import curses
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock
from bank import Bank
import terminal_ui as ui
import interface


class Interface(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 16, pad_ab=True)
        self.b.lengths[0] = self.b.positions[0] = 100
        self.c = ui.Controls(self.b, SimpleNamespace(level=55))
        self.c.win = MagicMock()
        self.c.win.getmaxyx.return_value = (16, 60)

    def test_back_row_returns_one_level(self):
        c = self.c
        c.open_strip_menu()
        c.press(chr(10))
        for expected in (True, False):
            c.press(curses.KEY_UP)
            c.menu.draw(c.win, c, None)
            self.assertTrue(c.menu.back.selected)
            c.press(chr(10))
            self.assertIs(c.menu.open, expected)

    def test_terminal_pad_menu_links_layers_without_key_up_events(self):
        c, b = self.c, self.b
        b.ensure_b()
        from sound_layers import B_OFFSET
        b.lengths[B_OFFSET] = 100
        for action, expected in (('layer_both', 'A+B'), ('layer_a', 'A')):
            c.menu.choose(c, interface.ROOT.index('Pad'))
            c.menu.row = c.menu.entries().index(('Layers', 'Layers'))
            c.press(curses.KEY_RIGHT)
            c.menu.row = [k for _, k in c.menu.entries()].index(action)
            c.menu.draw(c.win, c, None)
            c.press(chr(10))
            self.assertEqual(b.layer_label, expected)
            self.assertFalse(b.layer_holds)

    def test_terminal_pad_menu_keeps_layer_controls_on_partially_filled_pads(self):
        c, b = self.c, self.b
        b.select_layer('B')
        b.select_layer('A+B')
        self.assertFalse(b.lengths[c.sound])
        self.assertIsNone(c.menu.choose(c, interface.ROOT.index('Pad')))
        c.menu.row = c.menu.entries().index(('Layers', 'Layers'))
        c.press(chr(10))
        self.assertIn('layer_a', [k for _, k in c.menu.entries()])

    def test_general_menu(self):
        c = self.c
        c.open_strip_menu()
        c.menu.group_row = interface.ROOT.index('Settings')
        c.press(curses.KEY_RIGHT)
        c.press(curses.KEY_RIGHT)
        c.menu.draw(c.win, c, None)
        for key in (curses.KEY_DOWN, curses.KEY_DOWN, curses.KEY_RIGHT, curses.KEY_UP):
            c.press(key)
        self.assertEqual(self.b.input_gain, 105)
        c.press(curses.KEY_LEFT)
        c.press(curses.KEY_LEFT)
        self.assertIs(c.menu.open, True)
        self.assertEqual(self.b.strip_index, 0)

    def test_return_and_favorite(self):
        c = self.c
        c.press(chr(9))
        c.menu.group_row = interface.ROOT.index('Pad')
        c.press(chr(10))
        c.press(chr(10))
        self.assertEqual(c.mode, 'trim')
        c.press(chr(27))
        self.assertTrue(c.menu.open)
        c.press(curses.KEY_DOWN)
        c.press('f')
        self.assertEqual(c.menu.entries()[0][1], 'e')
        self.assertEqual(c.press(chr(10)), 'sample')

    def test_strip_picker_follows_record_mode(self):
        import grid_keys
        for record, expected in ((False, 'pitch'), (True, 'input_gain')):
            self.b.record_button.strip = record
            self.c.press(chr(9))
            self.c.menu.group_row = interface.ROOT.index('Pad')
            self.c.press(chr(10))
            self.c.menu.row = self.c.menu.entries().index(('Control strip', 'strip'))
            self.c.press(chr(10))
            self.c.press(curses.KEY_DOWN)
            self.c.press(chr(10))
            self.assertFalse(self.c.menu.open)
            self.assertEqual(grid_keys.strip_key(self.b), expected)

    def test_compact(self):
        self.b.lengths[0] = 0
        self.c.win.getmaxyx.return_value = (8, 28)
        ui.draw(self.c.win, self.c, 48000, (0, 0), None, False)
        text = [a.args[2] for a in self.c.win.addnstr.call_args_list]
        self.assertIn('09 -', [s.strip() for s in text])
        self.assertIn('>01 -', [s.strip() for s in text])

    def test_main_monitor_button(self):
        from input_router import Inputs
        router = self.b.inputs = Inputs(self.b, 16, 'Mic', None, None)
        for size in ((8,25), (16,60), (30,90)):
            self.c.win.getmaxyx.return_value = size
            self.c.win.reset_mock()
            ui.draw(self.c.win, self.c, 48000, (0,0), None, False)
            y, x, end = self.c.monitor_button
            self.assertTrue(any(a.args[:2] == (y,x) and 'OFF]' in a.args[2] for a in self.c.win.addnstr.call_args_list))
            with unittest.mock.patch('curses.getmouse', return_value=(0,end-1,y,0,curses.BUTTON1_PRESSED)):
                self.c.press(curses.KEY_MOUSE)
            self.assertEqual(router.level,25)
            self.c.press("'")
            self.assertEqual(router.level,0)
            self.assertEqual(self.c.mode,'')

    def test_cc_notice(self):
        self.b.meter_enabled = True
        self.b.midi(SimpleNamespace(type='control_change', control=77, value=0))
        interface.update(self.c, None)
        self.assertTrue(self.c.notice)

    def test_progress(self):
        self.b.lengths[0] = 100
        self.b.trim(0, 'trim_start', 20)
        self.b.positions[0] = 60
        self.assertEqual(interface.progress(self.b, 0), .5)

    def test_keypad_enter_selects_without_recording(self):
        self.c.press('j')
        self.c.press(chr(9))
        self.c.menu.group_row = interface.ROOT.index('Pad')
        self.c.win.getch.return_value = curses.KEY_ENTER
        self.c.press(ui.terminal_key(self.c.win, True))
        self.c.press(ui.terminal_key(self.c.win, True))
        self.assertEqual(self.c.mode, 'trim')
        self.assertFalse(self.b.recording)
        self.assertEqual(ui.terminal_key(self.c.win, False), chr(10))
