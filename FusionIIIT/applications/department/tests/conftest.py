from __future__ import annotations

from datetime import timedelta
import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from applications.globals.models import DepartmentInfo, Designation, ExtraInfo, HoldsDesignation


class BaseModuleTestCase(TestCase):
    execution_log = []

    @classmethod
    def setUpTestData(cls):
        cls.dept_cse = DepartmentInfo.objects.create(name="CSE")

        cls.student_user = User.objects.create_user(
            username="2021BCS001",
            password="test123",
            email="student@example.com",
        )
        cls.staff_user = User.objects.create_user(
            username="deptstaff",
            password="test123",
            email="staff@example.com",
        )
        cls.hod_user = User.objects.create_user(
            username="dephod",
            password="test123",
            email="hod@example.com",
        )
        cls.dept_admin_user = User.objects.create_user(
            username="deptadmin",
            password="test123",
            email="deptadmin@example.com",
        )

        cls.student_extra = ExtraInfo.objects.create(
            id="2021BCS001",
            user=cls.student_user,
            user_type="student",
            department=cls.dept_cse,
        )
        cls.staff_extra = ExtraInfo.objects.create(
            id="deptstaff",
            user=cls.staff_user,
            user_type="staff",
            department=cls.dept_cse,
        )
        cls.hod_extra = ExtraInfo.objects.create(
            id="dephod",
            user=cls.hod_user,
            user_type="staff",
            department=cls.dept_cse,
        )
        cls.dept_admin_extra = ExtraInfo.objects.create(
            id="deptadmin",
            user=cls.dept_admin_user,
            user_type="staff",
            department=cls.dept_cse,
        )

        cls.student_designation = Designation.objects.create(
            name="student",
            full_name="Student",
            type="academic",
        )
        cls.faculty_designation = Designation.objects.create(
            name="faculty",
            full_name="Faculty",
            type="academic",
        )
        cls.hod_designation = Designation.objects.create(
            name="hod",
            full_name="Head of Department",
            type="academic",
        )
        cls.dept_admin_designation = Designation.objects.create(
            name="dept_admin",
            full_name="Department Admin",
            type="administrative",
        )

        HoldsDesignation.objects.create(
            user=cls.student_user,
            working=cls.student_user,
            designation=cls.student_designation,
        )
        HoldsDesignation.objects.create(
            user=cls.staff_user,
            working=cls.staff_user,
            designation=cls.faculty_designation,
        )
        HoldsDesignation.objects.create(
            user=cls.hod_user,
            working=cls.hod_user,
            designation=cls.hod_designation,
        )
        HoldsDesignation.objects.create(
            user=cls.dept_admin_user,
            working=cls.dept_admin_user,
            designation=cls.dept_admin_designation,
        )

    def setUp(self):
        self._test_id = ""
        self._uc_id = ""
        self._br_id = ""
        self._wf_id = ""
        self._test_category = ""
        self._scenario = ""
        self._preconditions = ""
        self._input_action = ""
        self._expected_result = ""
        self._expected_final_state = ""
        self._wf_steps = []

    def login_as_student(self):
        self.client.force_login(self.student_user)

    def login_as_staff(self):
        self.client.force_login(self.staff_user)

    def login_as_hod(self):
        self.client.force_login(self.hod_user)

    def login_as_dept_admin(self):
        self.client.force_login(self.dept_admin_user)

    def logout(self):
        self.client.logout()

    def api_get(self, url, expected_status=200, **kwargs):
        response = self.client.get(url, **kwargs)
        if expected_status is not None:
            self.assertEqual(response.status_code, expected_status)
        return response

    def api_post(self, url, data=None, expected_status=200, content_type="application/json", **kwargs):
        payload = data if data is not None else {}
        if content_type == "application/json":
            response = self.client.post(url, data=json.dumps(payload), content_type=content_type, **kwargs)
        else:
            response = self.client.post(url, data=payload, content_type=content_type, **kwargs)
        if expected_status is not None:
            self.assertEqual(response.status_code, expected_status)
        return response

    def api_post_form(self, url, data=None, expected_status=200, **kwargs):
        response = self.client.post(url, data=data or {}, **kwargs)
        if expected_status is not None:
            self.assertEqual(response.status_code, expected_status)
        return response

    def api_post_raw(self, url, raw_body, content_type="application/json", expected_status=200, **kwargs):
        response = self.client.post(url, data=raw_body, content_type=content_type, **kwargs)
        if expected_status is not None:
            self.assertEqual(response.status_code, expected_status)
        return response

    def future_date(self, days=1):
        return (timezone.now().date() + timedelta(days=days)).isoformat()

    def past_date(self, days=1):
        return (timezone.now().date() - timedelta(days=days)).isoformat()

    def today(self):
        return timezone.now().date().isoformat()

    def _add_step(self, step_no, action, expected, actual, passed):
        self._wf_steps.append(
            {
                "step_no": step_no,
                "action": action,
                "expected": expected,
                "actual": actual,
                "passed": bool(passed),
            }
        )

    def _all_steps_passed(self):
        return all(step["passed"] for step in self._wf_steps)

    def _artifact_type(self):
        if self._test_id.startswith("UC-") or self._test_id.startswith("DEPT-UC-"):
            return "UC"
        if self._test_id.startswith("BR-"):
            return "BR"
        if self._test_id.startswith("WF-"):
            return "WF"
        return "OTHER"

    def _artifact_id(self):
        if self._artifact_type() == "UC":
            return self._uc_id
        if self._artifact_type() == "BR":
            return self._br_id
        if self._artifact_type() == "WF":
            return self._wf_id
        return ""

    def _record_result(self, actual_result, status, evidence=""):
        self.execution_log.append(
            {
                "test_id": self._test_id,
                "artifact_type": self._artifact_type(),
                "artifact_id": self._artifact_id(),
                "category": self._test_category,
                "scenario": self._scenario,
                "preconditions": self._preconditions,
                "input_action": self._input_action,
                "expected_result": self._expected_result or self._expected_final_state,
                "actual_result": str(actual_result),
                "status": status,
                "evidence": str(evidence),
                "steps": list(self._wf_steps),
            }
        )


class UCTestBase(BaseModuleTestCase):
    pass


class BRTestBase(BaseModuleTestCase):
    pass


class WFTestBase(BaseModuleTestCase):
    pass
