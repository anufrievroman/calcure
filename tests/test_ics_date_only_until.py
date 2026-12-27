"""Regression tests for recurring ICS events with non-UTC RRULE UNTIL values."""
import os
import tempfile
import unittest
from types import SimpleNamespace

from calcure.data import RepeatedEvents
from calcure.loaders import EventLoaderICS


def _ics(*event_bodies):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0"]
    for body in event_bodies:
        lines.extend(["BEGIN:VEVENT", body, "END:VEVENT"])
    lines.append("END:VCALENDAR")
    return "\n".join(lines) + "\n"


def _occurrence_dates(ics):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "events.ics")
        with open(path, "w", encoding="utf-8") as file:
            file.write(ics)
        config = SimpleNamespace(
            ICS_EVENT_FILES=[path],
            USE_PERSIAN_CALENDAR=False,
        )
        events = EventLoaderICS(config).load()
        repeated = RepeatedEvents(events, False, 2026)
    return [(event.year, event.month, event.day) for event in repeated.items]


class DateOnlyUntilTests(unittest.TestCase):
    def test_issue_178_minimal_example_is_not_skipped(self):
        # Google Calendar exports all-day series with a date-only UNTIL.
        ics = _ics(
            "DTSTART;VALUE=DATE:20240611\n"
            "DTEND;VALUE=DATE:20240612\n"
            "RRULE:FREQ=MONTHLY;UNTIL=20240910;INTERVAL=3;BYMONTHDAY=11\n"
            "SUMMARY:Test\n"
            "UID:test@example.com"
        )

        self.assertEqual(_occurrence_dates(ics), [(2024, 6, 11)])

    def test_monthly_series_with_date_only_until_is_expanded(self):
        ics = _ics(
            "DTSTART;VALUE=DATE:20240611\n"
            "DTEND;VALUE=DATE:20240612\n"
            "RRULE:FREQ=MONTHLY;UNTIL=20241231;INTERVAL=3;BYMONTHDAY=11\n"
            "SUMMARY:Test\n"
            "UID:test-monthly@example.com"
        )

        self.assertEqual(
            _occurrence_dates(ics),
            [(2024, 6, 11), (2024, 9, 11), (2024, 12, 11)],
        )

    def test_date_only_until_is_inclusive_of_the_until_date(self):
        ics = _ics(
            "DTSTART;VALUE=DATE:20240611\n"
            "DTEND;VALUE=DATE:20240612\n"
            "RRULE:FREQ=DAILY;UNTIL=20240613\n"
            "SUMMARY:Test\n"
            "UID:test-daily@example.com"
        )

        self.assertEqual(
            _occurrence_dates(ics),
            [(2024, 6, 11), (2024, 6, 12), (2024, 6, 13)],
        )

    def test_floating_datetime_until_is_interpreted_in_local_time(self):
        ics = _ics(
            "DTSTART:20240611T090000\n"
            "DTEND:20240611T100000\n"
            "RRULE:FREQ=DAILY;UNTIL=20240613T090000\n"
            "SUMMARY:Test\n"
            "UID:test-floating@example.com"
        )

        self.assertEqual(
            _occurrence_dates(ics),
            [(2024, 6, 11), (2024, 6, 12), (2024, 6, 13)],
        )


if __name__ == "__main__":
    unittest.main()
