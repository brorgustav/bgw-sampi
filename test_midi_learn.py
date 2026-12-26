import curses
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import audio_settings
from bank import Bank
import midi_settings
from terminal_ui import configure


def note(number, velocity=100):
    return SimpleNamespace(type='note_on', note=number, velocity=velocity, channel=0)


def cc(number, value=127):
    return SimpleNamespace(type='control_change', control=number, value=value)


class MidiLearn(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = patch.object(audio_settings, 'ROOT', Path(tmp.name))
        root.start()
        self.addCleanup(root.stop)
        self.bank = Bank(64, 16)
        self.controls = MagicMock()

    def menu(self, *events):
        win = MagicMock()
        win.getmaxyx.return_value = (16, 60)

        def keys():
            for event in events:
                if isinstance(event, int):
                    yield event
                else:
                    self.bank.midi(event, 'USB')
                    yield -1

        win.getch.side_effect = keys()
        configure(win, 'midi', self.bank, self.controls)
        self.assertIsNone(self.bank.midi_editor)
        return win

    def test_learn_and_trigger(self):
        with patch.object(self.bank, 'play') as play:
            self.menu(ord('l'), cc(64), note(48, 0), note(36), note(48), 10)
            play.assert_not_called()
            self.assertFalse(self.bank.pedal)
            self.bank.midi(note(36), 'BLE')
            play.assert_called_once_with(0)
        self.assertEqual(midi_settings.load()['play'], 36)
        self.menu(ord('d'), 10)
        self.assertEqual(midi_settings.load(), midi_settings.DEFAULTS)

    def test_replace_strip_cc(self):
        keys = [curses.KEY_DOWN]*2 + [ord('L'), cc(90)]
        self.menu(*keys, 27, 10)
        self.assertEqual(self.bank.mapping, midi_settings.DEFAULTS)
        self.menu(*keys, 10, 10)
        saved = midi_settings.load()
        self.assertEqual((saved['pedal'], saved['strip_left']), (90, 64))

    def test_pedal_and_loop(self):
        self.menu(curses.KEY_DOWN, ord('L'), note(80), curses.KEY_DOWN,
                  ord('L'), note(50), cc(123), cc(66), 10)
        self.assertEqual(self.bank.mapping['loop'], 80)
        self.assertEqual(self.bank.mapping['pedal'], 66)
        self.bank.midi(cc(66))
        self.bank.midi(note(48))
        self.assertEqual(self.bank.target, 0)

    def test_cancel_does_not_save_or_trigger(self):
        self.menu(ord('L'), note(36), cc(64), note(48), 27)
        self.assertFalse(self.bank.recording)
        self.assertFalse(self.bank.pedal)
        self.assertEqual(self.bank.mapping, midi_settings.DEFAULTS)
        self.assertFalse((audio_settings.ROOT / 'midi.json').exists())

    def test_invalid_ranges(self):
        win = self.menu(ord('L'), note(113), ord('L'), note(60), 10, 27)
        lines = [call.args[2] for call in win.addnstr.call_args_list]
        self.assertTrue(any('112' in line for line in lines))
        self.assertTrue(any('overlap' in line for line in lines))
        self.assertEqual(self.bank.mapping, midi_settings.DEFAULTS)

    def test_learn_live_gain(self):
        self.menu(*([curses.KEY_DOWN]*5), ord('L'), note(36), cc(38), 10)
        self.assertEqual(midi_settings.load()['input_gain'], 38)
        self.bank.midi(cc(38, 127), 'BLE')
        self.assertEqual(self.bank.input_gain, 400)

    def test_held_pedal_blocks_menu(self):
        self.bank.midi(cc(64))
        self.menu()
        self.controls.say.assert_called_once()
        self.bank.midi(cc(64, 0))
        self.assertFalse(self.bank.pedal)

    def test_save_failure_keeps_mapping(self):
        with patch('audio_settings.save', side_effect=OSError('disk full')):
            self.menu(ord('L'), note(36), 10, 27)
        self.assertEqual(self.bank.mapping, midi_settings.DEFAULTS)
