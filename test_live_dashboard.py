"""Live dashboard checks using rendered voices and real screen objects."""
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import live_dashboard
import panel_view
from terminal_ui import Controls, draw
from test_standalone import fixture
from test_ui_simplicity import Screen


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.panel = fixture()
        self.addCleanup(self.panel.close)
        self.bank = self.panel.b
        self.bank.stop()
        self.monitor = self.panel.monitor
        self.panel.select_page('Dashboard')

    def test_press_and_release_count_keys_separately_from_sounding_layers(self):
        b = self.bank
        b.set_key_layers(0, 1)
        b.transpose_pair(1)
        b.trigger(0, key=('pad:usb', '1'))
        b.trigger(4, key=('pad:usb', '5'))
        b.render(np.empty(128,'i2'), 1)
        self.panel.poll()
        self.assertEqual(self.panel.page, 'Dashboard')
        data = panel_view.snapshot(self.panel, time.monotonic()).dashboard
        self.assertEqual((data.held, data.voices), (2, 4))
        self.assertEqual(data.notes, ('C#4', 'F4'))
        b.release_gate(('pad:usb', '1'))
        b.release_gate(('pad:usb', '5'))
        self.assertEqual(live_dashboard.snapshot(b, None, 0).held, 0)
        b.stop()
        b.render(np.empty(128, 'i2'), 1)
        self.assertEqual(live_dashboard.snapshot(b, None, 0).notes, ())

    def test_vitals_reused_by_monitor_and_offline_input_visible(self):
        m, b = self.monitor, self.bank
        m.streams[1] = SimpleNamespace(cpu_load=.15, latency=.008)
        b.input_offline = True
        b.output_clip_until = 101
        with patch('performance.vitals', return_value='CPU 18% | CPU 51.2 C') as read:
            b.render(np.empty(128, 'i2'), 1)
            read.assert_not_called()
            b.out_peak = 32000
            a = live_dashboard.snapshot(b, m, 100)
            self.assertEqual((a.audio, a.cpu), ('15%', '18%'))
            self.assertEqual(a.levels, (-1, 32000))
            self.assertEqual(a.clips, (False, True))
            m.lines(100.2)
            result = live_dashboard.snapshot(b, m, 102)
            read.assert_called_once_with()
            self.assertFalse(any(result.clips))
            self.assertIn('IOff', result.character()[0])
            live_dashboard.snapshot(b, m, 103)
            self.assertEqual(read.call_count, 2)

    def test_graphic_and_character_display_and_priority(self):
        p = self.panel
        p.poll()
        view = panel_view.snapshot(p, time.monotonic())
        self.assertTrue(view.dashboard)
        self.assertTrue(all(len(line) <= 16 for line in panel_view.compact(view, p.display)))
        p.enter()
        p.poll()
        self.assertIsNone(panel_view.snapshot(p, time.monotonic()).dashboard)
        try:
            from PIL import ImageFont
        except ImportError:
            self.skipTest('Optional Pillow unavailable')
        if Path('/System/Library/Fonts/SFNSMono.ttf').exists():
            fonts = patch('graphic_display.font_at', lambda px: ImageFont.truetype(
                '/System/Library/Fonts/SFNSMono.ttf', px))
            fonts.start()
            self.addCleanup(fonts.stop)
        elif not Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf').exists():
            self.skipTest('Display font unavailable')
        from panel_draw import render
        for color, size in ((True, (240,240)), (False, (128,64))):
            self.assertEqual(render(p.display, view, color).size, size)

    def test_terminal_performance_view_and_note_names(self):
        b = self.bank
        c = Controls(b, self.panel.gain)
        b.key_mode(True)
        b.trigger(1, key=('pad:ble', 1))
        b.render(np.empty(128,'i2'), 1)
        c.press(chr(6))
        # An offline output correctly takes priority on narrow screens.
        self.monitor.streams[1] = SimpleNamespace(cpu_load=.15, latency=.008)
        for width, height in ((80,16), (40,12)):
            win = Screen(width, height)
            draw(win, c, 12000, self.monitor, 'Test', False)
            row = next(line for line in win.rows if 'Voices' in line)
            self.assertIn('CPU', row)
            self.assertIn('C#4', row)
            if width == 80:
                self.assertIn('Held 1', row)
        self.assertEqual(live_dashboard.fit(('C#4', 'D#4', 'E4'), 7), 'C#4 +2')
