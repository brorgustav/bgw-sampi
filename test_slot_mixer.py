import curses
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
from bank import Bank
from samples import Pad
import rgb_matrix
import storage
from terminal_ui import Controls


class SlotMixer(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64, 16, 1000, pad_ab=True)
        self.b.pads[:2] = [Pad(), Pad()]  # Compare exact mixer samples.
        self.b.audio[0] = np.arange(64) + 100
        self.b.audio[1] = 1000
        self.b.positions[:2] = self.b.lengths[:2] = [64,64]

    def cc(self, key, value):
        self.b.midi(SimpleNamespace(type='control_change', control=key, value=value))

    def render(self):
        data = np.empty((4,2), dtype=np.int16)
        self.b.render(data, 2)
        return data

    def test_solo_mute_loop_timing(self):
        self.b.cc_mode = 'value'
        self.b.toggle_loop(0)
        self.b.toggle_loop(1)
        self.cc(77, 0)
        self.cc(95, 127)
        self.assertEqual(self.render()[0].tolist(), [100,100])
        self.cc(94, 64)
        self.assertFalse(self.render().any())
        self.cc(77, 8)
        self.cc(95, 127)
        self.assertEqual(self.render()[0,0], 1000)
        self.cc(77, 0)
        self.cc(94, 1)
        self.assertEqual(self.render()[0,0], 1112)
        self.assertEqual(self.b.version, 0)

    def test_chromatic_and_rgb(self):
        self.b.cc_mode = 'value'
        self.b.chromatic = 0
        self.cc(94, 127)
        self.b.midi(SimpleNamespace(type='note_on', note=60, channel=0, velocity=127))
        self.assertFalse(self.render().any())
        self.assertEqual(rgb_matrix.draw(self.b, 0)[0][57], 0xff5000)
        self.cc(94, 0)
        self.assertEqual(self.render()[0,0], 104)

    def test_headless_selection_and_storage(self):
        from samples import put
        from sound_layers import B_OFFSET
        self.b.play(0)
        self.cc(77, 8)
        for key in (79,78,80,81,23,94,95):
            self.cc(key, 127)
        self.assertEqual(self.b.pads[0].pan, 0)
        self.cc(51, 127)
        self.assertEqual(self.b.edit_slot, 1 + B_OFFSET)
        put(self.b, self.b.edit_slot, np.full(64, 500, 'i2'), Pad(), 75)
        self.cc(79, 0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'pads.zip'
            storage.save(self.b, 1000, path)
            storage.load(self.b, 1000, path)
        self.assertEqual(self.b.levels[1], 150)
        p = self.b.pads[1]
        self.assertEqual((p.pan,p.attack,p.release,p.velocity), (100,5000,5000,True))
        # Mute and solo belong to the numbered pad and persist in a project.
        self.assertEqual((self.b.mute, self.b.solo), ({1}, {1}))
        self.assertEqual((self.b.pads[B_OFFSET+1].pan, self.b.levels[B_OFFSET+1]), (-100, 75))
        self.assertFalse(self.b.audible(B_OFFSET+1))
        self.assertEqual(self.b.control_slot, 0)

    def test_ui_and_cc(self):
        c = Controls(self.b, SimpleNamespace(level=50))
        c.press(':')
        c.press('\t')
        c.press(curses.KEY_RIGHT)
        self.assertEqual(c.selected, 0)
        self.assertEqual(self.b.levels[0], 101)
        self.cc(77, 127)
        self.assertEqual(c.selected, 15)
        c.press(curses.KEY_RIGHT)
        self.assertEqual(self.b.levels[15], 101)
        self.cc(94, 127)
        self.cc(95, 127)
        c.press('z')
        self.assertFalse(self.b.mute or self.b.solo)
        self.cc(79, 64)
        self.assertEqual(self.b.pads[15].pan, 0)
