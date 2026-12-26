import curses
import json
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from bank import Bank
import midi_settings
from terminal_ui import Controls, draw


class LiveControls(unittest.TestCase):
    def setUp(self):
        self.b = Bank(4000, 64, 1000)
        self.ui = Controls(self.b, SimpleNamespace(level=50))
        self.ui.press(':')

    def cc(self, number, value, source='USB'):
        self.b.midi(SimpleNamespace(type='control_change', control=number, value=value), source)

    def test_terminal_and_midi_share_state(self):
        self.cc(70, 127)
        self.ui.press(curses.KEY_LEFT)
        self.assertEqual(self.b.input_gain, 399)
        self.ui.press(curses.KEY_DOWN)
        self.ui.press(curses.KEY_RIGHT)
        self.assertEqual(self.b.trim_db, -41)
        self.cc(71, 0, 'BLE')
        self.assertEqual(self.b.threshold, 0)
        self.cc(21, 1)
        self.assertFalse(self.b.normalize)
        self.cc(21, 2)
        self.assertTrue(self.b.normalize)
        win = MagicMock()
        win.getmaxyx.return_value = (16, 60)
        draw(win, self.ui, 1000, (0,0), None, False)
        text = [c.args[2] for c in win.addnstr.call_args_list]
        self.assertTrue(any('399%' in line and 'CC 70' in line for line in text))
        self.ui.press(chr(27))
        self.assertEqual(self.ui.mode, '')

    def test_history_resize(self):
        self.b.capture(np.arange(50, dtype=np.int16), 1)
        self.cc(72, 127)
        self.assertEqual(len(self.b.history), 250)
        self.assertEqual(self.b.available, 50)
        self.cc(72, 2)
        self.assertEqual(self.b.history.tolist(), [46, 47, 48, 49])
        self.cc(72, 0)
        self.assertEqual(self.b.available, 0)

    def test_trigger_while_armed_and_trim_during_take(self):
        self.cc(73, 127)
        self.ui.press('r')
        self.b.trigger(0)
        self.assertTrue(self.b.armed)
        self.b.capture(np.full(4, 500, dtype=np.int16), 1)
        self.assertTrue(self.b.armed)
        self.cc(73, 0)
        self.assertFalse(self.b.armed)
        self.cc(71, 127)
        self.b.capture(np.full(64, 500, dtype=np.int16), 1)
        self.ui.press('r')
        self.assertEqual(self.b.lengths[0], 68)
        self.assertEqual(self.ui.mode, 'live')
        self.ui.press('r')
        self.b.trigger(0)
        self.assertEqual(self.b.take_threshold, self.b.threshold)
        self.ui.press('r')
        self.assertFalse(self.b.recording)

    def test_tempo_guard(self):
        self.ui.press(curses.KEY_UP)
        self.ui.press(curses.KEY_UP)
        self.ui.press(curses.KEY_RIGHT)
        self.assertEqual(self.b.tempo, 120)
        self.assertTrue(self.b.sync)
        self.b.looping[0] = True
        self.cc(76, 127)
        self.assertEqual(self.b.tempo, 120)
        self.assertIn('Stop loops', self.b.live_notice)
        self.b.stop()
        self.cc(76, 127)
        self.assertEqual(self.b.tempo, 300)
        self.cc(76, 0)
        self.assertFalse(self.b.tempo)

    def test_legacy_conflict(self):
        old = dict(midi_settings.BASE, pedal=70, sync=95)
        with patch('audio_settings.read', return_value=json.dumps(old)):
            self.b.mapping = midi_settings.load()
        self.cc(70, 127)
        self.assertTrue(self.b.pedal)
        self.assertEqual(self.b.input_gain, 100)
        self.cc(self.b.mapping['input_gain'], 127)
        self.assertEqual(self.b.input_gain, 400)
        with self.assertRaises(ValueError):
            midi_settings.validate(dict(self.b.mapping, tempo=70))

    def test_raw_bypass(self):
        self.b = Bank(4000, 64)
        self.cc(72, 127)
        self.assertFalse(len(self.b.history))
        self.assertIn('Raw mode', self.b.live_notice)
