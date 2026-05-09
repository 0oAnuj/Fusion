from __future__ import annotations

from applications.department.models import StockRequest

from .conftest import WFTestBase


class TestWF01_StockRequestLifecycle(WFTestBase):
    """WF-1: Create stock request and complete review decision."""

    def test_e2e_request_approval_flow(self):
        self._test_id = "WF-1-E2E-01"
        self._wf_id = "WF-1"
        self._test_category = "End-to-End"
        self._scenario = "Create request then approve it"
        self._expected_final_state = "Stock request status becomes Approved"

        self.login_as_staff()
        create_resp = self.api_post(
            "/dep/api/stock-requests/",
            {
                "itemName": "Extension Board",
                "quantity": 2,
                "department": "CSE",
                "description": "Needed in lab",
            },
            expected_status=None,
        )
        create_data = create_resp.json()
        created_ok = create_resp.status_code == 201 and create_data.get("success")
        request_id = create_data.get("id")
        self._add_step(1, "Create stock request", "201 with success", str(create_data), created_ok)

        if not request_id:
            self._record_result("Approval workflow failed", "Fail", f"Create step did not return request id: {create_data}")
            self.fail(f"Create step did not return request id: {create_data}")

        self.login_as_hod()
        approve_resp = self.api_post_form(
            f"/dep/api/stock-requests/{request_id}/approve/",
            data={},
            expected_status=None,
        )
        approve_data = approve_resp.json()
        approve_ok = approve_resp.status_code == 200 and approve_data.get("success")
        self._add_step(2, "Approve request", "200 with success", str(approve_data), approve_ok)

        final_status = StockRequest.objects.get(id=request_id).status if request_id else "UNKNOWN"
        final_ok = final_status == "Approved"
        self._add_step(3, "Verify final state", "Status is Approved", final_status, final_ok)

        if self._all_steps_passed():
            self._record_result("Approval workflow complete", "Pass")
        else:
            self._record_result("Approval workflow failed", "Fail")
            self.fail("WF-1 approval flow did not complete")

    def test_negative_request_rejection_flow(self):
        self._test_id = "WF-1-NEG-01"
        self._wf_id = "WF-1"
        self._test_category = "Negative"
        self._scenario = "Create request then reject it"
        self._expected_final_state = "Stock request status becomes Rejected"

        self.login_as_staff()
        create_resp = self.api_post(
            "/dep/api/stock-requests/",
            {
                "itemName": "Printer Cartridge",
                "quantity": 1,
                "department": "CSE",
                "description": "Low priority",
            },
            expected_status=None,
        )
        create_data = create_resp.json()
        created_ok = create_resp.status_code == 201 and create_data.get("success")
        request_id = create_data.get("id")
        self._add_step(1, "Create stock request", "201 with success", str(create_data), created_ok)

        if not request_id:
            self._record_result("Rejection workflow failed", "Fail", f"Create step did not return request id: {create_data}")
            self.fail(f"Create step did not return request id: {create_data}")

        self.login_as_hod()
        reject_resp = self.api_post_form(
            f"/dep/api/stock-requests/{request_id}/reject/",
            data={},
            expected_status=None,
        )
        reject_data = reject_resp.json()
        reject_ok = reject_resp.status_code == 200 and reject_data.get("success")
        self._add_step(2, "Reject request", "200 with success", str(reject_data), reject_ok)

        final_status = StockRequest.objects.get(id=request_id).status if request_id else "UNKNOWN"
        final_ok = final_status == "Rejected"
        self._add_step(3, "Verify final state", "Status is Rejected", final_status, final_ok)

        if self._all_steps_passed():
            self._record_result("Rejection workflow complete", "Pass")
        else:
            self._record_result("Rejection workflow failed", "Fail")
            self.fail("WF-1 rejection flow did not complete")
