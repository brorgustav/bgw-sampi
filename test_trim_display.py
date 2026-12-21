from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from bank import Bank
import hardware
import midi_settings
import rgb_matrix as rgb
import trim_display
from terminal_ui import Controls


class TrimDisplay(unittest.TestCase):
    def setUp(self):
        b = self.b = Bank(48000, 256, 48000)
        b.lengths[0] = b.positions[0] = 48000
        b.audio[0, 17000] = -32768
        self.ui = Controls(b, None)

    def cc(self, number, value):
        self.b.midi(SimpleNamespace(type='control_change', control=number, value=value))

    def test_coarse_and_frame_nudges(self):
        self.cc(72, 64)
        start = round(64*47999/127)
        for cc, value, delta in [(81,1,1), (81,127,0), (81,0,0), (81,64,0), (81,3,3)]:
            self.cc(cc, value)
            self.assertEqual(self.b.bounds(0), (start+delta, 48000))
        self.cc(82, 127)
        self.assertEqual(self.b.bounds(0), (start+3, 47999))
        self.assertEqual(self.ui.trim_edge, 1)
        self.cc(72, 127)
        self.cc(82, 126)
        self.assertEqual(self.b.bounds(0), (47998, 47999))

    def test_waveform_and_record_priority(self):
        self.ui.press('z')
        wave = trim_display.snapshot(self.b, 0)
        self.assertEqual(wave.peaks[5], 7)
        pixels = rgb.draw(self.b, 0)[0]
        self.assertEqual((pixels[0], pixels[63], pixels[10]), (rgb.GREEN, rgb.RED, rgb.CYAN))
        with patch('hardware.crowpi_lcd'):
            lcd = hardware.LCD(self.b, SimpleNamespace(level=50))
        top, bottom = lcd.lines(0)
        self.assertEqual((len(top), len(bottom)), (16,16))
        self.assertEqual(bottom[5], chr(7))
        self.assertEqual(bottom[0]+bottom[-1], '[]')
        lcd.done.wait = unittest.mock.Mock(side_effect=[False, False, True])
        lcd.refresh()
        self.assertEqual(lcd.screen.create_char.call_count, 7)
        self.assertEqual(lcd.screen.write.call_count, 16)
        self.assertEqual(lcd.screen.write_string.call_count, 1)
        self.b.record(1)
        self.assertIsNone(trim_display.snapshot(self.b, 0))
        self.assertIn('REC', lcd.lines(0)[0])
        self.assertEqual(rgb.draw(self.b, 0)[0][0], rgb.RED)

    def test_headless_timeout_and_zoom(self):
        self.cc(72, 64)
        expiry = self.b.trim_flash[1]
        self.assertEqual(trim_display.snapshot(self.b, expiry-1).end, 15)
        self.assertIsNone(trim_display.snapshot(self.b, expiry))
        self.cc(81, 1)
        self.assertGreater(trim_display.snapshot(self.b, expiry-1).end, 15)
        self.ui.press('z')
        self.ui.press('+')
        self.assertEqual(self.b.trim_zoom, 2)
        self.assertIsNotNone(trim_display.snapshot(self.b, expiry+10))
        self.ui.press('z')
        self.assertIsNone(trim_display.snapshot(self.b, 0))

    def test_matrix_wider_view_and_independent_cache(self):
        self.ui.press('z')
        self.b.trim_zoom = 4
        lcd = trim_display.snapshot(self.b, 0)
        self.assertGreater(lcd.end, 15)
        pixels = rgb.draw(self.b, 0)[0]
        self.assertEqual((pixels[10], pixels[63]), (rgb.CYAN, rgb.RED))
        self.assertIs(trim_display.snapshot(self.b, 0).peaks, lcd.peaks)
        self.b.trim_zoom = 8
        self.assertEqual(trim_display.snapshot(self.b, 0, matrix=True).end, 31)
        self.ui.press('z')
        self.cc(81, 1)
        wave = trim_display.snapshot(self.b, self.b.trim_flash[1]-1, matrix=True)
        self.assertEqual(wave.end, 47999*16//4096)

    def test_older_custom_map(self):
        mapping = dict(midi_settings.DEFAULTS, pedal=22)
        del mapping['fine_start'], mapping['fine_end']
        upgraded = midi_settings.upgrade(mapping)
        self.assertEqual(upgraded['pedal'], 22)
        self.assertNotEqual(upgraded['fine_start'], 22)

    def test_long_clip_zoom_and_locked_fine_controls(self):
        import curses
        self.ui.press('z')
        for _ in range(14):
            self.ui.press('+')
        self.assertEqual(self.b.trim_zoom, 1024)
        self.ui.press('t')
        self.ui.select(1)
        self.cc(81, 1)
        self.assertEqual(self.b.bounds(0), (1, 48000))
        self.ui.press(curses.KEY_DOWN)
        wave = trim_display.snapshot(self.b, 0)
        self.assertEqual((wave.slot, wave.edge, wave.frame), (0, 1, 48000))
        self.assertLess(wave.start, 0)
        self.assertEqual(wave.end, 15)
