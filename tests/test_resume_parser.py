import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from installer.windows.resume_parser import ResumeParseError, extract_text, parse_resume


class ResumeParserTests(unittest.TestCase):
    def test_parses_plain_text_into_private_yaml_shape(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "resume.txt"
            source.write_text(
                "测试候选人\n138****5678\ncandidate@example.invalid\n\n"
                "教育经历\n2022.09-2026.06 测试大学 产品管理 本科\n\n"
                "项目经历\n2025.01-2025.06 测试项目\n完成用户研究。\n",
                encoding="utf-8",
            )

            result = parse_resume(source)

            self.assertEqual(result["basic"]["name"], "测试候选人")
            self.assertEqual(result["basic"]["phone"], "138****5678")
            self.assertEqual(result["basic"]["email"], "candidate@example.invalid")
            self.assertTrue(result["_import"]["needs_agent_review"])
            self.assertIn("测试项目", result["_source"]["text"])

    def test_extracts_docx_without_microsoft_word(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "resume.docx"
            xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>测试候选人</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>candidate@example.invalid</w:t></w:r></w:p></w:body></w:document>'
            )
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("word/document.xml", xml)

            text = extract_text(source)

            self.assertIn("测试候选人", text)
            self.assertIn("candidate@example.invalid", text)

    def test_structured_json_is_imported_without_agent_review(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "resume.json"
            source.write_text(json.dumps({"basic": {"name": "Test Candidate"}}), encoding="utf-8")

            result = parse_resume(source)

            self.assertEqual(result["basic"]["name"], "Test Candidate")
            self.assertFalse(result["_import"]["needs_agent_review"])

    def test_rejects_unsupported_files(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "resume.doc"
            source.write_bytes(b"legacy")
            with self.assertRaises(ResumeParseError):
                parse_resume(source)


if __name__ == "__main__":
    unittest.main()
