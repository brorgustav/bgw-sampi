import curses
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
        for i in (1, 0):  # Leave the first clip active for editing.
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

    def test_join_uses_pinned_markers_and_leaves_playheads_alone(self):
        from dataclasses import replace
        b = self.b
        b.pads[0] = replace(b.pads[0], loop_start=2, loop_end=10)
        before = (b.version, b.trigger_count, b.positions.copy(), b.looping.copy())
        self.c.press('j')
        self.assertEqual(self.audio(9), [7, 8, 9, 10, 3, 4, 5, 6, 0])
        self.assertEqual((b.version, b.trigger_count, b.positions, b.looping), before)
        b.toggle_loop(0)
        self.c.press('J')
        self.c.press('s')
        self.assertIsNone(b.library_preview)
        self.assertTrue(b.looping[0])
        self.c.press('j')
        self.c.press(chr(27))
        self.assertIsNone(b.library_preview)
        self.assertTrue(b.looping[0])

    def test_join_matches_pitched_crossfaded_loop(self):
        from dataclasses import replace
        b = self.b
        b.pads[0] = replace(b.pads[0], pitch=-12, crossfade=100, loop_start=4, loop_end=8)
        self.c.press('j')
        preview = self.audio(8)
        b.toggle_loop(0)
        self.audio(4)
        self.assertEqual(self.audio(8), preview)

    def test_join_never_stops_newer_preview_or_touches_empty_pads(self):
        b = self.b
        self.c.press('j')
        audio = np.arange(6, dtype=np.int16)
        b.start_preview(audio)
        self.c.press(chr(27))
        self.assertIs(b.library_preview, audio)
        b.stop()
        self.assertIsNone(b.library_preview)
        self.c.select(3)
        self.c.press('z')
        self.c.press('j')
        self.assertIn('finished sample', self.c.notice)
        self.assertIsNone(b.library_preview)

    def test_separate_trim_loop_and_cursor_rows(self):
        b = self.b
        b.pin_loop(0)
        b.play(0)
        cells = {}
        self.c.clip.draw(lambda y, x, text, *a: cells.update({(y, x): text}), self.c)
        self.assertEqual([cells[y, 2] for y in (2, 5, 8)], ['S', '|', '['])
        self.assertIn('E', cells.values())
        self.assertIn(']', cells.values())

    def test_panel_join_and_cancel(self):
        from test_standalone import fixture
        from panel_view import compact, snapshot
        import time
        p = fixture()
        self.addCleanup(p.close)
        p.action('Wave editor')
        p.wave_index = p.editor_items.index('Hear join')
        p.navigate('X')
        p.poll()
        self.assertEqual(len(p.b.library_preview), p.b.sample_rate // 2)
        self.assertIn('X play  Y stop', compact(snapshot(p, time.monotonic()), p.display))
        p.navigate('Y')
        self.assertIsNone(p.b.library_preview)
        p.navigate('X')
        p.navigate('A')
        self.assertIsNone(p.b.library_preview)

    def test_lock(self):
        self.c.press('t')
        self.b.trigger(1)
        self.assertEqual(self.b.control_slot, 1)
        self.b.midi(SimpleNamespace(type='control_change', control=82, value=127))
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
        win.getch.side_effect = [9, 9, curses.KEY_DOWN, curses.KEY_DOWN, 10, 21, ord('1'),ord('2'),10,ord('z')]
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

    def test_take_mode_threshold(self):
        b = self.b
        for n, mode in ((16, 'gate'), (15, 'one-shot')):
            b.record()
            b.capture(np.ones(n, 'i2'), 1)
            b.release()
            self.assertEqual(b.pads[0].mode, mode)
        b.gate_ms = 0
        b.record()
        b.capture(np.ones(32, 'i2'), 1)
        b.release()
        self.assertEqual(b.pads[0].mode, 'one-shot')

    def test_take_mode_after_trim(self):
        b = Bank(2048, 64, 1000, preroll_ms=0)
        b.record()
        b.capture(np.pad(np.full(200, 4000, 'i2'), (600, 600)), 1)
        b.release()
        self.assertLess(b.lengths[0], 1000)
        self.assertEqual(b.pads[0].mode, 'one-shot')

    def test_slot_tuning(self):
        from samples import edit
        edit(self.b, 0, 'settings', dict(pitch=11, fine=100))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'a.zip'
            storage.save(self.b, 48000, path)
            storage.load(self.b, 48000, path)
        self.b.play(0)
        self.assertEqual(self.audio(9), [1,3,5,7,9,11,13,15,0])
        self.b.play(1)
        self.assertEqual(self.audio(3), [1,2,3])

    def test_tuned_loops(self):
        from samples import edit
        edit(self.b, 0, 'settings', dict(pitch=12))
        for sync in (False, True):
            self.b.sync = sync
            self.b.toggle_loop(0)
            self.assertEqual(self.audio(5)+self.audio(11), [1,3,5,7,9,11,13,15]*2)
            self.b.toggle_loop(0)
