import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from browser_agent import (
    BrowserAgent,
    SYSTEM_CHROME,
    resolve_session_identity,
    session_key,
    session_profile_dir,
)
from direct_apply import Runner, WorkflowClock


TEST_RESUME_PATH = Path(__file__).parent / "fixtures" / "resume.test.yaml"


class SessionIsolationTests(unittest.TestCase):
    def test_codex_thread_id_automatically_scopes_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(
                os.environ,
                {"CODEX_THREAD_ID": "thread-a", "CAA_PROFILE_ROOT": directory},
                clear=False,
            ):
                first = session_profile_dir()
                second = session_profile_dir()
            with patch.dict(
                os.environ,
                {"CODEX_THREAD_ID": "thread-b", "CAA_PROFILE_ROOT": directory},
                clear=False,
            ):
                other = session_profile_dir()

        self.assertEqual(first, second)
        self.assertNotEqual(first, other)
        self.assertEqual(first.name, session_key("thread-a"))
        self.assertEqual(other.name, session_key("thread-b"))

    def test_explicit_session_id_overrides_codex_thread(self):
        with patch.dict(
            os.environ,
            {"CODEX_THREAD_ID": "thread-from-codex", "CAA_SESSION_ID": "thread-from-env"},
            clear=False,
        ):
            identity, source = resolve_session_identity("thread-from-argument")

        self.assertEqual(identity, "thread-from-argument")
        self.assertEqual(source, "argument")

    def test_reports_are_scoped_to_the_browser_session(self):
        resume_path = TEST_RESUME_PATH
        first = Runner(resume_path, session_id="thread-a")
        second = Runner(resume_path, session_id="thread-b")

        self.assertNotEqual(first.agent.profile_dir, second.agent.profile_dir)
        self.assertNotEqual(first.report_dir, second.report_dir)
        self.assertEqual(first.report_dir.name, first.agent.session_key)
        self.assertEqual(second.report_dir.name, second.agent.session_key)


class WorkflowClockTests(unittest.TestCase):
    def test_separates_active_manual_recovery_and_residency_time(self):
        current = [100.0]

        def now():
            return current[0]

        with tempfile.TemporaryDirectory() as directory:
            first = WorkflowClock(directory, "https://example.test/job/1", now=now)
            current[0] = 105.0
            first.checkpoint("need_login")

            current[0] = 125.0
            second = WorkflowClock(directory, "https://example.test/job/1", now=now)
            current[0] = 130.0
            second.add_recovery(2.0)
            second.finish()
            timing = second.snapshot(browser_started_at=90.0)

        self.assertEqual(timing["activeAutomationSeconds"], 8.0)
        self.assertEqual(timing["manualWaitSeconds"], 20.0)
        self.assertEqual(timing["recoverySeconds"], 2.0)
        self.assertEqual(timing["browserResidencySeconds"], 40.0)
        self.assertEqual(timing["wallClockSeconds"], 30.0)
        self.assertEqual(timing["status"], "complete")


class CheckpointAgent:
    def __init__(self, state, application=False):
        self.state = state
        self.application = application

    def open_job(self, _url):
        return dict(self.state)

    def _looks_like_application(self, _state):
        return self.application

    def page_state(self):
        return dict(self.state)

    def section_diagnostics(self, _counts):
        return []

    def expand_sections(self, **_kwargs):
        return []

    def scan_plan(self, _resume_path):
        return {"fields": [], "plan": []}

    def fill_plan(self, _plan):
        return {"filled": 0, "failed": []}


class SavingCheckpointAgent(CheckpointAgent):
    def __init__(self):
        super().__init__({"status": "ready", "url": "https://example.test/apply"}, application=True)
        self.save_calls = 0
        self.audit_calls = 0

    def scan_plan(self, _resume_path):
        return {"fields": [], "plan": [{
            "id": "name",
            "label": "姓名",
            "displayLabel": "姓名",
            "section": "personal",
            "type": "text",
            "signature": "personal|姓名|text|0",
            "locatorKey": "personal|occurrence|姓名|text|0",
            "path": "basic.name",
            "value": "Test Candidate",
            "action": "fill",
            "reason": "匹配成功",
            "required": True,
        }]}

    def fill_plan(self, _plan):
        return {"filled": 1, "failed": []}

    def save_form(self):
        self.save_calls += 1
        return {"attempted": True, "saved": True, "reason": "saved"}

    def final_audit(self, _plan, _counts):
        self.audit_calls += 1
        return {
            "correctlyFilled": [{
                "label": "姓名",
                "path": "basic.name",
                "locatorKey": "personal|occurrence|姓名|text|0",
            }],
            "mismatched": [],
            "unverified": [],
            "requiredEmpty": [],
            "privacyChecked": False,
            "finalSubmitVisible": True,
            "attachmentCount": 0,
            "url": "https://example.test/apply",
            "title": "fixture",
            "auditAvailable": True,
            "finalSubmissionClicked": False,
        }


class RepairingCheckpointAgent(SavingCheckpointAgent):
    def __init__(self, makes_progress=True):
        super().__init__()
        self.makes_progress = makes_progress
        self.repair_calls = 0

    def fill_plan(self, _plan):
        return {"filled": 0, "failed": [{
            "label": "姓名",
            "path": "basic.name",
            "locatorKey": "personal|occurrence|姓名|text|0",
            "reason": "未保留",
        }]}

    def repair_failed_fields(self, _plan, _audit):
        self.repair_calls += 1
        return {"attempted": 1, "filled": int(self.makes_progress), "failed": []}

    def final_audit(self, _plan, _counts):
        self.audit_calls += 1
        repaired = self.makes_progress and self.repair_calls > 0
        base = {
            "label": "姓名",
            "path": "basic.name",
            "locatorKey": "personal|occurrence|姓名|text|0",
        }
        return {
            "correctlyFilled": [base] if repaired else [],
            "mismatched": [] if repaired else [{**base, "reason": "写后不一致"}],
            "unverified": [],
            "requiredEmpty": [],
            "privacyChecked": False,
            "finalSubmitVisible": True,
            "attachmentCount": 0,
            "url": "https://example.test/apply",
            "title": "fixture",
            "auditAvailable": True,
            "finalSubmissionClicked": False,
        }


class CountingRunner(Runner):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.report_count = 0

    def write_report(self, data):
        self.report_count += 1
        return super().write_report(data)


class NonBlockingCheckpointTests(unittest.TestCase):
    def test_login_checkpoint_returns_without_reading_stdin(self):
        runner = Runner(TEST_RESUME_PATH)
        runner.agent = CheckpointAgent({"status": "need_login", "url": "https://example.test/login"})

        status = runner.run("https://example.test/job/1", fill_confirmed=True)

        self.assertEqual(status, "need_login")

    def test_attachment_is_not_a_checkpoint(self):
        runner = Runner(TEST_RESUME_PATH)
        runner.agent = CheckpointAgent({"status": "ready", "url": "https://example.test/apply"}, application=True)

        status = runner.run("https://example.test/job/1", fill_confirmed=True)

        self.assertEqual(status, "needs_attention")

    def test_fill_flow_saves_audits_and_writes_one_report(self):
        runner = CountingRunner(TEST_RESUME_PATH)
        agent = SavingCheckpointAgent()
        runner.agent = agent

        status = runner.run("https://example.test/job/1", fill_confirmed=True)

        self.assertEqual(status, "ready")
        self.assertEqual(agent.save_calls, 1)
        self.assertEqual(agent.audit_calls, 2)
        self.assertEqual(runner.report_count, 1)

    def test_targeted_repair_continues_only_when_audit_improves(self):
        runner = CountingRunner(TEST_RESUME_PATH)
        agent = RepairingCheckpointAgent(makes_progress=True)
        runner.agent = agent

        status = runner.run("https://example.test/job/1", fill_confirmed=True)

        self.assertEqual(status, "ready")
        self.assertEqual(agent.repair_calls, 1)
        self.assertEqual(agent.save_calls, 1)
        self.assertEqual(agent.audit_calls, 3)
        self.assertEqual(runner.repair_rounds[0]["beforeFailures"], 1)
        self.assertEqual(runner.repair_rounds[0]["afterFailures"], 0)

    def test_no_progress_stops_repair_and_skips_save(self):
        runner = CountingRunner(TEST_RESUME_PATH)
        agent = RepairingCheckpointAgent(makes_progress=False)
        runner.agent = agent

        status = runner.run("https://example.test/job/1", fill_confirmed=True)

        self.assertEqual(status, "needs_attention")
        self.assertEqual(agent.repair_calls, 1)
        self.assertEqual(agent.save_calls, 0)
        self.assertEqual(agent.audit_calls, 2)
        self.assertFalse(runner.repair_rounds[0]["progress"])
        self.assertIn("正确性门未通过", runner.save_result["reason"])


class FailedReconnectAgent(BrowserAgent):
    def __init__(self, profile_dir):
        super().__init__(lambda _message: None, profile_dir=profile_dir)
        self.launch_attempted = False

    def _attach_session(self, _session, mode="reconnected"):
        self.last_connection_error = "synthetic handshake failure"
        return False

    def _endpoint_ready(self, _endpoint, timeout=0.5):
        return True

    def _profile_process_pids(self):
        return [12345]

    def _launch_session(self):
        self.launch_attempted = True


class FailedReconnectSafetyTests(unittest.TestCase):
    def test_keeps_live_session_metadata_when_playwright_attach_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = FailedReconnectAgent(directory)
            session = {
                "version": 1,
                "pid": 12345,
                "endpoint": "http://127.0.0.1:9222",
                "profileDir": str(Path(directory).resolve()),
                "startedAt": 100.0,
                "jobUrl": "https://example.test/job/1",
            }
            agent._write_session(session)

            with self.assertRaisesRegex(RuntimeError, "已保留会话记录"):
                agent.connect()

            self.assertTrue(agent.session_path.exists())
            self.assertFalse(agent.launch_attempted)


@unittest.skipUnless(SYSTEM_CHROME.exists(), "system Chrome is required for the CDP integration test")
class PersistentBrowserIntegrationTests(unittest.TestCase):
    def test_detach_and_reconnect_without_closing_browser(self):
        with tempfile.TemporaryDirectory() as directory:
            first = BrowserAgent(lambda _message: None, profile_dir=directory, headless=True)
            second = BrowserAgent(lambda _message: None, profile_dir=directory, headless=True)
            try:
                self.assertEqual(first.connect(), "launched")
                first.page.goto("data:text/html,<title>persistent-control</title><p>ready</p>")
                endpoint = first.session_info()["endpoint"]
                pid = first.session_info()["pid"]
                self.assertTrue(first._pid_alive(pid))
                self.assertTrue(first._endpoint_ready(endpoint))

                first.detach()
                self.assertTrue(first._pid_alive(pid))
                self.assertTrue(first._endpoint_ready(endpoint))

                self.assertEqual(second.connect(), "reconnected")
                self.assertEqual(second.page.title(), "persistent-control")
            finally:
                second.close()
                first.detach()

            deadline = time.time() + 5
            while time.time() < deadline and first._endpoint_ready(endpoint):
                time.sleep(0.1)
            self.assertFalse(first._endpoint_ready(endpoint))

    def test_two_conversations_control_independent_browsers(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = (
                "<p>&#22995;&#21517; &#25163;&#26426;&#21495; &#37038;&#31665;</p>"
                + "<input>" * 10
            )
            environment = {
                **os.environ,
                "CAA_PROFILE_ROOT": directory,
                "CAA_HEADLESS": "1",
            }
            resume_fixture = str(Path(__file__).parent / "fixtures" / "resume.test.yaml")
            first_run = subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).parents[1] / "direct_apply.py"),
                    f"data:text/html,<title>conversation-one</title>{fixture}#form",
                    "--session-id",
                    "codex-thread-one",
                    "--resume",
                    resume_fixture,
                ],
                cwd=Path(__file__).parents[1],
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            second_run = subprocess.Popen(
                [
                    sys.executable,
                    str(Path(__file__).parents[1] / "direct_apply.py"),
                    f"data:text/html,<title>conversation-two</title>{fixture}#form",
                    "--session-id",
                    "codex-thread-two",
                    "--resume",
                    resume_fixture,
                ],
                cwd=Path(__file__).parents[1],
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            first_stdout, first_stderr = first_run.communicate(timeout=30)
            second_stdout, second_stderr = second_run.communicate(timeout=30)
            self.assertEqual(first_run.returncode, 0, first_stdout + first_stderr)
            self.assertEqual(second_run.returncode, 0, second_stdout + second_stderr)

            with patch.dict(os.environ, {"CAA_PROFILE_ROOT": directory}, clear=False):
                first = BrowserAgent(
                    lambda _message: None,
                    session_id="codex-thread-one",
                    headless=True,
                )
                second = BrowserAgent(
                    lambda _message: None,
                    session_id="codex-thread-two",
                    headless=True,
                )
                try:
                    first_info = first.session_info()
                    second_info = second.session_info()

                    self.assertNotEqual(first_info["endpoint"], second_info["endpoint"])
                    self.assertNotEqual(first_info["profileDir"], second_info["profileDir"])
                    self.assertNotEqual(first_info["sessionKey"], second_info["sessionKey"])

                    self.assertEqual(first.connect(), "reconnected")
                    self.assertEqual(first.page.title(), "conversation-one")
                    first.detach()
                    self.assertEqual(second.connect(), "reconnected")
                    self.assertEqual(second.page.title(), "conversation-two")
                    second.detach()

                    first.close()
                    self.assertTrue(second._endpoint_ready(second_info["endpoint"]))

                    self.assertEqual(second.connect(), "reconnected")
                    self.assertEqual(second.page.title(), "conversation-two")
                finally:
                    second.close()
                    first.close()


if __name__ == "__main__":
    unittest.main()
