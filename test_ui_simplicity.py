"""Exercise the real input handlers and final cells, including overwritten rows."""
import curses
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import audio_settings
from bank import Bank
import grid_keys
import pad_layout
from input_router import Inputs
import panel_view
import preferences
import quick_settings
from terminal_ui import Controls, draw
from test_standalone import fixture


class Screen:
    def __init__(self, width=80, height=24):
        self.width, self.height = width, height
        self.erase()

    def erase(self):
        self.rows = [' ' * self.width for _ in range(self.height)]

    def getmaxyx(self):
        return self.height, self.width

    def addnstr(self, y, x, text, n, *attrs):
        value = text[:n]
        self.rows[y] = self.rows[y][:x] + value + self.rows[y][x+len(value):]

    def refresh(self):
        pass


class Simplicity(unittest.TestCase):
    def setUp(self):
        self.b = Bank(48000, 256, 48000, preroll_ms=0, trim_db=0)
        self.b.inputs = Inputs(self.b, 256, 'Mic', None, None)
        self.b.lengths[0] = self.b.positions[0] = 27600
        self.c = Controls(self.b, SimpleNamespace(level=80))
        self.c.win = Screen()

    def frame(self, width=80, height=24):
        win = Screen(width, height)
        draw(win, self.c, 48000, (0, 0), 'Keys', False)
        return '\n'.join(row.rstrip() for row in win.rows)

    def test_sequence_lamp_on_grid_editors_and_nested_menu(self):
        from pad_navigation import PollingWindow
        from sampler_menu import screen
        self.b.seq.start()
        self.assertNotIn('●', self.frame().splitlines()[0])
        self.b.seq.record(True)
        for mode in ('', 'help', 'seq', 'live'):
            self.c.mode = mode
            for size in ((25,8), (80,24)):
                self.assertEqual(self.frame(*size).splitlines()[0][-1], '●')
        w = PollingWindow(Screen(50,12), lambda: True)
        w.performance = self.c
        screen(w, 'Settings', ('Sound','Back'))
        self.assertEqual(w.win.rows[0][-1], '●')
        self.b.seq.stop()
        screen(w, 'Settings', ('Sound','Back'))
        self.assertEqual(w.win.rows[0][-1], ' ')
        self.c.mode = ''
        self.b.record_button.press(self.b, 'test')
        self.assertNotIn('●', self.frame().splitlines()[0])

    def test_live_key_notes_do_not_linger_in_the_octave_message(self):
        from dataclasses import replace
        self.b.pads[0] = replace(self.b.pads[0], mode='gate')
        for press in 'c7':
            self.c.press(press)
        self.assertIn('F#4', self.frame())
        self.c.press('0')
        self.c.press('3')
        for size in ((25, 8), (40, 16), (80, 24), (120, 40)):
            frame = self.frame(*size)
            self.assertIn('D5', frame)
            self.assertNotIn('F#4', frame)
        self.c.press('3')
        self.assertIn('F#4', self.frame())
        self.c.press('0')
        self.c.press('7')
        self.assertNotIn('F#4', self.frame())

    def test_hidden_edits_and_warning_reset_are_blocked_after_resize(self):
        c, b = self.c, self.b
        for key in ('z', ':', 'w'):
            c.press(key)
            for size in ((25,8), (40,12), (59,16), (60,15)):
                self.assertIn('paused', self.frame(*size))
                c.press(curses.KEY_RIGHT)
                if key == 'w':
                    self.assertIsNone(c.press('z'))
                self.assertEqual(b.bounds(0), (0, 27600))
                self.assertEqual(b.input_gain, 100)
            c.press(chr(27))
            self.assertFalse(c.mode or c.monitor)
        c.press('z')
        self.assertIn('Clip 01', self.frame(60,16))
        c.press(curses.KEY_RIGHT)
        self.assertEqual(b.bounds(0)[0], 276)

    def test_input_clip_and_finish_never_overwrite_each_other(self):
        for key in 'r4':
            self.c.press(key)
        self.b.capture(np.full(1024,32767, np.int16),1)
        self.c.press('o')
        for height in range(8, 17):
            for width in (25,40,80):
                screen = self.frame(width,height)
                self.assertIn('REC 04', screen)
                self.assertIn('IN CLIP', screen)
                self.assertIn('R to finish', screen)
        self.c.press('r')
        self.assertFalse(self.b.recording)

    def test_panel_gives_the_actual_stop_gesture(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        c = p.controls = Controls(b, p.gain)
        c.press('r')
        c.press('4')
        b.capture(np.full(64, 32767, np.int16), 1)
        p.poll()
        def lcd():
            return panel_view.compact(panel_view.snapshot(p, time.monotonic()), p.display)
        self.assertIn('CLIP',lcd()[0])
        self.assertEqual(lcd()[1], 'R to finish')
        c.press('r')
        c.press('r')
        b.trigger(3, key=('midi', 1))
        p.poll()
        self.assertEqual(lcd()[1], 'Release pad')

    def test_compact_source_and_monitor_visible_before_arming(self):
        for mode, label in (('Mic', 'MIC'), ('Apps', 'APPS'), ('Bluetooth', 'BT+APPS'),
                            ('Mix', 'MIC+APPS'), ('Mix + BT', 'MIC+APPS+BT')):
            self.b.inputs.mode = mode
            for level in (0, 100):
                self.b.inputs.set_monitor(level, True)
                for size in ((25,8), (32,10), (40,12)):
                    row = self.frame(*size).splitlines()[1]
                    self.assertIn('MON R100%' if level else 'MON OFF', row)
                    self.assertIn('MIC+APP+BT' if size == (25,8) and level and mode == 'Mix + BT'
                                  else label, row)
                    if mode == 'Mix':
                        self.assertNotIn('BT', row)
                    if size == (40,12):
                        self.assertRegex(row, r'O(?:ut )?\[')
        self.b.save_error = 'No space'
        self.b.input_changed(False)
        for size in ((32,10), (40,12), (80,24)):
            view = self.frame(*size)
            self.assertIn('SAVE ERROR', view)
            self.assertIn('INPUT OFF', view)

    def test_remapped_record_gestures_and_threshold_on_small_grids(self):
        c = self.c
        c.letters['x'], c.letters['r'] = c.letters['r'], c.letters['x']
        import live_controls
        live_controls.apply(self.b, 'trigger_db', -20)
        self.assertIn('X arm', self.frame(40,12))
        c.press('x', keyboard=True)
        for size in ((25,8), (32,10), (40,12)):
            self.assertIn('X twice to latch', self.frame(*size))
        self.assertIn('X to finish', self.frame())
        c.press('4')
        for size in ((32,10), (40,12), (80,24)):
            screen = self.frame(*size)
            self.assertIn('WAIT 04', screen)
            self.assertIn('X to cancel', screen)
        self.b.capture(np.full(1024, 17000, np.int16), 1)
        for size in ((32,10), (40,12), (80,24)):
            screen = self.frame(*size)
            self.assertIn('REC 04', screen)
            self.assertIn('X to finish', screen)

    def test_strip_fixed_while_recording(self):
        c, b = self.c, self.b
        for layout in pad_layout.LAYOUTS:
            b.pad_layout = layout
            positions = []
            for key in (None, 'r', '4', 'r'):
                if key:
                    c.press(key)
                if b.recording:
                    b.capture(np.full(64, 1500, np.int16), 1)
                positions.append([next(y for y, row in enumerate(self.frame(w,h).splitlines())
                                       if 'Browse' in row) for w,h in ((40,12),(60,16),(80,24))])
            self.assertEqual(positions, [positions[0]]*4)
            self.assertIn('K Save project', self.frame())
            c.press('1')

    def test_strip_hint_prefers_learned_directions_over_arrow_aliases(self):
        import calculator
        self.c.calculator = True
        self.c.keymap.update(dict(zip('1234', calculator.NAVIGATE)))
        self.assertIn('1/2 browse  3/4 adjust', self.frame())
        overrides = {'Key X':'Navigate Right', '4':'Loop'}
        assigned = calculator.navigation_keys(self.c.keymap, overrides)
        self.assertEqual(assigned['Navigate Right'], 'Key X')
        self.assertEqual(assigned, {'Navigate Right':'Key X'})

    def test_four_by_three_key_labels_and_page_turn(self):
        self.b.pad_layout = '4x3'
        for calc in (False, True):
            self.c.calculator = calc
            for width, height in ((25,8), (60,16), (80,24)):
                screen = self.frame(width, height)
                for key in ('F10', 'F11', 'F12'):
                    self.assertIn(key, screen)
                self.assertNotIn('F10/', screen)
                if width >= 60:
                    self.assertIn('0 page', screen)
            self.c.press('0')
            self.assertIn('[13] Key 1', self.frame())
            self.assertIn('1–4 play', self.frame())
            self.c.press('0')

    def test_three_by_four_bottom_row_and_short_page(self):
        self.b.pad_layout = '3x4'
        for width, height in ((25,8), (60,16), (80,24)):
            with self.subTest(size=(width, height)):
                self.c.select(0)
                lines = self.frame(width, height).splitlines()
                rows = [next(i for i, line in enumerate(lines) if label in line)
                        for label in ('F10', '07', '04', '01+' if width == 25 else '[01]')]
                self.assertEqual(rows, sorted(set(rows)))
                self.assertIn('03', lines[rows[-1]])
                self.c.press('0')
                lines = self.frame(width, height).splitlines()
                self.assertIn('16', lines[rows[-2]])
                for pad in ('13', '14', '15'):
                    self.assertIn(pad, lines[rows[-1]])
                self.assertFalse(self.b.trigger_count)

    def test_page_two_shows_real_remapped_key(self):
        self.c.press('0')
        self.assertIn('[10] Key 1', self.frame())
        self.c.shortcuts.update({'1':'Off', '8':'Page slot 1'})
        self.assertIn('[10] Key 8', self.frame())
        self.assertNotIn('1–7 play', self.frame())

    def test_clipped_take_is_identifiable_on_four_by_four(self):
        self.b.pad_layout = '4x4'
        self.c.press('r')
        self.c.press('4')
        self.b.capture(np.full(1024,32767, np.int16),1)
        for level in (0,25,100):
            self.b.inputs.set_monitor(level, True)
            text = self.frame(25,8)
            self.assertIn('CLIP',text)
            self.assertIn('REC',text)
            self.assertIn('R to finish',text)

    def test_monochrome_strip_never_clips_the_value(self):
        b = self.b
        b.inputs.set_monitor(100)
        b.select_slot(15)
        b.record_button.strip = True
        b.record_button.index = grid_keys.RECORD_STRIP.index('monitor')
        text = self.frame(25,8).splitlines()[-2]
        self.assertIn('#16 Monitor level 100%',text)

    def test_sequence_and_record_prompts_fit_25_by_8(self):
        self.c.press(';')
        screen = self.frame(25,8)
        self.assertIn('Space Play',screen)
        self.assertIn('Esc Back',screen)
        self.c.press(chr(27))
        self.c.press('r')
        self.assertIn('Pad then R', self.frame(25,8))
        self.c.press('3')
        self.assertIn('R to finish', self.frame(25,8))

    def test_mute_on_pad_loop_and_key_strips(self):
        b, c = self.c.bank, self.c
        i = b.control_slot
        b.lengths[i] = b.positions[i] = 8
        for context in ('Control', 'Loop', 'Key'):
            b.looping[i] = context == 'Loop'
            if context == 'Key':
                b.key_mode(True)
            self.assertEqual(grid_keys.strip_context(b), context)
            items = grid_keys.control_items(b)
            self.assertEqual(items.count('mute'), 1)
            b.strip_index = items.index('mute')
            grid_keys.adjust_strip(c, 1)
            self.assertEqual(b.mute, {i})
            self.assertIn('On', grid_keys.strip_text(c))
            grid_keys.adjust_strip(c, -1)
            self.assertFalse(b.mute)
            grid_keys.run(c, 'Mute')
            grid_keys.reset_strip(c)
            self.assertFalse(b.mute)
        self.assertNotIn('mute', grid_keys.RECORD_STRIP)
        b.strip = ('level', 'menu')
        self.assertNotIn('mute', grid_keys.control_items(b))
        self.assertEqual(grid_keys.strip_context(b), 'Key')
        b.key_mode(False)
        self.assertEqual(grid_keys.control_items(b), b.strip)

    def test_default_and_custom_orders_survive_saving(self):
        with TemporaryDirectory() as path, patch.object(audio_settings, 'ROOT', Path(path)):
            default = preferences.defaults()
            self.assertEqual(grid_keys.strip_order(default), ('level', 'pitch', 'trim_start', 'trim_end',
                                                               'mode', 'pan', 'attack', 'release', 'mute', 'menu'))
            self.assertEqual(grid_keys.RECORD_STRIP, ('input_source','input_gain','monitor','trigger_db','menu'))
            self.assertEqual(quick_settings.order(default), ('volume','tempo','input','monitor','devices','sample_lock'))
            old = {'strip_level':0, 'quick_volume':0, 'other_app':True}
            file = Path(path)/'defaults.json'
            file.write_text(json.dumps(old))
            values = preferences.load()
            self.assertIn('fine',grid_keys.strip_order(values))
            self.assertIn('shutdown',quick_settings.order(values))
            preferences.save(dict(values, show_notes=True), values)
            self.assertTrue(json.loads(file.read_text())['other_app'])
            again = preferences.load()
            self.assertEqual(grid_keys.strip_order(again),grid_keys.strip_order(values))
            self.assertEqual(quick_settings.order(again),quick_settings.order(values))
            preferences.save(default, again)
            self.assertEqual(grid_keys.strip_order(preferences.load()),grid_keys.STRIP)


class MenuFlow(unittest.TestCase):
    def test_layer_addresses_in_tui_confirmations_and_history(self):
        import samples
        from sound_layers import B_OFFSET
        self.p = fixture(pad_ab=True)
        self.addCleanup(self.p.close)
        b = self.p.b
        c = self.p.controls = Controls(b, self.p.gain)
        c.win = Screen()
        b.select_layer('B')
        samples.put(b, B_OFFSET, np.ones(2000, dtype='i2'), samples.Pad(name='Flute'), 100)
        b.confirm_paste = True
        samples.edit(b, B_OFFSET, 'settings', dict(attack=3))
        self.assertIn('01B Attack', b.history_rows()[2])
        self.assertIn('#01B', b.latest_edit())
        c.shortcut(chr(25))
        c.shortcut(chr(16))
        draw(c.win, c, 12000, self.p.monitor, 'USB', False)
        self.assertIn('Replace pad 01B?', ' '.join(c.win.rows))
        c.press(chr(27))
        grid_keys.run(c, 'Duplicate')
        draw(c.win, c, 12000, self.p.monitor, 'USB', False)
        self.assertIn('Pad 01B to empty pad 02B', ' '.join(c.win.rows))
        c.press(chr(27))
        b.select_layer('A+B')
        grid_keys.adjust_strip(c, 1, key='attack')
        self.assertIn('01 A+B', b.history_rows()[2])
        self.assertIn('#01 A+B', b.latest_edit())
        self.p.enter()
        self.p.poll()
        self.assertEqual(self.p.detail[1][:2], ('Edit pad 01 A+B', 'Record'))

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = patch.object(audio_settings, 'ROOT', Path(folder.name))
        root.start()
        self.addCleanup(root.stop)
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.b.project = Path(folder.name)/'working.zip'
        self.c = self.p.controls = Controls(self.b, self.p.gain)
        self.c.win = Screen()

    def open(self, category):
        import live_menu
        self.c.press(chr(9))
        for _ in range(live_menu.ROOT.index(category)):
            self.c.press(curses.KEY_DOWN)
        return self.c.press(chr(10))

    def test_same_root_from_grid_panel_strip_and_midi(self):
        p, c, b = self.p, self.c, self.b
        b.select_slot(4)
        b.strip_index = grid_keys.control_items(b).index('menu')
        for launch in (lambda: c.press(chr(9)), lambda: c.press(chr(7)),
                       lambda: c.press(curses.KEY_UP), lambda: p.action('Menu'),
                       lambda: p.midi_menu(True)):
            launch()
            p.poll()
            self.assertTrue(p.at_root)
            self.assertEqual(p.detail[1], ('Edit pad 05', 'Record', 'Sequencer', 'Project', 'Settings', 'Back'))
            self.assertEqual(p.group, 0)
            p.navigate('Y')
            self.assertEqual(p.category, 'Record')
            c.press(curses.KEY_DOWN)
            self.assertEqual(p.category, 'Sequencer')
            c.press(chr(27))
            self.assertFalse(p.modal or c.menu.open)

    def test_quick_labels_fit_the_character_display(self):
        p = self.p
        p.open_quick()
        for n, label in enumerate(('Master vol', 'Tempo', 'Input source',
                                   'Monitor mode', 'BT devices', 'Lock pad', 'Back'), 1):
            p.poll()
            self.assertEqual(p.display[0], f'{n}/7 {label}')
            self.assertLessEqual(len(p.display[0]), 16)
            if n == 1:
                self.assertIn('Master volume', p.detail[1][0])
            p.navigate('Y')

    def test_chord_shortcut_opens_the_saved_live_page_and_goes_back_once(self):
        import terminal_ui
        import interface
        win = Screen()
        win.keypad = win.timeout = lambda value: None
        down, ok = curses.KEY_DOWN, curses.KEY_RIGHT
        keys = iter([9, ok, down, down, down, ok, down, down, ok, ok, down, ok, 27, 27, 27, 27, ord('q')])
        frames = []
        def read():
            frames.append(' '.join(win.rows))
            return next(keys)
        win.getch = read
        with patch('curses.wrapper', side_effect=lambda f: f(win)), patch('curses.curs_set'), \
                patch('curses.set_escdelay', create=True):
            terminal_ui.run(self.b, 12000, lambda: True, self.p.monitor, self.b.project,
                            self.p.gain, None, interface_settings={'theme':'mono'})
        self.assertIn('Enable chords', frames[9])
        self.assertNotIn('Tonic', frames[9])
        self.assertIn('Tonic', frames[12])
        self.assertIn('Chords', frames[13])
        self.assertIn('Key Mode', frames[14])
        self.assertTrue(self.b.chords.enabled)
        self.assertTrue(preferences.load()['chord_enabled'])

    def test_record_and_session_shortcuts_return_to_their_caller(self):
        import terminal_ui
        win = Screen()
        win.keypad = win.timeout = lambda value: None
        down = curses.KEY_DOWN
        keys = iter([9, down, 10, down, down, 10, down, down, down, 10, 27, 27, 27, 27,
                     ord(':'), 10, curses.KEY_RIGHT, ord('+'), curses.KEY_RIGHT, 27, 27, ord('q')])
        frames = []

        def read():
            frames.append(' '.join(win.rows))
            return next(keys)

        win.getch = read
        with patch('curses.wrapper', side_effect=lambda f: f(win)), patch('curses.curs_set'), \
                patch('curses.set_escdelay', create=True):
            terminal_ui.run(self.b, 12000, lambda: True, self.p.monitor, self.b.project,
                            self.p.gain, None, interface_settings={'theme': 'mono'})
        self.assertIn('Record defaults', frames[9])
        self.assertIn('Seconds per pad', frames[10])
        self.assertIn('Record defaults', frames[11])
        self.assertIn('Settings / Audio / Input', frames[15])
        self.assertIn('Input gain', frames[16])
        self.assertIn('Session adjustments', frames[20])
        self.assertEqual(self.b.input_gain, 101)
        self.assertEqual(preferences.read_all()['gain'], 101)

    def bank_session(self, keys):
        import terminal_ui
        win = Screen()
        win.keypad = win.timeout = lambda value: None
        keys = iter([*keys, ord('q')])
        frames = []

        def active():
            self.p.poll()
            return True

        def read():
            frames.append((win.rows[0], self.p.category if self.p.at_root else None))
            return next(keys)

        win.getch = read
        with patch('curses.wrapper', side_effect=lambda f: f(win)), patch('curses.curs_set'), \
                patch('curses.set_escdelay', create=True):
            terminal_ui.run(self.b, 12000, active, self.p.monitor, self.b.project,
                            self.p.gain, None, interface_settings={'theme': 'mono'})
        return frames

    def test_terminal_session_returns_to_banks_then_grid(self):
        frames = self.bank_session([9, curses.KEY_DOWN, curses.KEY_DOWN, curses.KEY_DOWN, 10, 27, 27])
        self.assertIn('Project', frames[5][0])
        self.assertEqual(frames[6][1], 'Projects')
        self.assertEqual(frames[-1], frames[0])

    def test_open_bank_returns_to_terminal_grid_without_back(self):
        import storage
        b = self.b
        other = b.project.with_name('other.zip')
        storage.save(b, b.sample_rate, other)
        down = curses.KEY_DOWN
        frames = self.bank_session([9, down, down, down, 10, 10, 10, down, 10, down, 10])
        self.assertEqual(b.project, other)
        self.assertIsNone(frames[-1][1])
        self.assertIn('other', frames[-1][0])
        self.assertFalse(self.p.controls.menu.open or self.p.modal or b.dialog_open)

    def test_next_bank_from_live_settings_returns_to_terminal_grid(self):
        import storage
        b = self.b
        other = b.project.with_name('other.zip')
        storage.save(b, b.sample_rate, other)
        down = curses.KEY_DOWN
        frames = self.bank_session([9, *([down]*4), 10, *([down]*4), 10,
                                    *([down]*5), 10, *([down]*5), 10])
        self.assertEqual(b.project, other)
        self.assertIn('other', frames[-1][0])
        self.assertFalse(self.p.controls.menu.open or self.p.modal or b.dialog_open)

    def test_direct_actions_and_return_cursor(self):
        for title, action in [('Projects','open_project'), ('Settings','Shortcuts')]:
            self.open(title)
            self.assertEqual(self.p.key, action)
            self.c.press(chr(27))
            self.assertTrue(self.p.at_root)
            self.assertEqual(self.p.category,title)
            self.c.press(chr(27))
        self.open('Sequencer')
        for key in '--\n':
            self.c.press(key)
        self.assertEqual(self.p.tool.kind,'steps')
        self.c.press(chr(27))
        self.assertEqual(self.p.key, 'steps')
        self.c.press(chr(27))
        self.assertTrue(self.p.at_root)
        self.assertEqual(self.p.category, 'Sequencer')
        self.c.press(chr(27))
        self.open('Pad')
        for key in '-\n\n':
            self.c.press(key)
        self.assertIsNotNone(self.p.editor)
        self.c.press(chr(27))
        self.assertEqual(self.p.key, 'wave_editor')
        self.c.press(chr(27))
        self.assertEqual(self.p.key, 'Trim & loop')
        self.c.press(chr(27))
        self.assertTrue(self.p.at_root)
        self.assertEqual(self.p.category, 'Pad')
        self.c.press(chr(27))
        self.assertFalse(self.p.modal or self.c.menu.open)

    def test_arm_is_the_first_record_action(self):
        self.open('Record')
        self.assertEqual(self.p.detail[1][0], 'Arm pad')
        self.assertIn('Capture mix', self.p.detail[1])
        self.c.press(chr(10))
        self.assertEqual(self.b.record_button.source, 'hat-latch')
        self.assertFalse(self.b.recording or self.p.modal or self.c.menu.open)
        self.c.press('2')
        self.assertEqual(self.b.target,1)
        self.c.press('r')
        self.assertFalse(self.b.recording)

    def test_empty_pad_offers_actions_before_editors(self):
        self.b.select_slot(7)
        self.open('Pad')
        self.assertEqual(self.p.detail[1], ('Record here', 'Load sound', 'Back'))
        self.assertNotIn('paste', self.p.groups['Pad'])
        self.p.navigate('Y')
        self.p.navigate('B')
        self.assertEqual(self.p.key, 'library')
        self.assertIn('usb_files', self.p.groups['Pad'])
        self.p.row = self.p.groups['Pad'].index('Pad sound')
        self.p.navigate('B')
        self.p.row = self.p.groups['Pad'].index('slot')
        self.p.navigate('B')
        self.p.edit_knob('slot', 0)
        self.p.navigate('B')
        self.p.poll()
        self.assertEqual(self.p.key, 'slot')
        self.p.navigate('A')
        self.assertEqual(self.p.key, 'Pad sound')
        self.p.navigate('A')
        self.assertIn('Trim & loop', self.p.groups['Pad'])

    def test_panel_browsers_and_integrated_settings_return_one_level(self):
        import live_menu
        p = self.p
        p.enter()
        for title, kind in [('Projects', 'open_project'), ('Sequencer','steps')]:
            p.group = live_menu.ROOT.index(title)
            p.navigate('B')
            p.row = p.groups[title].index(kind)
            p.navigate('B')
            self.assertEqual(p.tool.kind, kind)
            p.navigate('A')
            self.assertEqual(p.key, kind)
            p.navigate('A')
            self.assertTrue(p.at_root)
            self.assertEqual(p.category, title)
        p.group = live_menu.ROOT.index('Settings')
        p.navigate('B')
        p.row = p.groups['Settings'].index('all_settings')
        p.navigate('B')
        settings = p.tool
        for label in ('Audio','Audio status'):
            page = settings.page
            self.assertNotIn('Live controls', [item.label for item in page.items])
            page.index = next(i for i, item in enumerate(page.items) if item.label==label)
            p.navigate('B')
        p.poll()
        self.assertIn('Hz', p.display[1])
        p.navigate('A')
        self.assertIs(p.tool, settings)
        self.assertEqual(settings.page.title,'Audio')
        self.assertEqual(settings.page.items[settings.page.index].label,'Audio status')
        p.navigate('A')
        self.assertEqual(settings.page.title,'All settings')
        p.navigate('A')
        self.assertEqual(p.key, 'all_settings')
        p.navigate('A')
        self.assertTrue(p.at_root)
        self.assertEqual(p.category,'Settings')

    def test_mixer_trim_returns_to_mixer(self):
        self.c.menu.choose(self.c, 0)  # Terminal-only mixer without a live LCD menu.
        self.c.menu.row = self.c.menu.entries().index(('Slot mixer', 'mixer'))
        self.c.press(chr(10))
        self.c.press(chr(10))
        self.assertEqual(self.c.mode, 'trim')
        self.c.press(chr(27))
        self.assertEqual(self.c.mode, 'live')
        self.c.press(chr(27))
        self.assertTrue(self.c.menu.open)
        self.assertEqual(self.c.menu.group, 'Pad')

    def test_back_after_resize_still_visits_the_mixer(self):
        self.c.menu.choose(self.c, 0)  # Terminal-only mixer without a live LCD menu.
        self.c.menu.row = self.c.menu.entries().index(('Slot mixer', 'mixer'))
        self.c.press(chr(10))
        self.c.press(chr(10))
        self.c.win = Screen(40, 12)
        self.c.press(chr(27))
        self.assertEqual(self.c.mode, 'live')
        self.c.press('s')
        self.assertEqual(self.c.mode, 'live')
        self.c.press(chr(27))
        self.assertTrue(self.c.menu.open)
        self.assertEqual(self.c.menu.group, 'Pad')

    def test_controller_status_can_be_found_and_closed(self):
        grid_keys.run(self.c,'Controller status')
        self.assertEqual(self.c.menu.open,'devices')
        self.c.press(chr(27))
        self.assertFalse(self.c.menu.open)
