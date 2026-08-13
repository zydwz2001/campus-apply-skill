import unittest
from pathlib import Path

from direct_apply import Runner


TEST_RESUME_PATH = Path(__file__).parent / "fixtures" / "resume.test.yaml"


class ReportRenderingTests(unittest.TestCase):
    def setUp(self):
        self.runner = Runner(TEST_RESUME_PATH)
        self.runner.agent.page_state = lambda: {"url": "https://example.test/form"}

    def test_unsaved_audit_is_called_write_back_not_post_save(self):
        report = self.runner.render_report({
            "plan": [{
                "label": "姓名",
                "displayLabel": "姓名",
                "path": "basic.name",
                "value": "Test Candidate",
                "action": "fill",
            }],
            "saveResult": {
                "attempted": False,
                "saved": None,
                "reason": "没有独立保存按钮",
            },
            "finalAudit": {
                "correctlyFilled": [{"label": "姓名", "path": "basic.name"}],
                "mismatched": [],
                "unverified": [],
                "requiredEmpty": [],
                "privacyChecked": None,
                "finalSubmitVisible": True,
                "attachmentCount": 0,
                "auditAvailable": True,
            },
        })

        self.assertIn("写后可见值匹配：1", report)
        self.assertNotIn("保存后可见值匹配", report)
        self.assertIn("## 计划自动填写（非成功证明）", report)

    def test_same_failed_audit_item_is_reported_once(self):
        failure = {
            "label": "学校名称",
            "path": "education.0.school",
            "locatorKey": "education|card:0|学校名称|text|0",
            "reason": "写后可见值与简历来源不一致",
        }
        report = self.runner.render_report({
            "plan": [],
            "fillResult": {"filled": 0, "failed": [failure]},
            "finalAudit": {
                "correctlyFilled": [],
                "mismatched": [dict(failure)],
                "unverified": [],
                "requiredEmpty": [],
                "privacyChecked": None,
                "finalSubmitVisible": None,
                "attachmentCount": 0,
                "auditAvailable": True,
            },
        })

        self.assertEqual(report.count("学校名称：写后可见值与简历来源不一致"), 1)

    def test_unavailable_audit_does_not_claim_no_required_fields_are_empty(self):
        report = self.runner.render_report({
            "plan": [],
            "finalAudit": {
                "correctlyFilled": [],
                "mismatched": [],
                "unverified": [{
                    "label": "页面值审计",
                    "reason": "当前平台没有专用写后可见值审计器；3 个计划字段未逐项复核",
                }],
                "requiredEmpty": None,
                "privacyChecked": None,
                "finalSubmitVisible": None,
                "attachmentCount": 0,
                "auditAvailable": False,
            },
        })

        self.assertIn("可见必填空项：未验证", report)
        self.assertNotIn("可见必填空项：未发现", report)

    def test_scanner_duplicate_is_not_reported_as_missing_resume_data(self):
        plan = [
            {
                "section": "education",
                "cardIndex": 0,
                "displayLabel": "学校名称",
                "path": "education.0.school",
                "value": "Test University",
                "action": "fill",
                "reason": "匹配成功",
            },
            {
                "section": "education",
                "cardIndex": 0,
                "displayLabel": "学校名称",
                "path": "",
                "value": "",
                "action": "review",
                "reason": "未匹配到简历字段",
            },
        ]

        missing = self.runner.missing_resume_items(plan)

        self.assertEqual(missing, [])

    def test_quality_gate_reports_verified_coverage_and_blockers(self):
        report = self.runner.render_report({
            "plan": [{
                "label": "姓名",
                "displayLabel": "姓名",
                "path": "basic.name",
                "value": "Test Candidate",
                "action": "fill",
            }],
            "qualityGate": {
                "passed": False,
                "planned": 1,
                "verified": 0,
                "coveragePercent": 0,
                "blockingReasons": ["1 个字段写后无法复核"],
            },
            "repairRounds": [{"round": 1, "progress": False}],
        })

        self.assertIn("自动填写质量门：未通过", report)
        self.assertIn("已验证覆盖率：0/1（0%）", report)
        self.assertIn("定向修复轮数：1", report)
        self.assertIn("## 质量门阻塞项", report)
        self.assertIn("1 个字段写后无法复核", report)


if __name__ == "__main__":
    unittest.main()
