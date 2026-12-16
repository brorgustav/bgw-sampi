import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from bank import Bank
import clip_editor
from terminal_ui import Controls
import storage


class Clips(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 64)
        self.b.sample_rate = 16
        for i in (0, 1):
            self.b.record(i)
            self.b.capture(np.arange(1, 17, dtype='i2'), 1)
            self.b.release()
        self.c = Controls(self.b, None)
        self.c.press('z')

    def audio(self, n):
        out = np.empty(n, 'i2')
        self.b.render(out, 1)
        return out.tolist()

    def test_pinned_loop(self):
        b = self.b
        b.trim(0, 'trim_start', 2)
        b.trim(0, 'trim_end', 5)
        self.c.press('b')
        b.trim(0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'a.zip'
            storage.save(b, 48000, path)
            storage.load(b, 48000, path)
        self.assertEqual(b.bounds(0), (0,16))
        self.assertEqual(b.loop_bounds(0), (2,5))
        for sync in (False, True):
            b.set_sync(sync)
            b.toggle_loop(0)
            self.assertEqual(self.audio(7), [3,4,5,3,4,5,3])
            b.stop()
        b.edit(0, 'reverse')
        self.assertEqual(b.loop_bounds(0), (11,14))

    def test_audition_and_undo(self):
        for key in '..[':
            self.c.press(key)
        self.assertEqual(self.audio(5), [3,4,5,6,0])
        self.c.press(']')
        self.assertEqual(self.audio(5), [13,14,15,16,0])
        self.c.press('i')
        self.assertEqual(self.audio(2), [1,2])
        self.c.press('p')
        self.assertEqual(self.audio(2), [3,4])
        self.c.press('u')
        self.assertEqual(self.b.bounds(0), (1,16))

    def test_lock(self):
        self.c.press('t')
        self.c.select(1)
        self.b.midi(SimpleNamespace(type='control_change', control=17, value=127))
        self.assertEqual(self.b.bounds(0), (15,16))
        self.assertEqual(self.b.bounds(1), (0,16))
        self.c.press('z')
        self.assertIsNone(self.b.trim_lock)

    def test_snap(self):
        self.assertEqual(clip_editor.snap(np.array([-5,-2,3,4]), 1, 0, 3), 2)

    def test_pitch_tab_and_waveform_roundtrip(self):
        from unittest.mock import MagicMock
        from sampler_menu import edit_menu
        win = MagicMock()
        win.getmaxyx.return_value = (24, 80)
        win.getch.side_effect = [9, 9, 10, 21, ord('1'),ord('2'),10,ord('z')]
        self.assertEqual(edit_menu(win, self.c), 'waveform')
        self.assertEqual(self.b.pads[0].transpose, 12)
        self.assertEqual(self.c.press(chr(9)), 'sample')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'a.zip'
            storage.save(self.b, 48000, path)
            storage.load(self.b, 48000, path)
        self.b.chromatic = 0
        self.b.midi(SimpleNamespace(type='note_on', note=60, velocity=127))
        self.assertEqual(self.audio(3), [1,3,5])
