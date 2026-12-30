from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import interface

import numpy as np
from bank import Bank
import grid_keys
import preferences
import rgb_matrix as rgb
import samples
import storage
from terminal_ui import Controls


class Workflow(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 16)
        self.b.sample_rate = 1000
        self.c = Controls(self.b, SimpleNamespace(level=60))
        samples.put(self.b, 0, np.arange(16, dtype=np.int16)*100, samples.Pad(choke=1), 100)

    def test_strip_and_copy(self):
        b, c = self.b, self.c
        c.ssh = False
        for key in grid_keys.STRIP:
            self.assertTrue(grid_keys.strip_text(c))
            grid_keys.move_strip(c, 1, 0)
        values = dict(preferences.defaults(), strip_level=0, strip_monitor=1)
        b.strip = grid_keys.strip_order(values)
        self.assertFalse(set(b.strip).intersection(grid_keys.GENERAL_SETTINGS))
        c.press(chr(25))
        c.press('2')
        c.press(chr(16))
        self.assertEqual(b.pads[1].choke, 1)
        self.assertEqual(b.lengths[1], 16)
        from input_router import Inputs
        b.inputs = Inputs(b, 16, 'Mic', None, None)
        grid_keys.adjust_strip(c, 1, fine=True, key='monitor')
        self.assertEqual(b.inputs.level, 1)
        grid_keys.adjust_strip(c, -1, fine=True, key='monitor')
        self.assertEqual(b.inputs.level, 0)
        b.confirm_paste = True
        samples.edit(b, 1, 'settings', {'choke': 2})
        c.press(chr(1))
        self.assertEqual(c.mode, 'paste')
        c.press(chr(10))
        self.assertEqual(b.pads[1].choke, 2)
        grid_keys.adjust_strip(c, 1, fine=True, key='input_gain')
        self.assertEqual(b.input_gain, 101)

    def test_ssh_pad_clipboard_is_menu_only_including_empty_destinations(self):
        b = self.b
        with patch('local_hid.via_ssh', return_value=True):
            c = Controls(b, None)
        def menu(action):
            c.menu.choose(c, interface.ROOT.index('Pad'))
            self.assertTrue(c.menu.open)
            c.menu.row = c.menu.entries().index(('Copy and history', 'Copy and history'))
            c.press(chr(10))
            c.menu.row = next(i for i, (_, key) in enumerate(c.menu.entries()) if key == action)
            c.press(chr(10))
            self.assertFalse(c.menu.open)

        c.letters['x'] = 'Copy pad'
        c.shortcuts['2'] = 'Copy pad'
        for key in (chr(25), 'x', '2'):
            c.press(key)
            self.assertIsNone(b.clipboard)
            self.assertIn('Tab > Sample', c.notice)
        menu(chr(25))
        self.assertEqual(b.clipboard[0], 0)
        c.select(1)
        c.calculator = True
        c.keymap['+'] = 'Paste pad'
        for key in (chr(16), chr(1), '+'):
            c.press(key)
            self.assertEqual(b.lengths[1], 0)
        c.calculator = False
        menu(chr(16))
        self.assertEqual((b.lengths[1], b.pads[1].choke), (16, 1))
        samples.edit(b, 1, 'settings', {'choke': 2})
        menu(chr(1))
        self.assertEqual((b.lengths[1], b.pads[1].choke), (16, 2))

    def test_resample_and_record_next(self):
        b,c = self.b,self.c
        b.trigger(0)
        c.press(chr(18))
        self.assertEqual(b.target, 1)
        b.capture(np.full(16, 30000, 'i2'), 1)
        b.bus.process = lambda buf: np.multiply(buf, 2, out=buf)
        b.render(bytearray(64), 2)
        c.press(chr(18))
        np.testing.assert_array_equal(b.audio[1,:16], b.audio[0,:16]*2)
        c.press(chr(14))
        self.assertEqual(b.target, 2)
        b.capture(np.full(16, 123, 'i2'), 1)
        c.press('r')
        self.assertEqual(b.lengths[2], 16)
        b.lengths[:] = [16]*16
        c.press(chr(18))
        self.assertIsNone(b.target)
        self.assertIn('No empty pads', c.notice)

    def test_choke_and_crossfade(self):
        b = self.b
        samples.put(b, 1, b.audio[0,:16], samples.Pad(choke=1, crossfade=4), 100)
        b.toggle_loop(0)
        b.trigger(1)
        self.assertFalse(b.looping[0])
        b.toggle_loop(1)
        out = np.empty(32, 'i2')
        b.render(out, 1)
        self.assertEqual(out[0], 750)
        self.assertEqual(out[15], out[16])
        np.testing.assert_array_equal(out[:16], out[16:])
        self.assertEqual(out[8], 800)
        b.stop()
        b.sync = True
        b.toggle_loop(1)
        b.render(out, 1)
        self.assertEqual(out[15], out[16])
        self.assertEqual(out[0], 750)

    def test_history_and_switch(self):
        b = self.b
        with TemporaryDirectory() as folder:
            a = b.project = Path(folder)/'a.zip'
            storage.save(b, 1000, a)
            for _ in range(6):
                b.change_level(0, 1)
                storage.save(b, 1000, a)
            self.assertEqual(len(storage.history(a)), 5)
            storage.save(Bank(128,16), 1000, a.with_name('b.zip'))
            storage.adjacent(b, 1000, 1)
            self.assertEqual(b.lengths[0], 0)
            storage.adjacent(b, 1000, -1)
            self.assertEqual(b.pads[0].choke, 1)
            storage.restore_copy(b, 1000, storage.history(a)[0])
            self.assertNotEqual(b.project, a)
            self.assertEqual(b.levels[0],105)

    def test_rgb_steps(self):
        b = self.b
        b.rgb_mode = rgb.MODES.index('sequencer')
        b.seq.bars[0][1][0] = object()
        b.seq.running, b.seq.step = True, 2
        pixels, _ = rgb.draw(b, 0)
        self.assertEqual((pixels[50], pixels[52]), (rgb.GREEN,rgb.CYAN))
