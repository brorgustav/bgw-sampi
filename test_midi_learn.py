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

    def test_find_active_cc_is_read_only_until_learn(self):
        with patch.object(self.bank, 'play') as play:
            win = self.menu(cc(90, 112), ord('f'), 27)
            play.assert_not_called()
        lines = [call.args[2] for call in win.addnstr.call_args_list]
        self.assertIn('CC 90=112  Strip left', lines)
        self.assertIn('Ch 1  USB', lines)
        self.assertTrue(any(c.args[2].startswith('> CC 90') and c.args[4] & curses.A_REVERSE
                            for c in win.addnstr.call_args_list))
        self.assertFalse((audio_settings.ROOT / 'midi.json').exists())
        self.menu(cc(90), ord('F'), ord('l'), cc(59), 10)
        self.assertEqual(self.bank.mapping['strip_left'], 59)

    def test_adjust_cancel_and_save_without_enter(self):
        right, left = curses.KEY_RIGHT, curses.KEY_LEFT
        before = self.bank.mapping['play']
        self.menu(right, right, ord('-'), left, left)
        self.assertEqual(self.bank.mapping['play'], before)
        self.menu(right, right, ord('-'), right, right, ord('-'), ord('-'), right)
        self.assertEqual(self.bank.mapping['play'], before - 1)
        self.assertEqual(midi_settings.load()['play'], before - 1)

    def test_learn_and_save_without_letter_keys(self):
        right, down = curses.KEY_RIGHT, curses.KEY_DOWN
        self.menu(right, down, right, note(46), right, down, down, right)
        self.assertEqual(self.bank.mapping['play'], 46)

    def test_find_ignores_disabled_layer_buttons_and_preserves_cc_assignments(self):
        number = self.bank.mapping['layer_b']
        win = self.menu(cc(number), ord('f'), 10)
        lines = [call.args[2] for call in win.addnstr.call_args_list]
        self.assertIn(f'CC {number}=127  Per-pad A/B off', lines)
        self.assertEqual(midi_settings.load()['layer_b'], number)
        self.bank = Bank(64, 16, pad_ab=True)
        win = self.menu(cc(number), ord('f'), 27)
        self.assertTrue(any(f'> CC {number}' in c.args[2] and 'Layer B' in c.args[2]
                            for c in win.addnstr.call_args_list))

    def test_activity_note_ranges_and_ignored_releases(self):
        b = self.bank
        with midi_settings.Editor(b) as editor:
            b.midi(note(53, 87))
            b.midi(note(48, 0))
            self.assertEqual(editor.activity(b.mapping)[:2], ('play', 'Note 53 v87  Pad 06'))
            b.midi(note(79))
            self.assertEqual(editor.activity(b.mapping)[:2], ('loop', 'Note 79 v100  Loop 16'))
            b.midi(note(25))
            self.assertIsNone(editor.activity(b.mapping)[0])
            self.assertEqual(editor.activity(dict(b.mapping, play=25))[0], 'play')
            b.chromatic = 2
            self.assertEqual(editor.activity(b.mapping)[:2], ('root', 'Note 25 v100  Key -35'))
        self.assertFalse(b.voices)

    def test_find_from_back_and_unmapped_control(self):
        win = self.menu(curses.KEY_UP, cc(59), ord('f'), cc(90), ord('F'), 27)
        lines = [call.args[2] for call in win.addnstr.call_args_list]
        self.assertIn('CC 59=127  Unmapped', lines)
        self.assertIn('No matching assignment', lines)
        self.assertTrue(any(s.startswith('> CC 90') for s in lines))

    def test_device_assignment_respects_channel_and_global_map(self):
        b = self.bank
        b.device_maps = True
        profile = dict(mapping=dict(b.mapping, strip_right=59),
                       alias='Pads', role='Controls only', channel=2)
        with midi_settings.Editor(b) as editor:
            event = cc(59)
            event.channel = 0
            b.midi(event, 'USB', profile)
            self.assertIsNone(editor.latest)
            event.channel = 1
            b.midi(event, 'USB', profile)
            self.assertEqual(editor.activity(b.mapping),
                             ('strip_right', 'CC 59=127  Strip right', 'Device map  Ch 2  Pads'))
        self.assertEqual(b.mapping['strip_right'], 91)

    def test_find_and_learn_sequencer_undo_does_not_consume_history(self):
        self.bank.seq.toggle_hit(self.bank, 0, 0)
        self.menu(cc(24), ord('f'), ord('l'), cc(59), 10)
        self.assertEqual(midi_settings.load()['seq_undo'], 59)
        self.bank.midi(cc(24))
        self.assertTrue(self.bank.seq.bars[0][0])
        self.bank.midi(cc(59))
        self.assertFalse(self.bank.seq.bars[0][0])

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
        self.menu(*([curses.KEY_DOWN]*5), ord('L'), note(36), cc(58), 10)
        self.assertEqual(midi_settings.load()['input_gain'], 58)
        self.bank.midi(cc(58, 127), 'BLE')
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
