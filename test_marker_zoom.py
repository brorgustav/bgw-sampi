"""Wave editor, control strip and small display time-window regressions."""
import curses
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

import numpy as np
import grid_keys
import input_view
import panel_view
import waveform
from samples import Pad, put
from terminal_ui import Controls
from test_standalone import fixture


class TimeWindows(unittest.TestCase):
    def test_windows_include_the_anchor_and_hide_offscreen_ends(self):
        for columns in (16, 22, 52, 110):
            for n in (1, columns-1, columns, columns+1, 12000, 48000*300):
                for frame in (0, n//2, n-1):
                    last = waveform.zoom_limit(n, columns)
                    for zoom in (1, 2, last, last*2):
                        v = waveform.marker_window(n, columns, frame, zoom)
                        self.assertTrue(0 <= v.first <= frame < v.stop <= n)
                        self.assertTrue(0 <= v.column(frame, columns) < columns)
                        self.assertTrue(0 <= v.marker(frame) <= 100)
                        self.assertTrue(0 <= v.marker(frame+1,end=True) <= 100)
                        self.assertEqual(v.marker(v.first,end=True), -1)
                        self.assertEqual(v.marker(v.stop), -1)
                        self.assertLessEqual(v.marker(v.stop-.1), 100)
                        self.assertEqual(len(v.locator(13)), 13)
                        self.assertIn('=', v.locator(13))
                        if zoom >= last:
                            self.assertEqual(v.span, min(n, columns))

    def test_character_editor_hides_the_far_cut(self):
        for marks, sign in (((0,-1), '['), ((-1,100), ']')):
            view = panel_view.Screen('Waveform', 100, wave=(100,)*110,
                                     markers=(*marks,-1,-1,-1), editing=True)
            top, bottom = panel_view.compact(view, ('01 Loop start','12345678'))
            self.assertEqual(len(top), 16)
            self.assertIn(sign, top)
            self.assertNotIn('|', top)
            self.assertLessEqual(len(bottom), 16)
            self.assertTrue(bottom.endswith('12345678'))


class MarkerZoom(unittest.TestCase):
    def setUp(self):
        self.p = fixture()
        self.addCleanup(self.p.close)
        b = self.b = self.p.b
        self.c = self.p.controls = Controls(b, self.p.gain)
        b.sample_rate = 1000
        self.pcm = np.arange(22735, dtype=np.int16)
        pad = Pad(trim_start=12300, trim_end=20456, loop_start=15805, loop_end=16543)
        put(b, 0, self.pcm.copy(), pad, 100)
        b.select_slot(0)

    def tearDown(self):
        np.testing.assert_array_equal(self.b.audio[0, :len(self.pcm)], self.pcm)

    def frame(self):
        self.p.poll()
        return panel_view.snapshot(self.p, time.monotonic())

    def draw(self, w=80, h=20):
        rows = {}
        def line(y, x, text, *args):
            if y < h:
                rows.setdefault(y, []).append((x, text[:w-x-1]))
        self.c.clip.draw(line, self.c, w, h)
        return rows

    def test_terminal_frame_nudge_temporarily_overrides_manual_zoom(self):
        b, c = self.b, self.c
        c.press('z')
        c.press('+')
        c.press('+')
        c.press(curses.KEY_DOWN)
        c.press(',')
        self.assertEqual(b.bounds(0), (12300,20455))
        for w, h in ((25,8),(53,12),(90,20)):
            rows = self.draw(w,h)
            first, stop, width, *_ = c.clip.preview.window
            self.assertEqual(stop-first, min(w-3,52))
            self.assertEqual(width, stop-first)
            self.assertEqual(first+width//2, 20454)
            self.assertIn('1:1', rows[0][0][1])
            self.assertIn('=', rows[1][0][1])
            self.assertIn((2+width//2,'E'), rows[2])
        self.assertEqual(c.clip.zoom, 4)
        with patch('clip_editor.time.monotonic',return_value=b.trim_flash[1]+1):
            self.draw()
            first, stop, *_ = c.clip.preview.window
            self.assertEqual(stop-first, (len(self.pcm)+3)//4)
        c.press(',')
        c.press(curses.KEY_RIGHT)
        self.draw()
        self.assertIsNone(b.trim_flash)
        self.assertEqual(b.bounds(0)[1], 20454+round(len(self.pcm)/400))

    def test_fine_encoder_detail_and_follow_playhead(self):
        b,c = self.b, self.c
        c.press('z')
        c.press('+')
        c.press('a')
        b.midi(SimpleNamespace(type='control_change', channel=0,
                               control=b.mapping['fine_start'], value=1))
        self.draw()
        self.assertEqual(c.clip.preview.window[:2], (12275, 12327))
        self.assertEqual(b.bounds(0)[0], 12301)
        c.press('-')
        self.draw()
        self.assertEqual(c.clip.preview.window[:2], (0,len(self.pcm)))
        self.assertTrue(c.clip.scroll)

    def test_strip_time_range_matches_graphics_and_terminal(self):
        b, p, c = self.b, self.p, self.c
        for edge, key in enumerate(('trim_start', 'trim_end')):
            b.strip_index = grid_keys.control_items(b).index(key)
            p.show_strip()
            v = self.frame()
            self.assertTrue(v.window.zoomed)
            self.assertEqual(v.markers[1-edge], -1)
            self.assertGreaterEqual(v.markers[edge], 0)
            rows = []
            input_view.waveform(c, lambda y,x,s,*_: rows.append(s), 0, 80, 1000)
            self.assertIn(v.window.label, rows)
            self.assertIn('[]'[edge], rows)
            self.assertNotIn('[]'[1-edge], rows)
            self.assertEqual(c.overview[4].window[:2], (v.window.first,v.window.stop))
            old = b.bounds(0)[edge]
            grid_keys.adjust_strip(c,1,fine=True)
            v = self.frame()
            self.assertEqual(v.window.span, 110)
            self.assertEqual(v.strip.value, str(old+1)+'fr')
            self.assertIn('1:1', panel_view.compact(v,p.display)[0])
            grid_keys.adjust_strip(c,-1)
            self.assertEqual(self.frame().window.label, '16x')
            self.assertEqual(b.bounds(0)[edge], old+1-round(len(self.pcm)*.01))
        b.strip_index = grid_keys.control_items(b).index('pitch')
        p.show_strip()
        self.assertFalse(self.frame().window.zoomed)

    def test_panel_zoom_and_snap_keep_the_last_edited_boundary(self):
        b,p = self.b, self.p
        p.action('Wave editor')
        for index in range(4):
            p.wave_index = index
            p.wave_press('X')
            marker = (*b.bounds(0), *b.loop_bounds(0))[index] - index%2
            while p.editor_items[p.wave_index] != 'Zoom':
                p.wave_press('B')
            p.wave_press('X', raw=127)
            v = self.frame()
            self.assertEqual(v.focus,index)
            self.assertEqual(v.window.span,110)
            self.assertEqual(v.window.first,marker-55)
            self.assertIn(p.editor_items[index],v.info)
            p.wave_press('B')
            p.wave_press('B')
            self.assertEqual(self.frame().window, v.window)
            p.wave_index = 4
            p.wave_press('X', raw=0)
            self.assertFalse(self.frame().window.zoomed)

    def test_panel_fine_tracks_pinned_end_outside_trim(self):
        p,b = self.p,self.b
        b.trim(0,'trim_end',14000)
        p.action('Wave editor')
        p.wave_index = 3
        p.fine = True
        p.wave_press('Y')
        v = self.frame()
        self.assertEqual(v.markers[:2], (-1,-1))
        self.assertGreaterEqual(v.markers[3], 0)
        self.assertEqual(v.window.first, 16543-1-1-55)
        self.assertIn(']',panel_view.compact(v,p.display)[0])
        self.assertIn('16542',panel_view.compact(v,p.display)[1])
        self.assertEqual(p.zoom,1)
        p.fine = False
        self.assertFalse(self.frame().window.zoomed)

    def test_short_clip_zoom_cap(self):
        p,b = self.p,self.b
        self.pcm = self.pcm[:50]
        put(b, 0, self.pcm.copy(), Pad(), 100)
        p.action('Wave editor')
        p.wave_index = 4
        p.wave_press('X',raw=127)
        p.wave_press('X')
        self.assertEqual(p.zoom,1)
        self.assertFalse(self.frame().window.zoomed)
