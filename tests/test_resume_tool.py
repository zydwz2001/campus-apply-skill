import json
import tempfile
import unittest
from pathlib import Path

import yaml

from resume_tool import ResumeToolError, check_resume, import_resume, initialize_resume, load_source


class ResumeToolTests(unittest.TestCase):
    def test_imports_yaml_without_printing_or_changing_values(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.yaml"
            output = root / "data" / "resume.yaml"
            payload = {"basic": {"name": "Test Candidate", "email": "candidate@example.invalid"}}
            source.write_text(yaml.safe_dump(payload), encoding="utf-8")

            summary = import_resume(source, output)

            self.assertEqual(yaml.safe_load(output.read_text(encoding="utf-8")), payload)
            self.assertEqual(summary["filled_scalars"], 2)

    def test_imports_json_from_markdown_fence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "resume.md"
            output = root / "resume.yaml"
            payload = {"basic": {"name": "Test Candidate"}, "projects": []}
            source.write_text(f"# Resume\n\n```json\n{json.dumps(payload)}\n```\n", encoding="utf-8")

            import_resume(source, output)

            self.assertEqual(yaml.safe_load(output.read_text(encoding="utf-8")), payload)

    def test_rejects_unstructured_markdown(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "resume.md"
            source.write_text("# Resume\n\nName: Test Candidate\n", encoding="utf-8")

            with self.assertRaises(ResumeToolError):
                load_source(source)

    def test_refuses_to_overwrite_without_force(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.yaml"
            output = root / "resume.yaml"
            source.write_text("basic:\n  name: Test Candidate\n", encoding="utf-8")
            output.write_text("basic:\n  name: Existing Candidate\n", encoding="utf-8")

            with self.assertRaises(ResumeToolError):
                import_resume(source, output)

    def test_blank_initialized_template_requires_completion(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "resume.yaml"

            initialize_resume(output)
            errors, warnings, summary = check_resume(output)

            self.assertIn("简历库没有任何已填写的值。", errors)
            self.assertTrue(warnings)
            self.assertEqual(summary["filled_scalars"], 0)


if __name__ == "__main__":
    unittest.main()
