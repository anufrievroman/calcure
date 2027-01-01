#!/usr/bin/env python

"""This is the main module that contains views and the main logic"""

import curses
import time
import sys
import importlib
import threading
import textwrap
from datetime import date

import holidays

from calcure.calendars import Calendar, convert_to_gregorian_date, PersianDate
from calcure.errors import Error
from calcure.configuration import Config, get_args
from calcure.weather import Weather
from calcure.importers import Importer
from calcure.dialogues import clear_line
from calcure.screen import Screen
from calcure.savers import TaskSaverCSV, EventSaverCSV
from calcure.colors import Color, initialize_colors
from calcure.loaders import *
from calcure.data import *
from calcure.controls import *
from calcure.moon import get_moon_phase


# Initialise config:
cf = Config()
error = Error(cf.LOG_FILE)

# Language:
if cf.LANG == "fr":
    from calcure.translations.fr import *
elif cf.LANG == "ru":
    from calcure.translations.ru import *
elif cf.LANG == "it":
    from calcure.translations.it import *
elif cf.LANG == "br":
    from calcure.translations.br import *
elif cf.LANG == "tr":
    from calcure.translations.tr import *
elif cf.LANG == "zh":
    from calcure.translations.zh import *
elif cf.LANG == "tw":
    from calcure.translations.tw import *
elif cf.LANG == "sk":
    from calcure.translations.sk import *
elif cf.LANG == "de":
    from calcure.translations.de import *
elif cf.LANG == "es":
    from calcure.translations.es import *
elif cf.LANG == "hu":
    from calcure.translations.hu import *
elif cf.LANG == "si":
    from calcure.translations.si import *
else:
    from calcure.translations.en import *


__version__ = "3.4"


def read_items_from_user_arguments(screen, user_tasks, user_events, task_saver_csv, event_saver_csv):
    """Read --task and --event flags from user arguments to create new tasks or events"""
    args = get_args()
    if args.task:
        user_tasks.add_item(Task(len(user_tasks.items), args.task, Status.NORMAL, Timer([]), False))
        screen.state = AppState.EXIT
        task_saver_csv.save()
    if args.event:
        try:
            parts = args.event.split("-", 3)
            year, month, day, name = int(parts[0]), int(parts[1]), int(parts[2]), parts[3]
            event_id = user_events.items[-1].item_id + 1 if not user_events.is_empty() else 1
            user_events.add_item(UserEvent(event_id, year, month, day, name,
                                    1, Frequency.ONCE, Status.NORMAL, False))
            screen.state = AppState.EXIT
            event_saver_csv.save()
        except (ValueError, IndexError):
            pass


class View:
    """Parent class of a view that displays things at certain coordinates"""

    def __init__(self, stdscr, y, x):
        self.stdscr = stdscr
        self.y = y
        self.x = x

    def display_line(self, y, x, text, color, bold=False, underlined=False):
        """Display the line of text respecting the slyling and available space"""

        # Make sure that we display inside the screen:
        y_max, x_max = self.stdscr.getmaxyx()
        if y >= y_max or x >= x_max:
            return

        # Cut the text if it does not fit the screen:
        real_text = text.replace('\u0336', "")
        number_of_characters = len(real_text)
        available_space = x_max - x
        number_of_special = text.count('\u0336')
        if number_of_characters > available_space:
            coefficient = 2 if number_of_special > 0 else 1
            text = f"{text[:(available_space - 1)*coefficient]}"

        try:
            if bold and underlined:
                self.stdscr.addstr(y, x, text, curses.color_pair(color.value) | curses.A_BOLD | curses.A_UNDERLINE)
            elif bold and not underlined:
                self.stdscr.addstr(y, x, text, curses.color_pair(color.value) | curses.A_BOLD)
            elif underlined and not bold:
                self.stdscr.addstr(y, x, text, curses.color_pair(color.value) | curses.A_UNDERLINE)
            else:
                self.stdscr.addstr(y, x, text, curses.color_pair(color.value))
        except curses.error: # Fix for occasional error with large zoom (reason is unclear)
            return


class TaskView(View):
    """Display a single task"""

    def __init__(self, stdscr, y, x, task, screen):
        super().__init__(stdscr, y, x)
        self.task = task
        self.screen = screen

    @property
    def color(self):
        """Select the color depending on the status"""
        if self.task.status == Status.DONE:
            return Color.DONE
        if self.task.status == Status.IMPORTANT:
            return Color.IMPORTANT
        if self.task.status == Status.UNIMPORTANT:
            return Color.UNIMPORTANT
        return Color.TODO

    @property
    def icon(self):
        """Select the icon for the task"""
        icon = cf.TODO_ICON
        if cf.DISPLAY_ICONS:
            for keyword in cf.ICONS:
                if keyword in self.task.name.lower():
                    icon = cf.ICONS[keyword]
        if self.task.status == Status.DONE:
            icon = cf.DONE_ICON
        if self.task.status == Status.IMPORTANT:
            icon = cf.IMPORTANT_ICON
        return icon

    @property
    def indent(self):
        """Calculate the left indentation depending on the task level"""
        if self.task.name[:4] == '----':
            return 4
        if self.task.name[:2] == '--':
            return 2
        return 0

    @property
    def info(self):
        """Icon and name of the task, which is decorated if needed"""
        name = self.task.name[self.indent:]
        if self.screen.privacy or self.task.privacy:
            return f'{cf.TODO_ICON} {cf.PRIVACY_ICON * len(name)}'
        if self.task.status == Status.DONE and cf.STRIKETHROUGH_DONE:
            strike = "\u0336"
            return f'{self.icon} {strike}{strike.join(name)}{strike}'
        return f'{self.icon} {name}'

    def render(self):
        """Render a line with an icon, task, deadline, and timer"""
        self.display_line(self.y, self.x + self.indent, self.info, self.color)

        deadline_indentation = self.screen.x_min + 2 + len(self.info) + self.indent
        deadline_view = TaskDeadlineView(self.stdscr, self.y, deadline_indentation, self.task)
        deadline_view.render()

        addition_indentation = (deadline_view.has_deadline)*(4 + len(deadline_view.info))
        timer_indentation = deadline_indentation + addition_indentation
        timer_view = TimerView(self.stdscr, self.y, timer_indentation, self.task.timer)
        timer_view.render()


class TaskDeadlineView(View):
    """Display deadline for a task"""

    def __init__(self, stdscr, y, x, task):
        super().__init__(stdscr, y, x)
        self.task = task
        self.color = Color.DEADLINES
        self.icon = cf.DEADLINE_ICON
        self.info = f"{self.task.year}/{self.task.month}/{self.task.day}"
        self.has_deadline = (self.task.year > 0)

    def render(self):
        """Render a line with the deadline date and icon"""
        if self.has_deadline:
            self.display_line(self.y, self.x, f"{self.icon} {self.info}", self.color)


class TimerView(View):
    """Display timer for a task"""

    def __init__(self, stdscr, y, x, timer):
        super().__init__(stdscr, y, x)
        self.timer = timer
        self.color = Color.TIMER if self.timer.is_counting else Color.TIMER_PAUSED

    @property
    def icon(self):
        """Return icon corresponding to timer state"""
        TIMER_RUNS_ICON = "⏵" if cf.DISPLAY_ICONS else "·"
        TIMER_PAUSED_ICON = "⏯︎" if cf.DISPLAY_ICONS else "·"
        return TIMER_RUNS_ICON if self.timer.is_counting else TIMER_PAUSED_ICON

    def render(self):
        """Render a line with a timer and icon"""
        if self.timer.is_started:
            self.display_line(self.y, self.x, f"{self.icon} {self.timer.passed_time}", self.color)


class JournalView(View):
    """Displays a list of all tasks"""

    def __init__(self, stdscr, y, x, user_tasks, user_ics_tasks, screen):
        super().__init__(stdscr, y, x)
        self.user_tasks = user_tasks
        self.user_ics_tasks = user_ics_tasks
        self.screen = screen

    def render(self):
        """Render the list of tasks"""
        if not self.user_tasks.items and not self.user_ics_tasks.items and cf.SHOW_NOTHING_PLANNED:
            self.display_line(self.y, self.x, MSG_TS_NOTHING, Color.UNIMPORTANT)
        for index, task in enumerate(self.user_tasks.visible_items):
            task_view = TaskView(self.stdscr, self.y, self.x, task, self.screen)
            task_view.render()
            if self.screen.selection_mode and self.screen.state == AppState.JOURNAL:
                self.display_line(self.y, self.x, str(index + 1), Color.ACTIVE_PANE)
            self.y += 1

        self.y += 1
        for index, task in enumerate(self.user_ics_tasks.visible_items):
            task_view = TaskView(self.stdscr, self.y, self.x, task, self.screen)
            task_view.render()
            self.y += 1

        hidden_count = (len(self.user_tasks.items) - len(self.user_tasks.visible_items) +
                        len(self.user_ics_tasks.items) - len(self.user_ics_tasks.visible_items))
        if hidden_count and cf.HIDDEN_DONE_COUNT:
            self.display_line(self.screen.y_max - 3, self.x, f"{MSG_TS_DONE_COUNT}: {hidden_count}", Color.DONE)


class EventView(View):
    """Parent class to display events"""

    def __init__(self, stdscr, y, x, event, screen):
        super().__init__(stdscr, y, x)
        self.event = event
        self.screen = screen
        self.start_time = ""

        # Show time for ICS events if it set:
        if hasattr(self.event, 'hour'):
            if self.event.hour is not None:
                if cf.USE_24_HOUR_FORMAT or self.event.hour <= 12:
                    self.start_time = f"{self.event.hour:0=2}:{self.event.minute:0=2} "
                else:
                    self.start_time = f"{self.event.hour-12:0=2}:{self.event.minute:0=2} "

        self.info = f"{self.icon} {self.start_time}{self.event.name}"

    @property
    def icon(self):
        """Select the right icon for the event"""
        return cf.EVENT_ICON

    @property
    def color(self):
        """Assign color depending on the status or calendar number if it's from .ics file"""
        if self.event.calendar_number is None:
            if self.event.status == Status.DONE:
                return Color.DONE
            if self.event.status == Status.IMPORTANT:
                return Color.IMPORTANT
            if self.event.status == Status.UNIMPORTANT:
                return Color.UNIMPORTANT
            return Color.EVENTS
        else:
            for color in Color:
                if color.value == Color.ICS_CALENDARS0.value + self.event.calendar_number:
                    return color
            return Color.EVENTS

    def decorate_info(self):
        """Icon and name of the event, which is decorated if needed"""
        if self.event.status == Status.DONE and cf.STRIKETHROUGH_DONE:
            strike = "\u0336"
            self.info = f'{self.icon} {strike}{strike.join(self.event.name)}{strike}'

    def obfuscate_info(self):
        """Obfuscate the info if privacy mode is on"""
        if self.screen.privacy or self.event.privacy:
            self.info = f'{cf.EVENT_ICON} {cf.PRIVACY_ICON * len(self.event.name)}'

    def cut_info(self):
        """Cut the name to fit into the cell of the calendar"""
        available_space = self.screen.x_max - self.x
        number_of_special = self.info[:available_space].count('\u0336')
        number_of_special += 2 if number_of_special > 2 else 0
        self.info = self.info[:self.screen.x_max - self.x + number_of_special]
        x_cell = self.screen.x_max // 7
        if (cf.CUT_TITLES or cf.SHOW_CALENDAR_BORDERS) and self.screen.calendar_state == CalState.MONTHLY:
            cell_space = max(0, x_cell - 1)
            if len(self.info.rstrip()) > cell_space:
                self.info = self.info[:max(0, cell_space - 1)] + "…"
            else:
                self.info = self.info[:cell_space]

    def minimize_info(self):
        """Reduce the info to just icon if not much space if available"""
        x_cell = self.screen.x_max // 7
        if x_cell < 7:
            self.info = self.icon

    def fill_remaining_space(self):
        """Fill rest of the line of the calendar with empty characters"""
        x_cell = self.screen.x_max // 7
        if len(self.info) < self.screen.x_max - self.x:
            self.info += " "*(self.screen.x_max - self.x - len(self.info))


class UserEventView(EventView):
    """Display a single user event"""

    @property
    def icon(self):
        """Select the right icon for the event"""
        icon = cf.EVENT_ICON
        if cf.DISPLAY_ICONS:
            for keyword in cf.ICONS:
                if keyword in self.event.name.lower():
                    icon = cf.ICONS[keyword]
        if self.screen.privacy or self.event.privacy:
            icon = cf.PRIVACY_ICON
        return icon

    def render(self):
        """Render this view on the screen"""
        self.decorate_info()
        self.obfuscate_info()
        self.fill_remaining_space()
        self.cut_info()
        self.minimize_info()
        self.display_line(self.y, self.x, self.info, self.color)


class BirthdayView(EventView):
    """Display a line with birthday icon and name"""

    @property
    def icon(self):
        """Set the icon for birthdays"""
        return cf.BIRTHDAY_ICON

    def render(self):
        """Render this view on the screen"""
        if self.screen.privacy:
            self.obfuscate_info()
        self.fill_remaining_space()
        self.cut_info()
        self.minimize_info()
        self.display_line(self.y, self.x, self.info, Color.BIRTHDAYS)


class HolidayView(EventView):
    """Display a line with holiday icon and occasion"""

    @property
    def icon(self):
        """Set the icon for holiday events"""
        return cf.HOLIDAY_ICON

    def render(self):
        """Render this view on the screen"""
        self.fill_remaining_space()
        self.cut_info()
        self.minimize_info()
        self.display_line(self.y, self.x, self.info, Color.HOLIDAYS)


class DeadlineView(EventView):
    """Display a line with deadline icon and task name"""

    def __init__(self, stdscr, y, x, event, screen):
        super().__init__(stdscr, y, x, event, screen)
        self.info = f"{self.icon} {self.event.name[self.indent:]}"

    @property
    def icon(self):
        """Set the icon for task deadline"""
        return cf.DEADLINE_ICON

    @property
    def indent(self):
        """Calculate the left indentation depending on the task level"""
        if self.event.name[:4] == '----':
            return 4
        if self.event.name[:2] == '--':
            return 2
        return 0

    def render(self):
        """Render this view on the screen"""
        if self.screen.privacy or self.event.privacy:
            self.obfuscate_info()
        self.fill_remaining_space()
        self.cut_info()
        self.minimize_info()
        self.display_line(self.y, self.x, self.info, Color.DEADLINES)


class DailyView(View):
    """Display all events occurring on this days"""

    def __init__(self, stdscr, y, x, repeated_user_events, repeated_ics_events, user_events,
                 user_ics_events, holidays, birthdays, user_tasks, user_ics_tasks, screen,
                 index_offset, is_selection_day=True):

        super().__init__(stdscr, y, x)
        self.repeated_user_events = repeated_user_events.filter_events_that_day(screen)
        self.repeated_ics_events = repeated_ics_events.filter_events_that_day(screen)
        self.user_events = user_events.filter_events_that_day(screen)
        self.user_ics_events = user_ics_events.filter_events_that_day(screen)
        # RRULE master events are templates expanded by RepeatedEvents; don't render them directly:
        self.user_ics_events.items = [e for e in self.user_ics_events.items if not getattr(e, "rrule", None)]
        self.user_ics_events.items = sorted(self.user_ics_events.items, key=lambda x: (x.hour is None, x.hour))
        self.holidays = holidays.filter_events_that_day(screen)
        self.birthdays = birthdays.filter_events_that_day(screen)
        self.deadlines = user_tasks.filter_events_that_day(screen)
        self.deadlines_ics = user_ics_tasks.filter_events_that_day(screen)
        self.screen = screen
        self.index_offset = index_offset
        self.y_cell = (self.screen.y_max - 3) // 6
        self.x_cell = self.screen.x_max // 7
        self.hidden_events_sign = cf.HIDDEN_ICON + " "*(self.screen.x_max-self.x-len(cf.HIDDEN_ICON))
        self.num_events_this_day = 0
        self.is_selection_day = is_selection_day

    def render(self):
        """Render this view on the screen"""
        index = 0

        # Show user events:
        for event in self.user_events.items:
            if index >= self.y_cell - 1 and self.screen.calendar_state == CalState.MONTHLY:
                self.display_line(self.y + self.y_cell - 2, self.x, self.hidden_events_sign, Color.EVENTS)
            else:
                user_event_view = UserEventView(self.stdscr, self.y + index, self.x, event, self.screen)
                user_event_view.render()

                if self.screen.selection_mode and self.is_selection_day and self.screen.state == AppState.CALENDAR:
                    self.display_line(self.y + index, self.x, str(index + self.index_offset + 1), Color.ACTIVE_PANE)
            index += 1

        # Show repeated user events and events from ics:
        for event_list in [self.repeated_user_events.items, self.user_ics_events.items, self.repeated_ics_events.items]:
            for event in event_list:
                if index >= self.y_cell - 1 and self.screen.calendar_state == CalState.MONTHLY:
                    self.display_line(self.y + self.y_cell - 2, self.x, self.hidden_events_sign, Color.EVENTS)
                else:
                    user_event_view = UserEventView(self.stdscr, self.y + index, self.x, event, self.screen)
                    user_event_view.render()
                index += 1

        # Show deadlines for tasks, both from csv and ics files:
        for deadline_list in [self.deadlines.items, self.deadlines_ics.items]:
            for event in deadline_list:
                if index >= self.y_cell - 1 and self.screen.calendar_state == CalState.MONTHLY:
                    self.display_line(self.y + self.y_cell - 2, self.x, self.hidden_events_sign, Color.DEADLINES)
                else:
                    deadline_view = DeadlineView(self.stdscr, self.y + index, self.x, event, self.screen)
                    deadline_view.render()
                index += 1

        # Show holidays:
        if cf.DISPLAY_HOLIDAYS:
            for event in self.holidays.items:
                if index >= self.y_cell - 1 and self.screen.calendar_state == CalState.MONTHLY:
                    self.display_line(self.y + self.y_cell - 2, self.x, self.hidden_events_sign, Color.HOLIDAYS)
                else:
                    holiday_view = HolidayView(self.stdscr, self.y + index, self.x, event, self.screen)
                    holiday_view.render()
                index += 1

        # Show birthdays:
        if cf.BIRTHDAYS_FROM_ABOOK:
            for event in self.birthdays.items:
                if index >= self.y_cell - 1 and self.screen.calendar_state == CalState.MONTHLY:
                    self.display_line(self.y + self.y_cell - 2, self.x, self.hidden_events_sign, Color.BIRTHDAYS)
                else:
                    birthday_view = BirthdayView(self.stdscr, self.y + index, self.x, event, self.screen)
                    birthday_view.render()
                index += 1

        self.num_events_this_day = index


class DayNumberView(View):
    """Display the date of the day in month with proper styling"""

    def __init__(self, stdscr, y, x, screen, day, day_in_week, x_cell):
        super().__init__(stdscr, y, x)
        self.screen = screen
        self.day = day
        self.day_in_week = day_in_week
        self.x_cell = x_cell
        self.screen.day = self.day

    @property
    def moon_icon(self):
        """Get moon icon if needed"""
        if cf.SHOW_MOON_PHASES:
            # Moon phases are computed in the Gregorian calendar, so convert first:
            if cf.USE_PERSIAN_CALENDAR:
                year, month, day = convert_to_gregorian_date(self.screen.year, self.screen.month, self.screen.day)
            else:
                year, month, day = self.screen.year, self.screen.month, self.screen.day
            return get_moon_phase(year, month, day)
        else:
            return ""

    def render(self):
        """Render this view on the screen"""
        if self.screen.date == self.screen.today:
            today = f"{self.day}{cf.TODAY_ICON}{self.moon_icon}{' '*(self.x_cell - len(str(self.day)) - 2)} "
            self.display_line(self.y, self.x, today, Color.TODAY, cf.BOLD_TODAY, cf.UNDERLINED_TODAY)
        elif cf.COLORIZE_HOLIDAYS_DATE and self.is_holiday():
            holiday = f"{self.day}{self.moon_icon}{' '*(self.x_cell - len(str(self.day)) - 1)}"
            self.display_line(self.y, self.x, holiday, Color.HOLIDAYS_DATE, cf.BOLD_HOLIDAYS, cf.UNDERLINED_HOLIDAYS)
        elif self.day_in_week + 1 in cf.WEEKEND_DAYS:
            weekend = f"{self.day}{self.moon_icon}{' '*(self.x_cell - len(str(self.day)) - 1)}"
            self.display_line(self.y, self.x, weekend, Color.WEEKENDS, cf.BOLD_WEEKENDS, cf.UNDERLINED_WEEKENDS)
        else:
            weekday = f"{self.day}{self.moon_icon}{' '*(self.x_cell - len(str(self.day)) - 1)}"
            self.display_line(self.y, self.x, weekday, Color.DAYS, cf.BOLD_DAYS, cf.UNDERLINED_DAYS)


    def is_holiday(self):
        """Check if current day is a holiday"""
        country_holiday_collections = [holidays.country_holidays(country) for country in cf.HOLIDAY_COUNTRY.split(",")]
        # Holidays are Gregorian, so convert the displayed date back if using Persian calendar:
        if cf.USE_PERSIAN_CALENDAR:
            year, month, day = convert_to_gregorian_date(self.screen.year, self.screen.month, self.screen.day)
        else:
            year, month, day = self.screen.year, self.screen.month, self.screen.day
        self_date = date(year, month, day)
        return any(self_date in holiday_collection for holiday_collection in country_holiday_collections)


class TitleView(View):
    """Show the title in the header"""

    def __init__(self, stdscr, y, x, title, screen):
        super().__init__(stdscr, y, x)
        self.title = title
        self.screen = screen

    def render(self):
        """Render this view on the screen"""
        if self.screen.is_active_pane and self.screen.split:
            self.display_line(0, self.screen.x_min, self.title, Color.ACTIVE_PANE, cf.BOLD_ACTIVE_PANE, cf.UNDERLINED_ACTIVE_PANE)
        else:
            self.display_line(0, self.screen.x_min, self.title, Color.CALENDAR_HEADER, cf.BOLD_TITLE, cf.UNDERLINED_TITLE)


class HeaderView(View):
    """Show the header that includes the weather, time, and title"""

    def __init__(self, stdscr, y, x, title, weather, screen):
        super().__init__(stdscr, y, x)
        self.title = title
        self.weather = weather
        self.screen = screen

    def render(self):
        """Render this view on the screen"""
        _, x_max = self.stdscr.getmaxyx()

        # Show title:
        title_view = TitleView(self.stdscr, 0, self.screen.x_min, self.title, self.screen)
        title_view.render()

        if self.screen.currently_drawn == AppState.JOURNAL and self.screen.split:
            return

        # Show weather is space allows and it is loaded:
        size_allows = len(self.weather.forecast) < self.screen.x_max - len(self.title)
        if cf.SHOW_WEATHER and size_allows:
            self.display_line(0, self.screen.x_max - len(self.weather.forecast) - 1, self.weather.forecast, Color.WEATHER)

        # Show time:
        time_string = time.strftime("%H:%M", time.localtime())
        size_allows = len(self.weather.forecast) < self.screen.x_max - len(self.title) - len(time_string)
        if cf.SHOW_CURRENT_TIME and size_allows:
            self.display_line(0, (self.screen.x_max // 2 - 2), time_string, Color.TIME)


class FooterView(View):
    """Display the footer with keybinding"""

    def __init__(self, stdscr, y, x, screen):
        super().__init__(stdscr, y, x)
        self.screen = screen

    def render(self):
        """Render this view on the screen"""
        if not cf.SHOW_KEYBINDINGS: return
        clear_line(self.stdscr, self.screen.y_max - 1)
        if self.screen.state == AppState.CALENDAR:
            if self.screen.calendar_state == CalState.MONTHLY:
                hint = CALENDAR_HINT
            elif self.screen.calendar_state == CalState.WEEKLY:
                hint = CALENDAR_HINT_W
            else:
                hint = CALENDAR_HINT_D
        elif self.screen.state == AppState.JOURNAL:
            hint = JOURNAL_HINT
        self.display_line(self.screen.y_max - 1, 0, hint, Color.HINTS)


class ErrorView(View):
    """Display the error messages"""

    def __init__(self, stdscr, y, x, screen):
        super().__init__(stdscr, y, x)
        self.screen = screen
        self.error = error


    def render(self):
        """Render this view on the screen"""
        if self.error.has_occurred:
            clear_line(self.stdscr, self.screen.y_max - 2)

            # Depending on error type, display different messages:
            if self.error.number_of_errors > 1 or "ERROR" in self.error.type:
                self.display_line(self.screen.y_max - 2, 0, MSG_ERRORS, Color.IMPORTANT)
            else:
                self.display_line(self.screen.y_max - 2, 0, MSG_INPUT, Color.HINTS)

            self.error.clear_buffer()


class SeparatorView(View):
    """Display the separator in the split screen"""

    def __init__(self, stdscr, y, x, screen):
        super().__init__(stdscr, y, x)
        self.screen = screen

    def render(self):
        """Render this view on the screen"""
        _, x_max = self.stdscr.getmaxyx()
        week_column_width = 4 if self.screen.show_week_numbers else 0
        x_separator = x_max - self.screen.journal_pane_width
        y_cell = (self.screen.y_max - 3) // 6
        height = self.screen.number_of_weeks * y_cell + 2 if cf.SHOW_CALENDAR_BORDERS else self.screen.y_max
        for row in range(height):
            self.display_line(row, x_separator, cf.SEPARATOR_ICON, Color.SEPARATOR)

        if cf.SHOW_CALENDAR_BORDERS and self.screen.calendar_state == CalState.MONTHLY:
            for row in range(1, self.screen.number_of_weeks):
                self.display_line(row * y_cell + 1, x_separator, "┤", Color.CALENDAR_BORDER)
            self.display_line(self.screen.number_of_weeks * y_cell + 1, x_separator, "┘", Color.CALENDAR_BORDER)


class CalenarBorderView(View):
    """Display the borders in the monthly view"""

    def __init__(self, stdscr, y, x, screen):
        super().__init__(stdscr, y, x)
        self.screen = screen
        self.rows = self.screen.number_of_weeks

    def render(self):
        """Render this view on the screen"""
        week_column_width = 4 if self.screen.show_week_numbers else 0
        calendar_start_x = week_column_width
        x_cell = (self.screen.x_max - week_column_width) // 7
        y_cell = (self.screen.y_max - 3) // 6

        # Vertical lines:
        for column in range(1, 7):
            for row in range(y_cell * self.rows):
                self.display_line(row + 2, calendar_start_x + column * x_cell - 1, "│", Color.CALENDAR_BORDER)

        # Horizontal lines:
        for row in range(1, self.rows + 1):
            for column in range(calendar_start_x, self.screen.x_max):
                self.display_line(row * y_cell + 1, column, "─", Color.CALENDAR_BORDER)

        # Connectors:
        for row in range(1, self.rows):
            for column in range(1, 7):
                self.display_line(row * y_cell + 1, calendar_start_x + column*x_cell - 1, "┼", Color.CALENDAR_BORDER)
        for column in range(1, 7):
            self.display_line(self.rows * y_cell + 1, calendar_start_x + column*x_cell - 1, "┴", Color.CALENDAR_BORDER)


class WeekNumberView(View):
    """Display week numbers in a column to the left of the calendar"""

    def __init__(self, stdscr, y, x, screen, week_numbers):
        super().__init__(stdscr, y, x)
        self.screen = screen
        self.week_numbers = week_numbers

    def render(self):
        """Render this view on the screen"""
        y_cell = (self.screen.y_max - 3) // 6

        for row, week_num in enumerate(self.week_numbers):
            # Position week number in the vertical middle of the cell
            y_pos = 2 + row * y_cell + (y_cell // 2)
            self.display_line(y_pos, self.x, str(week_num), Color.WEEK_NUMBERS, False, False)  # Use dedicated grey color


class DaysNameView(View):
    """Display day name depending on the screen available and with right style"""

    def __init__(self, stdscr, y, x, screen, x_cell=None):
        super().__init__(stdscr, y, x)
        self.screen = screen
        self.x_cell = x_cell

    def render(self):
        """Render this view on the screen"""
        num = 2 if self.screen.x_max < 74 else 12
        # Use provided x_cell if available, otherwise calculate as before
        if self.x_cell is None:
            x_cell = int(self.screen.x_max // 7)
        else:
            x_cell = self.x_cell

        # Depending on which day we start the week, weekends are shifted:
        for i in range(7):
            shift = cf.START_WEEK_DAY - 1
            day_number = i + shift - 7*((i + shift) > 6)
            day_names = DAYS_PERSIAN if cf.USE_PERSIAN_CALENDAR else DAYS
            name = day_names[day_number][:num]
            x = self.x + i*x_cell
            if day_number + 1 not in cf.WEEKEND_DAYS:
                self.display_line(self.y, x, name, Color.DAY_NAMES, cf.BOLD_DAY_NAMES, cf.UNDERLINED_DAY_NAMES)
            else:
                self.display_line(self.y, x, name, Color.WEEKEND_NAMES, cf.BOLD_WEEKEND_NAMES, cf.UNDERLINED_WEEKEND_NAMES)


##################### SCREENS ##########################


class DailyScreenView(View):
    """Daily view showing events of the day"""

    def __init__(self, stdscr, y, x, weather, user_events, user_ics_events, holidays, birthdays, user_tasks, user_ics_tasks, screen):
        super().__init__(stdscr, y, x)
        self.weather = weather
        self.user_events = user_events
        self.user_ics_events = user_ics_events
        self.holidays = holidays
        self.birthdays = birthdays
        self.user_tasks = user_tasks
        self.user_ics_tasks = user_ics_tasks
        self.screen = screen

    @property
    def dates(self):
        """Return dates that exist in this month"""
        return Calendar(cf.START_WEEK_DAY - 1, cf.USE_PERSIAN_CALENDAR).monthdayscalendar(self.screen.year, self.screen.month)

    @property
    def week_day(self):
        """Number of the day in week, from 0 to 6"""
        for week in self.dates:
            if self.screen.day not in week:
                continue
            weekday = (week.index(self.screen.day) + (cf.START_WEEK_DAY - 1)) % 7
        return weekday

    @property
    def color(self):
        """Color of the date and dayname"""
        if self.screen.date == self.screen.today:
            return Color.TODAY
        if self.week_day + 1 in cf.WEEKEND_DAYS:
            return Color.WEEKENDS
        return Color.DAYS

    @property
    def icon(self):
        """Icon of today"""
        return cf.TODAY_ICON if self.screen.date == self.screen.today else ''

    def render(self):
        """Render this view on the screen"""
        self.screen.currently_drawn = AppState.CALENDAR
        if self.screen.x_max < 6 or self.screen.y_max < 3:
            return

        # Form a string with month, year, and day with today icon:
        month_names = MONTHS_PERSIAN if cf.USE_PERSIAN_CALENDAR else MONTHS
        month_string = str(month_names[self.screen.month-1])
        date_string = f'{month_string} {self.screen.year}'

        # Display header and footer:
        header_view = HeaderView(self.stdscr, 0, 0, date_string, self.weather, self.screen)
        header_view.render()

        # Display the events from current day to as many as possible days:
        repeated_user_events = RepeatedEvents(self.user_events, cf.USE_PERSIAN_CALENDAR, self.screen.year)
        repeated_ics_events = RepeatedEvents(self.user_ics_events, cf.USE_PERSIAN_CALENDAR, self.screen.year)
        max_num_days = (self.screen.y_max - 5)//2
        vertical_shift = 0

        num_events = 0
        for _ in range(max_num_days):

            # Display day name:
            day_string = f"{self.screen.day} {DAYS[self.week_day]} {self.icon}"
            day_string += " " * (max([len(day_name) for day_name in DAYS]) + 3 + len(self.icon) - len(day_string))
            self.display_line(self.y + 2 + vertical_shift, self.x, day_string, self.color)

            # Display events of the day:
            daily_view = DailyView(self.stdscr, self.y + 3 + vertical_shift, self.x, repeated_user_events,
                                   repeated_ics_events, self.user_events, self.user_ics_events, self.holidays,
                                   self.birthdays, self.user_tasks, self.user_ics_tasks, self.screen, num_events)
            daily_view.render()
            num_events += len(self.user_events.filter_events_that_day(self.screen).items)

            # Move to the next day:
            vertical_shift += daily_view.num_events_this_day + 2
            self.screen.next_day()

        # Return screen day back to the original day:
        for _ in range(max_num_days):
            self.screen.previous_day()


class MonthlyScreenView(View):
    """Monthly view showing events of the month"""

    def __init__(self, stdscr, y, x, weather, user_events, user_ics_events, holidays, birthdays, user_tasks, user_ics_tasks, screen):
        super().__init__(stdscr, y, x)
        self.weather = weather
        self.user_events = user_events
        self.user_ics_events = user_ics_events
        self.holidays = holidays
        self.birthdays = birthdays
        self.user_tasks = user_tasks
        self.user_ics_tasks = user_ics_tasks
        self.screen = screen

    def render(self):
        """Render this view on the screen"""
        self.screen.currently_drawn = AppState.CALENDAR
        if self.screen.x_max < 6 or self.screen.y_max < 3: return

        # Info about the month:
        month_names = MONTHS_PERSIAN if cf.USE_PERSIAN_CALENDAR else MONTHS
        month_year_string = month_names[self.screen.month-1] + " " + str(self.screen.year)
        calendar = Calendar(cf.START_WEEK_DAY - 1, cf.USE_PERSIAN_CALENDAR)
        dates = calendar.monthdayscalendar(self.screen.year, self.screen.month)

        # Calculate week numbers and adjust layout if week numbers are enabled
        if self.screen.show_week_numbers:
            week_numbers = calendar.month_week_numbers(self.screen.year, self.screen.month)
            week_column_width = 4  # Space for week numbers (2 digits + 2 spaces for better separation)
            calendar_start_x = week_column_width
        else:
            week_numbers = []
            week_column_width = 0
            calendar_start_x = 0

        y_cell = (self.screen.y_max - 3) // 6
        x_cell = (self.screen.x_max - week_column_width) // 7

        header_view = HeaderView(self.stdscr, 0, 0, month_year_string, self.weather, self.screen)
        days_name_view = DaysNameView(self.stdscr, 1, calendar_start_x, self.screen, x_cell)
        header_view.render()
        days_name_view.render()

        if self.screen.show_week_numbers:
            week_number_view = WeekNumberView(self.stdscr, 0, 0, self.screen, week_numbers)
            week_number_view.render()

        # Displaying the dates and events:
        repeated_user_events = RepeatedEvents(self.user_events, cf.USE_PERSIAN_CALENDAR, self.screen.year)
        repeated_ics_events = RepeatedEvents(self.user_ics_events, cf.USE_PERSIAN_CALENDAR, self.screen.year)
        num_events_this_month = 0
        for row, week in enumerate(dates):
            for col, day in enumerate(week):
                if day != 0:
                    # Display dates of the month with proper styles:
                    day_in_week = col + (cf.START_WEEK_DAY - 1) - 7 * ((col + (cf.START_WEEK_DAY - 1)) > 6)
                    day_number_view = DayNumberView(self.stdscr, 2 + row * y_cell, calendar_start_x + col * x_cell, self.screen, day, day_in_week, x_cell)
                    day_number_view.render()

                    # Display the events:
                    self.screen.day = day
                    daily_view = DailyView(self.stdscr, 3 + row * y_cell, calendar_start_x + col * x_cell, repeated_user_events,
                                           repeated_ics_events, self.user_events, self.user_ics_events,
                                           self.holidays, self.birthdays, self.user_tasks, self.user_ics_tasks,
                                           self.screen, num_events_this_month)
                    daily_view.render()
                    num_events_this_month += len(self.user_events.filter_events_that_day(self.screen).items)

        if cf.SHOW_CALENDAR_BORDERS:
            calendar_border_view = CalenarBorderView(self.stdscr, 0, 0, self.screen)
            calendar_border_view.render()


class WeeklyScreenView(View):
    """Weekly view showing 7 days as columns"""

    def __init__(self, stdscr, y, x, weather, user_events, user_ics_events, holidays, birthdays, user_tasks, user_ics_tasks, screen):
        super().__init__(stdscr, y, x)
        self.weather = weather
        self.user_events = user_events
        self.user_ics_events = user_ics_events
        self.holidays = holidays
        self.birthdays = birthdays
        self.user_tasks = user_tasks
        self.user_ics_tasks = user_ics_tasks
        self.screen = screen

    def week_dates(self):
        """Return list of 7 date objects for the week containing the current screen date"""
        import datetime as _dt
        # Use PersianDate in Persian mode so the returned dates carry Persian
        # year/month/day, matching how events and the rest of the views store dates:
        if cf.USE_PERSIAN_CALENDAR:
            try:
                current = PersianDate(self.screen.year, self.screen.month, self.screen.day)
            except ValueError:
                current = PersianDate.today()
        else:
            try:
                current = _dt.date(self.screen.year, self.screen.month, self.screen.day)
            except ValueError:
                current = _dt.date.today()
        start_offset = (current.weekday() - (cf.START_WEEK_DAY - 1)) % 7
        week_start = current - _dt.timedelta(days=start_offset)
        return [week_start + _dt.timedelta(days=i) for i in range(7)]

    def render(self):
        """Render this view on the screen"""
        self.screen.currently_drawn = AppState.CALENDAR
        if self.screen.x_max < 14 or self.screen.y_max < 4:
            return

        x_cell = self.screen.x_max // 7
        dates = self.week_dates()
        week_start, week_end = dates[0], dates[-1]
        month_names = MONTHS_PERSIAN if cf.USE_PERSIAN_CALENDAR else MONTHS

        if week_start.month == week_end.month:
            header_string = f"{month_names[week_start.month-1]} {week_start.day}–{week_end.day}, {week_start.year}"
        else:
            header_string = (f"{month_names[week_start.month-1]} {week_start.day} – "
                             f"{month_names[week_end.month-1]} {week_end.day}, {week_end.year}")

        HeaderView(self.stdscr, 0, 0, header_string, self.weather, self.screen).render()
        DaysNameView(self.stdscr, 1, 0, self.screen, x_cell).render()

        repeated_user_events = RepeatedEvents(self.user_events, cf.USE_PERSIAN_CALENDAR, week_start.year)
        repeated_ics_events = RepeatedEvents(self.user_ics_events, cf.USE_PERSIAN_CALENDAR, week_start.year)

        orig_year, orig_month, orig_day = self.screen.year, self.screen.month, self.screen.day

        num_events = 0
        for col, d in enumerate(dates):
            self.screen.year = d.year
            self.screen.month = d.month
            self.screen.day = d.day

            DayNumberView(self.stdscr, 2, col * x_cell, self.screen, d.day, d.weekday(), x_cell).render()
            daily_view = DailyView(self.stdscr, 3, col * x_cell, repeated_user_events, repeated_ics_events,
                                   self.user_events, self.user_ics_events, self.holidays, self.birthdays,
                                   self.user_tasks, self.user_ics_tasks, self.screen, num_events)
            daily_view.render()
            num_events += len(self.user_events.filter_events_that_day(self.screen).items)

        self.screen.year, self.screen.month, self.screen.day = orig_year, orig_month, orig_day


class JournalScreenView(View):
    def __init__(self, stdscr, y, x, weather, user_tasks, user_ics_tasks, screen):
        super().__init__(stdscr, y, x)
        self.weather = weather
        self.user_tasks = user_tasks
        self.user_ics_tasks = user_ics_tasks
        self.screen = screen

    def render(self):
        """Journal view showing all tasks"""
        self.screen.currently_drawn = AppState.JOURNAL
        if self.screen.x_max < 6 or self.screen.y_max < 3:
            return

        # Display header and footer:
        header_view = HeaderView(self.stdscr, 0, 0, cf.JOURNAL_HEADER, self.weather, self.screen)
        header_view.render()

        # Display the tasks:
        journal_view = JournalView(self.stdscr, 2, self.screen.x_min, self.user_tasks, self.user_ics_tasks, self.screen)
        journal_view.render()


class DescriptionScreenView(View):
    """Full-screen list of event descriptions for the displayed month"""

    def __init__(self, stdscr, y, x, user_events, user_ics_events, screen):
        super().__init__(stdscr, y, x)
        self.user_events = user_events
        self.user_ics_events = user_ics_events
        self.screen = screen

    def events_with_descriptions(self):
        """Return events of the displayed month that have a description, sorted by date and time"""
        repeated_user_events = RepeatedEvents(self.user_events, cf.USE_PERSIAN_CALENDAR, self.screen.year)
        repeated_ics_events = RepeatedEvents(self.user_ics_events, cf.USE_PERSIAN_CALENDAR, self.screen.year)
        events = (list(self.user_events.items)
                  + list(repeated_user_events.items)
                  + [event for event in self.user_ics_events.items if not getattr(event, "rrule", None)]
                  + list(repeated_ics_events.items))
        described = [event for event in events
                     if event.year == self.screen.year and event.month == self.screen.month
                     and getattr(event, "description", "")]
        return sorted(described, key=lambda event: (event.day, event.hour is None, event.hour or 0, event.minute or 0))

    def build_lines(self, width):
        """Build the (text, color) lines of event headers and wrapped descriptions"""
        lines = []
        for event in self.events_with_descriptions():
            color = EventView(self.stdscr, 0, 0, event, self.screen).color
            time_string = ""
            if getattr(event, "hour", None) is not None:
                time_string = f"{event.hour:02}:{event.minute:02} "
            if self.screen.privacy or getattr(event, "privacy", False):
                title = cf.PRIVACY_ICON * len(event.name)
                description = ""
            else:
                title = event.name
                description = event.description
            lines.append((f"{event.year:04}/{event.month:02}/{event.day:02} {time_string}{title}", color))
            for paragraph in description.splitlines():
                for wrapped in textwrap.wrap(paragraph, width=max(10, width - 2)) or [""]:
                    lines.append((f"  {wrapped}", Color.DEFAULT))
            lines.append(("", Color.DEFAULT))
        if not lines:
            lines.append((MSG_DESC_NONE, Color.UNIMPORTANT))
        return lines

    def render(self):
        """Render the descriptions list on the screen"""
        y_max, x_max = self.stdscr.getmaxyx()
        if x_max < 6 or y_max < 4:
            return
        self.stdscr.clear()

        month_names = MONTHS_PERSIAN if cf.USE_PERSIAN_CALENDAR else MONTHS
        title = f"{TITLE_DESCRIPTIONS}: {month_names[self.screen.month - 1]} {self.screen.year}"
        self.display_line(0, 1, title, Color.ACTIVE_PANE, cf.BOLD_TITLE, cf.UNDERLINED_TITLE)

        lines = self.build_lines(max(20, x_max - 4))
        visible = y_max - 3
        max_scroll = max(0, len(lines) - visible)
        self.screen.description_max_scroll = max_scroll
        self.screen.description_scroll = min(max(0, self.screen.description_scroll), max_scroll)
        for offset in range(visible):
            index = self.screen.description_scroll + offset
            if index >= len(lines):
                break
            text, color = lines[index]
            self.display_line(2 + offset, 1, text, color)

        if cf.SHOW_KEYBINDINGS:
            clear_line(self.stdscr, y_max - 1)
            self.display_line(y_max - 1, 0, MSG_DESC_HINT, Color.HINTS)


class WelcomeScreenView(View):
    """Welcome screen displaying greeting info on the first run"""

    def __init__(self, stdscr, y, x, screen):
        super().__init__(stdscr, y, x)
        self.screen = screen

    def calibrate_position(self):
        """Depending on the screen space calculate the best position"""
        self.y_max, self.x_max = self.stdscr.getmaxyx()

    def render(self):
        """Draw the welcome screen"""
        self.calibrate_position()
        self.stdscr.clear()

        if self.x_max < len(MSG_WELCOME_4)+2 or self.y_max < 12:
            self.display_line(0, 0, "Welcome!", Color.ACTIVE_PANE)
            return

        d_x = self.x_max//2
        d_y = self.y_max//2 - 5

        self.display_line(d_y, d_x - len(MSG_WELCOME_1+__version__+" ")//2, f"{MSG_WELCOME_1} {__version__}", Color.ACTIVE_PANE)
        self.display_line(d_y + 1, d_x - len(MSG_WELCOME_2)//2, MSG_WELCOME_2, Color.TODO)
        self.display_line(d_y + 3, d_x - len(MSG_WELCOME_3)//2, MSG_WELCOME_3, Color.TODO)
        self.display_line(d_y + 4, d_x - len(str(cf.config_folder))//2, str(cf.config_folder), Color.TITLE)
        self.display_line(d_y + 6, d_x - len(MSG_WELCOME_4)//2, MSG_WELCOME_4, Color.TODO)
        self.display_line(d_y + 7, d_x - len(MSG_SITE)//2, MSG_SITE, Color.TITLE)
        self.display_line(d_y + 9, d_x - len(MSG_WELCOME_5)//2, MSG_WELCOME_5, Color.TODO)


class HelpScreenView(View):
    """Help screen displaying information about keybindings"""

    def __init__(self, stdscr, y, x, screen):
        super().__init__(stdscr, y, x)
        self.screen = screen

    def calibrate_position(self):
        """Depending on the screen space calculate the best position"""
        self.y_max, self.x_max = self.stdscr.getmaxyx()

        if self.x_max < 102:
            self.global_shift_x = 0
            self.shift_x = 0
            self.shift_y = 6 + len(KEYS_GENERAL) + len(KEYS_CALENDAR)
        else:
            self.global_shift_x = (self.x_max - 102) // 2
            self.shift_x = 45
            self.shift_y = 2

        if self.y_max > 20 and self.x_max >= 102:
            self.global_shift_y = (self.y_max - 25) // 2
        else:
            self.global_shift_y = 0

    def render(self):
        """Draw the help screen"""
        self.calibrate_position()
        if self.x_max < 6 or self.y_max < 3:
            return
        self.stdscr.clear()

        # Left column:
        self.display_line(self.global_shift_y, self.global_shift_x + 1, f"{MSG_NAME} {__version__}",
                            Color.ACTIVE_PANE, cf.BOLD_TITLE, cf.UNDERLINED_TITLE)
        self.display_line(self.global_shift_y + 2, self.global_shift_x + 8,
                          TITLE_KEYS_GENERAL, Color.TITLE, cf.BOLD_TITLE, cf.UNDERLINED_TITLE)
        for index, key in enumerate(KEYS_GENERAL):
            self.display_line(self.global_shift_y + index + 3, self.global_shift_x, key, Color.ACTIVE_PANE)
            self.display_line(self.global_shift_y + index + 3, self.global_shift_x + 8, KEYS_GENERAL[key], Color.TODO)

        self.display_line(self.global_shift_y + 4 + len(KEYS_GENERAL), self.global_shift_x + 8,
                          TITLE_KEYS_CALENDAR, Color.TITLE, cf.BOLD_TITLE, cf.UNDERLINED_TITLE)
        for index, key in enumerate(KEYS_CALENDAR):
            self.display_line(self.global_shift_y + index + 5 + len(KEYS_GENERAL), self.global_shift_x, key, Color.ACTIVE_PANE)
            self.display_line(self.global_shift_y + index + 5 + len(KEYS_GENERAL), self.global_shift_x + 8,
                                                                            KEYS_CALENDAR[key], Color.TODO)

        # Right column:
        d_x = self.global_shift_x + self.shift_x
        d_y = self.global_shift_y + self.shift_y
        self.display_line(d_y, d_x + 8, TITLE_KEYS_JOURNAL, Color.TITLE, cf.BOLD_TITLE, cf.UNDERLINED_TITLE)
        for index, key in enumerate(KEYS_TODO):
            self.display_line(d_y + index + 1, d_x, key, Color.ACTIVE_PANE)
            self.display_line(d_y + index + 1, d_x + 8, KEYS_TODO[key], Color.TODO)

        # Additional info:
        d_x = self.global_shift_x + self.shift_x + 8
        d_y = self.global_shift_y + len(KEYS_TODO) + self.shift_y
        self.display_line(d_y + 2, d_x, MSG_VIM, Color.ACTIVE_PANE)
        self.display_line(d_y + 4, d_x, MSG_INFO, Color.TODO)
        self.display_line(d_y + 5, d_x, MSG_SITE, Color.TITLE)
        self.display_line(d_y + 7, d_x, MSG_KEYS_INFO, Color.TODO)
        self.display_line(d_y + 8, d_x, MSG_KEYS_SITE, Color.TITLE)


def main(stdscr) -> None:
    """Main function that runs and switches screens"""

    # Load the weather:
    weather = Weather(cf.WEATHER_CITY, cf.WEATHER_METRIC_UNITS)
    if cf.SHOW_WEATHER:
        threading.Thread(target=weather.load_from_wttr).start()

    # Initialise terminal screen:
    initialize_colors(cf)
    stdscr.bkgd(" ", curses.color_pair(Color.DEFAULT.value))
    curses.curs_set(False)
    screen = Screen(stdscr, cf)

    # Initialise loaders:
    event_loader_csv = EventLoaderCSV(cf)
    task_loader_csv = TaskLoaderCSV(cf)
    event_loader_ics = EventLoaderICS(cf)
    task_loader_ics = TaskLoaderICS(cf)
    birthday_loader = BirthdayLoader(cf)
    holiday_loader = HolidayLoader(cf)

    # Load the data:
    user_events = event_loader_csv.load()
    user_tasks = task_loader_csv.load()
    user_ics_events = event_loader_ics.load()
    user_ics_tasks = task_loader_ics.load()
    holidays = holiday_loader.load()
    birthdays = birthday_loader.load()

    # Initialise savers and importers:
    event_saver_csv = EventSaverCSV(user_events, cf)
    task_saver_csv = TaskSaverCSV(user_tasks, cf)
    importer = Importer(user_tasks, user_events, cf)

    read_items_from_user_arguments(screen, user_tasks, user_events, task_saver_csv, event_saver_csv)

    # Initialise screen views:
    app_view = View(stdscr, 0, 0)
    monthly_screen_view = MonthlyScreenView(stdscr, 0, 0, weather, user_events, user_ics_events,
                                            holidays, birthdays, user_tasks, user_ics_tasks, screen)
    weekly_screen_view = WeeklyScreenView(stdscr, 0, 0, weather, user_events, user_ics_events,
                                          holidays, birthdays, user_tasks, user_ics_tasks, screen)
    daily_screen_view = DailyScreenView(stdscr, 0, 0, weather, user_events, user_ics_events,
                                        holidays, birthdays, user_tasks, user_ics_tasks, screen)
    journal_screen_view = JournalScreenView(stdscr, 0, 0, weather, user_tasks, user_ics_tasks, screen)
    description_screen_view = DescriptionScreenView(stdscr, 0, 0, user_events, user_ics_events, screen)
    help_screen_view = HelpScreenView(stdscr, 0, 0, screen)
    welcome_screen_view = WelcomeScreenView(stdscr, 0, 0, screen)
    footer_view = FooterView(stdscr, 0, 0, screen)
    separator_view = SeparatorView(stdscr, 0, 0, screen)
    error_view = ErrorView(stdscr, 0, 0, screen)

    # Show welcome screen on the first run:
    if cf.is_first_run:
        screen.state = AppState.WELCOME
    while screen.state == AppState.WELCOME:
        welcome_screen_view.render()
        control_welcome_screen(stdscr, screen)

    # Running different screens depending on the state:
    while screen.state != AppState.EXIT:
        # The screen is completely redrawn on each iteration of the loop. This
        # causes flicker on each iteration. If the screen would have to be
        # redrawn anyway, this is a non-issue, but redrawing only parts of the
        # screen should be the preferred default.
        # Note that the loop generally hangs waiting for user input.
        stdscr.clear()

        if user_tasks.has_active_timer and screen.state == AppState.JOURNAL:
            # By setting a `halfdelay`, we only wait for user input for the
            # configured number of seconds, then we crash. This causes another
            # iteration of the loop, which redraws the screen and updates the
            # timer as a consequence. A bit hacky.
            curses.halfdelay(cf.REFRESH_INTERVAL * 10)
        else:
            # We make sure there is no active `halfdelay` to prevent flickering.
            curses.cbreak()

        # Calendar screens:
        if screen.state == AppState.CALENDAR:

            if screen.calendar_state == CalState.MONTHLY:
                monthly_screen_view.render()
            elif screen.calendar_state == CalState.WEEKLY:
                weekly_screen_view.render()
            else:
                daily_screen_view.render()

            if screen.split:
                journal_screen_view.render()
                separator_view.render()
            footer_view.render()
            error_view.render()

            if screen.calendar_state == CalState.MONTHLY:
                control_monthly_screen(stdscr, screen, user_events, importer)
            elif screen.calendar_state == CalState.WEEKLY:
                control_weekly_screen(stdscr, screen, user_events, importer)
            else:
                control_daily_screen(stdscr, screen, user_events, importer)

        # Journal screen:
        elif screen.state == AppState.JOURNAL:
            if screen.split:
                if screen.calendar_state == CalState.MONTHLY:
                    monthly_screen_view.render()
                elif screen.calendar_state == CalState.WEEKLY:
                    weekly_screen_view.render()
                else:
                    daily_screen_view.render()
                separator_view.render()
            journal_screen_view.render()
            footer_view.render()
            error_view.render()
            control_journal_screen(stdscr, screen, user_tasks, importer)

        # Help screen:
        elif screen.state == AppState.HELP:
            help_screen_view.render()
            control_help_screen(stdscr, screen)

        # Event descriptions screen:
        elif screen.state == AppState.DESCRIPTIONS:
            description_screen_view.render()
            control_description_screen(stdscr, screen)

        else:
            break

        # If something has been changed, save the data:
        if user_events.changed:
            event_saver_csv.save()
        if user_tasks.changed:
            task_saver_csv.save()

        # If needed, reload the data:
        if screen.is_time_to_reload:
            user_events = event_loader_csv.load()
            user_tasks = task_loader_csv.load()
            user_ics_events = event_loader_ics.load()
            user_ics_tasks = task_loader_ics.load()

    # Cleaning up before quitting:
    curses.echo()
    curses.curs_set(True)
    curses.endwin()


def cli() -> None:
    try:
        curses.wrapper(main)
    except (KeyboardInterrupt, curses.error): # Hides strange curses quitting error
        pass


if __name__ == "__main__":
    cli()
