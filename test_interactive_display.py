"""Screen snapshots and real controller events without a Pi, MIDI port or speaker."""
import curses
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
import pickle
import time
import unittest
from unittest.mock import Mock, patch

import controllers
import graphic_display
import grid_keys
import pad_layout
from pad_navigation import Router
from panel_controls import keyboard_menu
import panel_draw
import panel_view
import samples
from screen_colors import ACCENTS
from sound_layers import B_OFFSET as B
from terminal_size import Canvas
from terminal_ui import Controls, draw
from test_standalone import fixture
from test_ui_simplicity import Screen


class InteractiveDisplay(unittest.TestCase):
    def setUp(self):
        p = self.p = fixture()
        self.addCleanup(p.close)
        b = self.b = p.b
        b.ensure_b()
        b.pads[0] = replace(b.pads[0],name='Cello',attack=5)
        samples.put(b, B, b.audio[0,:9300].copy(), samples.Pad(name='Tape Flute',attack=140),100)
        b.pad_balances[0] = 33.7
        b.select_slot(0)
        self.c = p.controls = Controls(b,p.gain)

    def frame(self):
        self.p.poll()
        return panel_view.snapshot(self.p, time.monotonic())

    def terminal(self, width=80, height=24):
        win = Screen(width, height)
        draw(win,self.c,12000,self.p.monitor,'USB',False)
        return win

    def click(self, action, offset=(0,0)):
        win = self.terminal()
        y,x,end,_ = next(r for r in self.c.grid_buttons if r[-1] == action)
        self.assertEqual(win.rows[y][x], '[')
        self.assertEqual(win.rows[y][end-1], ']')
        if offset != (0,0):
            with patch('terminal_size.curses.newpad'):
                self.c.win = Canvas(Mock(),(24,80))
            self.c.win.origin = offset
        event = (0,x+1+offset[1],y+offset[0],0,curses.BUTTON1_PRESSED)
        with patch('curses.getmouse',return_value=event):
            self.c.press(curses.KEY_MOUSE)

    def test_selecting_layers_keeps_grid_and_character_message(self):
        p,b = self.p,self.b
        before = b.trigger_count,b.version
        for side in ('B','A+B','A'):
            self.c.controller_notice(b.select_layer(side))
            view = self.frame()
            self.assertEqual(view.page,'Pads')
            self.assertFalse(view.menu)
            self.assertTrue(view.home.selecting)
            self.assertEqual(view.home.layers.focus,side)
            self.assertEqual(view.home.layers.ratio,'66.3:33.7')
            self.assertEqual(panel_view.compact(view,p.display),p.display)
            self.assertEqual(pickle.loads(pickle.dumps(view)),view)
            if side == 'A+B':
                self.assertEqual(view.home.layers.files,'B')
                self.assertIn('on B',p.display[1])
        self.assertEqual(before,(b.trigger_count,b.version))
        p.notice('Input offline'.ljust(16)+'Connect mic')
        self.assertEqual(self.frame().menu_kind,'notice')
        p.until = 0
        b.select_slot(4)
        p.action('Layer B')
        self.assertEqual(self.frame().home.value,'Empty')
        b.lcd_view = 'text'
        p.until = 0
        self.assertEqual(self.frame().page,'Text')

    def test_link_during_strip_keeps_envelopes_in_view(self):
        p,b = self.p,self.b
        b.strip_index = grid_keys.control_items(b).index('attack')
        p.show_strip()
        self.frame()
        for side, expected in (('B','140 ms'),('A+B','5/140 ms'),('A','5 ms')):
            self.c.controller_notice(b.select_layer(side))
            view = self.frame()
            self.assertEqual(view.strip.key,'attack')
            self.assertEqual(view.strip.value,expected)
            self.assertEqual(view.guide.linked,side == 'A+B')
            self.assertFalse(view.menu)

    def test_buttons_follow_canvas_and_never_play_a_pad(self):
        b = self.b
        before = b.trigger_count
        self.click('B', (6,13))
        self.assertEqual(b.layer_label,'B')
        self.click('A+B')
        self.assertEqual(b.layer_label,'A+B')
        self.click(curses.KEY_UP)
        self.assertEqual((b.levels[0],b.levels[B]),(105,105))
        self.click(curses.KEY_RIGHT)
        self.assertEqual(grid_keys.strip_key(b),'layer_balance')
        self.click('A')
        self.assertEqual((b.layer_label,b.trigger_count),('A',before))
        self.p.enter()
        self.p.poll()
        self.terminal()
        self.assertFalse(self.c.grid_buttons)

    def test_click_targets_survive_resize_and_clear_on_arm(self):
        for size in ((60,16),(80,24),(120,40),(25,8)):
            win = self.terminal(*size)
            for y,x,z,action in self.c.grid_buttons:
                self.assertTrue(0 <= x < z < size[0])
                self.assertTrue(win.rows[y][x:z].startswith('['),action)
                self.assertTrue(win.rows[y][x:z].endswith(']'),action)
        self.b.record_button.press(self.b,'test',False)
        self.terminal()
        self.assertNotIn('B',[r[-1] for r in self.c.grid_buttons])

    def test_linked_overview_reuses_each_waveform_and_yields_to_trim(self):
        b,c = self.b,self.c
        b.select_layer('A+B')
        rows = self.terminal().rows
        self.assertTrue(any(row.startswith('A  ') and '[' in row for row in rows))
        self.assertTrue(any(row.startswith('B  ') and '[' in row for row in rows))
        a,other = c.overview,c.second_overview
        self.assertIs(a[0],b.audio.clips[0])
        self.assertIs(other[0],b.audio.clips[B])
        self.terminal()
        self.assertIs(c.overview,a)
        self.assertIs(c.second_overview,other)
        b.strip_index = grid_keys.control_items(b).index('trim_start')
        self.terminal()
        self.assertIsNone(c.second_overview)
        self.assertEqual(c.overview[2],78)

    def test_pad_values_edit_and_controller_specific_prompts(self):
        c,p = self.c,self.p
        router = Router(controllers.Hub(c,'',False,[]),{},headless=True)
        router.owner = 'pad:test'
        router.device_keys = {'4':'Navigate Left','6':'Navigate Right',
                              '+':'Navigate Up','-':'Navigate Down'}
        self.b.select_layer('A+B')
        p.enter()
        p.navigate('Y')
        self.assertIn('Record to A.', keyboard_menu(self.frame().menu)[3])
        p.navigate('B')
        p.row = p.groups['Pad'].index('attack')
        v = self.frame()
        self.assertEqual(v.menu_kind,'fields')
        self.assertIn('Attack  5/140 ms',v.menu[1])
        self.assertTrue(v.menu[1][p.row+1].startswith('Release  '))
        self.assertEqual(v.menu[3],'4 Back  6 adjust')
        self.assertEqual(keyboard_menu(p.detail)[3],'Esc Back  Enter adjust')
        p.navigate('B')
        v = self.frame()
        self.assertEqual((v.menu_kind,v.menu[3]),('edit','+/- adjust  6 done'))
        self.assertEqual(keyboard_menu(p.detail)[3],'Up/Down adjust  Enter done')
        router.owner = None
        p.options['screen_rotate'] = 180
        self.assertEqual(self.frame().menu[3],'A/B adjust  X done')
        self.assertEqual(keyboard_menu(('Pad',(),0,'Layer B empty'))[3],'Layer B empty')

    def test_rendered_layer_badges_and_edit_focus(self):
        try:
            from PIL import ImageFont
        except ImportError:
            self.skipTest('Optional Pillow unavailable')
        mac = Path('/System/Library/Fonts/SFNSMono.ttf')
        if mac.exists():
            self.enterContext(patch.object(graphic_display,'font_at',
                              lru_cache()(lambda px: ImageFont.truetype(str(mac),px))))
        elif not Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf').exists():
            self.skipTest('Display font unavailable')
        b,p = self.b,self.p
        b.select_layer('A+B')
        for layout in pad_layout.LAYOUTS:
            b.pad_layout = layout
            view = self.frame()
            self.assertEqual(panel_draw.render(p.display,view,False).size,(128,64))
            for theme in ACCENTS:
                im = panel_draw.render(p.display,view,True,theme)
                self.assertEqual(im.size,(240,240))
                self.assertNotEqual(im.getpixel((9,188)),im.getpixel((126,188)))
        p.enter()
        p.navigate('Y')
        p.navigate('B')
        p.row = p.groups['Pad'].index('attack')
        browse = self.frame()
        p.navigate('B')
        edit = self.frame()
        for colour in (True,False):
            a = panel_draw.render(p.display,browse,colour)
            z = panel_draw.render(p.display,edit,colour)
            self.assertNotEqual(a.tobytes(),z.tobytes())
