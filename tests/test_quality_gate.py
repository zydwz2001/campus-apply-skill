import unittest
from pathlib import Path

from direct_apply import Runner


TEST_RESUME_PATH = Path(__file__).parent / "fixtures" / "resume.test.yaml"


class QualityGateTests(unittest.TestCase):
    def setUp(self):
        self.runner = Runner(TEST_RESUME_PATH)
        self.plan = [{
            "label": "姓名",
            "displayLabel": "姓名",
            "path": "basic.name",
            "value": "Test Candidate",
            "action": "fill",
            "required": True,
        }]

    def test_full_visible_coverage_passes(self):
        result = self.runner.evaluate_quality_gate(self.plan, {
            "auditAvailable": True,
            "correctlyFilled": [{"label": "姓名", "path": "basic.name"}],
            "mismatched": [],
            "unverified": [],
            "requiredEmpty": [],
            "sectionDiagnostics": [],
            "finalSubmissionClicked": False,
        })

        self.assertTrue(result["passed"])
        self.assertTrue(result["correctnessPassed"])
        self.assertEqual(result["coveragePercent"], 100.0)

    def test_missing_auditor_is_not_completion(self):
        result = self.runner.evaluate_quality_gate(self.plan, {
            "auditAvailable": False,
            "correctlyFilled": [],
            "mismatched": [],
            "unverified": [{"label": "页面值审计", "reason": "没有审计器"}],
            "requiredEmpty": None,
            "sectionDiagnostics": [],
            "finalSubmissionClicked": False,
        })

        self.assertFalse(result["passed"])
        self.assertFalse(result["correctnessPassed"])
        self.assertEqual(result["coveragePercent"], 0.0)
        self.assertTrue(any("缺少专用写后" in reason for reason in result["blockingReasons"]))

    def test_section_and_required_review_block_completion_but_not_verified_values(self):
        plan = self.plan + [{
            "label": "隐私声明",
            "path": "",
            "value": "",
            "action": "review",
            "required": True,
            "reason": "需要人工确认",
        }]
        result = self.runner.evaluate_quality_gate(plan, {
            "auditAvailable": True,
            "correctlyFilled": [{"label": "姓名", "path": "basic.name"}],
            "mismatched": [],
            "unverified": [],
            "requiredEmpty": [],
            "sectionDiagnostics": [{
                "key": "projects",
                "title": "项目经历",
                "target": 4,
                "current": 2,
            }],
            "finalSubmissionClicked": False,
        })

        self.assertFalse(result["passed"])
        self.assertTrue(result["correctnessPassed"])
        self.assertEqual(result["requiredReview"], 1)
        self.assertEqual(len(result["sectionBlockers"]), 1)


if __name__ == "__main__":
    unittest.main()
