import tempfile
import unittest
from pathlib import Path

from browser_agent import BrowserAgent, SCAN_FIELDS_JS, SYSTEM_CHROME
from direct_apply import Runner
from platform_adapters import HotjobAdapter


TEST_RESUME_PATH = Path(__file__).parent / "fixtures" / "resume.test.yaml"


HOTJOB_JOB_1 = (
    "https://wecruit.hotjob.cn/SU62b2ae672f9d24458d72f9cc/pb/"
    "posDetail.html?postId=job-one&postType=campus"
)
HOTJOB_JOB_2 = (
    "https://wecruit.hotjob.cn/SU62b2ae672f9d24458d72f9cc/pb/"
    "posDetail.html?postId=job-two&postType=campus"
)
HOTJOB_RESUME = (
    "https://wecruit.hotjob.cn/SU62b2ae672f9d24458d72f9cc/pb/"
    "resumeOperation.html"
)


class HotjobIdentityTests(unittest.TestCase):
    def test_matches_resume_route_and_extracts_tenant_post_id(self):
        self.assertTrue(HotjobAdapter.matches_url(HOTJOB_JOB_1))
        self.assertTrue(HotjobAdapter.is_resume_page(HOTJOB_RESUME))
        self.assertEqual(
            HotjobAdapter.job_key(HOTJOB_JOB_1),
            ("wecruit.hotjob.cn/SU62b2ae672f9d24458d72f9cc", "job-one"),
        )

    def test_different_hotjob_post_ids_are_not_the_same_target(self):
        self.assertTrue(BrowserAgent._same_job_target(HOTJOB_JOB_1, HOTJOB_JOB_1))
        self.assertFalse(BrowserAgent._same_job_target(HOTJOB_JOB_1, HOTJOB_JOB_2))


class HotjobRuleTests(unittest.TestCase):
    def test_nested_rule_schema_and_witness_transforms(self):
        runner = Runner(TEST_RESUME_PATH)
        runner.agent.page_state = lambda: {"url": HOTJOB_RESUME}
        plan = [
            {
                "signature": "education|证明人*|text|0",
                "section": "education",
                "action": "review",
                "label": "证明人*",
            },
            {
                "signature": "education|证明人电话*|text|0",
                "section": "education",
                "action": "review",
                "label": "证明人电话*",
            },
        ]

        result = runner.apply_rules(plan)

        self.assertEqual(result[0]["path"], "education.0.witness")
        self.assertEqual(result[0]["value"], "Test Witness")
        self.assertEqual(result[1]["value"], "+1-555-0101")

    def test_hotjob_preflight_runs_before_browser_and_has_no_current_gaps(self):
        runner = Runner(TEST_RESUME_PATH)

        gaps = runner.platform_preflight(HOTJOB_JOB_1)

        self.assertEqual(gaps, [])


@unittest.skipUnless(SYSTEM_CHROME.exists(), "system Chrome is required for the DOM adapter test")
class HotjobDomAdapterTests(unittest.TestCase):
    def test_hotjob_dom_scan_fill_count_save_and_audit(self):
        html = """
<style>
  .side { position: fixed; left: 0; top: 0; }
  .section { margin-left: 200px; }
  .ant-form-item { height: 40px; }
  .ant-select { display: inline-block; width: 180px; height: 28px; border: 1px solid #ccc; }
  .ant-select-dropdown-hidden { display: none; }
</style>
<div class="side"><div>个人基本信息</div><div>教育经历</div><div>实习经历</div></div>
<h1>编辑简历</h1>
<div class="section">
  <div class="heading">个人基本信息</div>
  <div class="ant-form-item">
    <div class="ant-form-item-label"><label>姓名*</label></div>
    <input value="测试用户">
  </div>
  <div class="ant-form-item">
    <div class="ant-form-item-label"><label>健康状况*</label></div>
    <div class="ant-select" onclick="document.querySelector('.ant-select-dropdown').classList.remove('ant-select-dropdown-hidden')">
      <span class="ant-select-selection-selected-value"></span>
    </div>
  </div>
</div>
<div class="section">
  <div class="heading">教育经历</div>
  <div class="ant-form-item"><div class="ant-form-item-label"><label>开始时间*</label></div><input></div>
  <div class="ant-form-item"><div class="ant-form-item-label"><label>开始时间*</label></div><input></div>
  <button>+ 添加新的教育经历</button>
</div>
<div class="ant-select-dropdown ant-select-dropdown-hidden">
  <div class="ant-select-dropdown-menu-item" onclick="
    document.querySelector('.ant-select-selection-selected-value').textContent='健康';
    this.parentElement.classList.add('ant-select-dropdown-hidden');
  ">健康</div>
</div>
<div id="save-status">尚未保存</div>
<button onclick="
  document.querySelector('#save-status').textContent='正在保存';
  setTimeout(() => document.querySelector('#save-status').textContent='12:00 自动保存成功', 20);
">保存</button>
"""
        with tempfile.TemporaryDirectory() as directory:
            agent = BrowserAgent(lambda _message: None, profile_dir=directory, headless=True)
            try:
                agent.connect()
                agent.page.route(
                    "https://wecruit.hotjob.cn/**",
                    lambda route: route.fulfill(
                        status=200,
                        headers={"Content-Type": "text/html; charset=utf-8"},
                        body=html,
                    ),
                )
                agent.page.goto(HOTJOB_RESUME)

                count = HotjobAdapter.count_section_entries(agent.page, "教育经历")
                snapshot = HotjobAdapter.section_snapshot(
                    agent.page,
                    ["教育经历", "实习经历"],
                )
                marked = HotjobAdapter.mark_add_control(agent.page, "教育经历")
                fields = agent.page.evaluate(SCAN_FIELDS_JS)
                health = next((field for field in fields if "健康状况" in field["label"]), None)
                self.assertIsNotNone(health, {"url": agent.page.url, "fields": fields})
                name = next(field for field in fields if "姓名" in field["label"])
                education_starts = [field for field in fields if "开始时间" in field["label"]]
                health.update({
                    "path": "basic.health_status",
                    "value": "健康",
                    "action": "fill",
                    "displayLabel": "健康状况",
                    "signature": "personal|健康状况*|select|0",
                })
                filled = agent._fill_hotjob_select(health, "健康")
                saved = HotjobAdapter.save(agent.page)
                relocated = agent._relocate_plan_for_audit([health])
                audit = HotjobAdapter.audit(agent.page, [health])

                self.assertEqual(count, 2)
                self.assertEqual(snapshot["教育经历"], {"matched": True, "count": 2})
                self.assertEqual(snapshot["实习经历"], {"matched": False, "count": 0})
                self.assertTrue(marked["found"])
                self.assertEqual(health["section"], "personal")
                self.assertEqual(health["hotjobControl"], "select")
                self.assertEqual(name["section"], "personal")
                self.assertEqual(
                    [(field["section"], field["cardIndex"]) for field in education_starts],
                    [("education", 0), ("education", 1)],
                )
                self.assertTrue(filled)
                self.assertTrue(saved["saved"])
                self.assertEqual(relocated, 1)
                self.assertEqual(len(audit["correctlyFilled"]), 1)
                self.assertEqual(
                    agent.page.locator('[data-caa-hotjob-add="target"]').count(),
                    1,
                )
            finally:
                agent.close()


if __name__ == "__main__":
    unittest.main()
