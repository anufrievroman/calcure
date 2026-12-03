"""Regression test for recurring ICS events set in another time zone."""
import datetime
import os
import tempfile
import time
import unittest
from types import SimpleNamespace

from calcure.data import RepeatedEvents
from calcure.loaders import EventLoaderICS

# Mondays 17:00 in New York are Tuesdays 07:00 in Tokyo.
ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261207T170000
DTEND;TZID=America/New_York:20261207T180000
RRULE:FREQ=WEEKLY;COUNT=3;BYDAY=MO
UID:sync@example.com
SUMMARY:Team sync
END:VEVENT
END:VCALENDAR
"""


class ICSRecurringTimezoneTests(unittest.TestCase):
    def setUp(self):
        self.old_tz = os.environ.get("TZ")
        os.environ["TZ"] = "Asia/Tokyo"
        time.tzset()

    def tearDown(self):
        if self.old_tz is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = self.old_tz
        time.tzset()

    def test_weekday_rule_follows_the_event_time_zone(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "events.ics")
            with open(path, "w") as f:
                f.write(ICS)
            config = SimpleNamespace(ICS_EVENT_FILES=[path], USE_PERSIAN_CALENDAR=False)
            events = EventLoaderICS(config).load()

        occurrences = RepeatedEvents(events, False, 2026).items
        self.assertEqual(
            [(datetime.date(e.year, e.month, e.day), e.hour, e.minute) for e in occurrences],
            [
                (datetime.date(2026, 12, 8), 7, 0),
                (datetime.date(2026, 12, 15), 7, 0),
                (datetime.date(2026, 12, 22), 7, 0),
            ],
        )


if __name__ == "__main__":
    unittest.main()
