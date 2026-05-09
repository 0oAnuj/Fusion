from __future__ import annotations

from datetime import date
from unittest.mock import patch

from django.http import HttpResponse
from django.contrib.auth.models import User

from applications.department.models import Announcements, DepartmentFeedback, SpecialRequest, StockRequest

from .conftest import UCTestBase


class UCMetaMixin:
    def set_uc_meta(
        self,
        test_id,
        uc_id,
        category,
        scenario,
        preconditions,
        input_action,
        expected_result,
    ):
        self._test_id = test_id
        self._uc_id = uc_id
        self._test_category = category
        self._scenario = scenario
        self._preconditions = preconditions
        self._input_action = input_action
        self._expected_result = expected_result


class TestUC01_SubmitDepartmentFeedback(UCMetaMixin, UCTestBase):
    """DEPT-UC-001: Users submit department feedback."""

    def test_hp01_submit_feedback_valid_payload(self):
        self.set_uc_meta(
            "DEPT-UC-001-HP-01",
            "DEPT-UC-001",
            "Happy Path",
            "Submit feedback with required fields",
            "Department feedback API available",
            "POST /dep/api/department-feedback/ with valid JSON",
            "Feedback entry is created",
        )

        self.login_as_student()
        payload = {"department": "CSE", "rating": "Excellent", "remark": "Useful portal"}
        response = self.api_post(
            "/dep/api/department-feedback/",
            payload,
            expected_status=None,
        )

        data = response.json()
        if response.status_code == 201 and data.get("success"):
            self._record_result("Feedback created", "Pass", str(data))
        else:
            self._record_result("Feedback creation failed", "Fail", str(data))
            self.fail(f"Expected 201 success, got {response.status_code}: {data}")

    def test_ap01_submit_feedback_without_remark(self):
        self.set_uc_meta(
            "DEPT-UC-001-AP-01",
            "DEPT-UC-001",
            "Alternate Path",
            "Submit feedback with optional remark omitted",
            "Department feedback API available",
            "POST /dep/api/department-feedback/ with department and rating",
            "Feedback entry is created",
        )

        self.login_as_student()
        payload = {"department": "CSE", "rating": "Good"}
        response = self.api_post(
            "/dep/api/department-feedback/",
            payload,
            expected_status=None,
        )
        data = response.json()

        if response.status_code == 201 and data.get("success"):
            self._record_result("Feedback created without remark", "Pass", str(data))
        else:
            self._record_result("Alternate path failed", "Fail", str(data))
            self.fail(f"Expected 201 success, got {response.status_code}: {data}")

    def test_ex01_submit_feedback_malformed_json(self):
        self.set_uc_meta(
            "DEPT-UC-001-EX-01",
            "DEPT-UC-001",
            "Exception",
            "Send malformed JSON",
            "Department feedback API available",
            "POST /dep/api/department-feedback/ with malformed JSON",
            "Request rejected with invalid JSON error",
        )

        self.login_as_student()
        response = self.api_post_raw(
            "/dep/api/department-feedback/",
            raw_body="{bad-json",
            expected_status=None,
        )
        data = response.json()

        if response.status_code == 400 and "error" in data:
            self._record_result("Malformed JSON rejected", "Pass", str(data))
        else:
            self._record_result("Malformed JSON not rejected", "Fail", str(data))
            self.fail(f"Expected 400 invalid JSON, got {response.status_code}: {data}")


class TestUC02_CreateAndListStockRequests(UCMetaMixin, UCTestBase):
    """DEPT-UC-002: Users create and list stock requests."""

    def test_hp01_create_stock_request(self):
        self.set_uc_meta(
            "DEPT-UC-002-HP-01",
            "DEPT-UC-002",
            "Happy Path",
            "Create stock request with required fields",
            "Stock request API available",
            "POST /dep/api/stock-requests/ with valid JSON",
            "Stock request is created with pending status",
        )

        self.login_as_staff()
        payload = {
            "itemName": "Whiteboard Marker",
            "quantity": 10,
            "department": "CSE",
            "description": "For classrooms",
        }
        response = self.api_post(
            "/dep/api/stock-requests/",
            payload,
            expected_status=None,
        )
        data = response.json()

        created = StockRequest.objects.filter(item_name="Whiteboard Marker", department="CSE").exists()
        if response.status_code == 201 and data.get("success") and created:
            self._record_result("Stock request created", "Pass", str(data))
        else:
            self._record_result("Stock request creation failed", "Fail", str(data))
            self.fail(f"Expected created stock request, got {response.status_code}: {data}")

    def test_ap01_list_stock_requests_by_department(self):
        self.set_uc_meta(
            "DEPT-UC-002-AP-01",
            "DEPT-UC-002",
            "Alternate Path",
            "List stock requests using department filter",
            "Stock requests exist for multiple departments",
            "GET /dep/api/stock-requests/?department=CSE",
            "Only CSE requests are returned",
        )

        StockRequest.objects.create(item_name="Projector", quantity=1, department="CSE", description="Lab")
        StockRequest.objects.create(item_name="Spare Fan", quantity=2, department="ME", description="Workshop")

        response = self.api_get(
            "/dep/api/stock-requests/?department=CSE",
            expected_status=None,
        )
        data = response.json()
        only_cse = isinstance(data, list) and all(item.get("department") == "CSE" for item in data)

        if response.status_code == 200 and only_cse:
            self._record_result("Department-filtered list returned", "Pass", str(data))
        else:
            self._record_result("Department filter behavior incorrect", "Fail", str(data))
            self.fail(f"Expected only CSE requests, got {response.status_code}: {data}")

    def test_ex01_create_stock_request_missing_item_name(self):
        self.set_uc_meta(
            "DEPT-UC-002-EX-01",
            "DEPT-UC-002",
            "Exception",
            "Create stock request without itemName",
            "Stock request API available",
            "POST /dep/api/stock-requests/ with missing itemName",
            "Request rejected with validation error",
        )

        self.login_as_staff()
        payload = {"quantity": 5, "department": "CSE"}
        response = self.api_post(
            "/dep/api/stock-requests/",
            payload,
            expected_status=None,
        )
        data = response.json()

        if response.status_code == 400 and "error" in data:
            self._record_result("Missing itemName rejected", "Pass", str(data))
        else:
            self._record_result("Missing itemName unexpectedly accepted", "Fail", str(data))
            self.fail(f"Expected 400 validation error, got {response.status_code}: {data}")


class TestUC03_ViewDepartmentLandingProfile(UCMetaMixin, UCTestBase):
    def test_hp01_authenticated_user_gets_profile(self):
        self.set_uc_meta(
            "DEPT-UC-003-HP-01",
            "DEPT-UC-003",
            "Happy Path",
            "Authenticated user fetches dep-main profile",
            "User session is active",
            "GET /dep/api/dep-main/",
            "Response contains user_designation and department",
        )
        self.login_as_student()
        response = self.api_get("/dep/api/dep-main/", expected_status=None)
        data = response.json()
        ok = response.status_code == 200 and "user_designation" in data and "department" in data
        self._record_result("Profile response validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ap01_unauthenticated_user_gets_fallback(self):
        self.set_uc_meta(
            "DEPT-UC-003-AP-01",
            "DEPT-UC-003",
            "Alternate Path",
            "Unauthenticated user fetches dep-main profile",
            "No active session",
            "GET /dep/api/dep-main/",
            "Fallback designation and department returned",
        )
        self.logout()
        response = self.api_get("/dep/api/dep-main/", expected_status=None)
        data = response.json()
        ok = response.status_code == 200 and data.get("department") == "CSE"
        self._record_result("Fallback profile path checked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ex01_dep_main_internal_error(self):
        self.set_uc_meta(
            "DEPT-UC-003-EX-01",
            "DEPT-UC-003",
            "Exception",
            "Internal error while resolving profile",
            "Unhandled runtime error",
            "GET /dep/api/dep-main/",
            "Error response is returned",
        )
        self.login_as_student()
        with patch("applications.department.views.ExtraInfo.objects.filter", side_effect=Exception("boom")):
            response = self.api_get("/dep/api/dep-main/", expected_status=None)
        data = response.json()
        ok = response.status_code == 500 and "error" in data
        self._record_result("Internal error handling validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestUC04_CreateAnnouncement(UCMetaMixin, UCTestBase):
    def test_hp01_create_announcement_with_message(self):
        self.set_uc_meta(
            "DEPT-UC-004-HP-01",
            "DEPT-UC-004",
            "Happy Path",
            "Create announcement with required message",
            "Authenticated user with department info",
            "POST /dep/api/announcements/ with message and department",
            "Announcement is created",
        )
        self.login_as_staff()
        response = self.api_post_form(
            "/dep/api/announcements/",
            data={"message": "Exam postponed", "department": "CSE", "programme": "B.Tech", "batch": "2021"},
            expected_status=None,
        )
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Announcement creation checked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ap01_create_announcement_with_defaults(self):
        self.set_uc_meta(
            "DEPT-UC-004-AP-01",
            "DEPT-UC-004",
            "Alternate Path",
            "Create announcement with optional fields omitted",
            "Authenticated user with department info",
            "POST /dep/api/announcements/ with message only",
            "Announcement is created with defaults",
        )
        self.login_as_staff()
        response = self.api_post_form(
            "/dep/api/announcements/",
            data={"message": "Lab closed"},
            expected_status=None,
        )
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Announcement default field path checked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ex01_create_announcement_without_message(self):
        self.set_uc_meta(
            "DEPT-UC-004-EX-01",
            "DEPT-UC-004",
            "Exception",
            "Create announcement without message",
            "Authenticated user with department info",
            "POST /dep/api/announcements/ without message",
            "Validation error for missing message",
        )
        self.login_as_staff()
        response = self.api_post_form("/dep/api/announcements/", data={"department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 400 and "error" in data
        self._record_result("Missing message rejected", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestUC05_ListBranchAnnouncements(UCMetaMixin, UCTestBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        Announcements.objects.create(
            maker_id=cls.staff_extra,
            message="CSE notice",
            department="CSE",
            programme="B.Tech",
            batch="2021",
            ann_date=date.today(),
        )
        Announcements.objects.create(
            maker_id=cls.staff_extra,
            message="ALL notice",
            department="ALL",
            programme="B.Tech",
            batch="2021",
            ann_date=date.today(),
        )

    def test_hp01_fetch_branch_announcements(self):
        self.set_uc_meta(
            "DEPT-UC-005-HP-01",
            "DEPT-UC-005",
            "Happy Path",
            "Fetch CSE and ALL announcements",
            "Announcements exist",
            "GET /dep/api/ann-data/CSE/",
            "CSE and ALL announcements returned",
        )
        response = self.api_get("/dep/api/ann-data/CSE/", expected_status=None)
        data = response.json()
        departments = {item.get("department") for item in data}
        ok = response.status_code == 200 and "CSE" in departments and "ALL" in departments
        self._record_result("Branch announcement list validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ap01_fetch_other_branch_announcements(self):
        self.set_uc_meta(
            "DEPT-UC-005-AP-01",
            "DEPT-UC-005",
            "Alternate Path",
            "Fetch ECE branch announcements with shared ALL",
            "Some ALL announcements exist",
            "GET /dep/api/ann-data/ECE/",
            "Only ECE/ALL announcements are returned",
        )
        response = self.api_get("/dep/api/ann-data/ECE/", expected_status=None)
        data = response.json()
        departments = {item.get("department") for item in data}
        ok = response.status_code == 200 and departments.issubset({"ECE", "ALL"}) and "ALL" in departments
        self._record_result("Alternate branch list validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ex01_announcement_data_internal_error(self):
        self.set_uc_meta(
            "DEPT-UC-005-EX-01",
            "DEPT-UC-005",
            "Exception",
            "Error while fetching announcements",
            "Unhandled runtime error",
            "GET /dep/api/ann-data/CSE/",
            "Error response returned",
        )
        with patch("applications.department.views.Announcements.objects.filter", side_effect=Exception("boom")):
            response = self.api_get("/dep/api/ann-data/CSE/", expected_status=None)
        data = response.json()
        ok = response.status_code == 500 and "error" in data
        self._record_result("Announcement list error handling validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestUC06_ListDepartmentFeedback(UCMetaMixin, UCTestBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        DepartmentFeedback.objects.create(department="CSE", rating="Good", remark="Sample")

    def test_hp01_fetch_feedback_list(self):
        self.set_uc_meta(
            "DEPT-UC-006-HP-01",
            "DEPT-UC-006",
            "Happy Path",
            "Fetch feedback list with entries",
            "At least one feedback exists",
            "GET /dep/api/department-feedback-list/",
            "Feedback list returned",
        )
        response = self.api_get("/dep/api/department-feedback-list/", expected_status=None)
        data = response.json()
        ok = response.status_code == 200 and isinstance(data, list) and len(data) >= 1
        self._record_result("Feedback listing validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ap01_fetch_feedback_list_when_empty(self):
        self.set_uc_meta(
            "DEPT-UC-006-AP-01",
            "DEPT-UC-006",
            "Alternate Path",
            "Fetch feedback list when no entries exist",
            "No feedback entries",
            "GET /dep/api/department-feedback-list/",
            "Empty list returned",
        )
        DepartmentFeedback.objects.all().delete()
        response = self.api_get("/dep/api/department-feedback-list/", expected_status=None)
        data = response.json()
        ok = response.status_code == 200 and data == []
        self._record_result("Empty feedback listing validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ex01_feedback_list_internal_error(self):
        self.set_uc_meta(
            "DEPT-UC-006-EX-01",
            "DEPT-UC-006",
            "Exception",
            "Error while listing feedback",
            "Unhandled runtime error",
            "GET /dep/api/department-feedback-list/",
            "Error response returned",
        )
        with patch("applications.department.views.DepartmentFeedback.objects.all", side_effect=Exception("boom")):
            response = self.api_get("/dep/api/department-feedback-list/", expected_status=None)
        data = response.json()
        ok = response.status_code == 500 and "error" in data
        self._record_result("Feedback error handling validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestUC07_ApproveStockRequest(UCMetaMixin, UCTestBase):
    def test_hp01_approve_existing_request(self):
        self.set_uc_meta(
            "DEPT-UC-007-HP-01",
            "DEPT-UC-007",
            "Happy Path",
            "Approve existing stock request",
            "Request exists",
            "POST /dep/api/stock-requests/{id}/approve/",
            "Status updates to Approved",
        )
        self.login_as_hod()
        req = StockRequest.objects.create(item_name="Mouse", quantity=3, department="CSE", requested_by=self.student_extra)
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/approve/", data={}, expected_status=None)
        req.refresh_from_db()
        ok = response.status_code == 200 and req.status == "Approved"
        self._record_result("Approval status update checked", "Pass" if ok else "Fail", str(response.json()))
        if not ok:
            self.fail(str(response.json()))

    def test_ap01_reapprove_already_approved_request(self):
        self.set_uc_meta(
            "DEPT-UC-007-AP-01",
            "DEPT-UC-007",
            "Alternate Path",
            "Approve request already approved",
            "Request already in Approved state",
            "POST /dep/api/stock-requests/{id}/approve/",
            "State remains Approved",
        )
        self.login_as_hod()
        req = StockRequest.objects.create(item_name="Keyboard", quantity=2, department="CSE", status="Approved")
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/approve/", data={}, expected_status=None)
        req.refresh_from_db()
        ok = response.status_code == 200 and req.status == "Approved"
        self._record_result("Re-approval idempotency checked", "Pass" if ok else "Fail", str(response.json()))
        if not ok:
            self.fail(str(response.json()))

    def test_ex01_approve_invalid_request_id(self):
        self.set_uc_meta(
            "DEPT-UC-007-EX-01",
            "DEPT-UC-007",
            "Exception",
            "Approve request with invalid id",
            "No matching request",
            "POST /dep/api/stock-requests/{id}/approve/",
            "No update performed or error returned",
        )
        self.login_as_hod()
        before = StockRequest.objects.count()
        response = self.api_post_form("/dep/api/stock-requests/999999/approve/", data={}, expected_status=None)
        after = StockRequest.objects.count()
        data = response.json()
        ok = response.status_code in (200, 404) and before == after
        self._record_result("Invalid approve id handling checked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestUC08_RejectStockRequest(UCMetaMixin, UCTestBase):
    def test_hp01_reject_existing_request(self):
        self.set_uc_meta(
            "DEPT-UC-008-HP-01",
            "DEPT-UC-008",
            "Happy Path",
            "Reject existing stock request",
            "Request exists",
            "POST /dep/api/stock-requests/{id}/reject/",
            "Status updates to Rejected",
        )
        self.login_as_hod()
        req = StockRequest.objects.create(item_name="Cable", quantity=5, department="CSE")
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/reject/", data={}, expected_status=None)
        req.refresh_from_db()
        ok = response.status_code == 200 and req.status == "Rejected"
        self._record_result("Rejection status update checked", "Pass" if ok else "Fail", str(response.json()))
        if not ok:
            self.fail(str(response.json()))

    def test_ap01_rereject_already_rejected_request(self):
        self.set_uc_meta(
            "DEPT-UC-008-AP-01",
            "DEPT-UC-008",
            "Alternate Path",
            "Reject request already rejected",
            "Request already in Rejected state",
            "POST /dep/api/stock-requests/{id}/reject/",
            "State remains Rejected",
        )
        self.login_as_hod()
        req = StockRequest.objects.create(item_name="Router", quantity=1, department="CSE", status="Rejected")
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/reject/", data={}, expected_status=None)
        req.refresh_from_db()
        ok = response.status_code == 409 and req.status == "Rejected"
        self._record_result("Re-reject idempotency checked", "Pass" if ok else "Fail", str(response.json()))
        if not ok:
            self.fail(str(response.json()))

    def test_ex01_reject_invalid_request_id(self):
        self.set_uc_meta(
            "DEPT-UC-008-EX-01",
            "DEPT-UC-008",
            "Exception",
            "Reject request with invalid id",
            "No matching request",
            "POST /dep/api/stock-requests/{id}/reject/",
            "No update performed or error returned",
        )
        before = StockRequest.objects.count()
        self.login_as_hod()
        response = self.api_post_form("/dep/api/stock-requests/999999/reject/", data={}, expected_status=None)
        after = StockRequest.objects.count()
        data = response.json()
        ok = response.status_code == 404 and before == after
        self._record_result("Invalid reject id handling checked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestUC09_CreateStockAllocation(UCMetaMixin, UCTestBase):
    def test_hp01_create_stock_allocation_valid(self):
        self.set_uc_meta(
            "DEPT-UC-009-HP-01",
            "DEPT-UC-009",
            "Happy Path",
            "Allocate approved stock request as Dept Admin",
            "Allocation API available",
            "POST /dep/api/stock-allocation/ with approved requestId",
            "Allocation record created and request state changes to Allocated",
        )

        self.login_as_staff()
        create_resp = self.api_post(
            "/dep/api/stock-requests/",
            {"itemName": "Switch", "quantity": 1, "department": "CSE", "notes": "Network room"},
            expected_status=None,
        )
        request_id = create_resp.json().get("id")

        self.login_as_hod()
        self.api_post_form(f"/dep/api/stock-requests/{request_id}/approve/", data={}, expected_status=None)

        self.login_as_dept_admin()
        response = self.api_post(
            "/dep/api/stock-allocation/",
            {"requestId": request_id, "notes": "Network room"},
            expected_status=None,
        )
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Allocation creation checked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ap01_create_allocation_without_notes(self):
        self.set_uc_meta(
            "DEPT-UC-009-AP-01",
            "DEPT-UC-009",
            "Alternate Path",
            "Create allocation without optional notes by Dept Admin",
            "Allocation API available",
            "POST /dep/api/stock-allocation/ with approved requestId only",
            "Allocation record created",
        )

        self.login_as_staff()
        create_resp = self.api_post(
            "/dep/api/stock-requests/",
            {"itemName": "UPS", "quantity": 2, "department": "CSE"},
            expected_status=None,
        )
        request_id = create_resp.json().get("id")

        self.login_as_hod()
        self.api_post_form(f"/dep/api/stock-requests/{request_id}/approve/", data={}, expected_status=None)

        self.login_as_dept_admin()
        response = self.api_post(
            "/dep/api/stock-allocation/",
            {"requestId": request_id},
            expected_status=None,
        )
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Allocation optional field path checked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ex01_create_allocation_without_item(self):
        self.set_uc_meta(
            "DEPT-UC-009-EX-01",
            "DEPT-UC-009",
            "Exception",
            "Create allocation as unauthorized non-admin",
            "Allocation API available",
            "POST /dep/api/stock-allocation/ as faculty user",
            "Forbidden error returned",
        )
        self.login_as_staff()
        response = self.api_post("/dep/api/stock-allocation/", {"quantity": 2, "department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 403 and "error" in data
        self._record_result("Unauthorized allocation rejected", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestUC10_FetchDepartmentDetails(UCMetaMixin, UCTestBase):
    def test_hp01_fetch_details_authenticated_user(self):
        self.set_uc_meta(
            "DEPT-UC-010-HP-01",
            "DEPT-UC-010",
            "Happy Path",
            "Authenticated user fetches department details",
            "User has ExtraInfo",
            "GET /dep/api/dept-details/",
            "Profile payload returned",
        )
        self.login_as_student()
        response = self.api_get("/dep/api/dept-details/", expected_status=None)
        data = response.json()
        ok = response.status_code == 200 and data.get("username") == self.student_user.username
        self._record_result("Department details payload validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ap01_fetch_details_with_optional_blank_names(self):
        self.set_uc_meta(
            "DEPT-UC-010-AP-01",
            "DEPT-UC-010",
            "Alternate Path",
            "Fetch details when optional names are blank",
            "User has ExtraInfo",
            "GET /dep/api/dept-details/",
            "Payload still returned with available fields",
        )
        self.login_as_student()
        self.student_user.first_name = ""
        self.student_user.last_name = ""
        self.student_user.save()
        response = self.api_get("/dep/api/dept-details/", expected_status=None)
        data = response.json()
        ok = response.status_code == 200 and "full_name" in data
        self._record_result("Optional name path validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_ex01_fetch_details_without_extrainfo(self):
        self.set_uc_meta(
            "DEPT-UC-010-EX-01",
            "DEPT-UC-010",
            "Exception",
            "Fetch details for authenticated user without ExtraInfo",
            "User has no ExtraInfo mapping",
            "GET /dep/api/dept-details/",
            "Error department information not found",
        )
        user = User.objects.create_user(username="nouserinfo", password="test123")
        self.client.force_login(user)
        response = self.api_get("/dep/api/dept-details/", expected_status=None)
        data = response.json()
        ok = response.status_code == 400 and "error" in data
        self._record_result("Missing ExtraInfo behavior validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestUC11_CreateSpecialRequest(UCMetaMixin, UCTestBase):
    def test_hp01_create_special_request(self):
        self.set_uc_meta(
            "DEPT-UC-011-HP-01",
            "DEPT-UC-011",
            "Happy Path",
            "Student submits valid special request",
            "Student logged in",
            "POST /dep/ with request_type, request_details, request_to",
            "Special request created as Pending",
        )
        self.login_as_student()
        with patch("applications.department.views.render", return_value=HttpResponse("ok")):
            response = self.api_post_form(
                "/dep/",
                data={"request_type": "Bonafide", "request_details": "Need certificate", "request_to": "deptstaff"},
                expected_status=None,
            )
        exists = SpecialRequest.objects.filter(request_receiver="deptstaff", brief="Bonafide").exists()
        ok = response.status_code == 200 and exists
        self._record_result("Special request creation checked", "Pass" if ok else "Fail", f"status={response.status_code}")
        if not ok:
            self.fail(f"status={response.status_code}")

    def test_ap01_create_special_request_minimal_data(self):
        self.set_uc_meta(
            "DEPT-UC-011-AP-01",
            "DEPT-UC-011",
            "Alternate Path",
            "Student submits minimal request data",
            "Student logged in",
            "POST /dep/ with minimal values",
            "Special request created",
        )
        self.login_as_student()
        with patch("applications.department.views.render", return_value=HttpResponse("ok")):
            response = self.api_post_form("/dep/", data={"request_to": "deptstaff"}, expected_status=None)
        exists = SpecialRequest.objects.filter(request_receiver="deptstaff").exists()
        ok = response.status_code == 200 and exists
        self._record_result("Minimal request path validated", "Pass" if ok else "Fail", f"status={response.status_code}")
        if not ok:
            self.fail(f"status={response.status_code}")

    def test_ex01_create_special_request_unauthenticated(self):
        self.set_uc_meta(
            "DEPT-UC-011-EX-01",
            "DEPT-UC-011",
            "Exception",
            "Unauthenticated user submits special request",
            "No active session",
            "POST /dep/",
            "Redirect to login",
        )
        self.logout()
        response = self.api_post_form("/dep/", data={"request_to": "deptstaff"}, expected_status=None)
        ok = response.status_code in (301, 302)
        self._record_result("Unauthenticated request redirect checked", "Pass" if ok else "Fail", f"status={response.status_code}")
        if not ok:
            self.fail(f"status={response.status_code}")


class TestUC12_ApproveSpecialRequest(UCMetaMixin, UCTestBase):
    def test_hp01_approve_pending_special_request(self):
        self.set_uc_meta(
            "DEPT-UC-012-HP-01",
            "DEPT-UC-012",
            "Happy Path",
            "Approve pending special request",
            "Request exists",
            "POST /dep/approved/ with id and remark",
            "Request status becomes Approved",
        )
        req = SpecialRequest.objects.create(
            request_maker=self.student_extra,
            brief="Leave",
            request_details="Approved please",
            request_receiver="deptstaff",
        )
        response = self.api_post_form("/dep/approved/", data={"id": req.id, "remark": "ok"}, expected_status=None)
        req.refresh_from_db()
        ok = response.status_code in (301, 302) and req.status == "Approved"
        self._record_result("Special request approval checked", "Pass" if ok else "Fail", f"status={response.status_code}")
        if not ok:
            self.fail(f"status={response.status_code}")

    def test_ap01_approve_with_custom_remark(self):
        self.set_uc_meta(
            "DEPT-UC-012-AP-01",
            "DEPT-UC-012",
            "Alternate Path",
            "Approve special request with custom remark",
            "Request exists",
            "POST /dep/approved/ with id and custom remark",
            "Status Approved with stored remark",
        )
        req = SpecialRequest.objects.create(
            request_maker=self.student_extra,
            brief="ID card",
            request_details="Need duplicate",
            request_receiver="deptstaff",
        )
        response = self.api_post_form("/dep/approved/", data={"id": req.id, "remark": "processed"}, expected_status=None)
        req.refresh_from_db()
        ok = response.status_code in (301, 302) and req.status == "Approved" and req.remarks == "processed"
        self._record_result("Approval remark persistence checked", "Pass" if ok else "Fail", f"status={response.status_code}")
        if not ok:
            self.fail(f"status={response.status_code}")

    def test_ex01_approve_with_invalid_request_id(self):
        self.set_uc_meta(
            "DEPT-UC-012-EX-01",
            "DEPT-UC-012",
            "Exception",
            "Approve with invalid request id",
            "No matching request",
            "POST /dep/approved/ with invalid id",
            "No request updated",
        )
        before = SpecialRequest.objects.count()
        response = self.api_post_form("/dep/approved/", data={"id": 999999, "remark": "na"}, expected_status=None)
        after = SpecialRequest.objects.count()
        ok = response.status_code in (301, 302) and before == after
        self._record_result("Invalid approval id handling checked", "Pass" if ok else "Fail", f"status={response.status_code}")
        if not ok:
            self.fail(f"status={response.status_code}")


class TestUC13_DenySpecialRequest(UCMetaMixin, UCTestBase):
    def test_hp01_deny_pending_special_request(self):
        self.set_uc_meta(
            "DEPT-UC-013-HP-01",
            "DEPT-UC-013",
            "Happy Path",
            "Deny pending special request",
            "Request exists",
            "POST /dep/deny/ with id and remark",
            "Request status becomes Denied",
        )
        req = SpecialRequest.objects.create(
            request_maker=self.student_extra,
            brief="Leave",
            request_details="Need denial test",
            request_receiver="deptstaff",
        )
        response = self.api_post_form("/dep/deny/", data={"id": req.id, "remark": "not approved"}, expected_status=None)
        req.refresh_from_db()
        ok = response.status_code in (301, 302) and req.status == "Denied"
        self._record_result("Special request denial checked", "Pass" if ok else "Fail", f"status={response.status_code}")
        if not ok:
            self.fail(f"status={response.status_code}")

    def test_ap01_deny_with_detailed_remark(self):
        self.set_uc_meta(
            "DEPT-UC-013-AP-01",
            "DEPT-UC-013",
            "Alternate Path",
            "Deny request with detailed remark",
            "Request exists",
            "POST /dep/deny/ with id and detailed remark",
            "Status Denied with stored remark",
        )
        req = SpecialRequest.objects.create(
            request_maker=self.student_extra,
            brief="Access",
            request_details="Need access",
            request_receiver="deptstaff",
        )
        response = self.api_post_form("/dep/deny/", data={"id": req.id, "remark": "insufficient docs"}, expected_status=None)
        req.refresh_from_db()
        ok = response.status_code in (301, 302) and req.status == "Denied" and req.remarks == "insufficient docs"
        self._record_result("Denial remark persistence checked", "Pass" if ok else "Fail", f"status={response.status_code}")
        if not ok:
            self.fail(f"status={response.status_code}")

    def test_ex01_deny_with_invalid_request_id(self):
        self.set_uc_meta(
            "DEPT-UC-013-EX-01",
            "DEPT-UC-013",
            "Exception",
            "Deny with invalid request id",
            "No matching request",
            "POST /dep/deny/ with invalid id",
            "No request updated",
        )
        before = SpecialRequest.objects.count()
        response = self.api_post_form("/dep/deny/", data={"id": 999999, "remark": "na"}, expected_status=None)
        after = SpecialRequest.objects.count()
        ok = response.status_code in (301, 302) and before == after
        self._record_result("Invalid denial id handling checked", "Pass" if ok else "Fail", f"status={response.status_code}")
        if not ok:
            self.fail(f"status={response.status_code}")

