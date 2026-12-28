"""Exercise physical keypad events all the way to the standalone screen frames."""
import curses
from pathlib import Path
import time
import unittest
from unittest.mock import patch

import numpy as np
import calculator
import controllers
import grid_keys
from pad_navigation import Router
from panel_view import compact, snapshot
from terminal_ui import Controls
from test_standalone import fixture


class StripPreview(unittest.TestCase):
    def setUp(self):
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.c = self.p.controls = Controls(self.b, self.p.gain, True)
        hub = controllers.Hub(self.c, '', False, [])
        self.addCleanup(hub.close)
        self.router = Router(hub, {}, headless=True)
        self.pad = controllers.profile('test', True)
        self.pad['keys'].update({'*':'Navigate Right', '/':'Navigate Left',
                                 '+':'Navigate Up', '-':'Navigate Down'})

    def key(self, k):
        now = time.monotonic()
        self.router.handle((k, self.pad, 'pad:test'), now)
        self.router.handle((calculator.KeyUp(k), self.pad, 'pad:test'), now+.05)
        self.p.poll()
        return snapshot(self.p, now+.05)

    def test_control_and_trim_preview_share_terminal_state(self):
        pitch = self.key('*')
        self.assertEqual(pitch.page, 'Strip')
        self.assertEqual(pitch.strip, grid_keys.strip_view(self.c))
        self.assertEqual(pitch.strip.previous, 'Level')
        self.assertEqual(pitch.strip.following, 'Start')
        self.assertTrue(pitch.wave)
        self.assertEqual(max(pitch.wave), 100)
        start = self.key('*')
        self.assertEqual(start.strip.key, 'trim_start')
        moved = self.key('+')
        self.assertIs(moved.wave, pitch.wave)
        self.assertGreater(moved.markers[0], start.markers[0])
        self.assertEqual(moved.markers[-1], moved.markers[0])
        self.assertEqual(moved.strip.value, '0.035s')
        self.assertTrue(self.b.cut_preview)
        audio = bytearray(256)
        self.b.render(audio, 1)
        self.assertTrue(any(audio))
        self.assertGreater(snapshot(self.p, time.monotonic()).markers[-1], moved.markers[-1])
        end = self.key('*')
        adjusted = self.key('-')
        self.assertLess(adjusted.markers[1], end.markers[1])
        self.assertEqual(adjusted.strip, grid_keys.strip_view(self.c))
        self.assertEqual(adjusted.strip.target, 'Sample #1')
        self.assertIn(adjusted.strip.value, grid_keys.strip_text(self.c))

    def test_envelopes_follow_the_pad_across_keypad_terminal_and_lcd(self):
        for expected in ('menu', 'release', 'attack'):
            self.assertEqual(self.key('/').strip.key, expected)
        view = self.key('+')
        self.assertEqual(compact(view, self.p.display)[1], 'Attack 10 ms')
        self.c.press('>')
        self.assertEqual(grid_keys.strip_view(self.c).value, '11 ms')
        self.c.press(curses.KEY_RIGHT)
        view = self.key('+')
        self.assertEqual(view.strip, grid_keys.strip_view(self.c))
        self.assertEqual(compact(view, self.p.display)[1], 'Release 10 ms')
        self.assertEqual((self.b.pads[0].attack, self.b.pads[0].release), (11, 10))
        self.b.select_slot(3)
        self.assertEqual(grid_keys.strip_view(self.c).value, '0 ms')
        self.assertEqual(self.b.pads[3].attack, 0)

    def test_terminal_and_keypad_match_with_locked_pages_and_text_view(self):
        self.b.lcd_view = 'text'
        self.p.locked = True
        self.p.base = 'Mixer'
        self.c.press(curses.KEY_RIGHT)
        self.p.poll()
        keyboard = snapshot(self.p, time.monotonic())
        self.key('/')
        keypad = self.key('*')
        self.assertEqual(keypad, keyboard)
        self.assertTrue(keypad.wave)
        self.assertEqual(self.p.base, 'Mixer')
        self.assertEqual(snapshot(self.p, self.p.strip_until+.1).page, 'Text')
        self.p.enter()
        self.p.poll()
        self.assertEqual(snapshot(self.p, time.monotonic()).page, 'Menu')

    def test_character_display_keeps_target_markers_and_value(self):
        self.key('*')
        view = self.key('*')
        top, bottom = compact(view, self.p.display)
        self.assertEqual(len(top), 16)
        self.assertTrue(top.startswith('#1 '))
        for mark in '[]|':
            self.assertIn(mark, top)
        self.assertEqual(bottom, 'Start 0.025s')
        self.key('*')
        view = self.key('*')
        self.assertEqual(compact(view,self.p.display)[1], 'Mode one-shot')
        self.b.select_slot(10)
        empty = self.key('*')
        self.assertFalse(empty.wave)
        self.assertEqual(empty.strip.target, 'Sample #11')
        self.assertEqual(compact(empty,self.p.display)[0], 'Sample #11')

    def test_record_strip_uses_live_input_instead_of_previous_sample(self):
        self.p.action('Record')
        self.p.release('Record')
        armed = self.key('*')
        self.assertEqual(armed.title, 'RECORD STRIP')
        self.assertEqual(armed.strip.target, 'ARMED')
        self.assertFalse(armed.wave)
        self.assertFalse(armed.markers)
        self.b.trigger(6, key=('pad',6))
        self.b.capture(np.full(2400, 16384, 'i2'), 1)
        view = self.key('*')
        self.assertEqual(view.strip.target, 'Sample #7')
        self.assertEqual(view.strip.label, 'Monitor level')
        self.assertTrue(view.wave)
        self.assertEqual(view.progress, (10,))
        self.assertTrue(view.status.startswith('REC'))
        top, bottom = compact(view, self.p.display)
        self.assertEqual(len(top), 16)
        self.assertTrue(top.startswith('#7 10% '))
        self.assertIn(chr(7), top)
        self.assertEqual(bottom, 'Monitor Disabled')
        self.b.release_gate(('pad',6))
        self.p.poll()
        self.assertFalse(self.b.recording)
        finished = snapshot(self.p, time.monotonic())
        self.assertEqual(finished.title, 'RECORD STRIP')
        self.assertEqual(finished.strip, view.strip)
        self.assertTrue(finished.wave)
        self.assertFalse(finished.levels)
        self.assertEqual(finished.markers[:2], (0,100))
        self.assertEqual(finished.info, '0.000 - 0.200s')
        self.b.trigger(6)
        self.p.poll()
        self.assertEqual(snapshot(self.p, time.monotonic()).title, 'CONTROL STRIP')

    def test_short_clip_and_empty_pad_do_not_reuse_previous_wave(self):
        original = self.key('*')
        self.b.select_slot(9)
        self.b.lengths[9] = self.b.positions[9] = 1
        self.b.audio[9,0] = -32768
        tiny = self.key('*')
        self.assertEqual(tiny.wave, (100,))
        self.assertEqual(tiny.strip.value, '0fr')
        self.assertIsNot(tiny.wave, original.wave)
        top, bottom = compact(tiny, self.p.display)
        self.assertEqual((len(top), bottom), (16, 'Start 0fr'))
        self.assertTrue(top.startswith('#10 '))
        self.b.select_slot(10)
        empty = self.key('*')
        self.assertFalse(empty.wave)
        self.assertEqual(empty.markers, (-1,)*5)

    def test_graphics_show_wave_cursor_and_changes_at_both_resolutions(self):
        try:
            from PIL import ImageFont
        except ImportError:
            self.skipTest('Optional Pillow unavailable')
        import graphic_display
        import panel_draw
        if Path('/System/Library/Fonts/SFNSMono.ttf').exists():
            fonts = patch.object(graphic_display,'font_at',
                                 lambda px: ImageFont.truetype('/System/Library/Fonts/SFNSMono.ttf',px))
            fonts.start()
            self.addCleanup(fonts.stop)
        elif not Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf').exists():
            self.skipTest('Display font unavailable')
        self.key('*')
        frame = self.key('*')
        self.b.positions[0] = 9000
        current = snapshot(self.p, time.monotonic())
        self.assertNotEqual(frame.markers, current.markers)
        for colour, size, region in ((True, (240,240), (5,34,235,114)),
                                     (False, (128,64), (5,12,123,37))):
            a = panel_draw.render(self.p.display, frame, colour)
            b = panel_draw.render(self.p.display, current, colour)
            self.assertEqual(a.size, size)
            self.assertNotEqual(a.crop(region).tobytes(), b.crop(region).tobytes())
            self.assertEqual(a.crop((0,region[3]+1,*size)).tobytes(),
                             b.crop((0,region[3]+1,*size)).tobytes())
