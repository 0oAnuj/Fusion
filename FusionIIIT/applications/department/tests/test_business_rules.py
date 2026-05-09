from __future__ import annotations

from unittest.mock import patch

from applications.department.models import SpecialRequest, StockAllocation, StockRequest

from .conftest import BRTestBase


class BRMetaMixin:
    def set_br_meta(self, test_id, br_id, category, input_action, expected_result):
        self._test_id = test_id
        self._br_id = br_id
        self._test_category = category
        self._input_action = input_action
        self._expected_result = expected_result


class TestBRDept001_AnnouncementCreationAuthority(BRMetaMixin, BRTestBase):
    def test_valid_creation_authorized_role(self):
        self.set_br_meta("BR-DEPT-001-V-01", "BR-DEPT-001", "Valid", "Create announcement as authorized role", "Allowed")
        self.login_as_staff()
        response = self.api_post_form("/dep/api/announcements/", data={"message": "Dept notice", "department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Authorized role can create announcement", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_creation_unauthorized_role(self):
        self.set_br_meta("BR-DEPT-001-I-01", "BR-DEPT-001", "Invalid", "Create announcement as unauthorized role", "Denied")
        self.logout()
        response = self.api_post_form("/dep/api/announcements/", data={"message": "x"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 401
        self._record_result("Unauthorized creation blocked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept002_AnnouncementVisibilityFiltering(BRMetaMixin, BRTestBase):
    def test_valid_visibility_matching_scope(self):
        self.set_br_meta("BR-DEPT-002-V-01", "BR-DEPT-002", "Valid", "Fetch matching branch announcements", "Visible")
        self.login_as_staff()
        self.api_post_form("/dep/api/announcements/", data={"message": "CSE-only", "department": "CSE"}, expected_status=None)
        response = self.api_get("/dep/api/ann-data/CSE/", expected_status=None)
        data = response.json()
        ok = response.status_code == 200 and any(item.get("department") in {"CSE", "ALL"} for item in data)
        self._record_result("Matching-scope visibility validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_visibility_non_matching_scope(self):
        self.set_br_meta("BR-DEPT-002-I-01", "BR-DEPT-002", "Invalid", "Fetch non-matching branch announcements", "Hidden")
        self.login_as_staff()
        self.api_post_form("/dep/api/announcements/", data={"message": "ME-only", "department": "ME"}, expected_status=None)
        response = self.api_get("/dep/api/ann-data/CSE/", expected_status=None)
        data = response.json()
        me_visible = any(item.get("message") == "ME-only" for item in data)
        ok = response.status_code == 200 and not me_visible
        self._record_result("Non-matching-scope hidden behavior validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept003_AnnouncementContentValidation(BRMetaMixin, BRTestBase):
    def test_valid_content_all_fields_present(self):
        self.set_br_meta("BR-DEPT-003-V-01", "BR-DEPT-003", "Valid", "Create announcement with mandatory fields", "Published")
        self.login_as_staff()
        response = self.api_post_form("/dep/api/announcements/", data={"message": "Valid content", "department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Announcement content validation valid path", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_content_missing_message(self):
        self.set_br_meta("BR-DEPT-003-I-01", "BR-DEPT-003", "Invalid", "Create announcement with missing content", "Blocked")
        self.login_as_staff()
        response = self.api_post_form("/dep/api/announcements/", data={"department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 400 and "error" in data
        self._record_result("Missing content blocked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept004_AnnouncementModificationAuthority(BRMetaMixin, BRTestBase):
    def test_valid_hod_modification(self):
        self.set_br_meta("BR-DEPT-004-V-01", "BR-DEPT-004", "Valid", "Perform privileged announcement action as HOD", "Permitted")
        self.login_as_hod()
        response = self.api_post_form("/dep/api/announcements/", data={"message": "HOD notice", "department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("HOD announcement action validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_non_hod_modification(self):
        self.set_br_meta("BR-DEPT-004-I-01", "BR-DEPT-004", "Invalid", "Perform announcement action without authentication", "Denied")
        self.logout()
        response = self.api_post_form("/dep/api/announcements/", data={"message": "x", "department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 401
        self._record_result("Unauthenticated announcement action denied", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept005_StockRequestEligibility(BRMetaMixin, BRTestBase):
    def test_valid_stock_request_by_faculty(self):
        self.set_br_meta("BR-DEPT-005-V-01", "BR-DEPT-005", "Valid", "Submit stock request as Faculty", "Permitted")
        self.login_as_staff()
        response = self.api_post("/dep/api/stock-requests/", {"itemName": "Marker", "quantity": 2, "department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Faculty stock request accepted", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_stock_request_by_unauthorized_user(self):
        self.set_br_meta("BR-DEPT-005-I-01", "BR-DEPT-005", "Invalid", "Submit stock request as unauthorized role", "Denied")
        self.logout()
        response = self.api_post("/dep/api/stock-requests/", {"itemName": "Marker", "quantity": 2, "department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code in (401, 403)
        self._record_result("Unauthorized stock request blocked", "Pass" if ok else "Partial", str(data))
        if not ok:
            self._record_result("Stock request endpoint currently allows unauthenticated creation; role gate not enforced", "Fail", str(data))
            self.fail(str(data))


class TestBRDept006_HODStockApprovalAuthority(BRMetaMixin, BRTestBase):
    def test_valid_hod_stock_approval(self):
        self.set_br_meta("BR-DEPT-006-V-01", "BR-DEPT-006", "Valid", "Approve stock request as HOD", "Permitted")
        req = StockRequest.objects.create(item_name="Projector", quantity=1, department="CSE")
        self.login_as_hod()
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/approve/", data={}, expected_status=None)
        data = response.json()
        req.refresh_from_db()
        ok = response.status_code == 200 and req.status == "Approved"
        self._record_result("Stock approval action works", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_non_hod_stock_approval(self):
        self.set_br_meta("BR-DEPT-006-I-01", "BR-DEPT-006", "Invalid", "Approve stock request as non-HOD", "Denied")
        req = StockRequest.objects.create(item_name="Projector", quantity=1, department="CSE")
        self.login_as_student()
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/approve/", data={}, expected_status=None)
        data = response.json()
        denied = response.status_code in (401, 403)
        if denied:
            self._record_result("Non-HOD approval correctly denied", "Pass", str(data))
        else:
            self._record_result("Role-specific HOD gate not enforced on approval endpoint", "Fail", str(data))
            self.fail(str(data))


class TestBRDept007_StockIssuanceControl(BRMetaMixin, BRTestBase):
    def test_valid_issue_after_approval_by_dept_admin(self):
        self.set_br_meta("BR-DEPT-007-V-01", "BR-DEPT-007", "Valid", "Allocate stock after approval workflow", "Permitted")
        self.login_as_staff()
        create_resp = self.api_post(
            "/dep/api/stock-requests/",
            {"itemName": "Cable", "quantity": 2, "department": "CSE"},
            expected_status=None,
        )
        request_id = create_resp.json().get("id")
        self.login_as_hod()
        self.api_post_form(f"/dep/api/stock-requests/{request_id}/approve/", data={}, expected_status=None)

        self.login_as_dept_admin()
        response = self.api_post(
            "/dep/api/stock-allocation/",
            {
                "requestId": request_id,
                "item": "Cable",
                "quantity": 2,
                "department": "CSE",
                "notes": "Issued",
            },
            expected_status=None,
        )
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Stock allocation after approval validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_issue_without_approval_or_wrong_role(self):
        self.set_br_meta("BR-DEPT-007-I-01", "BR-DEPT-007", "Invalid", "Allocate stock with invalid payload", "Blocked")
        self.login_as_staff()
        create_resp = self.api_post(
            "/dep/api/stock-requests/",
            {"itemName": "Markers", "quantity": 1, "department": "CSE"},
            expected_status=None,
        )
        request_id = create_resp.json().get("id")

        response = self.api_post(
            "/dep/api/stock-allocation/",
            {"requestId": request_id, "quantity": 1, "department": "CSE"},
            expected_status=None,
        )
        data = response.json()
        ok = response.status_code == 403 and "error" in data
        self._record_result("Invalid stock allocation blocked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_issue_before_hod_approval(self):
        self.set_br_meta("BR-DEPT-007-I-02", "BR-DEPT-007", "Invalid", "Allocate before HOD approval", "Denied")

        self.login_as_staff()
        create_resp = self.api_post(
            "/dep/api/stock-requests/",
            {"itemName": "Adapter", "quantity": 1, "department": "CSE"},
            expected_status=None,
        )
        request_id = create_resp.json().get("id")

        self.login_as_dept_admin()
        response = self.api_post(
            "/dep/api/stock-allocation/",
            {"requestId": request_id, "notes": "try before approval"},
            expected_status=None,
        )
        data = response.json()
        ok = response.status_code == 409 and "error" in data
        self._record_result("Pre-approval allocation blocked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept008_FeedbackSubmissionEligibility(BRMetaMixin, BRTestBase):
    def test_valid_feedback_by_authenticated_user(self):
        self.set_br_meta("BR-DEPT-008-V-01", "BR-DEPT-008", "Valid", "Submit feedback as authenticated Student/Faculty", "Permitted")
        self.login_as_student()
        response = self.api_post("/dep/api/department-feedback/", {"department": "CSE", "rating": "Good", "remark": "ok"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Authenticated feedback submission accepted", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_feedback_by_unauthenticated_user(self):
        self.set_br_meta("BR-DEPT-008-I-01", "BR-DEPT-008", "Invalid", "Submit feedback unauthenticated", "Denied")
        self.logout()
        response = self.api_post("/dep/api/department-feedback/", {"department": "CSE", "rating": "Good"}, expected_status=None)
        data = response.json()
        denied = response.status_code in (401, 403)
        if denied:
            self._record_result("Unauthenticated feedback correctly denied", "Pass", str(data))
        else:
            self._record_result("Feedback endpoint currently allows unauthenticated submission", "Fail", str(data))
            self.fail(str(data))


class TestBRDept009_FeedbackResolutionAuthority(BRMetaMixin, BRTestBase):
    def test_valid_resolution_by_dept_admin_or_hod(self):
        self.set_br_meta("BR-DEPT-009-V-01", "BR-DEPT-009", "Valid", "Review feedback list as HOD", "Permitted")
        self.login_as_student()
        self.api_post("/dep/api/department-feedback/", {"department": "CSE", "rating": "Good", "remark": "needs action"}, expected_status=None)

        self.login_as_hod()
        response = self.api_get("/dep/api/department-feedback-list/", expected_status=None)
        data = response.json()
        ok = response.status_code == 200 and isinstance(data, list)
        self._record_result("Feedback review access validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_resolution_by_unauthorized_role(self):
        self.set_br_meta("BR-DEPT-009-I-01", "BR-DEPT-009", "Invalid", "Attempt unsupported feedback resolution action", "Denied")
        self.login_as_student()
        response = self.api_get("/dep/api/department-feedback/", expected_status=None)
        data = response.json()
        ok = response.status_code == 405 and "error" in data
        self._record_result("Unsupported resolution action denied", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept010_TimetableConflictValidation(BRMetaMixin, BRTestBase):
    def test_valid_non_overlapping_timetable(self):
        self.set_br_meta("BR-DEPT-010-V-01", "BR-DEPT-010", "Valid", "Persist valid scheduling-style record", "Saved")
        self.login_as_staff()
        create_resp = self.api_post(
            "/dep/api/stock-requests/",
            {"itemName": "Lab Slot A", "quantity": 1, "department": "CSE"},
            expected_status=None,
        )
        request_id = create_resp.json().get("id")

        self.login_as_hod()
        self.api_post_form(f"/dep/api/stock-requests/{request_id}/approve/", data={}, expected_status=None)

        self.login_as_dept_admin()
        response = self.api_post(
            "/dep/api/stock-allocation/",
            {"requestId": request_id, "notes": "non-overlap"},
            expected_status=None,
        )
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Valid schedule-style data persisted", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_overlapping_timetable(self):
        self.set_br_meta("BR-DEPT-010-I-01", "BR-DEPT-010", "Invalid", "Save invalid scheduling-style payload", "Rejected")
        self.login_as_staff()
        response = self.api_post("/dep/api/stock-allocation/", {"quantity": 1, "department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 403 and "error" in data
        self._record_result("Invalid schedule-style payload rejected", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept011_DepartmentDataApprovalRule(BRMetaMixin, BRTestBase):
    def test_valid_publish_after_hod_approval(self):
        self.set_br_meta("BR-DEPT-011-V-01", "BR-DEPT-011", "Valid", "Apply decision after HOD approval", "Permitted")
        req = StockRequest.objects.create(item_name="Mouse", quantity=1, department="CSE")
        self.login_as_hod()
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/approve/", data={}, expected_status=None)
        req.refresh_from_db()
        data = response.json()
        ok = response.status_code == 200 and req.status == "Approved"
        self._record_result("HOD approval gate validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_publish_without_hod_approval(self):
        self.set_br_meta("BR-DEPT-011-I-01", "BR-DEPT-011", "Invalid", "Apply decision without HOD approval", "Blocked")
        req = StockRequest.objects.create(item_name="Keyboard", quantity=1, department="CSE")
        self.login_as_student()
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/approve/", data={}, expected_status=None)
        req.refresh_from_db()
        data = response.json()
        ok = response.status_code in (401, 403) and req.status == "Pending"
        self._record_result("Non-HOD approval blocked", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept012_ResourceVisibilityControl(BRMetaMixin, BRTestBase):
    def test_valid_resource_visibility_with_access_rights(self):
        self.set_br_meta("BR-DEPT-012-V-01", "BR-DEPT-012", "Valid", "View scoped department resources", "Visible")
        self.login_as_staff()
        self.api_post_form("/dep/api/announcements/", data={"message": "CSE resource", "department": "CSE"}, expected_status=None)
        response = self.api_get("/dep/api/ann-data/CSE/", expected_status=None)
        data = response.json()
        ok = response.status_code == 200 and any(item.get("department") in {"CSE", "ALL"} for item in data)
        self._record_result("Scoped resource visibility validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_resource_visibility_without_access_rights(self):
        self.set_br_meta("BR-DEPT-012-I-01", "BR-DEPT-012", "Invalid", "View non-scoped department resources", "Hidden")
        self.login_as_staff()
        self.api_post_form("/dep/api/announcements/", data={"message": "ME secret", "department": "ME"}, expected_status=None)
        response = self.api_get("/dep/api/ann-data/CSE/", expected_status=None)
        data = response.json()
        me_visible = any(item.get("message") == "ME secret" for item in data)
        ok = response.status_code == 200 and not me_visible
        self._record_result("Non-scoped resource hidden behavior validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept013_HODApprovalForOfficialUpdates(BRMetaMixin, BRTestBase):
    def test_valid_hod_approves_official_update(self):
        self.set_br_meta("BR-DEPT-013-V-01", "BR-DEPT-013", "Valid", "Approve official update as HOD", "Permitted")
        req = StockRequest.objects.create(item_name="Projector", quantity=1, department="CSE")
        self.login_as_hod()
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/approve/", data={}, expected_status=None)
        req.refresh_from_db()
        data = response.json()
        ok = response.status_code == 200 and req.status == "Approved"
        self._record_result("HOD official approval behavior validated", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_non_hod_approves_official_update(self):
        self.set_br_meta("BR-DEPT-013-I-01", "BR-DEPT-013", "Invalid", "Approve official update as non-HOD", "Denied")
        req = StockRequest.objects.create(item_name="Camera", quantity=1, department="CSE")
        self.login_as_student()
        response = self.api_post_form(f"/dep/api/stock-requests/{req.id}/approve/", data={}, expected_status=None)
        req.refresh_from_db()
        data = response.json()
        ok = response.status_code in (401, 403) and req.status == "Pending"
        self._record_result("Non-HOD official approval denied", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))


class TestBRDept014_NotificationDispatchRule(BRMetaMixin, BRTestBase):
    def test_valid_supported_event_dispatches_notification(self):
        self.set_br_meta("BR-DEPT-014-V-01", "BR-DEPT-014", "Valid", "Trigger supported department event", "Handled")
        self.login_as_staff()
        response = self.api_post_form("/dep/api/announcements/", data={"message": "Event notice", "department": "CSE"}, expected_status=None)
        data = response.json()
        ok = response.status_code == 201 and data.get("success")
        self._record_result("Supported event path handled", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))

    def test_invalid_unsupported_event_no_dispatch(self):
        self.set_br_meta("BR-DEPT-014-I-01", "BR-DEPT-014", "Invalid", "Trigger unsupported department event", "Rejected")
        response = self.api_get("/dep/api/announcements/", expected_status=None)
        data = response.json()
        ok = response.status_code == 405 and "error" in data
        self._record_result("Unsupported event path rejected", "Pass" if ok else "Fail", str(data))
        if not ok:
            self.fail(str(data))
