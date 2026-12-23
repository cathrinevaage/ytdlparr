"""Windows decide when the noisy step runs; off-by-one at the edges
means a 23:00 cutoff that writes to the library at 23:00."""

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from ytdlparr.windows import is_open, next_opening

ZONE = "Europe/Berlin"
WEEKDAY_EVENINGS = [
    {"days": ["mon", "tue", "wed", "thu", "fri"], "from": "09:00", "to": "23:00"},
    {"days": ["sat", "sun"], "from": "10:00", "to": "23:00"},
]


def local(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(ZONE))


class WindowTest(unittest.TestCase):
    def test_inside_a_weekday_window(self):
        # 2026-09-23 is a Wednesday
        self.assertTrue(is_open(WEEKDAY_EVENINGS, ZONE, local(2026, 9, 23, 12)))

    def test_start_is_inclusive_and_end_is_exclusive(self):
        self.assertTrue(is_open(WEEKDAY_EVENINGS, ZONE, local(2026, 9, 23, 9, 0)))
        self.assertFalse(is_open(WEEKDAY_EVENINGS, ZONE, local(2026, 9, 23, 23, 0)))
        self.assertTrue(is_open(WEEKDAY_EVENINGS, ZONE, local(2026, 9, 23, 22, 59)))

    def test_weekend_uses_its_own_window(self):
        # 2026-09-26 is a Saturday
        self.assertFalse(is_open(WEEKDAY_EVENINGS, ZONE, local(2026, 9, 26, 9, 30)))
        self.assertTrue(is_open(WEEKDAY_EVENINGS, ZONE, local(2026, 9, 26, 10, 0)))

    def test_the_night_is_closed(self):
        self.assertFalse(is_open(WEEKDAY_EVENINGS, ZONE, local(2026, 9, 23, 3)))

    def test_twenty_four_hundred_means_the_whole_day(self):
        always = [{"days": ["wed"], "from": "00:00", "to": "24:00"}]

        self.assertTrue(is_open(always, ZONE, local(2026, 9, 23, 23, 59)))

    def test_a_window_past_midnight_belongs_to_the_day_it_starts_on(self):
        nights = [{"days": ["wed"], "from": "22:00", "to": "06:00"}]

        for moment, expected in {
            local(2026, 9, 23, 22): True, local(2026, 9, 24, 5, 59): True,
            local(2026, 9, 24, 6): False, local(2026, 9, 23, 5): False,
            local(2026, 9, 24, 22): False,
        }.items():
            self.assertEqual(is_open(nights, ZONE, moment), expected, moment)

    def test_the_next_opening_can_be_next_week(self):
        wednesdays = [{"days": ["wed"], "from": "09:00", "to": "10:00"}]

        self.assertEqual(
            next_opening(wednesdays, ZONE, local(2026, 9, 23, 9)),
            local(2026, 9, 30, 9),
        )

    def test_no_windows_means_always_open(self):
        self.assertTrue(is_open([], ZONE, local(2026, 9, 23, 3)))

    def test_evaluates_in_the_configured_timezone(self):
        # 22:30 UTC on a Wednesday is 00:30 Thursday in Berlin - closed.
        utc = datetime(2026, 9, 23, 22, 30, tzinfo=ZoneInfo("UTC"))

        self.assertFalse(is_open(WEEKDAY_EVENINGS, ZONE, utc))
