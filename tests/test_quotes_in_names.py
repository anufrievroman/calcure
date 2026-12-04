"""Names with double quotes survive a save and load."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from calcure.data import Events, Frequency, Status, Task, Tasks, Timer, UserEvent
from calcure.loaders import EventLoaderCSV, TaskLoaderCSV
from calcure.savers import EventSaverCSV, TaskSaverCSV


class QuotesInNamesTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cf = SimpleNamespace(
            TASKS_FILE=Path(self.dir.name, "tasks.csv"),
            EVENTS_FILE=Path(self.dir.name, "events.csv"),
            USE_PERSIAN_CALENDAR=False,
            HIDE_DONE_TASKS=False,
        )

    def tearDown(self):
        self.dir.cleanup()

    def test_event_name_round_trip(self):
        events = Events()
        for i, name in enumerate(['Movie night: "Dune", 8pm', 'Say "hi"']):
            events.add_item(UserEvent(i + 1, 2026, 12, 10, name, 1, Frequency.ONCE, Status.NORMAL, False))
        for _ in range(3):
            EventSaverCSV(events, self.cf).save()
            events = EventLoaderCSV(self.cf).load()
        self.assertEqual([e.name for e in events.items], ['Movie night: "Dune", 8pm', 'Say "hi"'])

    def test_task_name_round_trip(self):
        tasks = Tasks()
        tasks.add_item(Task(1, 'Watch "Dune", 2pm', Status.NORMAL, Timer([]), False))
        for _ in range(3):
            TaskSaverCSV(tasks, self.cf).save()
            tasks = TaskLoaderCSV(self.cf).load()
        self.assertEqual([t.name for t in tasks.items], ['Watch "Dune", 2pm'])


if __name__ == "__main__":
    unittest.main()
