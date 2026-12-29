"""One octave of QWERTY keycaps, shared by the grid and physical displays."""
from dataclasses import replace
from types import SimpleNamespace
import unittest

import calculator
from bank import Bank
import grid_keys
import hardware
import pad_layout
import rgb_matrix
from terminal_ui import Controls, draw
from test_ui_simplicity import Screen


class Piano(unittest.TestCase):
    def setUp(self):
        self.b = b = Bank(128, 16, 48000)
        b.pad_layout = 'Piano'
        b.lengths[:] = b.positions[:] = [64]*16
        self.c = Controls(b, SimpleNamespace(level=70))

    def test_white_keys_and_staggered_accidentals(self):
        for origin in pad_layout.ORIGINS:
            self.b.pad_origin = origin
            g = pad_layout.grid(self.b)
            self.assertEqual(g.size, 13)
            self.assertEqual([g.position(i) for i in [0,2,4,5,7,9,11,12]],
                             [(1,col) for col in range(8)])
            self.assertEqual([g.position(i) for i in [1,3,6,8,10]],
                             [(0,col+.5) for col in (0,1,3,4,5)])
            self.assertEqual(g.move(3,0,1), 6)
            self.assertEqual(g.move(0,-1,0), 1)
            self.assertEqual(g.move(15,0,1), 15)
            self.assertEqual(list(g.slots(13)), [13,14,15])
            self.assertEqual(g.turn(13), 0)

    def test_thirteen_chromatic_positions_and_short_page_in_both_input_modes(self):
        b, c = self.b, self.c
        for calc in (False, True):
            c.calculator = calc
            c.select(0)
            for i,key in enumerate('zsxdcvgbhnjm,'):
                # The SSH path has no local keypad, even in calculator mode.
                c.press(key, physical=calc, keyboard=True)
                self.assertEqual((c.selected, b.positions[i], c.mode), (i,0,''))
                self.assertIsNone(b.chromatic)
                b.stop()
            c.press('0')
            for i,key in enumerate('zsx', 13):
                c.press(key)
                self.assertEqual(c.selected,i)
            count = b.trigger_count
            c.press(',')
            self.assertEqual((c.selected,b.trigger_count), (15,count))
            self.assertIn('1-3',c.notice)
            c.press('0')
            self.assertLess(c.selected,13)
        self.assertIn('Page pad 13', calculator.ACTIONS)
        self.assertIn('Page slot 13', grid_keys.ACTIONS)

    def test_gate_record_and_shortcuts_never_edit_the_keymap(self):
        b, c = self.b, self.c
        original = c.keymap.copy()
        b.pads[3] = replace(b.pads[3],mode='gate')
        c.press('d')
        self.assertTrue(b.gates[3])
        c.press('d')
        self.assertIsNone(b.gates[3])
        c.press('H')
        self.assertEqual(c.mode,'help')
        c.press('h')
        self.assertEqual(c.mode,'')
        self.assertEqual(c.press('G'),'banks')
        c.press('r')
        c.press(',')
        self.assertEqual(b.target,12)
        c.press('r')
        self.assertIsNone(b.target)
        c.press('?')
        c.press('z')
        self.assertEqual((c.mode,c.query), ('search','z'))
        c.press(chr(27))
        b.pad_layout = '3x3'
        c.press('z')
        self.assertEqual(c.mode, 'trim')
        self.assertEqual(c.keymap, original)

    def test_record_targets_visible_pads_even_from_upper_octave(self):
        for slot, key, target in ((0, 'z', 0), (15, 'z', 13), (15, 'x', 15)):
            with self.subTest(slot=slot,key=key):
                b = Bank(128, 16, 48000)
                b.pad_layout = 'Piano'
                b.lengths[slot] = b.positions[slot] = 64
                c = Controls(b, SimpleNamespace(level=70))
                c.select(slot)
                c.press('C')
                c.press('0')
                c.press('r')
                grid = pad_layout.grid(b)
                self.assertFalse(grid.pitched)
                self.assertEqual(grid_keys.visible_keys(c, grid.slots(slot))[0][target], key.upper())
                if slot == 15:
                    c.press(',')
                    self.assertIsNone(b.target)
                c.press(key)
                self.assertEqual(b.target, target)

    def test_plain_piano_note_cancels_pending_delete(self):
        b, c = self.b, self.c
        c.press('D')
        self.assertEqual(c.mode, 'delete')
        c.press('d')
        self.assertEqual((c.mode,c.selected,b.lengths[0]), ('',3,64))
        c.press('D')
        c.press('D')
        self.assertEqual(b.lengths[3], 0)

    def test_full_octave_on_pad_sixteen_and_live_chord_highlights(self):
        b, c = self.b, self.c
        c.select(15)
        c.press('C')
        for k in 'zcg,':
            c.press(k)
        self.assertEqual((b.chromatic,b.key_note), (15,'C5'))
        grid = pad_layout.grid(b)
        self.assertEqual(grid.notes[0], 'C4')
        self.assertEqual(grid.sounding(b), (12, {0,4,6,12}))
        view = rgb_matrix.snapshot(b,0)
        self.assertEqual({i for i,state in view.pads if state == '>'}, {0,4,6,12})
        self.assertEqual(len(view.pads),13)
        b.seq.toggle_hit(b, 0, 15)
        b.rgb_mode = 4
        steps = rgb_matrix.snapshot(b,0)
        self.assertEqual((steps.selected, steps.pixels[pad_layout.pixels(0)[0]]), (15,rgb_matrix.GREEN))
        self.assertEqual(len(hardware.character_lines(('Sample #16', 'Level 100%'),view)[0]),16)
        c.press('0')
        c.press(',')
        self.assertEqual(b.key_note,'C6')
        self.assertEqual(pad_layout.grid(b).notes[-1], 'C6')
        c.press('C')
        self.assertEqual(list(pad_layout.grid(b).slots(c.selected)), [13,14,15])

    def test_grid_legends_fit_minimum_and_full_terminal_sizes(self):
        for width,height in ((25,8),(60,16),(80,24),(120,36)):
            win = Screen(width,height)
            draw(win,self.c,48000,(0,0),'',False)
            offset = 2 if width < 60 else 4 if height < 36 else 10
            rows = win.rows[offset:offset+10]
            self.assertTrue(all(k in rows[0] for k in 'SDGHJ'))
            self.assertTrue(any(all(k in row for k in 'ZXCVBNM,') for row in rows))
            self.assertIn('Shift+H', ''.join(win.rows[-3:]))
            if width >= 60:
                self.assertIn('Shift+C',win.rows[offset-1])
                self.assertTrue(any('13' in row for row in rows))
