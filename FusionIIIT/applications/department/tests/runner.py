from __future__ import annotations

import csv
import os
from pathlib import Path

import yaml
from django.test.runner import DiscoverRunner

from .conftest import BaseModuleTestCase


class ReportingTestRunner(DiscoverRunner):
    def run_tests(self, test_labels, extra_tests=None, **kwargs):
        BaseModuleTestCase.execution_log = []
        failures = super().run_tests(test_labels, extra_tests=extra_tests, **kwargs)
        self._generate_reports()
        return failures

    def _generate_reports(self):
        tests_dir = Path(__file__).resolve().parent
        specs_dir = tests_dir / "specs"
        reports_dir = tests_dir / "reports"
        reports_dir.mkdir(exist_ok=True)

        use_cases = self._load_yaml(specs_dir / "use_cases.yaml").get("use_cases", [])
        business_rules = self._load_yaml(specs_dir / "business_rules.yaml").get("business_rules", [])
        workflows = self._load_yaml(specs_dir / "workflows.yaml").get("workflows", [])

        uc_design_rows = self._flatten_uc_design(use_cases)
        br_design_rows = self._flatten_br_design(business_rules)
        wf_design_rows = self._flatten_wf_design(workflows)

        execution_log = list(BaseModuleTestCase.execution_log)
        summary = self._build_summary(use_cases, business_rules, workflows, uc_design_rows, br_design_rows, wf_design_rows, execution_log)
        defects = [
            row for row in execution_log if row.get("status") in {"Fail", "Partial"}
        ]
        evaluation_rows = self._build_artifact_evaluation(use_cases, business_rules, workflows, execution_log)

        self._write_csv(
            reports_dir / "Module_Test_Summary.csv",
            ["Metric", "Value"],
            [[k, v] for k, v in summary],
        )

        self._write_csv(
            reports_dir / "UC_Test_Design.csv",
            ["UC ID", "UC Title", "Test Category", "Scenario", "Preconditions", "Input Action", "Expected Result"],
            uc_design_rows,
        )

        self._write_csv(
            reports_dir / "BR_Test_Design.csv",
            ["BR ID", "BR Title", "Test Category", "Input Action", "Expected Result"],
            br_design_rows,
        )

        self._write_csv(
            reports_dir / "WF_Test_Design.csv",
            ["WF ID", "WF Title", "Test Category", "Scenario", "Expected Final State"],
            wf_design_rows,
        )

        self._write_csv(
            reports_dir / "Test_Execution_Log.csv",
            [
                "Test ID",
                "Artifact Type",
                "Artifact ID",
                "Category",
                "Scenario",
                "Preconditions",
                "Input Action",
                "Expected Result",
                "Actual Result",
                "Status",
                "Evidence",
                "Workflow Steps",
                "Tester",
            ],
            [
                [
                    row.get("test_id", ""),
                    row.get("artifact_type", ""),
                    row.get("artifact_id", ""),
                    row.get("category", ""),
                    row.get("scenario", ""),
                    row.get("preconditions", ""),
                    row.get("input_action", ""),
                    row.get("expected_result", ""),
                    row.get("actual_result", ""),
                    row.get("status", ""),
                    row.get("evidence", ""),
                    self._stringify_steps(row.get("steps", [])),
                    os.environ.get("TESTER_NAME", "Unknown"),
                ]
                for row in execution_log
            ],
        )

        self._write_csv(
            reports_dir / "Defect_Log.csv",
            [
                "Test ID",
                "Artifact Type",
                "Artifact ID",
                "Status",
                "Expected Result",
                "Actual Result",
                "Evidence",
            ],
            [
                [
                    row.get("test_id", ""),
                    row.get("artifact_type", ""),
                    row.get("artifact_id", ""),
                    row.get("status", ""),
                    row.get("expected_result", ""),
                    row.get("actual_result", ""),
                    row.get("evidence", ""),
                ]
                for row in defects
            ],
        )

        self._write_csv(
            reports_dir / "Artifact_Evaluation.csv",
            ["Artifact Type", "Artifact ID", "Title", "Pass", "Partial", "Fail", "Final Status"],
            evaluation_rows,
        )

    def _load_yaml(self, path):
        if not path.exists():
            return {}
        with path.open("r", encoding="utf-8") as handle:
            return yaml.safe_load(handle) or {}

    def _flatten_uc_design(self, use_cases):
        rows = []
        for uc in use_cases:
            uc_id = uc.get("id", "")
            title = uc.get("title", "")
            for path_name, category in [("happy_paths", "Happy Path"), ("alternate_paths", "Alternate Path"), ("exception_paths", "Exception")]:
                for item in uc.get(path_name, []):
                    rows.append([
                        uc_id,
                        title,
                        category,
                        item.get("scenario", ""),
                        item.get("preconditions", uc.get("preconditions", "")),
                        item.get("input_action", ""),
                        item.get("expected_result", ""),
                    ])
        return rows

    def _flatten_br_design(self, business_rules):
        rows = []
        for br in business_rules:
            br_id = br.get("id", "")
            title = br.get("title", "")
            for item in br.get("valid_tests", []):
                rows.append([
                    br_id,
                    title,
                    "Valid",
                    item.get("input_action", ""),
                    item.get("expected_result", ""),
                ])
            for item in br.get("invalid_tests", []):
                rows.append([
                    br_id,
                    title,
                    "Invalid",
                    item.get("input_action", ""),
                    item.get("expected_result", ""),
                ])
        return rows

    def _flatten_wf_design(self, workflows):
        rows = []
        for wf in workflows:
            wf_id = wf.get("id", "")
            title = wf.get("title", "")
            for item in wf.get("e2e_tests", []):
                rows.append([
                    wf_id,
                    title,
                    "End-to-End",
                    item.get("scenario", ""),
                    item.get("expected_final_state", ""),
                ])
            for item in wf.get("negative_tests", []):
                rows.append([
                    wf_id,
                    title,
                    "Negative",
                    item.get("scenario", ""),
                    item.get("expected_final_state", ""),
                ])
        return rows

    def _build_summary(self, use_cases, business_rules, workflows, uc_design_rows, br_design_rows, wf_design_rows, execution_log):
        required_uc = 3 * len(use_cases)
        required_br = 2 * len(business_rules)
        required_wf = 2 * len(workflows)

        designed_uc = len(uc_design_rows)
        designed_br = len(br_design_rows)
        designed_wf = len(wf_design_rows)

        total = len(execution_log)
        total_pass = sum(1 for r in execution_log if r.get("status") == "Pass")
        total_partial = sum(1 for r in execution_log if r.get("status") == "Partial")
        total_fail = sum(1 for r in execution_log if r.get("status") == "Fail")

        return [
            ("Total Use Cases", len(use_cases)),
            ("Total Business Rules", len(business_rules)),
            ("Total Workflows", len(workflows)),
            ("Required UC Tests", required_uc),
            ("Designed UC Tests", designed_uc),
            ("Required BR Tests", required_br),
            ("Designed BR Tests", designed_br),
            ("Required WF Tests", required_wf),
            ("Designed WF Tests", designed_wf),
            ("UC Adequacy %", self._percent(designed_uc, required_uc)),
            ("BR Adequacy %", self._percent(designed_br, required_br)),
            ("WF Adequacy %", self._percent(designed_wf, required_wf)),
            ("Total Tests Executed", total),
            ("Total Pass", total_pass),
            ("Total Partial", total_partial),
            ("Total Fail", total_fail),
            ("Strict Pass Rate %", self._percent(total_pass, total)),
        ]

    def _build_artifact_evaluation(self, use_cases, business_rules, workflows, execution_log):
        rows = []
        rows.extend(self._evaluate_group("UC", use_cases, execution_log))
        rows.extend(self._evaluate_group("BR", business_rules, execution_log))
        rows.extend(self._evaluate_group("WF", workflows, execution_log))
        return rows

    def _evaluate_group(self, artifact_type, specs, execution_log):
        rows = []
        for item in specs:
            artifact_id = item.get("id", "")
            title = item.get("title", "")
            statuses = [
                row.get("status")
                for row in execution_log
                if row.get("artifact_type") == artifact_type and row.get("artifact_id") == artifact_id
            ]
            pass_count = sum(1 for s in statuses if s == "Pass")
            partial_count = sum(1 for s in statuses if s == "Partial")
            fail_count = sum(1 for s in statuses if s == "Fail")
            final = self._final_status(artifact_type, statuses)
            rows.append([artifact_type, artifact_id, title, pass_count, partial_count, fail_count, final])
        return rows

    def _final_status(self, artifact_type, statuses):
        if artifact_type == "UC":
            if not statuses:
                return "Not Implemented"
            if all(s == "Pass" for s in statuses):
                return "Implemented Correctly"
            if any(s == "Fail" for s in statuses):
                if any(s in {"Pass", "Partial"} for s in statuses):
                    return "Partially Implemented"
                return "Incorrectly Implemented"
            if any(s == "Partial" for s in statuses):
                return "Partially Implemented"
            return "Incorrectly Implemented"

        if artifact_type == "BR":
            if not statuses:
                return "Not Enforced"
            if all(s == "Pass" for s in statuses):
                return "Enforced Correctly"
            if any(s == "Fail" for s in statuses):
                if any(s in {"Pass", "Partial"} for s in statuses):
                    return "Partially Enforced"
                return "Incorrectly Enforced"
            if any(s == "Partial" for s in statuses):
                return "Partially Enforced"
            return "Incorrectly Enforced"

        if not statuses:
            return "Missing"
        if all(s == "Pass" for s in statuses):
            return "Complete"
        if any(s == "Pass" for s in statuses):
            return "Partial"
        return "Incorrect"

    def _stringify_steps(self, steps):
        if not steps:
            return ""
        parts = []
        for step in steps:
            mark = "PASS" if step.get("passed") else "FAIL"
            parts.append(
                f"Step {step.get('step_no')}: {step.get('action')} | expected={step.get('expected')} | actual={step.get('actual')} | {mark}"
            )
        return " || ".join(parts)

    def _write_csv(self, path, headers, rows):
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(headers)
            writer.writerows(rows)

    def _percent(self, numerator, denominator):
        if denominator == 0:
            return "0.0%"
        return f"{(float(numerator) / float(denominator)) * 100:.1f}%"
