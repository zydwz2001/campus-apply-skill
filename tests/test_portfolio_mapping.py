import unittest

from browser_agent import BrowserAgent


class PortfolioMappingTests(unittest.TestCase):
    def setUp(self):
        self.agent = BrowserAgent(lambda _message: None)
        self.resume = {
            "portfolio": {
                "title": "韩菁芸 AI 产品经理作品集",
                "link": "https://example.test/portfolio",
                "attachment_path": "/tmp/portfolio.pdf",
                "description": "作品集总描述",
                "items": [
                    {"title": "Campus Apply Skill", "description": "作品 1 描述"},
                    {"title": "AI-KP", "description": "作品 2 描述"},
                ],
            },
            "projects": [
                {"name": "项目 A", "description": "项目 A 描述"},
            ],
        }

    def _field(self, field_id, label, *, context="", field_type="input", section="attachments", manual=False):
        return {
            "id": field_id,
            "ids": None,
            "label": label,
            "context": context or label,
            "type": field_type,
            "section": section,
            "required": False,
            "options": [],
            "manual": manual,
            "manualReason": "文件上传控件" if manual else "",
        }

    def test_maps_portfolio_link_and_repeated_item_fields(self):
        plan = self.agent._build_plan(
            [
                self._field("1", "作品链接", context="作品链接"),
                self._field("2", "名称", context="作品 名称"),
                self._field("3", "描述", context="作品 描述"),
                self._field("4", "名称", context="作品 名称"),
                self._field("5", "描述", context="作品 描述"),
            ],
            self.resume,
        )

        self.assertEqual([item["path"] for item in plan], [
            "portfolio.link",
            "portfolio.items.0.title",
            "portfolio.items.0.description",
            "portfolio.items.1.title",
            "portfolio.items.1.description",
        ])
        self.assertTrue(all(item["action"] == "fill" for item in plan))

    def test_maps_explicit_portfolio_description_to_overall_description(self):
        plan = self.agent._build_plan(
            [self._field("1", "作品集描述", context="作品集描述")],
            self.resume,
        )

        self.assertEqual(plan[0]["path"], "portfolio.description")
        self.assertEqual(plan[0]["value"], "作品集总描述")
        self.assertEqual(plan[0]["action"], "fill")

    def test_works_section_prefers_public_pages_link_over_repository(self):
        self.resume["portfolio"]["link"] = "https://candidate.example/portfolio/"
        self.resume["portfolio"]["repository_link"] = "https://github.com/example/portfolio"
        self.resume["links"] = {
            "portfolio": "https://candidate.example/portfolio/",
            "portfolio_repository": "https://github.com/example/portfolio",
        }

        plan = self.agent._build_plan(
            [
                self._field("1", "作品链接", context="作品 作品链接"),
                self._field("2", "作品说明", context="作品 作品说明", field_type="textarea"),
                self._field("3", "附件", context="作品附件", field_type="file", manual=True),
            ],
            self.resume,
        )

        self.assertEqual(plan[0]["path"], "portfolio.link")
        self.assertEqual(plan[0]["value"], "https://candidate.example/portfolio/")
        self.assertNotIn("github.com", plan[0]["value"])
        self.assertEqual(plan[1]["path"], "portfolio.description")
        self.assertEqual(plan[1]["value"], "作品集总描述")
        self.assertEqual(plan[2]["path"], "portfolio.attachment_path")
        self.assertEqual(plan[2]["action"], "review")

    def test_keeps_portfolio_attachment_manual_but_points_to_attachment_path(self):
        plan = self.agent._build_plan(
            [self._field("1", "附件上传", context="请上传作品集附件", field_type="file", manual=True)],
            self.resume,
        )

        self.assertEqual(plan[0]["path"], "portfolio.attachment_path")
        self.assertEqual(plan[0]["value"], "/tmp/portfolio.pdf")
        self.assertEqual(plan[0]["action"], "review")
        self.assertIn("portfolio.attachment_path", plan[0]["reason"])

    def test_portfolio_logic_does_not_override_project_fields(self):
        plan = self.agent._build_plan(
            [
                self._field("1", "项目名称", context="项目经历 项目名称", section="projects"),
                self._field("2", "描述", context="项目经历 描述", field_type="textarea", section="projects"),
            ],
            self.resume,
        )

        self.assertEqual(plan[0]["path"], "projects.0.name")
        self.assertEqual(plan[1]["path"], "projects.0.description")


if __name__ == "__main__":
    unittest.main()
