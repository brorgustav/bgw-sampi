import curses
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from bank import Bank
import grid_keys
from panel_tools import Tools
import samples
from sequencer import Sequencer
import storage
from terminal_ui import Controls, draw
from test_standalone import fixture
from test_ui_simplicity import Screen


class Groups(unittest.TestCase):
    def setUp(self):
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.c = self.p.controls = Controls(self.b, self.p.gain)
        self.win = self.c.win = Screen()

    def frame(self):
        draw(self.win, self.c, 12000, self.p.monitor, 'Long device name', False)
        return '\n'.join(self.win.rows)

    def test_store_recall_and_cancel_without_changing_pad_keys(self):
        c, b = self.c, self.b
        b.solo.add(0)
        c.press(':')
        c.press(chr(9))
        c.press('g')
        self.assertIn('Store or replace', self.frame())
        c.press('1')
        self.assertIn('1 Live', self.frame())
        version = b.version
        c.press('z')
        c.press('1')
        self.assertEqual((b.mute, b.solo), ({2}, {0}))
        self.assertEqual(b.version, version)
        c.press('g')
        c.press('g')
        c.press('2')
        self.assertIsNone(b.seq.mute_groups[1])
        c.press(chr(27))
        c.press('4')
        self.assertEqual(b.control_slot, 3)
        b.mute.clear()
        grid_keys.run(c, 'Recall mute group 1')
        self.assertEqual(b.mute, {2})

    def test_group_round_trip_and_old_banks(self):
        b = self.b
        b.solo.add(1)
        b.mute_group(3, store=True)
        b.mute.clear()
        b.solo.clear()
        b.mute_group(0, store=True)
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'song.zip'
            storage.save(b, b.sample_rate, path)
            storage.load(b, b.sample_rate, path)
            self.assertFalse(b.mute or b.solo)
            b.mute_group(3)
            self.assertEqual((b.mute, b.solo), ({2}, {1}))
            b.mute_group(0)
            self.assertFalse(b.mute or b.solo)
            self.assertEqual(b.saved_version, b.version)
        self.assertEqual(Sequencer.load(None)[0].mute_groups, [None] * 4)
        draft = dict(events=[], chain=[], edit=0, bpm=100, swing=0)
        for groups in ([None], [0]*4, [[[16], []]]*4, [[[], [True]]]*4):
            with self.assertRaises(ValueError):
                Sequencer.load(dict(draft, mute_groups=groups))

    def test_recall_changes_audio_without_retrigger(self):
        b = Bank(16, 8)
        samples.put(b, 0, np.arange(1, 9, dtype='i2'), samples.Pad(), 100)
        b.mute.add(0)
        b.mute_group(1, store=True)
        b.mute.clear()
        b.mute_group(2, store=True)
        b.toggle_loop(0)
        out = np.empty(2, dtype='i2')
        b.render(out, 1)
        self.assertEqual(out.tolist(), [1, 2])
        b.mute_group(1)
        b.render(out, 1)
        self.assertEqual(out.tolist(), [0, 0])
        b.mute_group(2)
        b.render(out, 1)
        self.assertEqual(out.tolist(), [5, 6])
        self.assertTrue(b.looping[0])

    def test_panel_confirm_and_readonly(self):
        tool = Tools(self.b, 'mute_groups')
        self.addCleanup(tool.close)
        tool.index = 4
        tool.key('B')
        self.assertEqual(tool.kind, 'confirm')
        self.assertIsNone(self.b.seq.mute_groups[0])
        tool.key('Y')
        self.assertIn('Stored', tool.key('B'))
        self.b.readonly = True
        self.b.mute.clear()
        self.b.mute_group(0)
        self.assertEqual(self.b.mute, {2})
        with self.assertRaises(ValueError):
            self.b.mute_group(0, store=True)

    def test_performance_toggle_preserves_previous_view_and_faults(self):
        self.c.view = 'detailed'
        self.c.press(chr(6))
        self.b.mute_group(0, store=True)
        view = self.frame()
        for label in ('LIVE', 'Ctrl+F return', 'MUTE', '1 Live'):
            self.assertIn(label, view)
        self.assertNotIn('Long device name', view)
        self.p.monitor.reconnecting = 'output'
        self.assertIn('Reconnecting', self.frame())
        self.c.press(chr(6))
        self.assertEqual(self.c.view, 'detailed')
