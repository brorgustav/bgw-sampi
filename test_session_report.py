import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from warning_monitor import WarningMonitor, SessionReport


class Reports(unittest.TestCase):
    def test_timed_snapshot_once(self):
        monitor = WarningMonitor(48000, 256)
        with tempfile.TemporaryDirectory() as d:
            report = SessionReport(monitor, d)
            try:
                report.poll()
                self.assertIsNone(report.pending)
                monitor.start -= 1801
                monitor.stats[1].timed(.007, 256, 48000)
                report.poll()
                monitor.reset()
                report.poll()
            finally:
                report.close()
            files = list(Path(d).glob('warnings-*'))
            self.assertEqual(len(files), 1)
            self.assertIn('Out 7.000', files[0].read_text())
            self.assertIn('Out 1/1', files[0].read_text())

    def test_short_session(self):
        with tempfile.TemporaryDirectory() as d:
            report = SessionReport(WarningMonitor(44100, 64), d)
            report.close()
            self.assertEqual(len(list(Path(d).glob('warnings-*'))), 1)

    def test_disk_failure_does_not_break_shutdown(self):
        report = SessionReport(WarningMonitor(44100, 64))
        with patch('warning_monitor.write_report', side_effect=OSError('full')):
            report.close()
