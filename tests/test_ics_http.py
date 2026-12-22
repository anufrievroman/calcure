"""Regression tests for HTTP content encoding in remote ICS calendars."""
import gzip
import io
import unittest
from unittest.mock import patch

from calcure.loaders import LoaderICS


class ICSHTTPTests(unittest.TestCase):
    calendar = "BEGIN:VCALENDAR\nX-WR-CALNAME:节假日\nEND:VCALENDAR\n"

    def read_response(self, body, headers):
        response = io.BytesIO(body)
        response.headers = headers
        with patch("urllib.request.urlopen", return_value=response):
            return LoaderICS().read_url("https://example.org/calendar.ics")

    def test_gzip_response(self):
        body = gzip.compress(self.calendar.encode())
        self.assertEqual(self.read_response(body, {"Content-Encoding": "GZip"}), self.calendar)

    def test_plain_response(self):
        self.assertEqual(self.read_response(self.calendar.encode(), {}), self.calendar)

    def test_truncated_gzip_response(self):
        body = gzip.compress(self.calendar.encode())[:-8]
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.read_response(body, {"Content-Encoding": "gzip"}), "")
