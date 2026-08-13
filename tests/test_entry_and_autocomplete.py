import tempfile
import unittest

from browser_agent import BrowserAgent, SCAN_FIELDS_JS, SYSTEM_CHROME


@unittest.skipUnless(SYSTEM_CHROME.exists(), "system Chrome is required for browser workflow tests")
class ApplicationEntryTests(unittest.TestCase):
    def open_agent(self):
        directory = tempfile.TemporaryDirectory()
        logs = []
        agent = BrowserAgent(logs.append, profile_dir=directory.name, headless=True)
        agent.test_logs = logs
        agent.connect()
        return directory, agent

    def test_open_job_advances_two_safe_entry_steps_to_login(self):
        html = """
<style>button { display:block; width:140px; height:36px; }</style>
<h1>岗位详情</h1>
<button onclick="document.body.innerHTML = `
  <h2>申请确认</h2>
  <button style='display:block;width:140px;height:36px'
    onclick='document.body.innerHTML=\"<h2>微信扫码登录</h2><input placeholder=验证码>\"'>投简历</button>
`">立即申请</button>
"""
        directory, agent = self.open_agent()
        try:
            agent.page.route(
                "https://careers.example.test/**",
                lambda route: route.fulfill(
                    status=200,
                    headers={"Content-Type": "text/html; charset=utf-8"},
                    body=html,
                ),
            )

            state = agent.open_job("https://careers.example.test/job/123")

            self.assertEqual(state["status"], "need_login", {
                "state": state,
                "pages": [page.url for page in agent.context.pages],
                "logs": agent.test_logs,
            })
            self.assertIn("微信扫码登录", state["text"])
        finally:
            agent.close()
            directory.cleanup()

    def test_open_job_adopts_popup_and_reaches_login(self):
        job_html = """
<style>button { display:block; width:140px; height:36px; }</style>
<h1>岗位详情</h1>
<a href="/login" target="_blank" style="display:block;width:140px;height:36px">立即投递</a>
"""
        login_html = "<h1>微信扫码登录</h1><input placeholder='验证码'>"
        directory, agent = self.open_agent()
        try:
            def fulfill(route):
                body = login_html if route.request.url.endswith("/login") else job_html
                route.fulfill(
                    status=200,
                    headers={"Content-Type": "text/html; charset=utf-8"},
                    body=body,
                )

            agent.context.route("https://careers.example.test/**", fulfill)

            state = agent.open_job("https://careers.example.test/job/456")

            self.assertEqual(state["status"], "need_login", {
                "state": state,
                "pages": [page.url for page in agent.context.pages],
                "logs": agent.test_logs,
            })
            self.assertTrue(state["url"].endswith("/login"))
            self.assertIs(agent.page, agent.context.pages[-1])
        finally:
            agent.close()
            directory.cleanup()


def autocomplete_field(label, key, option):
    return f"""
<div class="ant-form-item">
  <label>{label}</label>
  <div class="ant-select">
    <input role="combobox" oninput="document.getElementById('{key}-dropdown').style.display='block'">
    <span class="ant-select-selection-item"></span>
  </div>
</div>
<div id="{key}-dropdown" class="ant-select-dropdown" style="display:none">
  <div class="ant-select-item-option" role="option" onclick="
    document.querySelectorAll('.ant-form-item')[{0 if key == 'school' else 1}]
      .querySelector('.ant-select-selection-item').textContent='{option}';
    document.querySelectorAll('.ant-form-item')[{0 if key == 'school' else 1}]
      .querySelector('input').value='';
    this.parentElement.style.display='none';
  ">{option}</div>
</div>
"""


@unittest.skipUnless(SYSTEM_CHROME.exists(), "system Chrome is required for browser workflow tests")
class AutocompleteCommitTests(unittest.TestCase):
    def open_form(self, html):
        directory = tempfile.TemporaryDirectory()
        agent = BrowserAgent(lambda _message: None, profile_dir=directory.name, headless=True)
        agent.connect()
        agent.page.set_content(
            "<style>h2,.ant-form-item,.ant-select,input,.ant-select-dropdown,.ant-select-item-option"
            "{display:block;min-width:180px;min-height:24px}</style>" + html
        )
        return directory, agent

    def test_school_and_major_commit_visible_candidates_and_survive_blur(self):
        html = (
            "<h2>教育经历</h2>"
            + autocomplete_field("毕业院校", "school", "香港中文大学（深圳）")
            + autocomplete_field("专业", "major", "会计学")
        )
        directory, agent = self.open_form(html)
        try:
            fields = agent.page.evaluate(SCAN_FIELDS_JS)
            plan = agent._build_plan(fields, {
                "education": [{"school": "香港中文大学（深圳）", "major": "会计学"}],
            })
            selected = [item for item in plan if item.get("action") == "fill"]

            result = agent.fill_plan(selected)

            self.assertEqual([item["path"] for item in selected], [
                "education.0.school",
                "education.0.major",
            ])
            self.assertEqual(result["filled"], 2, {
                "result": result,
                "selected": agent.page.locator(".ant-select-selection-item").all_inner_texts(),
                "inputs": agent.page.locator(".ant-form-item input").evaluate_all(
                    "nodes => nodes.map(node => node.value)"
                ),
                "dropdowns": agent.page.locator(".ant-select-dropdown").evaluate_all(
                    "nodes => nodes.map(node => getComputedStyle(node).display)"
                ),
            })
            self.assertEqual(result["failed"], [])
            self.assertEqual(
                agent.page.locator(".ant-select-selection-item").all_inner_texts(),
                ["香港中文大学（深圳）", "会计学"],
            )
        finally:
            agent.close()
            directory.cleanup()

    def test_uncommitted_query_is_not_counted_as_filled(self):
        html = "<h2>教育经历</h2>" + autocomplete_field("毕业院校", "school", "其他学校")
        directory, agent = self.open_form(html)
        try:
            fields = agent.page.evaluate(SCAN_FIELDS_JS)
            plan = agent._build_plan(fields, {
                "education": [{"school": "香港中文大学（深圳）"}],
            })

            result = agent.fill_plan(plan)

            self.assertEqual(result["filled"], 0)
            self.assertEqual(len(result["failed"]), 1)
            self.assertIn("自定义控件未能确认写入", result["failed"][0]["reason"])
            self.assertEqual(agent.page.locator(".ant-select-selection-item").inner_text(), "")
        finally:
            agent.close()
            directory.cleanup()


if __name__ == "__main__":
    unittest.main()
