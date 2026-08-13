import unittest

from browser_agent import BrowserAgent


class ExpansionAgent(BrowserAgent):
    def __init__(
        self,
        counts=None,
        *,
        mokahr=False,
        hotjob=False,
        click_changes_count=True,
        click_deltas=None,
        gate_enabled=True,
    ):
        super().__init__(lambda message: None)
        self.page = object()
        self.counts = dict(counts or {})
        self.mokahr = mokahr
        self.hotjob = hotjob
        self.click_changes_count = click_changes_count
        self.click_deltas = list(click_deltas or [])
        self.gate_enabled = gate_enabled
        self.clicks = []
        self.gate_checks = []
        self.increase_waits = 0
        self.target_waits = 0

    def _require_page(self):
        return self.page

    def _is_mokahr_page(self):
        return self.mokahr

    def _is_hotjob_page(self):
        return self.hotjob

    def _has_section(self, label):
        return label in self.counts

    def _count_section_entries(self, label):
        return self.counts.get(label, 0)

    def _click_add_section(self, label):
        self.clicks.append(label)
        if self.click_changes_count:
            delta = self.click_deltas.pop(0) if self.click_deltas else 1
            self.counts[label] = self.counts.get(label, 0) + delta
        return True

    def _wait_for_section_count_increase(self, label, previous_count, timeout=7000):
        self.increase_waits += 1
        return self.counts.get(label, 0)

    def _wait_for_section_count_at_least(self, label, target_count, timeout=7000):
        self.target_waits += 1
        return self.counts.get(label, 0)

    def _ensure_mokahr_experience_enabled(self, title):
        self.gate_checks.append(title)
        return self.gate_enabled


class ExpandSectionsTests(unittest.TestCase):
    def test_adds_and_verifies_each_education_section(self):
        agent = ExpansionAgent({"教育背景": 1})

        result = agent.expand_sections(education_count=2)

        self.assertEqual(agent.clicks, ["教育背景"])
        self.assertEqual(
            result,
            [{"section": "教育背景", "added": 1, "verified": True}],
        )

    def test_stops_after_click_when_count_does_not_increase(self):
        agent = ExpansionAgent({"教育背景": 1}, click_changes_count=False)

        result = agent.expand_sections(education_count=2)

        self.assertEqual(agent.clicks, ["教育背景"])
        self.assertEqual(result, [])
        self.assertEqual(
            agent.section_expansion_failures,
            [{"section": "教育背景", "reason": "点击后页面段数未从 1 增加"}],
        )

    def test_adds_internships_one_at_a_time_to_target(self):
        agent = ExpansionAgent({"教育背景": 1, "实习经历": 1})

        result = agent.expand_sections(education_count=1, internship_count=5)

        self.assertEqual(agent.clicks, ["实习经历"] * 4)
        self.assertEqual(
            result,
            [{"section": "实习经历", "added": 4, "verified": True}],
        )

    def test_hotjob_verifies_first_add_then_batches_remaining_adds(self):
        agent = ExpansionAgent(
            {"教育背景": 1, "实习经历": 1},
            hotjob=True,
        )

        result = agent.expand_sections(education_count=1, internship_count=5)

        self.assertEqual(agent.clicks, ["实习经历"] * 4)
        self.assertEqual(agent.increase_waits, 1)
        self.assertEqual(agent.target_waits, 1)
        self.assertEqual(
            result,
            [{"section": "实习经历", "added": 4, "verified": True}],
        )

    def test_hotjob_does_not_assume_first_zero_to_two_delta_will_repeat(self):
        agent = ExpansionAgent(
            {"教育背景": 1, "实习经历": 0},
            hotjob=True,
            click_deltas=[2, 1, 1],
        )

        result = agent.expand_sections(education_count=1, internship_count=4)

        self.assertEqual(agent.clicks, ["实习经历"] * 3)
        self.assertEqual(agent.increase_waits, 2)
        self.assertEqual(agent.target_waits, 1)
        self.assertEqual(agent.counts["实习经历"], 4)
        self.assertEqual(result[0]["added"], 4)

    def test_mokahr_stops_before_add_when_experience_gate_is_not_enabled(self):
        agent = ExpansionAgent(
            {"教育背景": 1, "实习经历": 0},
            mokahr=True,
            gate_enabled=False,
        )

        result = agent.expand_sections(education_count=1, internship_count=2)

        self.assertEqual(agent.gate_checks, ["是否有实习经历"])
        self.assertEqual(agent.clicks, [])
        self.assertEqual(result, [])
        self.assertEqual(agent.section_expansion_failures[0]["section"], "实习经历")

    def test_mokahr_rechecks_gate_after_every_added_module(self):
        agent = ExpansionAgent(
            {"教育背景": 1, "实习经历": 1},
            mokahr=True,
            gate_enabled=True,
        )

        result = agent.expand_sections(education_count=1, internship_count=3)

        self.assertEqual(agent.clicks, ["实习经历", "实习经历"])
        self.assertEqual(agent.gate_checks, ["是否有实习经历"] * 3)
        self.assertEqual(result[0]["added"], 2)
        self.assertTrue(result[0]["verified"])


if __name__ == "__main__":
    unittest.main()
