import tempfile
import unittest

from browser_agent import BrowserAgent, SCAN_FIELDS_JS, SYSTEM_CHROME
from platform_adapters import ZhiyeAdapter


ZHIYE_FORM_URL = "https://tenant.zhiye.com/form"


def field(label, value="", *, oninput=""):
    handler = f' oninput="{oninput}"' if oninput else ""
    return f"""
<div class="form-part">
  <label>{label}</label>
  <input type="text" value="{value}"{handler}>
</div>
"""


def card(*fields):
    return '<div class="form oneLineFormStyle">' + "".join(fields) + "</div>"


def module(title, *cards, add_button=""):
    return f"""
<section class="module">
  <div class="module-title">{title}</div>
  <div class="records">{"".join(cards)}</div>
  {add_button}
</section>
"""


class ZhiyeIdentityTests(unittest.TestCase):
    def test_matches_all_zhiye_tenant_hosts(self):
        self.assertTrue(ZhiyeAdapter.matches_url(ZHIYE_FORM_URL))
        self.assertTrue(ZhiyeAdapter.matches_url("https://zhiye.com/form"))
        self.assertFalse(ZhiyeAdapter.matches_url("https://example.com/form"))


@unittest.skipUnless(SYSTEM_CHROME.exists(), "system Chrome is required for the DOM adapter test")
class ZhiyeDomAdapterTests(unittest.TestCase):
    def open_page(self, html):
        directory = tempfile.TemporaryDirectory()
        agent = BrowserAgent(lambda _message: None, profile_dir=directory.name, headless=True)
        agent.connect()
        agent.page.route(
            "https://tenant.zhiye.com/**",
            lambda route: route.fulfill(
                status=200,
                headers={"Content-Type": "text/html; charset=utf-8"},
                body=html,
            ),
        )
        agent.page.goto(ZHIYE_FORM_URL)
        return directory, agent

    @staticmethod
    def page_shell(body):
        return """
<style>
  .side { position: fixed; left: 0; top: 0; width: 120px; }
  .module { display: block; margin: 12px 12px 12px 160px; padding: 8px; }
  .module-title { min-height: 24px; }
  .oneLineFormStyle { display: block; min-height: 48px; border: 1px solid #ccc; margin: 6px; }
  .form-part { display: block; min-height: 32px; }
  input { width: 220px; height: 24px; }
  button { width: 120px; height: 28px; }
  .phoenix-select { display: inline-block; width: 220px; min-height: 24px; }
</style>
<div class="side">
  <div>个人信息</div><div>教育经历</div><div>实习经历</div>
  <div>项目经历</div><div>获奖情况</div>
</div>
<section class="module">
  <div class="module-title">个人信息</div>
  <div class="form oneLineFormStyle">
    <div class="form-part"><label>姓名</label><input value="测试用户"></div>
    <div class="form-part"><label>选择器标记</label><div class="phoenix-select"><input></div></div>
  </div>
</section>
""" + body + """
<label><input type="checkbox" checked>个人信息处理声明</label>
<button>提交</button>
"""

    def test_real_record_cards_drive_scan_count_mapping_and_audit(self):
        project_add = """
<button onclick="this.parentElement.querySelector('.records').insertAdjacentHTML(
  'beforeend',
  '<div class=&quot;form oneLineFormStyle&quot;><div class=&quot;form-part&quot;><label>项目名称</label><input></div><div class=&quot;form-part&quot;><label>项目描述</label><input></div></div>'
)">添加项目经历</button>
"""
        html = self.page_shell(
            module(
                "教育经历",
                card(field("学校名称"), field("专业名称"), field("成绩(GPA)")),
                card(field("学校名称"), field("专业名称"), field("成绩(GPA)")),
            )
            + module(
                "实习经历",
                card(field("单位名称"), field("职位名称"), field("实习内容")),
                card(field("单位名称"), field("职位名称"), field("实习内容")),
            )
            + module(
                "项目经历",
                card(field("项目名称"), field("项目描述")),
                add_button=project_add,
            )
            + module(
                "获奖情况",
                card(field("获奖项"), field("获奖描述")),
                card(field("获奖项"), field("获奖描述")),
            )
        )
        directory, agent = self.open_page(html)
        try:
            fields = agent.page.evaluate(SCAN_FIELDS_JS)
            schools = [item for item in fields if item.get("label") == "学校名称"]
            internship_companies = [item for item in fields if item.get("label") == "单位名称"]
            award_descriptions = [item for item in fields if item.get("label") == "获奖描述"]

            self.assertEqual(
                [(item["section"], item["cardIndex"]) for item in schools],
                [("education", 0), ("education", 1)],
            )
            self.assertEqual(
                [(item["section"], item["cardIndex"]) for item in internship_companies],
                [("internships", 0), ("internships", 1)],
            )
            self.assertEqual([item["cardIndex"] for item in award_descriptions], [0, 1])
            self.assertEqual(ZhiyeAdapter.count_section_entries(agent.page, "教育经历"), 2)
            self.assertEqual(ZhiyeAdapter.count_section_entries(agent.page, "实习经历"), 2)
            self.assertEqual(ZhiyeAdapter.count_section_entries(agent.page, "获奖"), 2)

            resume = {
                "education": [
                    {"school": "学校 A", "major": "专业 A", "gpa": "3.8/4.0"},
                    {"school": "学校 B", "major": "专业 B", "gpa": "3.6/4.0"},
                ],
                "internships": [
                    {"company": "公司 A", "title": "职位 A", "description": "内容 A"},
                    {"company": "公司 B", "title": "职位 B", "description": "内容 B"},
                ],
                "projects": [{"name": "项目 A", "description": "描述 A"}],
                "awards": [
                    {"name": "奖项 A", "description": "奖项描述 A"},
                    {"name": "奖项 B", "description": "奖项描述 B"},
                ],
            }
            plan = agent._build_plan(fields, resume)
            self.assertEqual(
                [item["path"] for item in plan if item.get("displayLabel") == "学校名称"],
                ["education.0.school", "education.1.school"],
            )
            self.assertEqual(
                [item["path"] for item in plan if item.get("displayLabel") == "获奖描述"],
                ["awards.0.description", "awards.1.description"],
            )
            self.assertNotIn(
                "awards.0.date",
                [item["path"] for item in plan if item.get("displayLabel") == "获奖描述"],
            )

            selected = [
                item for item in plan
                if item.get("path") in {"internships.0.company", "internships.1.company"}
            ]
            result = agent.fill_plan(selected)
            audit = agent.final_audit(selected, {"education": 2})
            self.assertEqual(result["filled"], 2)
            self.assertEqual(result["failed"], [])
            self.assertEqual(len(audit["correctlyFilled"]), 2)
            self.assertEqual(audit["unverified"], [])

            marked = ZhiyeAdapter.mark_add_control(agent.page, "项目经历")
            self.assertTrue(marked["found"])
            agent.page.locator('[data-caa-zhiye-add="target"]').click()
            self.assertEqual(ZhiyeAdapter.count_section_entries(agent.page, "项目经历"), 2)
        finally:
            agent.close()
            directory.cleanup()

    def test_write_back_failure_gets_one_targeted_retry(self):
        html = self.page_shell(module(
            "实习经历",
            card(field(
                "单位名称",
                oninput="if (!this.dataset.failedOnce) { this.dataset.failedOnce='1'; setTimeout(() => this.value='', 0); }",
            )),
        ))
        directory, agent = self.open_page(html)
        try:
            fields = agent.page.evaluate(SCAN_FIELDS_JS)
            plan = agent._build_plan(fields, {"internships": [{"company": "重试后保留"}]})
            selected = [item for item in plan if item.get("path") == "internships.0.company"]

            result = agent.fill_plan(selected)

            self.assertEqual(result["filled"], 1)
            self.assertEqual(result["failed"], [])
            self.assertEqual(
                agent.page.locator('.module').filter(has_text="实习经历").locator('input').input_value(),
                "重试后保留",
            )
        finally:
            agent.close()
            directory.cleanup()

    def test_last_project_card_maps_to_portfolio_fallback(self):
        html = self.page_shell(module(
            "项目经历",
            card(field("项目名称"), field("项目描述")),
            card(field("项目名称"), field("项目描述")),
        ))
        directory, agent = self.open_page(html)
        try:
            fields = agent.page.evaluate(SCAN_FIELDS_JS)
            plan = agent._build_plan(fields, {
                "projects": [{"name": "普通项目", "description": "普通描述"}],
                "portfolio": {
                    "fallback_project_name": "个人作品集",
                    "link": "https://portfolio.example.test",
                    "description": "作品集说明",
                },
            })
            second_card = [item for item in plan if item.get("cardIndex") == 1]
            by_label = {item.get("displayLabel"): item for item in second_card}

            self.assertEqual(by_label["项目名称"]["path"], "portfolio.fallback_project_name")
            self.assertEqual(by_label["项目描述"]["path"], "portfolio.description")
            self.assertIn("https://portfolio.example.test", by_label["项目描述"]["value"])
        finally:
            agent.close()
            directory.cleanup()

    def test_only_blank_or_exact_duplicate_trailing_card_is_trimmed(self):
        duplicate = card(
            field("单位名称", "公司 B"),
            field("职位名称", "职位 B"),
            '<div class="form-part"><button onclick="this.closest(\'.oneLineFormStyle\').remove()">删除</button></div>',
        )
        html = self.page_shell(module(
            "实习经历",
            card(field("单位名称", "公司 A"), field("职位名称", "职位 A")),
            card(field("单位名称", "公司 B"), field("职位名称", "职位 B")),
            duplicate,
        ))
        directory, agent = self.open_page(html)
        try:
            result = agent.reconcile_excess_sections({"internships": 2})

            self.assertEqual(result, [
                {"section": "实习经历", "removed": 1, "verified": True}
            ])
            self.assertEqual(ZhiyeAdapter.count_section_entries(agent.page, "实习经历"), 2)
            self.assertEqual(agent.section_reconciliation_failures, [])
        finally:
            agent.close()
            directory.cleanup()


if __name__ == "__main__":
    unittest.main()
