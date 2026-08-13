import tempfile
import unittest

from browser_agent import BrowserAgent, SCAN_FIELDS_JS, SYSTEM_CHROME


MOKAHR_URL = "https://app.mokahr.com/campus_apply"


def field(title):
    return f"""
<div class="apply-field-Q2iJ7AtQGX">
  <div class="title-IWWQ0Xa4L7">{title} *</div>
  <input value="">
</div>
"""


def custom_select_field(title, option):
    return f"""
<div class="apply-field-Q2iJ7AtQGX">
  <div class="title-IWWQ0Xa4L7">{title} *</div>
  <div class="sd-Dropdown-container-282zZ">
    <input oninput="this.parentElement.querySelector('.sd-Dropdown-dropdown-1c-rG').style.display='block'">
    <span class="sd-Input-display-value-1RTHN"></span>
    <div class="sd-Dropdown-dropdown-1c-rG" style="display:none">
      <div class="sd-Select-common-item-3mSTZ" role="option" onclick="
        this.closest('.sd-Dropdown-container-282zZ').querySelector('.sd-Input-display-value-1RTHN').textContent='{option}';
        this.closest('.sd-Dropdown-container-282zZ').querySelector('input').value='{option}';
        this.parentElement.style.display='none';
      ">{option}</div>
    </div>
  </div>
</div>
"""


@unittest.skipUnless(SYSTEM_CHROME.exists(), "system Chrome is required for the DOM adapter test")
class MokahrDomAdapterTests(unittest.TestCase):
    def test_repeated_custom_school_and_major_use_their_own_card_index(self):
        html = """
<style>
  .apply-field-Q2iJ7AtQGX,.sd-Dropdown-container-282zZ,input,
  .sd-Dropdown-dropdown-1c-rG,.sd-Select-common-item-3mSTZ {
    display:block; min-width:220px; min-height:24px;
  }
</style>
<h2>教育背景</h2>
""" + custom_select_field("学校名称", "学校 A") \
            + custom_select_field("专业名称", "专业 A") \
            + custom_select_field("学校名称", "学校 B") \
            + custom_select_field("专业名称", "专业 B")
        with tempfile.TemporaryDirectory() as directory:
            agent = BrowserAgent(lambda _message: None, profile_dir=directory, headless=True)
            try:
                agent.connect()
                agent.page.route(
                    "https://app.mokahr.com/**",
                    lambda route: route.fulfill(
                        status=200,
                        headers={"Content-Type": "text/html; charset=utf-8"},
                        body=html,
                    ),
                )
                agent.page.goto(MOKAHR_URL)

                school_ok = agent._fill_mokahr_select_by_title(
                    "学校名称", "学校 B", ["学校 B"], item={"cardIndex": 1}
                )
                major_ok = agent._fill_mokahr_select_by_title(
                    "专业名称", "专业 B", ["专业 B"], item={"cardIndex": 1}
                )

                schools = agent._mokahr_field_locators_by_title("学校名称")
                majors = agent._mokahr_field_locators_by_title("专业名称")
                self.assertTrue(school_ok)
                self.assertTrue(major_ok)
                self.assertEqual(agent._mokahr_field_text(schools[0]), "")
                self.assertIn("学校 B", agent._mokahr_field_text(schools[1]))
                self.assertEqual(agent._mokahr_field_text(majors[0]), "")
                self.assertIn("专业 B", agent._mokahr_field_text(majors[1]))
            finally:
                agent.close()

    def test_stable_titles_drive_mapping_fill_and_write_back_audit(self):
        html = """
<style>
  h2, .apply-field-Q2iJ7AtQGX { display: block; min-height: 30px; }
  input { width: 220px; height: 24px; }
</style>
<h2>个人信息</h2>
""" + field("姓名") + """
<h2>教育背景</h2>
""" + field("学校名称") + field("专业名称") + field("学校名称") + field("专业名称")
        resume = {
            "basic": {"name": "测试用户"},
            "education": [
                {"school": "学校 A", "major": "专业 A"},
                {"school": "学校 B", "major": "专业 B"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            agent = BrowserAgent(lambda _message: None, profile_dir=directory, headless=True)
            try:
                agent.connect()
                agent.page.route(
                    "https://app.mokahr.com/**",
                    lambda route: route.fulfill(
                        status=200,
                        headers={"Content-Type": "text/html; charset=utf-8"},
                        body=html,
                    ),
                )
                agent.page.goto(MOKAHR_URL)

                fields = agent.page.evaluate(SCAN_FIELDS_JS)
                education = [
                    item for item in fields
                    if item.get("label") in {"学校名称", "专业名称"}
                ]
                self.assertEqual(
                    [(item["label"], item["section"], item["cardIndex"]) for item in education],
                    [
                        ("学校名称", "education", 0),
                        ("专业名称", "education", 0),
                        ("学校名称", "education", 1),
                        ("专业名称", "education", 1),
                    ],
                )
                self.assertTrue(all(item.get("mokahrTitle") == item["label"] for item in fields))

                plan = agent._build_plan(fields, resume)
                selected = [item for item in plan if item.get("action") == "fill"]
                self.assertEqual(
                    [item["path"] for item in selected],
                    [
                        "basic.name",
                        "education.0.school",
                        "education.0.major",
                        "education.1.school",
                        "education.1.major",
                    ],
                )

                result = agent.fill_plan(plan)
                audit = agent.final_audit(plan, {"education": 2})

                self.assertEqual(result["filled"], 5)
                self.assertEqual(result["failed"], [])
                self.assertEqual(len(audit["correctlyFilled"]), 5)
                self.assertEqual(audit["mismatched"], [])
                self.assertEqual(audit["unverified"], [])
                self.assertTrue(audit["auditAvailable"])
            finally:
                agent.close()


if __name__ == "__main__":
    unittest.main()
