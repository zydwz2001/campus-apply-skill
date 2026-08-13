import unittest

from browser_agent import BrowserAgent, full_date_with_first_day


class DatePrecisionTests(unittest.TestCase):
    def test_month_only_dates_use_first_day_for_start_and_end(self):
        self.assertEqual(full_date_with_first_day("2025-06"), "2025-06-01")
        self.assertEqual(full_date_with_first_day("2025年6月"), "2025-06-01")

        agent = BrowserAgent.__new__(BrowserAgent)
        self.assertEqual(
            agent._hotjob_date_text({"path": "internships.0.end_date"}, "2025-06"),
            "2025-06-01",
        )

    def test_explicit_day_is_preserved(self):
        self.assertEqual(full_date_with_first_day("2025.06.18"), "2025-06-18")
        self.assertEqual(full_date_with_first_day("2025年6月18日"), "2025-06-18")

    def test_year_only_current_and_invalid_dates_are_not_invented(self):
        self.assertEqual(full_date_with_first_day("2025"), "")
        self.assertEqual(full_date_with_first_day("至今"), "")
        self.assertEqual(full_date_with_first_day("2025-13"), "")
        self.assertEqual(full_date_with_first_day("2025-02-30"), "")

    def test_generic_day_selector_receives_first_day(self):
        agent = BrowserAgent.__new__(BrowserAgent)
        calls = []

        def fill_part(control_id, candidates, expected=None):
            calls.append((control_id, candidates, expected))
            return True

        agent._fill_date_select_part = fill_part
        item = {"ids": {"year": "year-id", "month": "month-id", "day": "day-id"}}

        self.assertTrue(agent._fill_month_picker(item, "2025-06"))
        self.assertEqual([call[0] for call in calls], ["year-id", "month-id", "day-id"])
        self.assertEqual(calls[-1][2], "1")
        self.assertIn("1日", calls[-1][1])

    def test_mokahr_day_selector_receives_first_day(self):
        agent = BrowserAgent.__new__(BrowserAgent)
        calls = []

        def fill_part(control_id, candidates, expected):
            calls.append((control_id, candidates, expected))
            return True

        agent._fill_mokahr_date_part = fill_part
        item = {"ids": {"year": "year-id", "month": "month-id", "day": "day-id"}}

        self.assertTrue(agent._fill_mokahr_month_picker(item, "2025年6月"))
        self.assertEqual([call[0] for call in calls], ["year-id", "month-id", "day-id"])
        self.assertEqual(calls[-1][2], "1")
        self.assertIn("1日", calls[-1][1])


if __name__ == "__main__":
    unittest.main()
