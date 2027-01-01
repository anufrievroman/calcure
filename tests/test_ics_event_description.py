"""Regression tests for viewing ICS event descriptions (issue #135)."""
import atexit
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from calcure.data import Events, Frequency, RepeatedEvents, Status, UserEvent
from calcure.loaders import EventLoaderICS

# Importing the main module initializes configuration, so isolate its home and CLI args.
_test_home = tempfile.TemporaryDirectory(prefix="calcure-desc-test-home-")
Path(_test_home.name, ".config").mkdir()
_original_argv = sys.argv
sys.argv = [_original_argv[0]]
try:
    with patch.dict(os.environ, {"HOME": _test_home.name, "USERPROFILE": _test_home.name}):
        with patch.object(Path, "home", return_value=Path(_test_home.name)):
            from calcure.__main__ import DescriptionScreenView, MSG_DESC_NONE, cf
finally:
    sys.argv = _original_argv


def _cleanup_test_home():
    import logging

    logging.shutdown()
    _test_home.cleanup()


atexit.register(_cleanup_test_home)

ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART:20260611T090000Z
DTEND:20260611T100000Z
SUMMARY:Standup
DESCRIPTION:Line one\\nLine two\\, with comma
UID:standup@example.com
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20260612
DTEND;VALUE=DATE:20260613
SUMMARY:No description event
UID:nodesc@example.com
END:VEVENT
END:VCALENDAR
"""

ICS_RRULE = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART:20260611T090000Z
DTEND:20260611T100000Z
SUMMARY:Daily standup
DESCRIPTION:Daily notes
RRULE:FREQ=DAILY;COUNT=3
UID:daily@example.com
END:VEVENT
END:VCALENDAR
"""


class ICSDescriptionParsingTests(unittest.TestCase):
    def load(self, ics_text):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "events.ics")
            with open(path, "w") as f:
                f.write(ics_text)
            config = SimpleNamespace(ICS_EVENT_FILES=[path], USE_PERSIAN_CALENDAR=False)
            return EventLoaderICS(config).load()

    def test_description_is_parsed_and_decoded(self):
        events = self.load(ICS).items
        self.assertEqual("Line one\nLine two, with comma", events[0].description)

    def test_missing_description_defaults_to_empty_string(self):
        events = self.load(ICS).items
        self.assertEqual("", events[1].description)

    def test_rrule_occurrences_keep_master_description(self):
        events = self.load(ICS_RRULE)
        repeated = RepeatedEvents(events, False, 2026).items
        self.assertEqual(3, len(repeated))
        self.assertEqual(["Daily notes"] * 3, [event.description for event in repeated])


class DescriptionPropagationTests(unittest.TestCase):
    def test_manually_repeated_events_keep_description(self):
        events = Events()
        events.add_item(UserEvent(1, 2026, 6, 11, "Weekly", 3, Frequency.WEEKLY,
                                  Status.NORMAL, False, description="Weekly notes"))
        repeated = RepeatedEvents(events, False, 2026).items
        self.assertEqual(2, len(repeated))
        self.assertEqual(["Weekly notes"] * 2, [event.description for event in repeated])


class DescriptionViewTests(unittest.TestCase):
    def build_lines(self, events, year=2026, month=6, privacy=False):
        screen = SimpleNamespace(year=year, month=month, privacy=privacy)
        view = DescriptionScreenView(None, 0, 0, Events(), events, screen)
        return view.build_lines(40)

    def test_only_described_events_of_the_month_are_listed(self):
        events = Events()
        events.add_item(UserEvent(1, 2026, 6, 11, "Standup", 1, Frequency.ONCE,
                                  Status.NORMAL, False, hour=9, minute=30,
                                  description="Short note"))
        events.add_item(UserEvent(2, 2026, 6, 12, "Undescribed", 1, Frequency.ONCE,
                                  Status.NORMAL, False))
        events.add_item(UserEvent(3, 2026, 7, 1, "Next month", 1, Frequency.ONCE,
                                  Status.NORMAL, False, description="Other month"))

        lines = [text for text, _ in self.build_lines(events)]

        self.assertEqual("2026/06/11 09:30 Standup", lines[0])
        self.assertIn("  Short note", lines)
        joined = "\n".join(lines)
        self.assertNotIn("Undescribed", joined)
        self.assertNotIn("Next month", joined)

    def test_long_description_is_wrapped(self):
        events = Events()
        events.add_item(UserEvent(1, 2026, 6, 11, "Long", 1, Frequency.ONCE,
                                  Status.NORMAL, False,
                                  description="word " * 30))
        lines = [text for text, _ in self.build_lines(events)]
        description_lines = [line for line in lines if line.startswith("  ")]
        self.assertGreater(len(description_lines), 1)
        for line in description_lines:
            self.assertLessEqual(len(line), 40)

    def test_privacy_mode_hides_description(self):
        events = Events()
        events.add_item(UserEvent(1, 2026, 6, 11, "Secret", 1, Frequency.ONCE,
                                  Status.NORMAL, False, description="Top secret"))
        lines = [text for text, _ in self.build_lines(events, privacy=True)]
        joined = "\n".join(lines)
        self.assertNotIn("Secret", joined)
        self.assertNotIn("Top secret", joined)

    def test_empty_month_reports_no_descriptions(self):
        lines = [text for text, _ in self.build_lines(Events())]
        self.assertEqual([MSG_DESC_NONE], lines)


if __name__ == "__main__":
    unittest.main()
