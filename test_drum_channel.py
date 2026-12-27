import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from bank import Bank
from terminal_ui import Controls, draw


class DrumChannel(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64, 16)

    def note(self, channel, note, velocity=100):
        self.b.midi(SimpleNamespace(type='note_on', channel=channel-1,
                                    note=note, velocity=velocity))

    def test_interleaved_channels(self):
        with patch.object(self.b, 'trigger') as play:
            for channel in (1, 9, 10, 11, 16):
                first = 48
                for slot in range(16):
                    self.note(channel, first+slot)
                    play.assert_called_with(slot, 100, ('MIDI',channel-1,first+slot))
            self.note(10, 36)
            self.note(10, 35)
            self.note(1, 36)
            self.assertEqual(play.call_count, 80)
        with patch.object(self.b, 'toggle_loop') as loop:
            self.note(10, 64)
            loop.assert_called_once_with(0)

    def test_record_and_release(self):
        self.b.midi(SimpleNamespace(type='control_change', channel=9, control=64, value=127))
        self.note(10, 48)
        self.assertEqual(self.b.target, 0)
        self.note(1, 48, 0)
        self.assertTrue(self.b.recording)
        self.note(10, 48, 0)
        self.assertFalse(self.b.recording)

    def test_custom_map_and_chromatic(self):
        self.b.mapping['play'] = 24
        self.assertEqual(self.b.first_play_note(9), 24)
        self.b.mapping.update(play=48, loop=32)
        self.assertEqual(self.b.first_play_note(9), 48)
        self.b.chromatic = 0
        self.b.lengths[0] = 8
        self.note(10, 60)
        self.assertEqual(self.b.voices[('MIDI',9,60)][2], 1)

    def test_grid_follows_last_note(self):
        self.b.readonly = True
        controls = Controls(self.b, SimpleNamespace(level=50))
        win = MagicMock()
        win.getmaxyx.return_value = (16,80)
        for channel, first in [(10,48),(1,48)]:
            self.note(channel, first)
            win.addnstr.reset_mock()
            draw(win, controls, 48000, (0,0), None, False)
            rows = [c.args[2] for c in win.addnstr.call_args_list]
            self.assertTrue(any(f'ch{channel} {first} play' in row for row in rows))
