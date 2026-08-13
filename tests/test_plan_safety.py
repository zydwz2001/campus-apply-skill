import unittest
from pathlib import Path
from types import SimpleNamespace

from browser_agent import BrowserAgent
from direct_apply import Runner


class PlanSafetyTests(unittest.TestCase):
    def setUp(self):
        resume_path = Path(__file__).parent / "fixtures" / "resume.test.yaml"
        self.runner = Runner(resume_path, fill_experience_dates=True)

    def test_current_checkbox_is_only_promoted_inside_internships(self):
        plan = [
            {
                "label": "至今",
                "displayLabel": "至今",
                "signature": "work|至今|checkbox|0",
                "section": "work",
                "path": "",
                "action": "skip",
            },
            {
                "label": "至今",
                "displayLabel": "至今",
                "signature": "internships|至今|checkbox|0",
                "section": "internships",
                "path": "internships.0.end_date",
                "action": "review",
            },
        ]

        self.runner.promote_confirmed_fields(plan, {"internships.0.end_date": "至今"})

        self.assertEqual(plan[0]["action"], "skip")
        self.assertEqual(plan[0]["path"], "")
        self.assertEqual(plan[1]["action"], "fill")
        self.assertEqual(plan[1]["path"], "internships.0.end_date")

    def test_cross_section_mapping_is_downgraded_before_fill(self):
        plan = [{
            "label": "工作职责描述",
            "section": "work",
            "path": "projects.0.description",
            "action": "fill",
        }]

        rejected = self.runner.reject_unsafe_section_mappings(plan)

        self.assertEqual(rejected, 1)
        self.assertEqual(plan[0]["action"], "review")
        self.assertIn("planner defect", plan[0]["reason"])

    def test_repeated_card_index_must_match_resume_index(self):
        plan = [{
            "label": "学校名称",
            "section": "education",
            "cardIndex": 1,
            "path": "education.0.school",
            "action": "fill",
        }]

        rejected = self.runner.reject_inconsistent_repeated_mappings(plan)

        self.assertEqual(rejected, 1)
        self.assertEqual(plan[0]["action"], "review")
        self.assertIn("记录索引不一致", plan[0]["reason"])

    def test_repeated_field_attribute_must_match_its_label(self):
        plan = [{
            "label": "获奖描述",
            "displayLabel": "获奖描述",
            "section": "awards",
            "cardIndex": 0,
            "path": "awards.0.date",
            "action": "fill",
        }]

        rejected = self.runner.reject_inconsistent_repeated_mappings(plan)

        self.assertEqual(rejected, 1)
        self.assertEqual(plan[0]["action"], "review")
        self.assertIn("不允许使用 awards.0.date", plan[0]["reason"])

    def test_repeated_collection_cannot_hide_in_personal_section(self):
        plan = [{
            "label": "职位名称",
            "section": "personal",
            "path": "internships.0.title",
            "action": "fill",
        }]

        rejected = self.runner.reject_unsafe_section_mappings(plan)

        self.assertEqual(rejected, 1)
        self.assertEqual(plan[0]["action"], "review")

    def test_duplicate_repeated_source_path_is_blocked(self):
        plan = [
            {
                "label": "获奖描述",
                "section": "awards",
                "cardIndex": 0,
                "path": "awards.0.description",
                "action": "fill",
            },
            {
                "label": "获奖描述",
                "section": "awards",
                "cardIndex": 0,
                "path": "awards.0.description",
                "action": "fill",
            },
        ]

        rejected = self.runner.reject_inconsistent_repeated_mappings(plan)

        self.assertEqual(rejected, 1)
        self.assertEqual(plan[0]["action"], "fill")
        self.assertEqual(plan[1]["action"], "review")

    def test_exact_repeated_label_never_falls_through_to_other_attribute(self):
        agent = BrowserAgent(lambda _message: None)
        agent.page = SimpleNamespace(url="https://tenant.zhiye.com/form")
        fields = [
            {
                "id": "award-description-1",
                "label": "获奖描述",
                "context": "获奖情况 获奖描述 获奖时间",
                "type": "textarea",
                "section": "awards",
                "cardIndex": 0,
                "required": False,
                "options": [],
                "manual": False,
            },
            {
                "id": "award-description-duplicate",
                "label": "获奖描述",
                "context": "获奖情况 获奖描述 获奖时间",
                "type": "textarea",
                "section": "awards",
                "cardIndex": 0,
                "required": False,
                "options": [],
                "manual": False,
            },
        ]
        resume = {
            "awards": [{
                "description": "正确描述",
                "date": "2026-01",
            }]
        }

        plan = agent._build_plan(fields, resume)

        self.assertEqual(plan[0]["path"], "awards.0.description")
        self.assertEqual(plan[1]["path"], "")
        self.assertNotEqual(plan[1]["path"], "awards.0.date")

    def test_work_description_does_not_consume_project_description_index(self):
        agent = BrowserAgent(lambda _message: None)
        fields = [
            {
                "id": "work-company",
                "label": "公司名称",
                "context": "工作经历 公司名称",
                "type": "text",
                "section": "work",
                "required": False,
                "options": [],
                "manual": False,
            },
            {
                "id": "work-description",
                "label": "工作职责描述",
                "context": "工作经历 工作职责描述",
                "type": "textarea",
                "section": "projects",
                "required": False,
                "options": [],
                "manual": False,
            },
            {
                "id": "project-name",
                "label": "项目名称",
                "context": "项目经历 项目名称",
                "type": "text",
                "section": "projects",
                "required": False,
                "options": [],
                "manual": False,
            },
            {
                "id": "project-description",
                "label": "项目描述",
                "context": "项目经历 项目描述",
                "type": "textarea",
                "section": "projects",
                "required": False,
                "options": [],
                "manual": False,
            },
        ]
        resume = {
            "projects": [{"name": "项目 A", "description": "项目 A 描述"}],
        }

        plan = agent._build_plan(fields, resume)

        self.assertEqual(plan[1]["section"], "work")
        self.assertEqual(plan[1]["action"], "skip")
        self.assertEqual(plan[2]["path"], "projects.0.name")
        self.assertEqual(plan[3]["path"], "projects.0.description")

    def test_education_type_is_distinct_from_training_type(self):
        agent = BrowserAgent(lambda _message: None)
        fields = [
            {
                "id": "education-type",
                "label": "学历类型",
                "context": "教育经历 学历类型",
                "type": "text",
                "section": "education",
                "required": True,
                "options": [],
                "manual": False,
            },
            {
                "id": "training-type",
                "label": "培养方式",
                "context": "教育经历 培养方式",
                "type": "text",
                "section": "education",
                "required": True,
                "options": [],
                "manual": False,
            },
        ]
        resume = {
            "education": [{
                "education_type": "海外及港澳台",
                "training_type": "全日制统招",
            }],
        }

        plan = agent._build_plan(fields, resume)

        self.assertEqual(plan[0]["path"], "education.0.education_type")
        self.assertEqual(plan[0]["value"], "海外及港澳台")
        self.assertEqual(plan[1]["path"], "education.0.training_type")
        self.assertEqual(plan[1]["value"], "全日制统招")

    def test_resume_backed_application_modules_are_default_targets(self):
        counts = self.runner._target_section_counts()

        self.assertEqual(counts["projects"], 4)
        self.assertEqual(counts["awards"], 2)
        self.assertEqual(counts["self_evaluation"], 1)
        self.assertEqual(counts["portfolio"], 1)
        # Language remains explicitly opt-in; the user's new default rule
        # applies to projects, awards, self-evaluation, and portfolio/works.
        self.assertEqual(counts["languages"], 0)

    def test_portfolio_becomes_one_extra_project_when_no_works_section_exists(self):
        self.runner.agent._has_section = lambda label: label in {"项目经历", "项目经验"}
        counts = self.runner._target_section_counts()

        adjusted = self.runner._adjust_portfolio_target_for_page(counts)

        self.assertTrue(self.runner.portfolio_project_fallback)
        self.assertEqual(adjusted["projects"], counts["projects"] + 1)
        self.assertEqual(adjusted["portfolio"], 0)

    def test_vivo_evaluation_content_maps_to_selected_self_evaluation(self):
        agent = BrowserAgent(lambda _message: None)
        fields = [{
            "id": "evaluation-content",
            "label": "评价内容",
            "context": "个人信息 评价内容",
            "type": "textarea",
            "section": "personal",
            "required": False,
            "options": [],
            "manual": False,
        }]

        plan = agent._build_plan(fields, {
            "product_self_evaluation": "产品版自我评价",
        })

        self.assertEqual(plan[0]["path"], "product_self_evaluation")
        self.assertEqual(plan[0]["value"], "产品版自我评价")
        self.assertEqual(plan[0]["action"], "fill")

    def test_internship_descriptions_keep_card_identity_and_exact_source_paths(self):
        agent = BrowserAgent(lambda _message: None)
        resume = {
            "internships": [
                {"company": "公司 A", "title": "产品经理", "description": "原文 A\n第二行"},
                {"company": "公司 B", "title": "AI 产品经理", "description": "原文 B"},
            ]
        }
        fields = [
            {
                "id": "desc-0",
                "label": "工作内容",
                "context": "实习经历 工作内容",
                "type": "textarea",
                "section": "internships",
                "required": True,
                "options": [],
                "manual": False,
            },
            {
                "id": "desc-1",
                "label": "工作内容",
                "context": "实习经历 工作内容",
                "type": "textarea",
                "section": "internships",
                "required": True,
                "options": [],
                "manual": False,
            },
        ]

        plan = agent._build_plan(fields, resume)

        self.assertEqual([item["path"] for item in plan], [
            "internships.0.description",
            "internships.1.description",
        ])
        self.assertEqual(plan[0]["value"], "原文 A\n第二行")
        self.assertEqual(plan[0]["recordIdentity"], {"company": "公司 A", "title": "产品经理"})
        self.assertEqual(plan[1]["recordIdentity"], {"company": "公司 B", "title": "AI 产品经理"})

    def test_internship_description_guard_rejects_other_fields(self):
        self.assertTrue(Runner._is_internship_description_field({
            "section": "internships",
            "displayLabel": "工作职责",
        }))
        self.assertFalse(Runner._is_internship_description_field({
            "section": "projects",
            "displayLabel": "项目描述",
        }))
        self.assertTrue(BrowserAgent._is_internship_description_item({
            "path": "internships.0.description",
        }))
        self.assertFalse(BrowserAgent._is_internship_description_item({
            "path": "internships.0.title",
        }))

    def test_neighbouring_context_cannot_turn_foreign_language_into_graduation_date(self):
        agent = BrowserAgent(lambda _message: None)
        plan = agent._build_plan([{
            "id": "foreign-language",
            "label": "外语水平",
            "context": "毕业时间 2027.03 外语水平",
            "type": "text",
            "section": "personal",
            "required": False,
            "options": [],
            "manual": False,
        }], {
            "basic": {"graduation_date": "2027.03"},
            "language_summary": "CET-6 600",
        })

        self.assertEqual(plan[0]["path"], "language_summary")
        self.assertNotEqual(plan[0]["path"], "basic.graduation_date")

    def test_selected_value_is_not_used_as_an_education_field_label(self):
        agent = BrowserAgent(lambda _message: None)
        plan = agent._build_plan([{
            "id": "selected-major",
            "label": "会计学",
            "context": "学校名称 香港中文大学（深圳） 专业名称 会计学",
            "type": "text",
            "section": "education",
            "required": True,
            "options": [],
            "manual": False,
        }], {
            "education": [{"school": "香港中文大学（深圳）", "major": "会计学"}],
        })

        self.assertEqual(plan[0]["action"], "review")
        self.assertEqual(plan[0]["path"], "")

    def test_company_adjustment_question_cannot_match_internship_company(self):
        agent = BrowserAgent(lambda _message: None)
        plan = agent._build_plan([{
            "id": "company-adjustment",
            "label": "是否愿意服从公司分配",
            "context": "是否愿意服从公司分配",
            "type": "text",
            "section": "internships",
            "required": True,
            "options": [],
            "manual": False,
        }], {
            "internships": [{"company": "测试公司"}],
        })

        self.assertEqual(plan[0]["action"], "review")
        self.assertEqual(plan[0]["path"], "")

    def test_historical_mokahr_value_labels_and_questions_are_blocked(self):
        plan = [
            {
                "displayLabel": "外语水平",
                "section": "personal",
                "path": "basic.graduation_date",
                "value": "2027.03",
                "action": "fill",
            },
            {
                "displayLabel": "会计学",
                "section": "education",
                "path": "education.0.school",
                "value": "香港中文大学（深圳）",
                "action": "fill",
            },
            {
                "displayLabel": "是否愿意服从公司分配",
                "section": "internships",
                "path": "internships.0.company",
                "value": "测试公司",
                "action": "fill",
            },
            {
                "displayLabel": "必填项未填写",
                "section": "personal",
                "path": "education.0.degree",
                "value": "研究生",
                "action": "fill",
            },
        ]
        values = {
            "basic.graduation_date": "2027.03",
            "education.0.school": "香港中文大学（深圳）",
            "education.0.major": "会计学",
            "internships.0.company": "测试公司",
            "education.0.degree": "研究生",
        }

        rejected = self.runner.reject_semantic_label_mappings(plan, values)

        self.assertEqual(rejected, 4)
        self.assertTrue(all(item["action"] == "review" for item in plan))
        self.assertTrue(all("planner defect" in item["reason"] for item in plan))


if __name__ == "__main__":
    unittest.main()
