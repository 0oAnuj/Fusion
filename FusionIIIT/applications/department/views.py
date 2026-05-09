from datetime import date
import json
import logging
from threading import Thread

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse  # ✅ FIXED
from django.db.models import Q
from django.shortcuts import get_object_or_404, render, redirect
from django.contrib.auth.models import User
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.db import close_old_connections
from django.core.cache import cache
from rest_framework.authtoken.models import Token

from applications.academic_information.models import Spi, Student
from applications.globals.models import (Designation, ExtraInfo,
                                         HoldsDesignation, Faculty)
# from applications.eis.models import (faculty_about, emp_research_projects)  # Temporarily disabled

# from notification.views import department_notif  # Temporarily disabled
from .models import (
    SpecialRequest,
    Announcements,
    DepartmentFeedback,
    StockRequest,
    StockAllocation,
    DepartmentInformation,
    DepartmentLab,
    DepartmentFacility,
)
from .services import (
    StockWorkflowError,
    list_stock_requests,
    create_stock_request,
    approve_stock_request,
    reject_stock_request,
    allocate_stock,
)
from jsonschema import validate
from jsonschema.exceptions import ValidationError
import re


logger = logging.getLogger(__name__)

# BR-DEPT-014 supported event types
SUPPORTED_DEPARTMENT_NOTIFICATION_EVENTS = {
    "stock_request_created",
    "stock_request_approved",
    "stock_request_rejected",
    "stock_request_issued",
    "feedback_submitted",
    "announcement_created",
    "official_change_pending_approval",
}


def _resolve_user(request):
    if getattr(request, "user", None) and request.user.is_authenticated:
        return request.user

    auth_header = request.META.get("HTTP_AUTHORIZATION", "")
    if auth_header.startswith("Token "):
        token_key = auth_header.split(" ", 1)[1].strip()
        token_obj = Token.objects.filter(key=token_key).select_related("user").first()
        if token_obj:
            return token_obj.user

    return None


def _canonical_role(value):
    role_text = (value or "").strip().lower().replace("-", "_")

    if "student" in role_text:
        return "student"
    if "professor" in role_text or "faculty" in role_text:
        return "faculty"
    if "hod" in role_text:
        return "hod"
    if "deptadmin" in role_text or "dept_admin" in role_text:
        return "dept_admin"

    return role_text


def _has_designation(user, allowed_designations):
    if not user:
        return False

    normalized_allowed = {_canonical_role(item) for item in allowed_designations}

    designation_names = user.holds_designations.values_list("designation__name", flat=True)
    for designation_name in designation_names:
        if _canonical_role(designation_name) in normalized_allowed:
            return True

    # Fallback for users whose role is stored in ExtraInfo.user_type but not in HoldsDesignation.
    extra = ExtraInfo.objects.filter(user=user).first()
    if extra and _canonical_role(extra.user_type) in normalized_allowed:
        return True

    return False


def _department_aliases(value):
    raw = (value or "").strip()
    upper = raw.upper().replace("_", " ")

    if upper in {"DS", "DESIGN"}:
        return ["DS", "Design"]
    if upper in {"NS", "NATURAL SCIENCE", "NATURAL_SCIENCE"}:
        return ["NS", "Natural Science"]

    return [raw] if raw else []


def _normalize_department(value):
    aliases = _department_aliases(value)
    return aliases[0] if aliases else ""


def _normalize_feedback_rating(value):
    rating_map = {
        "poor": 1,
        "good": 2,
        "excellent": 3,
    }

    raw = str(value).strip()
    if not raw:
        return None

    lowered = raw.lower()
    if lowered in rating_map:
        return rating_map[lowered]

    if raw.isdigit():
        numeric = int(raw)
        if numeric in {1, 2, 3}:
            return numeric

    return None


def _to_bool(value):
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    return text in {"1", "true", "yes", "y", "on"}


def _feedback_rating_label(value):
    label_map = {
        "1": "Poor",
        "2": "Good",
        "3": "Excellent",
        "poor": "Poor",
        "good": "Good",
        "excellent": "Excellent",
    }

    raw = str(value).strip().lower()
    return label_map.get(raw, str(value))


def _extract_feedback_lifecycle(remark):
    marker = "\n\n---META---\n"
    raw = remark or ""

    if marker not in raw:
        return raw.strip(), {
            "status": "Open",
            "resolution_remark": "",
            "resolved_by": None,
            "resolved_at": None,
            "closed_at": None,
            "escalated_to_hod": False,
            "updated_at": None,
            "submitted_by": None,
            "submitted_by_id": None,
        }

    user_remark, meta_raw = raw.split(marker, 1)
    try:
        meta = json.loads(meta_raw)
    except Exception:
        meta = {}

    return user_remark.strip(), {
        "status": meta.get("status", "Open"),
        "resolution_remark": meta.get("resolution_remark", ""),
        "resolved_by": meta.get("resolved_by"),
        "resolved_at": meta.get("resolved_at"),
        "closed_at": meta.get("closed_at"),
        "escalated_to_hod": bool(meta.get("escalated_to_hod", False)),
        "updated_at": meta.get("updated_at"),
        "submitted_by": meta.get("submitted_by"),
        "submitted_by_id": meta.get("submitted_by_id"),
    }


def _pack_feedback_lifecycle(user_remark, meta):
    marker = "\n\n---META---\n"
    cleaned_remark = (user_remark or "").strip()
    return f"{cleaned_remark}{marker}{json.dumps(meta, separators=(',', ':'))}"


def _is_feedback_resolution_authorized(user, selected_role=""):
    role_via_selected_role = _canonical_role(selected_role) in {"hod", "dept_admin"}
    role_via_designation = _has_designation(user, ["hod", "dept_admin", "deptadmin"])
    return role_via_selected_role or role_via_designation


def _notify_feedback_submitter(feedback, resolver_user, status):
    try:
        _, meta = _extract_feedback_lifecycle(feedback.remark)
        submitter = None

        submitter_id = meta.get("submitted_by_id")
        if submitter_id:
            submitter = User.objects.filter(id=submitter_id, is_active=True).first()

        if not submitter and meta.get("submitted_by"):
            submitter = User.objects.filter(username=meta.get("submitted_by"), is_active=True).first()

        if not submitter:
            return

        from notifications.signals import notify

        notify.send(
            sender=resolver_user,
            recipient=[submitter],
            url="/department",
            module="Department",
            verb=f"Your feedback #{feedback.id} was marked as {status}.",
            data={
                "event_type": "feedback_resolved",
                "feedback_id": feedback.id,
                "status": status,
                "department": feedback.department,
            },
        )
    except Exception:
        return


def _role_recipients(role_names, department=None):
    canonical_roles = {_canonical_role(name) for name in role_names}

    qs = (
        User.objects.filter(is_active=True)
        .select_related("extrainfo__department")
        .prefetch_related("holds_designations__designation")
    )

    if department and str(department).upper() != "ALL":
        aliases = _department_aliases(department)
        if aliases:
            qs = qs.filter(extrainfo__department__name__in=aliases)

    recipients = []
    for user in qs.distinct():
        designation_names = [
            item.designation.name
            for item in user.holds_designations.all()
            if getattr(item, "designation", None)
        ]

        matched_by_designation = any(
            _canonical_role(designation_name) in canonical_roles
            for designation_name in designation_names
        )

        matched_by_user_type = False
        extra = getattr(user, "extrainfo", None)
        if extra and extra.user_type:
            matched_by_user_type = _canonical_role(extra.user_type) in canonical_roles

        if matched_by_designation or matched_by_user_type:
            recipients.append(user)

    return recipients


def _event_recipients(event_type, context):
    context = context or {}
    department = context.get("department")
    requestor_user_id = context.get("requestor_user_id")
    recipients = []

    if event_type == "stock_request_created":
        recipients.extend(_role_recipients(["hod", "dept_admin", "deptadmin"], department=department))
    elif event_type in {"stock_request_approved", "stock_request_rejected", "stock_request_issued"}:
        if requestor_user_id:
            requestor = User.objects.filter(id=requestor_user_id, is_active=True).first()
            if requestor:
                recipients.append(requestor)
    elif event_type == "feedback_submitted":
        recipients.extend(_role_recipients(["hod", "dept_admin", "deptadmin"], department=department))
    elif event_type == "announcement_created":
        recipients.extend(_role_recipients(["faculty", "student"], department=department))
    elif event_type == "official_change_pending_approval":
        recipients.extend(_role_recipients(["hod"], department=department))

    unique = {}
    for user in recipients:
        unique[user.id] = user

    return list(unique.values())


def _event_verb(event_type, context):
    context = context or {}
    department = context.get("department") or "Department"
    item_name = context.get("item_name") or "item"

    if event_type == "stock_request_created":
        return f"New stock request created for {item_name} in {department}."
    if event_type == "stock_request_approved":
        return f"Your stock request for {item_name} has been approved."
    if event_type == "stock_request_rejected":
        return f"Your stock request for {item_name} has been rejected."
    if event_type == "stock_request_issued":
        return f"Stock issued: {item_name} ({context.get('quantity', 1)}) in {department}."
    if event_type == "feedback_submitted":
        return f"New department feedback submitted for {department}."
    if event_type == "announcement_created":
        return f"New announcement posted for {department}."
    if event_type == "official_change_pending_approval":
        return f"Official department/profile change request pending approval for {department}."
    return "Department event notification"


def _log_notification_retry(event_type, actor_user_id, context, recipient_ids, error_text):
    retry_key = "department_notification_retry_queue"
    queue = cache.get(retry_key, [])
    queue.append(
        {
            "event_type": event_type,
            "actor_user_id": actor_user_id,
            "context": context or {},
            "recipient_ids": recipient_ids or [],
            "error": error_text,
            "timestamp": timezone.now().isoformat(),
        }
    )
    cache.set(retry_key, queue[-500:], timeout=7 * 24 * 60 * 60)
    logger.error(
        "BR-DEPT-014 notification dispatch failed; logged for retry. event=%s recipients=%s error=%s",
        event_type,
        len(recipient_ids or []),
        error_text,
    )


def _dispatch_department_event_worker(event_type, actor_user_id, context):
    if event_type not in SUPPORTED_DEPARTMENT_NOTIFICATION_EVENTS:
        return

    try:
        close_old_connections()

        recipients = _event_recipients(event_type, context)
        if not recipients:
            return

        actor_user = User.objects.filter(id=actor_user_id, is_active=True).first() if actor_user_id else None
        if not actor_user:
            actor_user = User.objects.filter(is_superuser=True, is_active=True).first()
        if not actor_user:
            actor_user = User.objects.filter(is_active=True).order_by("id").first()
        if not actor_user:
            _log_notification_retry(
                event_type,
                actor_user_id,
                context,
                [user.id for user in recipients],
                "No active sender available",
            )
            return

        from notifications.signals import notify

        notify.send(
            sender=actor_user,
            recipient=recipients,
            url="/department",
            module="Department",
            verb=_event_verb(event_type, context),
            data={
                "event_type": event_type,
                "department": (context or {}).get("department"),
            },
        )
    except Exception as exc:
        _log_notification_retry(
            event_type,
            actor_user_id,
            context,
            [],
            str(exc),
        )
    finally:
        close_old_connections()


def _queue_department_event_notification(event_type, actor_user=None, context=None):
    if event_type not in SUPPORTED_DEPARTMENT_NOTIFICATION_EVENTS:
        return False

    worker = Thread(
        target=_dispatch_department_event_worker,
        args=(event_type, actor_user.id if actor_user else None, context or {}),
        daemon=True,
    )
    worker.start()
    return True


def _dispatch_system_notifications_async(sender_id, recipient_ids, title, message):
    try:
        close_old_connections()
        sender = User.objects.filter(id=sender_id).first()
        recipients = list(User.objects.filter(id__in=recipient_ids, is_active=True))
        if not sender or not recipients:
            return

        from notifications.signals import notify

        notify.send(
            sender=sender,
            recipient=recipients,
            url="/department",
            module="Department",
            verb=f"{title}: {message}",
        )
    except Exception:
        # Do not bubble async errors to request thread.
        return
    finally:
        close_old_connections()


def _parse_official_change_payload(change_request):
    payload = {}
    try:
        parsed = json.loads(change_request.remarks or "{}")
        if isinstance(parsed, dict):
            payload = parsed
    except Exception:
        payload = {}

    maker = getattr(change_request, "request_maker", None)
    maker_user = getattr(maker, "user", None)
    maker_department = getattr(getattr(maker, "department", None), "name", "")

    payload.setdefault("department", _normalize_department(payload.get("department") or maker_department))
    payload.setdefault("requested_by", maker_user.username if maker_user else None)
    payload.setdefault("phone_number", "")
    payload.setdefault("email", "")
    payload.setdefault("profile_name", "")
    payload.setdefault("profile_email", "")
    return payload


def _is_hod_approval_authorized(user, selected_role=""):
    _ = selected_role
    return _has_designation(user, ["hod"])


def _notify_official_change_decision(actor_user, decision, change_request, payload):
    if not actor_user:
        return

    department = _normalize_department(payload.get("department")) or ""
    recipients = _role_recipients(["dept_admin", "deptadmin"], department=department)

    requester = getattr(getattr(change_request, "request_maker", None), "user", None)
    if requester and requester.is_active:
        recipients.append(requester)

    unique_ids = []
    seen = set()
    for recipient in recipients:
        if recipient.id not in seen:
            seen.add(recipient.id)
            unique_ids.append(recipient.id)

    if not unique_ids:
        return

    message = (
        f"Official department change request #{change_request.id} has been {decision.lower()} by HOD."
    )

    Thread(
        target=_dispatch_system_notifications_async,
        args=(actor_user.id, unique_ids, "Official Change Decision", message),
        daemon=True,
    ).start()


# ---------------- EXISTING FUNCTIONS ---------------- #

def browse_announcements():
    cse_ann = Announcements.objects.filter(department="CSE")
    ece_ann = Announcements.objects.filter(department="ECE")
    me_ann = Announcements.objects.filter(department="ME")
    sm_ann = Announcements.objects.filter(department="SM")
    all_ann = Announcements.objects.filter(department="ALL")

    return {
        "cse": cse_ann,
        "ece": ece_ann,
        "me": me_ann,
        "sm": sm_ann,
        "all": all_ann
    }


def get_make_request(user_id):
    return SpecialRequest.objects.filter(request_maker=user_id)


def get_to_request(username):
    return SpecialRequest.objects.filter(request_receiver=username)


@login_required(login_url='/accounts/login')
def dep_main(request):
    user = request.user
    usrnm = get_object_or_404(User, username=request.user.username)

    user_info = ExtraInfo.objects.select_related('user', 'department').filter(user=usrnm).first()
    ann_maker_id = user_info.id
    user_info = ExtraInfo.objects.select_related('user', 'department').get(id=ann_maker_id)

    requests_made = get_make_request(user_info)

    fac_view = request.user.holds_designations.filter(designation__name='faculty').exists()
    student = request.user.holds_designations.filter(designation__name='student').exists()

    context = browse_announcements()
    context_f = faculty()

    if request.method == 'POST':
        SpecialRequest.objects.get_or_create(
            request_maker=user_info,
            request_date=date.today(),
            brief=request.POST.get('request_type', ''),
            request_details=request.POST.get('request_details', ''),
            status="Pending",
            remarks="--",
            request_receiver=request.POST.get('request_to', '')
        )

    if student:
        return render(request, "department/index.html", {
            "announcements": context,
            "fac_list": context_f,
            "requests_made": requests_made
        })
    elif fac_view:
        return HttpResponseRedirect("facView")
    else:
        return HttpResponseRedirect("staffView")


def faculty_view(request):
    usrnm = get_object_or_404(User, username=request.user.username)
    user_info = ExtraInfo.objects.select_related('user', 'department').filter(user=usrnm).first()

    requests_received = get_to_request(usrnm)

    if request.method == 'POST':
        Announcements.objects.get_or_create(
            maker_id=user_info,
            batch=request.POST.get('batch', ''),
            programme=request.POST.get('programme', ''),
            message=request.POST.get('announcement', ''),
            upload_announcement=request.FILES.get('upload_announcement'),
            department=request.POST.get('department'),
            ann_date=date.today()
        )

    context = browse_announcements()

    return render(request, 'department/dep_request.html', {
        "user_designation": user_info.user_type,
        "announcements": context,
        "request_to": requests_received
    })


def staff_view(request):
    return faculty_view(request)


@login_required(login_url='/accounts/login')
def all_students(request, bid):
    student_list = Student.objects.all()[:50]
    return render(request, 'department/AllStudents.html', {"student_list": student_list})


def faculty():
    cse_f = ExtraInfo.objects.filter(department__name='CSE', user_type='faculty')
    return {"cse_f": cse_f}


def approved(request):
    if request.method == 'POST':
        SpecialRequest.objects.filter(id=request.POST.get('id')).update(
            status="Approved",
            remarks=request.POST.get('remark')
        )
    return redirect('/dep/facView/')


def deny(request):
    if request.method == 'POST':
        SpecialRequest.objects.filter(id=request.POST.get('id')).update(
            status="Denied",
            remarks=request.POST.get('remark')
        )
    return redirect('/dep/facView/')


# ---------------- 🔥 NEW API FOR FRONTEND ---------------- #
from django.http import JsonResponse

def dep_api(request):
    try:
        # ❗ REMOVE dependency on login session
        user = _resolve_user(request)

        if user:
            fac = user.holds_designations.filter(designation__name='faculty').exists()
            student = user.holds_designations.filter(designation__name='student').exists()

            if fac:
                role = "faculty"
            elif student:
                role = "student"
            else:
                role = "staff"

            extra = ExtraInfo.objects.filter(user=user).first()
            dept = extra.department.name if extra and extra.department else "CSE"
        else:
            # ✅ fallback (IMPORTANT)
            role = "student"
            dept = "CSE"

        return JsonResponse({
            "user_designation": role,
            "department": dept
        })

    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def announcements_api(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        extra = ExtraInfo.objects.filter(user=user).first()
        if not extra:
            return JsonResponse({"error": "User department information not found"}, status=400)

        message = request.POST.get("message") or request.POST.get("announcement")
        programme = request.POST.get("programme", "")
        batch = request.POST.get("batch", "")
        department = request.POST.get("department", "ALL")

        if not message:
            return JsonResponse({"error": "Announcement message is required."}, status=400)

        announcement = Announcements.objects.create(
            maker_id=extra,
            batch=batch,
            programme=programme,
            message=message,
            department=department,
            upload_announcement=request.FILES.get("upload_announcement"),
            ann_date=date.today(),
        )

        _queue_department_event_notification(
            "announcement_created",
            actor_user=user,
            context={
                "department": department,
                "announcement_id": announcement.id,
            },
        )

        return JsonResponse({"success": True, "id": announcement.id}, status=201)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def announcements_data_api(request, branch):
    try:
        user = _resolve_user(request)
        
        # Check if user is HOD or Dept_Admin
        is_admin = False
        if user:
            selected_role = request.META.get("HTTP_X_SELECTED_ROLE") or ""
            is_admin = _canonical_role(selected_role) in {"hod", "dept_admin"} or _has_designation(user, ["hod", "dept_admin", "deptadmin"])
        
        # Get announcements for the branch
        query = Announcements.objects.filter(
            Q(department=branch) | Q(department="ALL")
        )
        
        # Filter out hidden announcements for non-admin users
        if not is_admin:
            query = query.filter(is_hidden=False)
        
        announcements = query.order_by("-ann_date")

        data = [
            {
                "id": ann.id,
                "maker_id": ann.maker_id.user.username,
                "ann_date": ann.ann_date.isoformat(),
                "message": ann.message,
                "batch": ann.batch,
                "department": ann.department,
                "programme": ann.programme,
                "is_hidden": ann.is_hidden,
            }
            for ann in announcements
        ]

        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def announcement_delete_api(request, announcement_id):
    if request.method != "DELETE":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        selected_role_from_payload = payload.get("selectedRole") or ""
        selected_role_from_header = request.META.get("HTTP_X_SELECTED_ROLE") or ""
        selected_role = selected_role_from_payload or selected_role_from_header

        can_remove_via_selected_role = _canonical_role(selected_role) in {"hod", "dept_admin"}
        can_remove_via_designation = _has_designation(user, ["hod", "dept_admin", "deptadmin"])

        if not can_remove_via_selected_role and not can_remove_via_designation:
            return JsonResponse({"error": "Only HOD or Dept_Admin can remove announcements"}, status=403)

        announcement = Announcements.objects.filter(id=announcement_id).first()
        if not announcement:
            return JsonResponse({"error": "Announcement not found"}, status=404)

        announcement.delete()
        return JsonResponse({"success": True})
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def announcement_hide_api(request, announcement_id):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        selected_role_from_payload = payload.get("selectedRole") or ""
        selected_role_from_header = request.META.get("HTTP_X_SELECTED_ROLE") or ""
        selected_role = selected_role_from_payload or selected_role_from_header

        can_hide_via_selected_role = _canonical_role(selected_role) in {"hod", "dept_admin"}
        can_hide_via_designation = _has_designation(user, ["hod", "dept_admin", "deptadmin"])

        if not can_hide_via_selected_role and not can_hide_via_designation:
            return JsonResponse({"error": "Only HOD or Dept_Admin can hide announcements"}, status=403)

        announcement = Announcements.objects.filter(id=announcement_id).first()
        if not announcement:
            return JsonResponse({"error": "Announcement not found"}, status=404)

        is_hidden = payload.get("is_hidden", True)
        announcement.is_hidden = is_hidden
        announcement.save()
        
        return JsonResponse({
            "success": True,
            "is_hidden": announcement.is_hidden
        })
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def announcement_edit_api(request, announcement_id):
    if request.method != "PUT":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        selected_role_from_payload = payload.get("selectedRole") or ""
        selected_role_from_header = request.META.get("HTTP_X_SELECTED_ROLE") or ""
        selected_role = selected_role_from_payload or selected_role_from_header

        can_edit_via_selected_role = _canonical_role(selected_role) in {"hod", "dept_admin"}
        can_edit_via_designation = _has_designation(user, ["hod", "dept_admin", "deptadmin"])

        if not can_edit_via_selected_role and not can_edit_via_designation:
            return JsonResponse({"error": "Only HOD or Dept_Admin can edit announcements"}, status=403)

        announcement = Announcements.objects.filter(id=announcement_id).first()
        if not announcement:
            return JsonResponse({"error": "Announcement not found"}, status=404)

        # Update fields if provided
        if "message" in payload:
            announcement.message = payload["message"]
        
        announcement.save()
        
        return JsonResponse({
            "success": True,
            "announcement": {
                "id": announcement.id,
                "message": announcement.message,
                "ann_date": announcement.ann_date.isoformat() if announcement.ann_date else None,
                "department": announcement.department,
                "is_hidden": announcement.is_hidden,
            }
        })
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def faculty_data_api(request, branch):
    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        branch_aliases = {
            "DS": "Design",
            "Natural_Science": "Natural Science",
            "NS": "Natural Science",
        }
        normalized_branch = branch_aliases.get(branch, branch)
        branch_with_spaces = normalized_branch.replace("_", " ")

        faculty_qs = (
            ExtraInfo.objects
            .select_related("user", "department")
            .filter(
                Q(department__name__iexact=normalized_branch)
                | Q(department__name__iexact=branch_with_spaces),
                Q(user_type="faculty")
                | Q(user__holds_designations__designation__name="faculty"),
            )
            .distinct()
            .order_by("id")
        )

        data = [
            {
                "id": item.id,
                "title": item.title,
                "research_interest": None,
                "place_of_cabin": None,
                "orchid_id": None,
                "google_scholar_link": None,
                "highest_qualification": None,
            }
            for item in faculty_qs
        ]

        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def all_students_api(request, bid):
    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        match = re.match(r"^([a-zA-Z]+)(\d+)(.+)$", bid or "")
        if not match:
            return JsonResponse({"error": "Invalid student category format"}, status=400)

        category_prefix, year_index_raw, branch_raw = match.groups()
        year_index = int(year_index_raw)

        programme_map = {
            "btech": "B.Tech",
            "bdes": "B.Des",
            "mtech": "M.Tech",
            "phd": "PhD",
        }

        category_key = category_prefix.lower()
        programme = programme_map.get(category_key)
        if not programme:
            return JsonResponse({"error": "Unsupported student category"}, status=400)

        branch_aliases = {
            "DS": "Design",
            "DESIGN": "Design",
            "NATURAL_SCIENCE": "Natural Science",
            "NATURAL SCIENCE": "Natural Science",
            "NS": "Natural Science",
        }
        normalized_branch = branch_aliases.get(branch_raw.upper(), branch_raw.replace("_", " "))

        now = date.today()
        current_academic_year = now.year if now.month >= 8 else now.year - 1
        target_batch = current_academic_year - (year_index - 1)

        students_qs = (
            Student.objects
            .select_related("id__user", "id__department")
            .filter(programme=programme)
        )

        students_qs = students_qs.filter(
            Q(id__department__name__iexact=normalized_branch)
            | Q(specialization__iexact=normalized_branch)
        )

        # Primary filter by requested study year. Fallback to all rows for that branch/programme
        # if no records exist for the computed batch to keep UI useful with historical data.
        filtered_qs = students_qs.filter(batch=target_batch)
        if not filtered_qs.exists():
            filtered_qs = students_qs

        data = [
            {
                "id": item.id_id,
                "first_name": item.id.user.first_name,
                "specialization": item.id.department.name if item.id.department else normalized_branch,
                "programme": item.programme,
                "batch": item.batch,
                "hall_no": item.hall_no,
                "room_no": (
                    item.room_no
                    if item.room_no and str(item.room_no).strip().lower() != "null"
                    else "N/A"
                ),
            }
            for item in filtered_qs.order_by("id_id")
        ]

        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def alumni_data_api(request, category, branch):
    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        programme_map = {
            "btech": "B.Tech",
            "mtech": "M.Tech",
            "phd": "PhD",
        }
        programme = programme_map.get((category or "").lower())
        if not programme:
            return JsonResponse({"error": "Unsupported alumni category"}, status=400)

        branch_aliases = {
            "DS": "Design",
            "DESIGN": "Design",
            "NATURAL_SCIENCE": "Natural Science",
            "NATURAL SCIENCE": "Natural Science",
            "NS": "Natural Science",
        }
        normalized_branch = branch_aliases.get((branch or "").upper(), (branch or "").replace("_", " "))

        now = date.today()
        current_academic_year = now.year if now.month >= 8 else now.year - 1

        tenure_by_programme = {
            "B.Tech": 4,
            "M.Tech": 2,
            "PhD": 5,
        }
        alumni_cutoff_batch = current_academic_year - tenure_by_programme.get(programme, 1)

        alumni_qs = (
            Student.objects
            .select_related("id__user", "id__department")
            .filter(programme=programme)
            .filter(
                Q(id__department__name__iexact=normalized_branch)
                | Q(specialization__iexact=normalized_branch)
            )
            .filter(batch__lte=alumni_cutoff_batch)
            .order_by("-batch", "id_id")
        )

        data = [
            {
                "id": item.id_id,
                "name": f"{item.id.user.first_name} {item.id.user.last_name}".strip() or item.id.user.username,
                "department": item.id.department.name if item.id.department else normalized_branch,
                "year": f"Batch {item.batch}",
            }
            for item in alumni_qs
        ]

        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def create_department_feedback(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8"))

        selected_role_from_payload = (payload.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_payload or selected_role_from_header
        feedback_role_via_selected_role = selected_role in {"student", "faculty"}

        if not feedback_role_via_selected_role and not _has_designation(user, ["student", "faculty"]):
            return JsonResponse({"error": "Only students or faculty can submit feedback"}, status=403)

        department = _normalize_department(payload.get("department", "ALL"))
        rating = payload.get("rating", "Good")
        remark = payload.get("remark", "")

        if not department or not rating:
            return JsonResponse({"error": "Department and rating are required."}, status=400)

        normalized_rating = _normalize_feedback_rating(rating)
        if normalized_rating is None:
            return JsonResponse({"error": "Rating must be Poor, Good, Excellent, or 1/2/3."}, status=400)

        feedback = DepartmentFeedback.objects.create(
            department=department,
            rating=normalized_rating,
            remark=_pack_feedback_lifecycle(
                remark,
                {
                    "status": "Open",
                    "resolution_remark": "",
                    "resolved_by": None,
                    "resolved_at": None,
                    "closed_at": None,
                    "escalated_to_hod": False,
                    "updated_at": timezone.now().isoformat(),
                    "submitted_by": user.username,
                    "submitted_by_id": user.id,
                },
            ),
        )

        _queue_department_event_notification(
            "feedback_submitted",
            actor_user=user,
            context={
                "department": department,
                "feedback_id": feedback.id,
            },
        )

        return JsonResponse({"success": True, "id": feedback.id}, status=201)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def list_department_feedback(request):
    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        selected_role_from_query = (request.GET.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_query or selected_role_from_header
        # Feedback review is reserved for HOD and Dept Admin roles.
        if not _is_feedback_resolution_authorized(user, selected_role):
            return JsonResponse({"error": "Only HOD or Dept_Admin can view feedback list"}, status=403)

        department_filter = _normalize_department(request.GET.get("department", ""))
        feedback_list = DepartmentFeedback.objects.all().order_by("-created_at")
        if department_filter:
            feedback_list = feedback_list.filter(department__in=_department_aliases(department_filter))

        data = [
            {
                "id": item.id,
                "department": item.department,
                "rating": _feedback_rating_label(item.rating),
                "remark": _extract_feedback_lifecycle(item.remark)[0],
                "status": _extract_feedback_lifecycle(item.remark)[1]["status"],
                "resolution_remark": _extract_feedback_lifecycle(item.remark)[1]["resolution_remark"],
                "submitted_by": _extract_feedback_lifecycle(item.remark)[1]["submitted_by"],
                "resolved_by": _extract_feedback_lifecycle(item.remark)[1]["resolved_by"],
                "resolved_at": _extract_feedback_lifecycle(item.remark)[1]["resolved_at"],
                "closed_at": _extract_feedback_lifecycle(item.remark)[1]["closed_at"],
                "escalated_to_hod": _extract_feedback_lifecycle(item.remark)[1]["escalated_to_hod"],
                "updated_at": _extract_feedback_lifecycle(item.remark)[1]["updated_at"],
                "created_at": item.created_at.isoformat(),
            }
            for item in feedback_list
        ]
        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def my_department_feedback(request):
    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        if not _has_designation(user, ["student", "faculty"]):
            return JsonResponse({"error": "Only students or faculty can view submitted feedback"}, status=403)

        department_filter = _normalize_department(request.GET.get("department", ""))
        feedback_list = DepartmentFeedback.objects.all().order_by("-created_at")
        if department_filter:
            feedback_list = feedback_list.filter(department__in=_department_aliases(department_filter))

        mine = []
        for item in feedback_list:
            user_remark, meta = _extract_feedback_lifecycle(item.remark)
            submitted_by_id = meta.get("submitted_by_id")
            submitted_by_name = (meta.get("submitted_by") or "").strip().lower()

            is_owner = (submitted_by_id == user.id) or (submitted_by_name and submitted_by_name == user.username.lower())
            if not is_owner:
                continue

            mine.append(
                {
                    "id": item.id,
                    "department": item.department,
                    "rating": _feedback_rating_label(item.rating),
                    "remark": user_remark,
                    "status": meta.get("status", "Open"),
                    "resolution_remark": meta.get("resolution_remark", ""),
                    "resolved_by": meta.get("resolved_by"),
                    "resolved_at": meta.get("resolved_at"),
                    "closed_at": meta.get("closed_at"),
                    "updated_at": meta.get("updated_at"),
                    "created_at": item.created_at.isoformat(),
                }
            )

        return JsonResponse(mine, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def department_feedback_lifecycle_api(request, feedback_id):
    if request.method not in {"POST", "PATCH"}:
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        selected_role_from_payload = (payload.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_payload or selected_role_from_header

        # BR-DEPT-009: only Dept_Admin or HOD may resolve/close feedback.
        if not _is_feedback_resolution_authorized(user, selected_role):
            return JsonResponse({"error": "Only HOD or Dept_Admin can update feedback lifecycle"}, status=403)

        feedback = DepartmentFeedback.objects.filter(id=feedback_id).first()
        if not feedback:
            return JsonResponse({"error": "Feedback not found"}, status=404)

        action_raw = (payload.get("action") or "").strip().lower()
        action = {
            "close": "unresolvable",
            "escalate": "underprocess",
            "under_process": "underprocess",
        }.get(action_raw, action_raw)
        resolution_remark = (payload.get("resolutionRemark") or payload.get("resolution_remark") or "").strip()
        user_remark, meta = _extract_feedback_lifecycle(feedback.remark)
        now_iso = timezone.now().isoformat()

        if action == "resolve":
            meta["status"] = "Resolved"
            meta["resolved_by"] = user.username
            meta["resolved_at"] = now_iso
            meta["closed_at"] = None
            meta["escalated_to_hod"] = False
            if resolution_remark:
                meta["resolution_remark"] = resolution_remark
            meta["updated_at"] = now_iso
            feedback.remark = _pack_feedback_lifecycle(user_remark, meta)
            feedback.save(update_fields=["remark"])
            _notify_feedback_submitter(feedback, user, meta["status"])
        elif action == "unresolvable":
            meta["status"] = "Unresolvable"
            meta["resolved_by"] = user.username
            meta["closed_at"] = now_iso
            if not meta.get("resolved_at"):
                meta["resolved_at"] = now_iso
            meta["escalated_to_hod"] = False
            if resolution_remark:
                meta["resolution_remark"] = resolution_remark
            meta["updated_at"] = now_iso
            feedback.remark = _pack_feedback_lifecycle(user_remark, meta)
            feedback.save(update_fields=["remark"])
            _notify_feedback_submitter(feedback, user, meta["status"])
        elif action == "underprocess":
            meta["status"] = "Under Process"
            meta["resolved_by"] = user.username
            meta["resolved_at"] = None
            meta["closed_at"] = None
            meta["escalated_to_hod"] = False
            if resolution_remark:
                meta["resolution_remark"] = resolution_remark
            meta["updated_at"] = now_iso
            feedback.remark = _pack_feedback_lifecycle(user_remark, meta)
            feedback.save(update_fields=["remark"])
            _notify_feedback_submitter(feedback, user, meta["status"])
        elif action == "remark":
            if not resolution_remark:
                return JsonResponse({"error": "resolutionRemark is required for remark action"}, status=400)
            meta["resolution_remark"] = resolution_remark
            meta["updated_at"] = now_iso
            feedback.remark = _pack_feedback_lifecycle(user_remark, meta)
            feedback.save(update_fields=["remark"])
        else:
            return JsonResponse({"error": "Unsupported lifecycle action"}, status=400)

        return JsonResponse(
            {
                "success": True,
                "id": feedback.id,
                "status": meta["status"],
                "resolution_remark": meta["resolution_remark"],
                "resolved_by": meta["resolved_by"],
                "resolved_at": meta["resolved_at"],
                "closed_at": meta["closed_at"],
                "escalated_to_hod": meta["escalated_to_hod"],
            }
        )
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def send_system_notifications_api(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        selected_role_from_payload = (payload.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_payload or selected_role_from_header

        if not _is_feedback_resolution_authorized(user, selected_role):
            return JsonResponse({"error": "Only HOD or Dept_Admin can send system notifications"}, status=403)

        title = (payload.get("title") or "").strip()
        message = (payload.get("message") or "").strip()
        recipient_group = (payload.get("recipient") or "all").strip().lower()

        if not title or not message:
            return JsonResponse({"error": "Title and message are required"}, status=400)

        if recipient_group not in {"all", "faculty", "students", "admins"}:
            return JsonResponse({"error": "Invalid recipient group"}, status=400)

        recipients_qs = User.objects.filter(is_active=True)
        if recipient_group == "faculty":
            recipients_qs = recipients_qs.filter(holds_designations__designation__name__iexact="faculty")
        elif recipient_group == "students":
            recipients_qs = recipients_qs.filter(holds_designations__designation__name__iexact="student")
        elif recipient_group == "admins":
            recipients_qs = recipients_qs.filter(
                Q(holds_designations__designation__name__iexact="hod")
                | Q(holds_designations__designation__name__iexact="dept_admin")
                | Q(holds_designations__designation__name__iexact="deptadmin")
            )

        recipients = list(recipients_qs.distinct())
        if not recipients:
            return JsonResponse({"success": True, "dispatched": 0})

        recipient_ids = [item.id for item in recipients]
        worker = Thread(
            target=_dispatch_system_notifications_async,
            args=(user.id, recipient_ids, title, message),
            daemon=True,
        )
        worker.start()

        return JsonResponse(
            {
                "success": True,
                "queued": True,
                "dispatched": len(recipient_ids),
                "failed": 0,
            },
            status=202,
        )
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def stock_requests_api(request):
    if request.method == "GET":
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        selected_role_from_query = (request.GET.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_query or selected_role_from_header

        is_hod = selected_role == "hod" or _has_designation(user, ["hod"])
        is_dept_admin = selected_role in {"dept_admin", "deptadmin"} or _has_designation(
            user,
            ["dept_admin", "deptadmin"],
        )
        is_faculty = selected_role in {"faculty", "professor"} or _has_designation(user, ["faculty"])

        if not (is_hod or is_dept_admin or is_faculty):
            return JsonResponse({"error": "Only faculty, HOD, or Dept_Admin can view stock requests"}, status=403)

        department = request.GET.get("department")
        status = request.GET.get("status")
        page = request.GET.get("page")
        page_size = request.GET.get("page_size")

        if page is not None and page_size is not None:
            data = list_stock_requests(
                department=department,
                status=status,
                page=page,
                page_size=page_size,
            )

            # Faculty can only see their own requests.
            if is_faculty and not (is_hod or is_dept_admin):
                username = user.username.lower()
                results = [
                    item
                    for item in data.get("results", [])
                    if (item.get("requested_by") or "").lower() == username
                ]
                data["results"] = results
                data["count"] = len(results)

            return JsonResponse(data, safe=False)

        data = list_stock_requests(department=department, status=status)

        if is_faculty and not (is_hod or is_dept_admin):
            username = user.username.lower()
            data = [
                item
                for item in data
                if (item.get("requested_by") or "").lower() == username
            ]

        return JsonResponse(data, safe=False)

    if request.method == "POST":
        try:
            user = _resolve_user(request)
            if not user:
                return JsonResponse({"error": "Authentication required"}, status=401)

            payload = json.loads(request.body.decode("utf-8"))
            selected_role_from_payload = (payload.get("selectedRole") or "").strip().lower()
            selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
            selected_role = selected_role_from_payload or selected_role_from_header
            faculty_via_selected_role = selected_role in {"faculty", "professor"}

            if not faculty_via_selected_role and not _has_designation(user, ["faculty"]):
                return JsonResponse({"error": "Only faculty can request stock"}, status=403)

            item_name = payload.get("itemName") or payload.get("item_name")
            quantity = payload.get("quantity", 1)
            department = payload.get("department", "ALL")
            description = payload.get("description", "")

            if not item_name or not quantity:
                return JsonResponse({"error": "Item name and quantity are required."}, status=400)

            requestor = ExtraInfo.objects.filter(user=user).first() if user else None

            stock_request = create_stock_request(
                item_name=item_name,
                quantity=quantity,
                department=department,
                description=description,
                requestor=requestor,
            )

            _queue_department_event_notification(
                "stock_request_created",
                actor_user=user,
                context={
                    "department": department,
                    "request_id": stock_request.id,
                    "item_name": stock_request.item_name,
                    "quantity": stock_request.quantity,
                },
            )

            return JsonResponse({"success": True, "id": stock_request.id}, status=201)
        except StockWorkflowError as exc:
            return JsonResponse({"error": exc.message}, status=exc.status_code)
        except json.JSONDecodeError:
            return JsonResponse({"error": "Invalid JSON."}, status=400)
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)

    return JsonResponse({"error": "Method not allowed"}, status=405)


@csrf_exempt
def stock_request_approve(request, request_id):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        selected_role_from_payload = (payload.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_payload or selected_role_from_header
        hod_via_selected_role = selected_role == "hod"

        if not hod_via_selected_role and not _has_designation(user, ["hod"]):
            return JsonResponse({"error": "Only HOD can approve stock requests"}, status=403)

        stock_request = approve_stock_request(request_id)

        _queue_department_event_notification(
            "stock_request_approved",
            actor_user=user,
            context={
                "department": stock_request.department,
                "request_id": stock_request.id,
                "item_name": stock_request.item_name,
                "quantity": stock_request.quantity,
                "requestor_user_id": (
                    stock_request.requested_by.user.id if stock_request.requested_by else None
                ),
            },
        )

        return JsonResponse({"success": True})
    except StockWorkflowError as exc:
        return JsonResponse({"error": exc.message}, status=exc.status_code)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def stock_request_reject(request, request_id):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        selected_role_from_payload = (payload.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_payload or selected_role_from_header
        hod_via_selected_role = selected_role == "hod"

        if not hod_via_selected_role and not _has_designation(user, ["hod"]):
            return JsonResponse({"error": "Only HOD can reject stock requests"}, status=403)

        stock_request = reject_stock_request(request_id)

        _queue_department_event_notification(
            "stock_request_rejected",
            actor_user=user,
            context={
                "department": stock_request.department,
                "request_id": stock_request.id,
                "item_name": stock_request.item_name,
                "quantity": stock_request.quantity,
                "requestor_user_id": (
                    stock_request.requested_by.user.id if stock_request.requested_by else None
                ),
            },
        )

        return JsonResponse({"success": True})
    except StockWorkflowError as exc:
        return JsonResponse({"error": exc.message}, status=exc.status_code)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def stock_allocation_api(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        payload = json.loads(request.body.decode("utf-8"))
        request_id = payload.get("requestId") or payload.get("request_id")
        item = payload.get("item")
        quantity = payload.get("quantity", 1)
        department = payload.get("department", "ALL")
        notes = payload.get("notes", "")

        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        selected_role_from_payload = (payload.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_payload or selected_role_from_header

        dept_admin_via_selected_role = selected_role in {"dept_admin", "deptadmin"}
        if not dept_admin_via_selected_role and not _has_designation(user, ["dept_admin", "deptadmin"]):
            return JsonResponse({"error": "Only Dept_Admin can allocate and issue stock"}, status=403)

        allocator = ExtraInfo.objects.filter(user=user).first() if user else None
        allocation = allocate_stock(
            request_id=request_id,
            item=item,
            quantity=quantity,
            department=department,
            notes=notes,
            allocator=allocator,
        )

        related_request = allocation.related_request
        _queue_department_event_notification(
            "stock_request_issued",
            actor_user=user,
            context={
                "department": allocation.department,
                "request_id": related_request.id if related_request else request_id,
                "item_name": allocation.item,
                "quantity": allocation.quantity,
                "requestor_user_id": (
                    related_request.requested_by.user.id
                    if related_request and related_request.requested_by
                    else None
                ),
            },
        )

        return JsonResponse({"success": True, "id": allocation.id}, status=201)
    except StockWorkflowError as exc:
        return JsonResponse({"error": exc.message}, status=exc.status_code)
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def department_details_api(request):
    try:
        user = _resolve_user(request)
        extra = ExtraInfo.objects.filter(user=user).first() if user else None
        if not extra:
            return JsonResponse({"error": "User department information not found"}, status=400)

        data = {
            "username": user.username if user else None,
            "full_name": f"{user.first_name} {user.last_name}".strip() if user else None,
            "email": user.email if user else None,
            "department": extra.department.name if extra.department else None,
            "user_type": extra.user_type,
            "designation": extra.designation.name if hasattr(extra, 'designation') and extra.designation else None,
        }
        return JsonResponse(data)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def information_api(request):
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        data = [
            {
                "id": info.id,
                "department": info.department,
                "department_name": info.department,
                "phone_number": info.phone_number,
                "email": info.email,
            }
            for info in DepartmentInformation.objects.all().order_by("department")
        ]
        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def information_update_create_api(request):
    if request.method not in ["PUT", "POST"]:
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        try:
            payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        except json.JSONDecodeError:
            payload = {}

        selected_role_from_payload = (payload.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_payload or selected_role_from_header

        # UC-010 actors: Dept_Admin and HOD.
        allowed_via_designation = _has_designation(user, ["dept_admin", "deptadmin", "hod"])
        if not allowed_via_designation:
            return JsonResponse({"error": "Only Dept_Admin or HOD can update department settings"}, status=403)

        department_raw = payload.get("department") or request.POST.get("department")
        phone_number = payload.get("phone_number") or request.POST.get("phone_number", "")
        email = payload.get("email") or request.POST.get("email", "")
        profile_name = (payload.get("profile_name") or payload.get("full_name") or "").strip()
        profile_email = (payload.get("profile_email") or "").strip()
        is_official = _to_bool(payload.get("is_official") or payload.get("official"))
        change_type = (payload.get("change_type") or "").strip().lower()
        if change_type == "official":
            is_official = True

        normalized_department = _normalize_department(department_raw)
        if not normalized_department:
            return JsonResponse({"error": "Department is required"}, status=400)

        if not phone_number and not email and not profile_name and not profile_email:
            return JsonResponse({"error": "At least one field must be provided for update"}, status=400)

        if email and "@" not in str(email):
            return JsonResponse({"error": "Invalid department email format"}, status=400)

        if profile_email and "@" not in str(profile_email):
            return JsonResponse({"error": "Invalid profile email format"}, status=400)

        extra = ExtraInfo.objects.filter(user=user).select_related("department").first()
        if not extra:
            return JsonResponse({"error": "User department information not found"}, status=400)

        # BR-DEPT-011: official department changes must stay pending until HOD approval.
        if is_official:
            official_payload = {
                "department": normalized_department,
                "phone_number": str(phone_number or ""),
                "email": str(email or ""),
                "profile_name": profile_name,
                "profile_email": profile_email,
                "requested_by": user.username,
                "selected_role": selected_role,
                "change_type": "official",
            }

            summary = (
                f"Official update: dept={normalized_department}; "
                f"phone={phone_number or '-'}; email={email or '-'}"
            )

            change_request = SpecialRequest.objects.create(
                request_maker=extra,
                request_date=timezone.now(),
                brief="OfficialDeptChange",
                request_details=summary[:200],
                status="Pending",
                remarks=json.dumps(official_payload, separators=(",", ":"))[:300],
                request_receiver="HOD",
            )

            _queue_department_event_notification(
                "official_change_pending_approval",
                actor_user=user,
                context={
                    "department": normalized_department,
                    "change_request_id": change_request.id,
                },
            )

            return JsonResponse(
                {
                    "success": True,
                    "pending_approval": True,
                    "request_id": change_request.id,
                    "message": "Official change request submitted and sent for HOD approval.",
                },
                status=202,
            )

        info, _ = DepartmentInformation.objects.update_or_create(
            department__iexact=normalized_department,
            defaults={
                "department": normalized_department,
                "phone_number": phone_number,
                "email": email,
            },
        )

        if profile_name:
            name_tokens = profile_name.split()
            user.first_name = name_tokens[0]
            user.last_name = " ".join(name_tokens[1:]) if len(name_tokens) > 1 else ""

        if profile_email:
            user.email = profile_email

        if profile_name or profile_email:
            user.save(update_fields=[
                field
                for field in ["first_name", "last_name", "email"]
                if (field in {"first_name", "last_name"} and profile_name) or (field == "email" and profile_email)
            ])

        return JsonResponse(
            {
                "id": info.id,
                "department": info.department,
                "phone_number": info.phone_number,
                "email": info.email,
                "pending_approval": False,
            }
        )
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def hod_list_api(request):
    """
    API endpoint to get list of all HODs with their contact information.
    Returns: [
        {
            "department": "CSE",
            "hod_name": "Dr. John Doe",
            "hod_email": "john@example.com",
            "hod_phone": "9876543210"
        }
    ]
    """
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        # Get all HOD designations and their current holders
        hod_designations = HoldsDesignation.objects.filter(
            designation__name__icontains="hod",
            working__isnull=False
        ).select_related("working", "designation").distinct()

        result = []

        for hod_record in hod_designations:
            hod_user = hod_record.working
            
            # Get user's extra info for phone and department
            extra_info = ExtraInfo.objects.filter(user=hod_user).select_related("department").first()
            
            if not extra_info or not extra_info.department:
                continue
            
            # Build HOD name, avoiding duplicate titles
            name_parts = []
            
            # Get cleaned title and names
            title = (extra_info.title or "").strip()
            first_name = (hod_user.first_name or "").strip()
            last_name = (hod_user.last_name or "").strip()
            
            # Add title if it exists and is not empty/NA
            if title and title not in ["NA", ""]:
                name_parts.append(title)
            
            # Add first name, removing title prefix if it exists
            if first_name:
                # Remove title prefix from first name if it starts with it
                if title and first_name.lower().startswith(title.lower()):
                    # Remove the title prefix and any extra spaces
                    first_name = first_name[len(title):].strip()
                
                if first_name:  # Only add if something remains
                    name_parts.append(first_name)
            
            # Add last name
            if last_name:
                name_parts.append(last_name)
            
            hod_name = " ".join(name_parts) if name_parts else hod_user.username
            
            # Get phone number
            phone_no = str(extra_info.phone_no) if extra_info.phone_no and extra_info.phone_no != 9999999999 else "NA"
            
            # Get email
            email = hod_user.email if hod_user.email else "NA"
            
            # Get department name
            department_name = extra_info.department.name if extra_info.department.name else "NA"
            
            result.append({
                "department": department_name,
                "hod_name": hod_name,
                "hod_email": email,
                "hod_phone": phone_no
            })

        # Sort by department name
        result.sort(key=lambda x: x["department"])
        
        return JsonResponse(result, safe=False)

    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def official_change_requests_api(request):
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        selected_role_from_query = (request.GET.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_query or selected_role_from_header

        # BR-DEPT-013: only HOD can review/approve official changes.
        if not _is_hod_approval_authorized(user, selected_role):
            return JsonResponse({"error": "Only HOD can review official department changes"}, status=403)

        status_filter = (request.GET.get("status") or "Pending").strip()
        requested_department = _normalize_department(request.GET.get("department") or "")
        extra = ExtraInfo.objects.filter(user=user).select_related("department").first()
        user_department = extra.department.name if extra and extra.department else ""

        requests_qs = (
            SpecialRequest.objects
            .select_related("request_maker__user", "request_maker__department")
            .filter(brief__iexact="OfficialDeptChange")
            .order_by("-request_date", "-id")
        )

        department_filter = requested_department or _normalize_department(user_department)
        if department_filter:
            requests_qs = requests_qs.filter(request_maker__department__name__in=_department_aliases(department_filter))

        if status_filter.lower() != "all":
            requests_qs = requests_qs.filter(status__iexact=status_filter)

        data = []
        for item in requests_qs:
            payload = _parse_official_change_payload(item)
            maker = getattr(item, "request_maker", None)
            maker_user = getattr(maker, "user", None)
            data.append(
                {
                    "id": item.id,
                    "status": item.status,
                    "requested_at": item.request_date.isoformat() if item.request_date else None,
                    "requested_by": maker_user.username if maker_user else payload.get("requested_by"),
                    "department": payload.get("department"),
                    "proposed_changes": {
                        "phone_number": payload.get("phone_number", ""),
                        "email": payload.get("email", ""),
                        "profile_name": payload.get("profile_name", ""),
                        "profile_email": payload.get("profile_email", ""),
                    },
                }
            )

        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def my_official_change_requests_api(request):
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        selected_role_from_query = (request.GET.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_query or selected_role_from_header

        # Request initiation actors for UC-010.
        if not _has_designation(user, ["dept_admin", "deptadmin", "hod"]):
            return JsonResponse({"error": "Only Dept_Admin or HOD can view official change history"}, status=403)

        status_filter = (request.GET.get("status") or "All").strip()

        requests_qs = (
            SpecialRequest.objects
            .select_related("request_maker__user", "request_maker__department")
            .filter(brief__iexact="OfficialDeptChange", request_maker__user=user)
            .order_by("-request_date", "-id")
        )

        if status_filter.lower() != "all":
            requests_qs = requests_qs.filter(status__iexact=status_filter)

        data = []
        for item in requests_qs:
            payload = _parse_official_change_payload(item)
            data.append(
                {
                    "id": item.id,
                    "status": item.status,
                    "requested_at": item.request_date.isoformat() if item.request_date else None,
                    "department": payload.get("department"),
                    "proposed_changes": {
                        "phone_number": payload.get("phone_number", ""),
                        "email": payload.get("email", ""),
                        "profile_name": payload.get("profile_name", ""),
                        "profile_email": payload.get("profile_email", ""),
                    },
                }
            )

        return JsonResponse(data, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def official_change_request_decision_api(request, request_id):
    if request.method not in {"POST", "PATCH"}:
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        selected_role_from_payload = (payload.get("selectedRole") or "").strip().lower()
        selected_role_from_header = (request.META.get("HTTP_X_SELECTED_ROLE") or "").strip().lower()
        selected_role = selected_role_from_payload or selected_role_from_header

        # BR-DEPT-013 enforcement.
        if not _is_hod_approval_authorized(user, selected_role):
            return JsonResponse({"error": "Only HOD can approve/reject official department changes"}, status=403)

        decision = (payload.get("action") or "").strip().lower()
        if decision not in {"approve", "reject"}:
            return JsonResponse({"error": "Action must be 'approve' or 'reject'"}, status=400)

        change_request = (
            SpecialRequest.objects
            .select_related("request_maker__user", "request_maker__department")
            .filter(id=request_id, brief__iexact="OfficialDeptChange")
            .first()
        )
        if not change_request:
            return JsonResponse({"error": "Official change request not found"}, status=404)

        if str(change_request.status).lower() != "pending":
            return JsonResponse({"error": "This request is already processed"}, status=409)

        official_payload = _parse_official_change_payload(change_request)
        department = _normalize_department(official_payload.get("department"))

        if decision == "approve":
            if not department:
                return JsonResponse({"error": "Invalid official request payload: missing department"}, status=400)

            DepartmentInformation.objects.update_or_create(
                department__iexact=department,
                defaults={
                    "department": department,
                    "phone_number": str(official_payload.get("phone_number") or ""),
                    "email": str(official_payload.get("email") or ""),
                },
            )

            requester = getattr(getattr(change_request, "request_maker", None), "user", None)
            profile_name = str(official_payload.get("profile_name") or "").strip()
            profile_email = str(official_payload.get("profile_email") or "").strip()
            if requester and (profile_name or profile_email):
                update_fields = []
                if profile_name:
                    name_parts = profile_name.split()
                    requester.first_name = name_parts[0]
                    requester.last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""
                    update_fields.extend(["first_name", "last_name"])
                if profile_email:
                    requester.email = profile_email
                    update_fields.append("email")
                if update_fields:
                    requester.save(update_fields=list(dict.fromkeys(update_fields)))

            change_request.status = "Approved"
        else:
            # A1 flow: rejected updates are discarded and no data is applied.
            change_request.status = "Rejected"

        summary = f"{change_request.request_details} | Decision: {change_request.status} by {user.username}"
        change_request.request_details = summary[:200]
        change_request.save(update_fields=["status", "request_details"])

        _notify_official_change_decision(user, change_request.status, change_request, official_payload)

        return JsonResponse(
            {
                "success": True,
                "id": change_request.id,
                "status": change_request.status,
                "published": change_request.status == "Approved",
            }
        )
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def labs_api(request):
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        labs = [
            {
                "id": lab.id,
                "name": lab.name,
                "capacity": lab.capacity,
                "location": lab.location,
                "department": lab.department,
            }
            for lab in DepartmentLab.objects.all().order_by("name")
        ]
        return JsonResponse(labs, safe=False)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def labs_add_api(request):
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        try:
            payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        except json.JSONDecodeError:
            payload = {}

        name = payload.get("name") or request.POST.get("name")
        capacity = payload.get("capacity") or request.POST.get("capacity") or 0
        location = payload.get("location") or request.POST.get("location", "")
        department = payload.get("department") or request.POST.get("department")

        normalized_department = _normalize_department(department)
        if not name or not normalized_department:
            return JsonResponse({"error": "Lab name and department are required"}, status=400)

        lab = DepartmentLab.objects.create(
            name=name,
            capacity=int(capacity or 0),
            location=location,
            department=normalized_department,
        )

        return JsonResponse(
            {
                "id": lab.id,
                "name": lab.name,
                "capacity": lab.capacity,
                "location": lab.location,
                "department": lab.department,
            },
            status=201,
        )
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def labs_delete_api(request):
    if request.method != "DELETE":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        lab_ids = payload.get("lab_ids", [])

        if not isinstance(lab_ids, list) or not lab_ids:
            return JsonResponse({"error": "lab_ids must be a non-empty list"}, status=400)

        deleted_count, _ = DepartmentLab.objects.filter(id__in=lab_ids).delete()
        return JsonResponse({"success": True, "deleted": deleted_count})
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def facilities_api(request):
    if request.method == "GET":
        try:
            facilities = [
                {
                    "id": facility.id,
                    "name": facility.name,
                    "branch": facility.branch,
                    "location": facility.location,
                    "amount": facility.amount,
                    "picture": facility.picture.url if facility.picture else None,
                }
                for facility in DepartmentFacility.objects.all().order_by("name")
            ]
            return JsonResponse(facilities, safe=False)
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)

    if request.method == "POST":
        try:
            user = _resolve_user(request)
            if not user:
                return JsonResponse({"error": "Authentication required"}, status=401)

            name = request.POST.get("name")
            branch = request.POST.get("branch")
            location = request.POST.get("location", "")
            amount = request.POST.get("amount") or 0
            picture = request.FILES.get("picture")

            normalized_branch = _normalize_department(branch)
            if not name or not normalized_branch:
                return JsonResponse({"error": "Facility name and branch are required"}, status=400)

            facility = DepartmentFacility.objects.create(
                name=name,
                branch=normalized_branch,
                location=location,
                amount=int(amount or 0),
                picture=picture,
            )

            return JsonResponse(
                {
                    "id": facility.id,
                    "name": facility.name,
                    "branch": facility.branch,
                    "location": facility.location,
                    "amount": facility.amount,
                    "picture": facility.picture.url if facility.picture else None,
                },
                status=201,
            )
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)

    return JsonResponse({"error": "Method not allowed"}, status=405)


@csrf_exempt
def facilities_delete_api(request):
    if request.method != "DELETE":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    try:
        user = _resolve_user(request)
        if not user:
            return JsonResponse({"error": "Authentication required"}, status=401)

        payload = json.loads(request.body.decode("utf-8")) if request.body else {}
        facility_ids = payload.get("facility_ids", [])

        if not isinstance(facility_ids, list) or not facility_ids:
            return JsonResponse({"error": "facility_ids must be a non-empty list"}, status=400)

        deleted_count, _ = DepartmentFacility.objects.filter(id__in=facility_ids).delete()
        return JsonResponse({"success": True, "deleted": deleted_count})
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)