import tempfile
import unittest

from browser_agent import BrowserAgent, SCAN_FIELDS_JS, SYSTEM_CHROME
from platform_adapters import FeishuAdapter


FEISHU_APPLY_URL = "https://tenant.jobs.feishu.cn/123/resume/456/apply"


def field(label, value="", required=False):
    required_attr = " aria-required=\"true\"" if required else ""
    return f"""
<div class="ud-formily-item" data-form-field-i18n-name="{label}">
  <label>{label}{'*' if required else ''}</label>
  <input class="ud__native-input" value="{value}"{required_attr}>
</div>
"""


def card(*fields):
    return '<div class="apply-form-array-card__1d6856">' + "".join(fields) + "</div>"


def module(title, *cards):
    return f"""
<section class="applyFormModuleWrapper__d8a302">
  <div class="applyFormModuleWrapper-left">{title}</div>
  <div class="applyFormModuleWrapper-right">{"".join(cards)}</div>
</section>
"""


class FeishuIdentityTests(unittest.TestCase):
    def test_matches_all_feishu_tenant_hosts(self):
        self.assertTrue(FeishuAdapter.matches_url(FEISHU_APPLY_URL))
        self.assertTrue(FeishuAdapter.matches_url("https://jobs.feishu.cn/apply"))
        self.assertFalse(FeishuAdapter.matches_url("https://example.com/apply"))


@unittest.skipUnless(SYSTEM_CHROME.exists(), "system Chrome is required for the DOM adapter test")
class FeishuDomAdapterTests(unittest.TestCase):
    def open_page(self, html):
        directory = tempfile.TemporaryDirectory()
        agent = BrowserAgent(lambda _message: None, profile_dir=directory.name, headless=True)
        agent.connect()
        agent.page.route(
            "https://tenant.jobs.feishu.cn/**",
            lambda route: route.fulfill(
                status=200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                body=html,
            ),
        )
        agent.page.goto(FEISHU_APPLY_URL)
        return directory, agent

    def test_scan_fill_and_final_audit_use_real_card_identity(self):
        html = """
<style>
  .applyFormModuleWrapper__d8a302 { display: block; margin: 12px; }
  .apply-form-array-card__1d6856 { display: block; padding: 8px; border: 1px solid #ccc; }
  .ud-formily-item { display: block; min-height: 32px; }
  input { width: 200px; height: 24px; }
</style>
""" + module(
            "实习经历",
            card(field("公司名称"), field("职位名称")),
            card(field("公司名称"), field("职位名称")),
        ) + """
<section class="applyFormModuleWrapper__d8a302">
  <div class="applyFormModuleWrapper-left">教育经历</div>
  <div class="apply-form-array-card__1d6856">
    <div class="ud-formily-item" data-form-field-i18n-name="学历">
      <label>学历</label>
      <div class="ud__select">
        <input class="ud__native-input">
        <span class="ud__select__selected-value">硕士</span>
      </div>
    </div>
  </div>
</section>
<section class="applyFormModuleWrapper__d8a302">
  <div class="applyFormModuleWrapper-left">工作经历</div>
  <div class="apply-form-array-card__1d6856">
    <div class="ud-formily-item" data-form-field-i18n-name="单位名称">
      <label>单位名称</label><input class="ud__native-input">
    </div>
  </div>
</section>
<span>candidate-resume.pdf</span>
<label><input type="checkbox" checked>个人信息处理声明</label>
<button>提交简历</button>
"""
        directory, agent = self.open_page(html)
        try:
            fields = agent.page.evaluate(SCAN_FIELDS_JS)
            companies = [item for item in fields if item.get("label") == "公司名称"]
            titles = [item for item in fields if item.get("label") == "职位名称"]
            self.assertEqual(
                [(item["section"], item["cardIndex"]) for item in companies],
                [("internships", 0), ("internships", 1)],
            )
            self.assertEqual([item["cardIndex"] for item in titles], [0, 1])
            work_company = next(item for item in fields if item.get("label") == "单位名称")
            self.assertEqual((work_company["section"], work_company["cardIndex"]), ("work", 0))
            degree = next(item for item in fields if item.get("label") == "学历")
            degree.update({
                "action": "fill",
                "path": "education.0.education_level",
                "value": "硕士",
                "displayLabel": "学历",
            })
            selected_audit = FeishuAdapter.audit(agent.page, [degree])
            self.assertEqual(len(selected_audit["correctlyFilled"]), 1)

            resume = {
                "internships": [
                    {"company": "公司 A", "title": "产品经理 A"},
                    {"company": "公司 B", "title": "产品经理 B"},
                ]
            }
            plan = agent._build_plan(fields, resume)
            plan = [
                item for item in plan
                if item.get("path", "").endswith((".company", ".title"))
            ]
            self.assertEqual([item["path"] for item in plan], [
                "internships.0.company",
                "internships.0.title",
                "internships.1.company",
                "internships.1.title",
            ])
            self.assertTrue(all("card:" in item["locatorKey"] for item in plan))

            result = agent.fill_plan(plan)
            self.assertEqual(result["filled"], 4)
            self.assertEqual(result["failed"], [])

            agent.page.locator('.apply-form-array-card__1d6856').nth(1).evaluate(
                """card => {
  card.innerHTML = `
    <div class="ud-formily-item" data-form-field-i18n-name="公司名称">
      <label>公司名称</label><input class="ud__native-input" value="公司 B">
    </div>
    <div class="ud-formily-item" data-form-field-i18n-name="职位名称">
      <label>职位名称</label><input class="ud__native-input" value="错误职位">
    </div>`;
}"""
            )
            audit = agent.final_audit(plan, {"internships": 2})
            self.assertEqual(len(audit["correctlyFilled"]), 3)
            self.assertEqual([item["path"] for item in audit["mismatched"]], [
                "internships.1.title"
            ])
            self.assertEqual(audit["unverified"], [])
            self.assertTrue(audit["privacyChecked"])
            self.assertTrue(audit["finalSubmitVisible"])
            self.assertEqual(audit["attachmentCount"], 1)
        finally:
            agent.close()
            directory.cleanup()

    def test_fill_result_counts_only_values_retained_after_events(self):
        html = """
<style>
  .applyFormModuleWrapper__d8a302,.apply-form-array-card__1d6856,.ud-formily-item {
    display: block; min-height: 24px;
  }
  input { width: 200px; height: 24px; }
</style>
<section class="applyFormModuleWrapper__d8a302">
  <div class="applyFormModuleWrapper-left">实习经历</div>
  <div class="apply-form-array-card__1d6856">
    <div class="ud-formily-item" data-form-field-i18n-name="公司名称">
      <label>公司名称</label>
      <input class="ud__native-input" oninput="setTimeout(() => this.value = '', 0)">
    </div>
  </div>
</section>
"""
        directory, agent = self.open_page(html)
        try:
            fields = agent.page.evaluate(SCAN_FIELDS_JS)
            plan = agent._build_plan(fields, {
                "internships": [{"company": "不会保留的公司"}],
            })

            result = agent.fill_plan(plan)

            self.assertEqual(result["filled"], 0)
            self.assertEqual([item["path"] for item in result["failed"]], [
                "internships.0.company"
            ])
            self.assertIn("未保留", result["failed"][0]["reason"])
        finally:
            agent.close()
            directory.cleanup()

    def test_missing_field_in_first_card_does_not_shift_second_card_path(self):
        html = """
<style>
  .applyFormModuleWrapper__d8a302,.apply-form-array-card__1d6856,.ud-formily-item {
    display: block; min-height: 24px;
  }
  input { width: 200px; height: 24px; }
</style>
""" + module(
            "实习经历",
            card(field("公司名称")),
            card(field("公司名称"), field("职位名称")),
        )
        directory, agent = self.open_page(html)
        try:
            fields = agent.page.evaluate(SCAN_FIELDS_JS)
            plan = agent._build_plan(fields, {
                "internships": [
                    {"company": "公司 A", "title": "职位 A"},
                    {"company": "公司 B", "title": "职位 B"},
                ]
            })
            second_title = next(item for item in plan if item.get("displayLabel") == "职位名称")

            self.assertEqual(second_title["cardIndex"], 1)
            self.assertEqual(second_title["path"], "internships.1.title")
            self.assertEqual(second_title["value"], "职位 B")
        finally:
            agent.close()
            directory.cleanup()


if __name__ == "__main__":
    unittest.main()
