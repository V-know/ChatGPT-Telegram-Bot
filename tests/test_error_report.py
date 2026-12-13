import unittest
from pathlib import Path
from unittest.mock import patch

from utils import error_report


def _raise_in_fake_site_packages():
    code = compile("raise FileNotFoundError('No such file: <photo>.jpg')",
                   "/x/venv/lib/python3.12/site-packages/telegram/_files/file.py", "exec")
    exec(code)


def _project_caller():
    _raise_in_fake_site_packages()


class TestErrorReport(unittest.TestCase):
    def _capture(self):
        try:
            _project_caller()
        except FileNotFoundError as e:
            return e

    def test_relevant_frame_skips_site_packages(self):
        frame = error_report.find_relevant_frame(self._capture())
        self.assertEqual(Path(frame.filename).resolve(), Path(__file__).resolve())
        self.assertEqual(frame.name, "_raise_in_fake_site_packages")

    def test_summary_is_short_and_html_escaped(self):
        summary = error_report.build_summary(None, self._capture(), suppressed=3)
        self.assertIn("<b>FileNotFoundError</b>  (+3 similar suppressed)", summary)
        self.assertIn("&lt;photo&gt;.jpg", summary)
        self.assertIn("tests/test_error_report.py", summary)
        self.assertNotIn("site-packages", summary)

    def test_summary_respects_caption_limit(self):
        error = ValueError("<" * 2000)
        self.assertLessEqual(len(error_report.build_summary(None, error)), error_report.CAPTION_LIMIT)

    def test_throttle_suppresses_repeats_and_reports_count(self):
        key = ("X", "f.py:1")
        with patch.dict(error_report._recent_errors, clear=True):
            self.assertEqual(error_report.check_throttle(key, now=0), (True, 0))
            self.assertEqual(error_report.check_throttle(key, now=10), (False, 0))
            self.assertEqual(error_report.check_throttle(key, now=20), (False, 0))
            self.assertEqual(error_report.check_throttle(key, now=100), (True, 2))


if __name__ == "__main__":
    unittest.main()
