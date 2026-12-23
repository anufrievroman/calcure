"""Regression test for due dates of ICS tasks."""
import os
import tempfile
import time
import unittest
from types import SimpleNamespace

from calcure.loaders import TaskLoaderICS

ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VTODO
UID:date@example.com
SUMMARY:Date only
DUE;VALUE=DATE:20261224
END:VTODO
BEGIN:VTODO
UID:floating@example.com
SUMMARY:No time zone
DUE:20261224T203000
END:VTODO
BEGIN:VTODO
UID:utc@example.com
SUMMARY:UTC
DUE:20261224T203000Z
END:VTODO
BEGIN:VTODO
UID:none@example.com
SUMMARY:No due date
END:VTODO
END:VCALENDAR
"""


class ICSTaskDueDateTests(unittest.TestCase):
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

    def load_due_dates(self, use_persian_calendar):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "tasks.ics")
            with open(path, "w") as f:
                f.write(ICS)
            config = SimpleNamespace(ICS_TASK_FILES=[path], HIDE_DONE_TASKS=False,
                                     USE_PERSIAN_CALENDAR=use_persian_calendar)
            tasks = TaskLoaderICS(config).load().items
        return [(t.year, t.month, t.day) for t in tasks]

    def test_due_time_is_converted_to_local_time(self):
        # 20:30 UTC on 24 December is 05:30 on 25 December in Tokyo:
        self.assertEqual(self.load_due_dates(use_persian_calendar=False),
                         [(2026, 12, 24), (2026, 12, 24), (2026, 12, 25), (0, 0, 0)])

    def test_due_date_is_converted_to_persian_calendar(self):
        self.assertEqual(self.load_due_dates(use_persian_calendar=True),
                         [(1405, 10, 3), (1405, 10, 3), (1405, 10, 4), (0, 0, 0)])


if __name__ == "__main__":
    unittest.main()
