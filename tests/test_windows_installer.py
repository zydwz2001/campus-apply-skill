import tempfile
import unittest
from pathlib import Path

import yaml

from installer.windows.app import install


class WindowsInstallerTests(unittest.TestCase):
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
