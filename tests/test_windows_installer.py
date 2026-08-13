import tempfile
import unittest
from pathlib import Path

import yaml

from installer.windows.app import detected_install_targets, install


class WindowsInstallerTests(unittest.TestCase):
    def test_detects_only_existing_agent_profiles(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / ".codex").mkdir()
            (home / ".claude").mkdir()

            targets = detected_install_targets(home)

            self.assertEqual([target.name for target in targets], ["Codex", "Claude Code"])
            self.assertEqual(targets[0].destination, (home / ".agents" / "skills" / "campus-apply").resolve())
            self.assertEqual(targets[1].destination, (home / ".claude" / "skills" / "campus-apply").resolve())

    def test_falls_back_to_codex_when_no_agent_profile_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            targets = detected_install_targets(Path(directory))

            self.assertEqual([target.name for target in targets], ["Codex"])

    def test_detects_workbuddy_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / ".workbuddy").mkdir()

            targets = detected_install_targets(home)

            self.assertEqual([target.name for target in targets], ["WorkBuddy"])
            self.assertEqual(
                targets[0].destination,
                (home / ".workbuddy" / "skills" / "campus-apply").resolve(),
            )

    def test_installs_minimal_skill_and_private_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "resume.txt"
            destination = root / ".agents" / "skills" / "campus-apply"
            source.write_text("测试候选人\n138****5678\n", encoding="utf-8")

            result = install(source, destination=destination, source_root=Path(__file__).parents[1])

            self.assertEqual(result.destination, destination.resolve())
            self.assertTrue((destination / "SKILL.md").is_file())
            self.assertTrue((destination / "agents" / "openai.yaml").is_file())
            self.assertTrue((destination / "references" / "application-workflow.md").is_file())
            self.assertTrue((destination / "rules" / "app.mokahr.com.json").is_file())
            resume = yaml.safe_load((destination / "data" / "resume.yaml").read_text(encoding="utf-8"))
            self.assertEqual(resume["basic"]["name"], "测试候选人")
            self.assertTrue(resume["_import"]["needs_agent_review"])

    def test_existing_resume_is_backed_up_before_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / "campus-apply"
            resume_file = destination / "data" / "resume.yaml"
            resume_file.parent.mkdir(parents=True)
            resume_file.write_text("basic:\n  name: Existing Candidate\n", encoding="utf-8")
            source = root / "new.txt"
            source.write_text("New Candidate\ncandidate@example.invalid\n", encoding="utf-8")

            result = install(source, destination=destination, source_root=Path(__file__).parents[1])

            self.assertIsNotNone(result.backup)
            self.assertIn("Existing Candidate", result.backup.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
