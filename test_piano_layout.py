"""Nineteen QWERTY pads, shared by the grid and physical displays."""
from dataclasses import replace
from types import SimpleNamespace
import re
import unittest
from unittest.mock import Mock, patch

import graphic_display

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
        b.lengths[:] = b.positions[:] = [64]*b.slot_count
        self.c = Controls(b, SimpleNamespace(level=70))

    def test_first_key_tunes_local_notes_without_renumbering_slots_or_midi(self):
        from test_bgwxchords import pitches
        from test_sequence_notes import note
        b, c = self.b, self.c
        b.piano_start = 57
        c.press('d')
        self.assertEqual(c.selected, 3)
        b.stop()
        c.select(0)
        b.pads[0] = replace(b.pads[0], mode='gate', release=0)
        c.press('C')
        for key, n in [('z',57), ('d',60), (chr(92),75)]:
            c.press(key)
            self.assertEqual(pitches(b), [n])
            c.press(key)
            self.assertFalse(pitches(b))
        c.press('0')
        c.press('z')
        self.assertEqual(pitches(b), [69])
        b.piano_start = 58
        c.press('z')
        self.assertFalse(pitches(b))
        note(b,60,100)
        self.assertEqual(pitches(b), [60])
        note(b,60,0)
        c.press('r')
        c.press('z')
        self.assertEqual(b.target, 0)

    def test_korg_classifies_each_input_before_pad_transpose(self):
        import bgwxchords
        from test_bgwxchords import pitches
        b, c = self.b, self.c
        b.piano_start = 57
        b.pads[0] = replace(b.pads[0], mode='gate', release=0, transpose=1)
        c.press('C')
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Korg'))
        g = pad_layout.grid(b)
        self.assertEqual((g.notes[0],g.notes[3],g.notes[-1]), ('A3','C4','D#5'))
        self.assertEqual([i+1 for i in range(19) if g.cell(i)[0] == 0],
                         [2,5,7,10,12,14,17,19])
        for i,key in enumerate(pad_layout.PIANO_KEYS):
            c.press(key)
            expected = bgwxchords.harmony(57+i, b.chords.settings).notes
            self.assertEqual(pitches(b), sorted(n+1 for n in expected))
            self.assertEqual(g.sounding(b)[0], i)
            c.press(key)
            self.assertFalse(pitches(b))

    def test_piano_tracks_physical_keys_by_default_and_can_follow_tuning(self):
        from test_bgwxchords import pitches
        b, c = self.b, self.c
        b.piano_start = 57
        b.pads[0] = replace(b.pads[0], mode='gate', release=0, transpose=4)
        c.press('C')
        c.press('d')
        self.assertFalse(b.piano_transposed)
        self.assertEqual(pad_layout.grid(b).notes[0], 'A3')
        self.assertEqual(pad_layout.grid(b).sounding(b), (3, {3}))
        self.assertEqual(b.key_note, 'E4')
        b.piano_transposed = True
        self.assertEqual(pad_layout.grid(b).notes[0], 'C#4')
        self.assertEqual(pad_layout.grid(b).sounding(b), (3, {3}))
        self.assertEqual(pitches(b), [64])
        c.press('d')
        b.piano_transposed = False
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Keys'))
        c.press('d')
        self.assertEqual(pad_layout.grid(b).sounding(b), (3, {3,7,10}))
        self.assertEqual(pitches(b), [64,68,71])
        c.press('d')
        self.assertFalse(b.voices)

    def test_korg_piano_can_show_chord_and_melody_before_or_after_transpose(self):
        from test_bgwxchords import pitches
        b, c = self.b, self.c
        b.pads[0] = replace(b.pads[0], mode='gate', release=0, transpose=1)
        c.press('C')
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Korg',
                                   chord_black=2, chord_melody=3))
        c.press('s')
        c.press('v')
        first = rgb_matrix.snapshot(b, 0)
        self.assertEqual(first.selected, 5)
        self.assertEqual({i for i,state in first.pads if state == '>'}, {0,4,5,7,11})
        self.assertEqual(pitches(b), [63,67,69,70,74])
        b.piano_transposed = True
        self.assertEqual(pad_layout.grid(b).sounding(b), (5, {3,7,9,10,14}))
        self.assertEqual(pitches(b), [63,67,69,70,74])
        c.press('v')
        c.press('s')
        self.assertFalse(b.voices)

    def test_korg_overlap_exposes_both_positions_for_one_common_pitch(self):
        from test_bgwxchords import pitches
        b, c = self.b, self.c
        b.pads[0] = replace(b.pads[0], mode='gate', release=0)
        c.press('C')
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Korg',
                                   chord_black=12, chord_retrigger='New notes'))
        c.press('s')
        c.press(',')
        self.assertEqual(pitches(b), [72,76,79,83])
        self.assertEqual(pad_layout.grid(b).sounding(b), (12, {0,4,7,11,12}))
        c.press(',')
        self.assertEqual(pad_layout.grid(b).sounding(b), (1, {0,4,7,11}))
        c.press('s')
        self.assertFalse(b.voices)

    def test_enter_escape_and_strip_knob_use_one_chord_submenu(self):
        import grid_keys
        from test_bgwxchords import pitches
        b, c = self.b, self.c
        b.pads[0] = replace(b.pads[0], mode='gate', release=0)
        b.key_mode(True)
        b.strip_index = grid_keys.control_items(b).index('chord_settings')
        c.press(chr(10))
        self.assertEqual(grid_keys.strip_heading(b), ('Chord', 1, 3))
        grid_keys.adjust_strip(c, 1)
        self.assertEqual(b.chords.preset, 'Korg')
        c.press('s')
        self.assertEqual(pitches(b), [60, 64, 67, 71])
        b.strip_index = grid_keys.control_items(b).index('chord_black')
        grid_keys.set_strip_value(c, 0)
        self.assertEqual(pitches(b), [36, 40, 43, 47])
        grid_keys.reset_strip(c)
        self.assertEqual(pitches(b), [60, 64, 67, 71])
        c.press('s')
        c.press(chr(27))
        self.assertEqual(grid_keys.strip_key(b), 'chord_settings')
        self.assertFalse(c.menu.open or b.voices)

    def test_learn_uses_first_note_and_auto_follows_key_root(self):
        import keypad_config
        import preferences
        values = preferences.defaults()
        values.update(pad_layout='Piano', midi_root=65)
        self.assertEqual(keypad_config.SlotLearner(values).title, 'Slot 01/19 F4')
        values['piano_start'] = 57
        wizard = keypad_config.SlotLearner(values)
        self.assertEqual(wizard.title, 'Slot 01/19 A3')
        wizard.index = 18
        self.assertEqual(wizard.title, 'Slot 19/19 D#5')

    def test_all_twelve_starts_fit_narrow_screens_even_with_leading_sharp(self):
        for start in range(54,66):
            self.b.piano_start = start
            g = pad_layout.grid(self.b)
            self.assertEqual(g.position(0)[1], 0)
            for i in range(19):
                left,_,right,_ = graphic_display.piano_box(g,i,False)
                self.assertTrue(0 <= left <= right < 128)
                self.assertGreaterEqual(right-left+1, 9)
            for width in (25,28,29,30,40):
                win = Screen(width,9)
                draw(win,self.c,48000,(0,0),'',False)
                rows = 3 if width < (30 if g.cols == 12 else 28) else 2
                numbers = [int(n) for row in win.rows[2:2+rows] for n in re.findall(r'\d+',row)]
                self.assertEqual(sorted(numbers), list(range(1,20)), (start,width))

    def test_white_keys_and_staggered_accidentals(self):
        for origin in pad_layout.ORIGINS:
            self.b.pad_origin = origin
            g = pad_layout.grid(self.b)
            self.assertEqual(g.size, 19)
            self.assertEqual([g.position(i) for i in [0,2,4,5,7,9,11,12,14,16,17]],
                             [(1,col) for col in range(11)])
            self.assertEqual([g.position(i) for i in [1,3,6,8,10,13,15,18]],
                             [(0,col+.5) for col in (0,1,3,4,5,7,8,10)])
            self.assertEqual(g.move(3,0,1), 6)
            self.assertEqual(g.move(0,-1,0), 1)
            self.assertEqual(g.move(15,0,1), 18)
            self.assertEqual(g.move(18,0,1), 18)
            self.assertEqual(g.move(10,0,1), 13)
            self.assertEqual(g.move(13,0,1), 15)
            self.assertEqual(list(g.slots(13)), list(range(19)))
            self.assertEqual(g.turn(13), 13)
            for i in range(12):
                self.assertEqual(g.leds(i), pad_layout.pixels(i))
            for i in range(12,19):
                self.assertEqual(len(g.leds(i)), 2)

    def test_all_nineteen_chromatic_keys_play_in_both_input_modes(self):
        b, c = self.b, self.c
        for calc in (False, True):
            c.calculator = calc
            c.select(0)
            count = b.trigger_count
            for i,key in enumerate("zsxdcvgbhnjm,l.;/'" + chr(92)):
                c.press(key, physical=calc, keyboard=True)
                self.assertEqual((c.selected, b.positions[i], c.mode), (i,0,''))
                self.assertIsNone(b.chromatic)
                b.stop()
            c.press('0')
            self.assertEqual((c.selected, b.trigger_count), (18, count+19))
        self.assertIn('Page pad 19', calculator.ACTIONS)
        self.assertIn('Page slot 19', grid_keys.ACTIONS)

    def test_loop_and_sequencer_shortcuts_do_not_play_extra_pads(self):
        b, c = self.b, self.c
        c.press('l')
        self.assertFalse(b.loop_label(13))
        c.press('L')
        self.assertTrue(b.loop_label(13))
        c.press(chr(5))
        self.assertEqual(c.mode, 'seq')
        c.press(';')
        self.assertEqual((c.mode,c.selected,b.trigger_count), ('',13,1))
        c.press(';')
        self.assertEqual((c.mode,c.selected,b.trigger_count), ('',15,2))

    def test_search_distinguishes_keys_from_their_shifted_commands(self):
        self.c.press('?')
        with patch('sampler_menu.screen') as screen:
            grid_keys.draw_search(None,self.c)
        labels = {row[:22].strip():row[22:].strip() for row in screen.call_args.args[2]}
        self.assertEqual(labels['Page slot 14'], 'L')
        self.assertEqual(labels['Page slot 15'], '.')
        self.assertEqual(labels['Page slot 16'], ';')
        self.assertEqual(labels['Loop'], 'Shift+L')
        self.assertEqual(labels['Step sequencer'], 'Ctrl+E')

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
        for slot, key, target in ((0, 'z', 0), (15, 'z', 0), (15, 'l', 13),
                                  (15, '.', 14), (15, ';', 15)):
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
        self.assertEqual(len(view.pads),19)
        b.seq.toggle_hit(b, 0, 15)
        b.rgb_mode = 4
        steps = rgb_matrix.snapshot(b,0)
        self.assertEqual((steps.selected, steps.pixels[pad_layout.pixels(0)[0]]), (15,rgb_matrix.GREEN))
        self.assertEqual(len(hardware.character_lines(('Sample #16', 'Level 100%'),view)[0]),16)
        c.press('0')
        c.press(',')
        self.assertEqual(b.key_note,'C6')
        c.press(';')
        self.assertEqual(b.key_note,'D#6')
        c.press(chr(92))
        self.assertEqual(b.key_note,'F#6')
        self.assertEqual(pad_layout.grid(b).notes[-1], 'F#6')
        c.press('C')
        self.assertEqual(list(pad_layout.grid(b).slots(c.selected)), list(range(19)))

    def test_piano_uses_the_same_pad_colors_and_selection_as_four_by_four(self):
        b, c = self.b, self.c
        b.pad_colors = {'pad_16':0xff5000, 'selected':0x5de0cc}
        c.press('z')
        b.mute.add(2)
        b.lengths[6] = b.positions[6] = 0
        c.select(15)

        def palette(layout):
            b.pad_layout = layout
            draw = Mock()
            with patch.object(graphic_display, 'font_at', return_value=None):
                graphic_display.draw_matrix(draw, rgb_matrix.snapshot(b,0), True)
            calls = draw.rounded_rectangle.call_args_list
            self.assertEqual([call.args[1] for call in draw.text.call_args_list
                              if call.args[1].isdigit()], [f'{n:02}' for n in range(1,20 if layout == 'Piano' else 17)])
            return [(call.kwargs.get('fill'),call.kwargs.get('outline')) for call in calls]

        colors = palette('Piano')
        self.assertIn(('#ff5000',None),colors)
        self.assertIn((None,'#5de0cc'),colors)
        four = palette('4x4')
        self.assertEqual(colors[:-3], four)

    def test_lcd_and_oled_show_only_numbers_or_notes_on_idle_pads(self):
        for pitched in (False, True):
            if pitched:
                self.c.press('C')
            view = rgb_matrix.snapshot(self.b,0)
            if pitched:
                self.assertEqual(view.selected, -1)
                self.assertEqual([i for i,_ in view.pads], list(range(19)))
                self.assertEqual(len(rgb_matrix.snapshot(self.b,0,leds=True).pixels),64)
            for color in (True,False):
                with self.subTest(pitched=pitched, color=color):
                    draw = Mock()
                    with patch.object(graphic_display,'font_at',return_value=None), patch.object(
                            graphic_display, 'oled_label', wraps=graphic_display.oled_label) as tiny:
                        graphic_display.draw_matrix(draw, view, color)
                    expected = [f'{n:02}' for n in range(1,20)]
                    if pitched:
                        expected = list(view.grid.notes) if color else list(pad_layout.PIANO_NOTES)
                    labels = draw.text if color else tiny
                    self.assertEqual([call.args[1].replace('\n','') for call in labels.call_args_list], expected)
                    if not color:
                        for (slot, _), call in zip(view.pads, draw.point.call_args_list):
                            x, y, right, bottom = graphic_display.piano_box(view.grid, slot, False)
                            self.assertEqual(len({py for px, py in call.args[0]}), 7)
                            self.assertTrue(all(x < px < right and y < py < bottom
                                                for px, py in call.args[0]))

    def test_expanded_keys_have_separate_screen_and_led_positions_for_every_start(self):
        for size in (25, 32, 37):
            self.b.pad_slots = size
            self.b.select_slot(size-1)
            for start in range(12):
                with self.subTest(size=size, start=start):
                    self.b.piano_start = 60 + start
                    grid = pad_layout.grid(self.b)
                    self.assertEqual(len(rgb_matrix.snapshot(self.b, 0, leds=True).pixels), 64)
                    leds = [led for i in range(size) for led in grid.leds(i)]
                    self.assertEqual(len(leds), size * (2 if size <= 32 else 1))
                    self.assertEqual(len(set(leds)), len(leds))
                    self.assertTrue(0 <= min(leds) <= max(leds) < 64)
                    for color, width, height in ((True,240,156), (True,240,172), (False,128,44)):
                        boxes = [graphic_display.piano_box(grid,i,color,height=height) for i in range(size)]
                        self.assertLess(max(y2 for _,_,_,y2 in boxes[grid.split:]),
                                        min(y for _,y,_,_ in boxes[:grid.split]))
                        for i, (x, y, right, bottom) in enumerate(boxes):
                            self.assertTrue(0 <= x < right < width and 0 <= y < bottom < height-1)
                            self.assertGreaterEqual(right-x+1, 16 if color else 9)
                            self.assertGreaterEqual(bottom-y+1, 24 if color else 8)
                            for left, top, r, end in boxes[:i]:
                                self.assertTrue(right < left or bottom < top or x > r or y > end)

    def test_expanded_grid_survives_terminal_resizing_and_tracks_highest_pad(self):
        for size in (25, 32, 37):
            self.b.pad_slots = size
            self.b.select_slot(size-1)
            for start in range(12):
                self.b.piano_start = 60 + start
                for width, height in ((25,8), (40,12), (60,16), (80,24), (120,24)):
                    with self.subTest(size=size, start=start, width=width):
                        win = Screen(width, height)
                        draw(win, self.c, 48000, (0,0), '', False)
                        if height == 8:
                            self.assertIn(f'>{size}', ''.join(win.rows[2:5]))
                        else:
                            labels = [int(n) for row in win.rows[2:6 if width == 40 else height-4]
                                      for n in re.findall(r'(?<![.\d])\d\d(?![.\d])', row)]
                            self.assertEqual(sorted(labels), list(range(1, size+1)))

    def test_compact_keyboard_is_centered_and_fits_both_displays_at_all_roots(self):
        for start in range(12):
            grid = pad_layout.piano_pads(start)
            for color, width, height in ((True,240,156), (True,240,172), (False,128,44)):
                with self.subTest(start=start, color=color, height=height):
                    boxes = [graphic_display.piano_box(grid,i,color,height=height) for i in range(19)]
                    top = min(box[1] for box in boxes)
                    bottom_space = height-1-max(box[3] for box in boxes)
                    self.assertAlmostEqual(top, bottom_space, delta=3)
                    self.assertGreaterEqual(bottom_space, 1)  # OLED selection underline
                    self.assertLessEqual(min(box[0] for box in boxes), 4)
                    self.assertGreaterEqual(max(box[2] for box in boxes), width-6)
                    for i,(x,y,right,bottom) in enumerate(boxes):
                        self.assertTrue(0 <= x < right < width and 0 <= y < bottom < height)
                        self.assertAlmostEqual((bottom-y+1)/(right-x+1), 2.1, delta=.06)
                        self.assertGreaterEqual(bottom-y+1, 36 if color else 19)
                        for x2,y2,right2,bottom2 in boxes[:i]:
                            self.assertTrue(right < x2 or right2 < x or bottom < y2 or bottom2 < y)
                    if start == 0:
                        self.assertAlmostEqual(boxes[1][0], (boxes[0][0]+boxes[2][0])/2, delta=1)
                        self.assertLess(boxes[1][3],boxes[0][1])

    def test_lcd_keeps_playback_and_mute_indicators_inside_compact_keys(self):
        b = self.b
        b.looping[0] = True
        b.mute.add(1)
        b.positions[3] = 0
        view = rgb_matrix.snapshot(b,0)
        canvas = Mock()
        with patch.object(graphic_display,'font_at',return_value=None):
            graphic_display.draw_matrix(canvas,view,True)
        labels = {call.args[1]: call.args[0] for call in canvas.text.call_args_list}
        for slot, tag in ((0,'L'), (1,'M'), (3,'>')):
            x,y,right,bottom = graphic_display.piano_box(view.grid,slot,True)
            tx,ty = labels[tag]
            center = labels[f'{slot+1:02}'][1]
            self.assertTrue(x < tx < right and y < ty < center < bottom)
            self.assertGreaterEqual(center-ty, 10)
            self.assertGreaterEqual(bottom-center, 16)

    def test_narrow_key_mode_keeps_accidentals_separate(self):
        self.c.press('C')
        for width in range(25,49):
            win = Screen(width,9)
            draw(win,self.c,48000,(0,0),'',False)
            upper = 'C# D# F# G# A# C# D# F#' if width < 47 else 'C#4 D#4 F#4 G#4 A#4 C#5 D#5 F#5'
            self.assertEqual(win.rows[2].split(), upper.split(), width)
            self.assertEqual(len(win.rows[3].split()),11,width)

    def test_piano_pad_numbers_replace_computer_key_labels_at_all_sizes(self):
        for width,height in ((25,8),(27,8),(28,8),(29,9),(42,12),(58,12),(59,12),(60,16),(80,24),(120,36)):
            win = Screen(width,height)
            draw(win,self.c,48000,(0,0),'',False)
            offset = 2 if width < 60 else {16:4,24:5,36:14}[height]
            stride = (1 if width < 59 else 2) if width < 60 else {16:4,24:5,36:5}[height]
            labels = [[2,4,7,9,11,14,16], [1,3,5,6,8,10,12,13,15]]
            if width < 28:
                labels.append([17,18,19])
            else:
                labels[0].append(19)
                labels[1].extend([17,18])
            for row, expected in enumerate(labels):
                heading = win.rows[offset+row*stride]
                self.assertRegex(heading, r'^[ 0-9\[\]>]+$', width)
                self.assertEqual([int(n) for n in re.findall(r'\d+',heading)], expected, width)
            self.assertIn('Shift+H', ''.join(win.rows[-3:]))
            if width >= 60:
                self.assertIn('Shift+C',win.rows[3 if height < 36 else 9])

    def test_performance_view_centers_the_keyboard_on_tall_terminals(self):
        self.c.view = 'performance'
        win = Screen(100, 40)
        draw(win,self.c,48000,(0,0),'',False)
        self.assertIn('02',win.rows[15])
        self.assertIn('[01]',win.rows[20])
