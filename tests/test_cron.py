"""The cron parser (LEARNING-010): five fields, ranges, steps, lists, the names of days and months, the aliases; the
moments a rule gives (next, previous, count) and the refusals that say why. Pure: no clock, no file."""

import unittest
from datetime import datetime, timedelta

import context  # noqa: F401

from lutin import cron


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


class Parsing(unittest.TestCase):
    def test_five_fields_with_stars_numbers_ranges_steps_and_lists(self):
        rule = cron.parse("*/15 8-10 1,15 * 1-5")
        self.assertEqual(rule.minutes, (0, 15, 30, 45))
        self.assertEqual(rule.hours, (8, 9, 10))
        self.assertEqual(rule.days, (1, 15))
        self.assertEqual(rule.months, tuple(range(1, 13)))
        self.assertEqual(rule.weekdays, (1, 2, 3, 4, 5))

    def test_a_step_after_a_start_runs_to_the_end_of_the_field(self):
        self.assertEqual(cron.parse("5/20 * * * *").minutes, (5, 25, 45))
        self.assertEqual(cron.parse("0 0-12/4 * * *").hours, (0, 4, 8, 12))

    def test_names_of_months_and_days_in_any_case_and_in_ranges(self):
        rule = cron.parse("0 9 * JAN,mar-May Mon-Fri")
        self.assertEqual(rule.months, (1, 3, 4, 5))
        self.assertEqual(rule.weekdays, (1, 2, 3, 4, 5))
        self.assertEqual(cron.parse("0 9 * * sun,SAT").weekdays, (0, 6))

    def test_sunday_is_0_or_7_and_monday_is_1(self):
        self.assertEqual(cron.parse("0 9 * * 7").weekdays, (0,))
        self.assertEqual(cron.parse("0 9 * * 0").weekdays, (0,))
        self.assertEqual(cron.parse("0 9 * * 5-7").weekdays, (0, 5, 6))

    def test_the_aliases(self):
        self.assertEqual(cron.parse("@daily"), cron.parse("0 0 * * *"))
        self.assertEqual(cron.parse("@hourly"), cron.parse("0 * * * *"))
        self.assertEqual(cron.parse("@weekly"), cron.parse("0 0 * * 0"))
        self.assertEqual(cron.parse("@monthly"), cron.parse("0 0 1 * *"))
        self.assertEqual(cron.parse("@yearly"), cron.parse("0 0 1 1 *"))

    def test_extra_spaces_are_taken(self):
        self.assertEqual(cron.parse("  0   8 *  * 1 "), cron.parse("0 8 * * 1"))

    def test_what_is_not_a_rule_is_refused_with_a_message(self):
        for bad in (
            "",
            "   ",
            "* * * *",  # four fields
            "* * * * * *",  # six fields
            "60 * * * *",
            "* 24 * * *",
            "* * 0 * *",
            "* * 32 * *",
            "* * * 13 *",
            "* * * 0 *",
            "* * * * 8",
            "-1 * * * *",
            "5-2 * * * *",  # reversed range
            "*/0 * * * *",
            "*/-3 * * * *",
            "*/x * * * *",
            "1,,2 * * * *",
            "1- * * * *",
            "abc * * * *",
            "* * * foo *",
            "* * * * monday",
            "@sometimes",
            "$(reboot) * * * *",
            "1.5 * * * *",
            "0 0 * * * ; ls",
            "x" * 300,
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(cron.CronError) as error:
                    cron.parse(bad)
                self.assertTrue(str(error.exception))

    def test_a_value_that_is_not_text_is_refused(self):
        for bad in (None, 5, ["* * * * *"]):
            with self.assertRaises(cron.CronError):
                cron.parse(bad)


class Moments(unittest.TestCase):
    def test_next_is_strictly_after_and_previous_is_at_or_before(self):
        rule = cron.parse("30 8 * * *")
        self.assertEqual(rule.next_after(at("2026-11-09 08:29")), at("2026-11-09 08:30"))
        self.assertEqual(rule.next_after(at("2026-11-09 08:30")), at("2026-11-10 08:30"), "not the same minute again")
        self.assertEqual(rule.previous(at("2026-11-09 08:30")), at("2026-11-09 08:30"), "the minute itself counts")
        self.assertEqual(rule.previous(at("2026-11-09 08:29")), at("2026-11-08 08:30"))

    def test_seconds_are_ignored(self):
        rule = cron.parse("30 8 * * *")
        self.assertEqual(rule.previous(datetime(2026, 11, 9, 8, 30, 59)), at("2026-11-09 08:30"))
        self.assertEqual(rule.next_after(datetime(2026, 11, 9, 8, 29, 59)), at("2026-11-09 08:30"))

    def test_every_five_minutes(self):
        rule = cron.parse("*/5 * * * *")
        self.assertEqual(rule.next_after(at("2026-11-09 10:03")), at("2026-11-09 10:05"))
        self.assertEqual(rule.previous(at("2026-11-09 10:03")), at("2026-11-09 10:00"))
        self.assertEqual(rule.next_after(at("2026-11-09 23:57")), at("2026-11-10 00:00"))

    def test_weekdays_with_a_monday_that_is_the_9th(self):
        rule = cron.parse("0 9 * * 1-5")  # 2026-11-09 is a Monday
        self.assertEqual(rule.next_after(at("2026-11-07 12:00")), at("2026-11-09 09:00"), "Saturday goes to Monday")
        self.assertEqual(rule.previous(at("2026-11-08 12:00")), at("2026-11-06 09:00"), "Sunday looks back to Friday")

    def test_day_of_month_or_day_of_week_when_both_are_restricted(self):
        # The classic rule: with both restricted a day matches when EITHER does.
        rule = cron.parse("0 0 13 * 5")  # the 13th, or any Friday
        self.assertTrue(rule.matches(at("2026-11-13 00:00")))  # a Friday and the 13th
        self.assertTrue(rule.matches(at("2026-11-06 00:00")))  # a Friday
        self.assertTrue(rule.matches(at("2026-12-13 00:00")))  # a Sunday, the 13th
        self.assertFalse(rule.matches(at("2026-11-10 00:00")))  # neither

    def test_a_star_in_one_of_them_leaves_the_other_alone(self):
        self.assertTrue(cron.parse("0 0 13 * *").matches(at("2026-12-13 00:00")))
        self.assertFalse(cron.parse("0 0 13 * *").matches(at("2026-12-06 00:00")))
        self.assertTrue(cron.parse("0 0 * * 5").matches(at("2026-11-06 00:00")))
        self.assertFalse(cron.parse("0 0 * * 5").matches(at("2026-11-07 00:00")))

    def test_months_and_a_leap_day_that_comes_years_later(self):
        self.assertEqual(cron.parse("0 12 1 jun *").next_after(at("2026-11-09 08:00")), at("2027-06-01 12:00"))
        self.assertEqual(cron.parse("0 0 29 2 *").next_after(at("2026-11-09 08:00")), at("2028-02-29 00:00"))

    def test_a_rule_that_never_happens_has_no_moment_and_is_not_a_loop(self):
        rule = cron.parse("0 0 31 2 *")  # the 31st of February
        self.assertIsNone(rule.next_after(at("2026-11-09 08:00")))
        self.assertIsNone(rule.previous(at("2026-11-09 08:00")))

    def test_between_counts_the_moments_in_a_window_and_is_bounded(self):
        rule = cron.parse("0 * * * *")
        window = rule.between(at("2026-11-09 08:00"), at("2026-11-09 12:00"))
        self.assertEqual(
            window, [at("2026-11-09 09:00"), at("2026-11-09 10:00"), at("2026-11-09 11:00"), at("2026-11-09 12:00")]
        )
        many = cron.parse("* * * * *").between(at("2026-01-01 00:00"), at("2026-12-01 00:00"), limit=50)
        self.assertEqual(len(many), 50, "a year of minutes is cut at the limit")

    def test_the_smallest_gap(self):
        self.assertEqual(cron.parse("*/5 * * * *").smallest_gap(at("2026-11-09 08:00")), timedelta(minutes=5))
        self.assertEqual(cron.parse("0 8 * * *").smallest_gap(at("2026-11-09 08:00")), timedelta(days=1))
        self.assertEqual(cron.parse("0,1 * * * *").smallest_gap(at("2026-11-09 08:00")), timedelta(minutes=1))
        self.assertIsNone(cron.parse("0 0 31 2 *").smallest_gap(at("2026-11-09 08:00")))

    def test_describe_is_the_text_that_was_written_normalised(self):
        self.assertEqual(cron.parse(" 0   8 * * mon ").text, "0 8 * * mon")


if __name__ == "__main__":
    unittest.main()
