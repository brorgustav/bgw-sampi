import curses
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import numpy as np

from bank import Bank
import samples
import storage
from terminal_ui import Controls, draw_trim


class LiveTrim(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 32)
        self.b.record()
        self.b.capture(np.arange(1, 9, dtype=np.int16), 1)
        self.b.release()
        self.ui = Controls(self.b, None)

    def render(self, n):
        out = np.empty(n, dtype=np.int16)
        self.b.render(out, 1)
        return out.tolist()

    def cc(self, control, value):
        self.b.midi(SimpleNamespace(type='control_change', control=control, value=value))

    def test_relative_trim_scales_across_strip_editor_and_lcd(self):
        import grid_keys
        import lcd_menu
        for n, step in ((8,1),(4800,48),(480000,4800)):
            with self.subTest(length=n):
                b = Bank(n,32,48000)
                b.lengths[0] = n
                c = Controls(b,None)
                menu = lcd_menu.Menu(b,None,None)
                b.strip_index = grid_keys.control_items(b).index('trim_start')
                grid_keys.adjust_strip(c,1)
                menu.adjust('trim_end',-1)
                self.assertEqual(b.bounds(0),(step,n-step))
                menu.adjust('trim_start',-1)
                b.strip_index = grid_keys.control_items(b).index('trim_end')
                grid_keys.adjust_strip(c,1)
                self.assertEqual(b.bounds(0),(0,n))
                grid_keys.adjust_strip(c,-1,fine=True)
                self.assertEqual(b.bounds(0),(0,n-1))
                c.clip.zoom = 2
                c.trim_edge = 0
                c.clip.key(c,curses.KEY_RIGHT)
                self.assertEqual(b.bounds(0)[0],max(1,step//2))

    def test_automatic_trim_only_at_finish_and_replay(self):
        b = self.b = Bank(512, 64, 1000, preroll_ms=0, trim_db=-30)
        b.pads[0] = samples.Pad()  # Compare the source frames at each trim point.
        tone = list(range(2000, 2020))
        for leading in [47, 13, 61]:
            raw = np.array([0]*leading + tone + [0]*40, dtype='i2')
            b.record()
            for chunk in np.array_split(raw, 7):
                b.capture(chunk, 1)
                self.assertEqual(b.trim(0, 'trim_start', 4), 'Choose a finished sample')
                b.trigger(0)
                self.assertEqual(self.render(3), [0]*3)
            self.assertEqual(b.audio[0, :len(raw)].tolist(), raw.tolist())
            b.release()
            clip = [0]*3 + tone + [0]*20
            self.assertEqual(b.audio[0].tolist(), clip)
            for n in (1, 5, 13, 32, 54):
                b.trigger(0)
                self.render(n)
                b.midi(SimpleNamespace(type='note_on', note=48, velocity=127))
                self.assertEqual(self.render(44), clip + [0])
            b.trim(0, 'trim_start', 5)
            b.trigger(0)
            self.assertEqual(self.render(4), tone[2:6])
        self.assertTrue(b.restore(raw=True))
        self.assertEqual(b.audio[0, :len(raw)].tolist(), raw.tolist())

    def test_follow_midi_inside_and_outside_trim(self):
        b = self.b
        b.record(1)
        b.capture(np.arange(21, 29, dtype='i2'), 1)
        b.release()
        self.assertEqual(self.ui.selected, 1)
        self.ui.press('1')
        self.ui.press('z')
        self.ui.press('.')
        def note(n):
            b.midi(SimpleNamespace(type='note_on', note=48+n, velocity=100), 'port:keys')
        note(0)
        self.assertEqual(self.render(2), [2, 3])
        note(0)
        self.assertEqual(self.render(8), [2, 3, 4, 5, 6, 7, 8, 0])
        note(1)
        self.assertEqual(self.ui.mode, 'trim')
        self.assertEqual(self.ui.selected, 1)
        self.assertEqual(b.control_slot, 1)
        self.ui.press('.')
        self.ui.press('.')
        self.ui.press('p')
        self.assertEqual(self.render(2), [23, 24])
        note(2)  # No clip on this MIDI note.
        self.assertEqual(self.ui.selected, 1)
        note(0)
        self.assertEqual(self.ui.selected, 0)
        self.assertEqual(b.bounds(0), (1, 8))
        self.assertEqual(b.bounds(1), (2, 8))
        self.ui.press(chr(27))
        note(1)
        self.assertEqual(self.ui.selected, 1)

    def test_calculator_keys_keep_trim_open(self):
        self.ui.press('j')
        self.ui.press('z')
        self.ui.press('.')
        self.ui.press('1')
        self.assertEqual(self.render(2), [2, 3])
        self.ui.press('1')
        self.assertEqual(self.render(2), [2, 3])
        self.ui.press('0')
        self.assertEqual(self.ui.selected, 9)
        self.ui.press(curses.KEY_F1)
        self.assertEqual(self.ui.selected, 0)
        self.assertEqual(self.b.bounds(0), (1, 8))
        self.ui.press(chr(127))
        self.assertEqual(self.b.bounds(0), (0, 8))
        self.assertEqual(self.ui.mode, 'trim')

    def test_replay_every_offset(self):
        for start in range(8):
            self.b.trim(0, 'trim_start', start)
            for offset in range(1, 10):
                self.ui.press('p')
                self.render(offset)
                self.b.midi(SimpleNamespace(type='note_on', note=48, velocity=100))
                self.assertEqual(self.render(9), list(range(start+1, 9)) + [0]*(start+1))

    def test_sync_replay_isolated_then_rejoins_grid(self):
        self.b.set_sync(True)
        self.b.toggle_loop(0)
        self.assertEqual(self.render(3), [1, 2, 3])
        self.ui.press('p')
        self.assertEqual(self.render(16), list(range(1, 9)) + [0]*5 + [1, 2, 3])

    def test_synced_preview_extends_without_doubling(self):
        b = self.b
        b.trim(0, 'trim_end', 4)
        b.set_sync(True)
        b.toggle_loop(0)
        self.assertEqual(self.render(5), [1, 2, 3, 4, 1])
        b.preview(0)
        self.assertEqual(self.render(2), [1, 2])
        b.trim(0)
        self.assertEqual(self.render(10), [3, 4, 5, 6, 7, 8, 0, 0, 0, 1])

    def test_live_loop_and_reset(self):
        for key in ('z', '.', '.', curses.KEY_DOWN, ',', 'l'):
            self.ui.press(key)
        self.assertEqual(self.render(7), [3, 4, 5, 6, 7, 3, 4])
        self.ui.press(',')
        # This whole loop fits in an edge preview. Hear it once from the
        # new cut, then rejoin the still-running loop at its original phase.
        self.assertEqual(self.render(4), [3, 4, 5, 6])
        self.assertEqual(self.render(4), [5, 6, 3, 4])
        self.ui.press('p')
        self.assertEqual(self.render(1), [3])
        self.ui.press('0')
        self.assertEqual(self.render(2), [1, 2])
        self.assertTrue(self.b.looping[0])
        self.ui.press('s')
        self.assertEqual(self.render(2), [0, 0])
        draw_trim(lambda *args: None, self.ui)
        self.ui.press('z')
        self.assertEqual(self.ui.mode, '')

    def test_midi_chromatic_and_clamps(self):
        self.cc(82, 36)
        self.cc(83, 91)
        self.assertEqual(self.b.bounds(0), (2, 6))
        self.b.chromatic = 0
        self.b.midi(SimpleNamespace(type='note_on', note=60, velocity=127))
        self.assertEqual(self.render(2), [3, 4])
        self.cc(82, 127)
        self.assertEqual(self.render(3), [6, 0, 0])
        self.cc(83, 0)
        self.assertEqual(self.b.bounds(0), (5, 6))
        self.cc(77, 8)
        self.cc(82, 0)
        self.assertEqual(self.b.bounds(0), (0, 6))
        self.b.key_mode(False)
        self.cc(77, 8)
        self.cc(82, 127)
        self.assertEqual(self.b.control_slot, 1)
        self.assertEqual(self.b.bounds(0), (0, 6))

    def test_save_export_record_undo(self):
        b = self.b
        self.cc(82, 36)
        self.cc(83, 91)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'test.zip'
            storage.save(b, 48000, path)
            b.trim(0)
            storage.load(b, 48000, path)
            self.assertEqual(b.bounds(0), (2, 6))
            wav = Path(tmp)/'test.wav'
            samples.export_wav(b, 0, wav)
            self.assertEqual(samples.read_wav(wav, 48000, 128).tolist(), [3, 4, 5, 6])
        b.record()
        b.capture(np.array([50], dtype=np.int16), 1)
        b.release()
        self.assertEqual(b.bounds(0), (0, 1))
        b.restore()
        self.assertEqual(b.bounds(0), (2, 6))
        b.trim(0)
        b.trigger(0)
        self.assertEqual(self.render(8), list(range(1, 9)))
