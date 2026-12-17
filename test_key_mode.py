import curses
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bank import Bank
import midi_settings
from terminal_ui import Controls


class KeyMode(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64, 16)
        self.ui = Controls(self.b, None)
        for i in range(3):
            self.b.audio[i, :16] = (i+1)*100
            self.b.positions[i] = self.b.lengths[i] = 16

    def note(self, source, note, velocity=127):
        self.b.midi(SimpleNamespace(type='note_on', channel=0, note=note, velocity=velocity), source)

    def cc(self, source, cc, value):
        self.b.midi(SimpleNamespace(type='control_change', control=cc, value=value), source)

    def test_terminal_uses_last_midi_pad_without_moving_cursor(self):
        self.note('BLE', 49)
        self.b.stop()
        self.ui.press('c')
        self.assertEqual(self.ui.selected, 0)
        self.assertEqual(self.b.key_source, 'BLE')
        self.note('USB', 48)
        self.note('BLE', 48)
        self.assertEqual(self.b.voices['BLE', 0, 48][:3], (1, 0., .5))
        out = bytearray(8)
        self.b.render(out, 1)
        self.assertEqual(list(memoryview(out).cast('h')), [300]*4)
        self.ui.press('c')
        self.assertFalse(self.b.voices)
        self.assertEqual(self.b.positions[0], 4)

    def test_terminal_selection_first_note_and_disconnect(self):
        self.note('USB', 48)
        self.ui.press(curses.KEY_RIGHT)
        self.ui.press('c')
        self.assertIsNone(self.b.key_source)
        self.note('USB', 48, 0)
        self.note('BLE', 60)
        self.assertEqual(self.b.voices['BLE', 0, 60][0], 1)
        self.note('USB', 66)
        self.b.disconnect('BLE')
        self.assertIsNone(self.b.chromatic)
        self.assertFalse(self.b.voices)
        self.assertTrue(self.b.looping[2])

    def test_cc_sender_owns_keys_and_other_port_cannot_steal(self):
        self.b.cc_mode = 'value'
        self.cc('USB', 16, 16)
        self.cc('BLE', 21, 127)
        self.note('USB', 49)
        self.cc('USB', 21, 127)
        self.cc('USB', 21, 0)
        self.cc('BLE', 21, 127)
        self.note('BLE', 72)
        self.assertEqual(self.b.voices['BLE', 0, 72][:3], (2, 0., 2.))
        self.cc('BLE', 21, 0)
        self.assertFalse(self.b.voices)
        self.note('BLE', 48)
        self.assertEqual(self.b.positions[0], 0)

    def test_empty_selection_does_not_capture_input(self):
        self.cc('BLE', 16, 127)
        self.ui.press('c')
        self.assertIsNone(self.b.chromatic)
        self.assertIn('finished sample', self.ui.notice)

    def test_migration_respects_previously_assigned_cc(self):
        old = dict(midi_settings.DEFAULTS, pedal=21)
        del old['key_mode']
        with patch('audio_settings.read', return_value=json.dumps(old)):
            mapping = midi_settings.load()
        self.assertEqual(mapping['pedal'], 21)
        self.assertNotEqual(mapping['key_mode'], 21)
