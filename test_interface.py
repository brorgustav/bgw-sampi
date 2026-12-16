import curses
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock
from bank import Bank
import terminal_ui as ui
import interface


class Interface(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 16)
        self.c = ui.Controls(self.b, SimpleNamespace(level=55))
        self.c.win = MagicMock()
        self.c.win.getmaxyx.return_value = (16, 60)

    def test_return_and_favorite(self):
        c = self.c
        c.press(chr(9))
        c.press(chr(10))
        self.assertEqual(c.mode, 'trim')
        c.press(chr(27))
        self.assertTrue(c.menu.open)
        c.press(curses.KEY_DOWN)
        c.press('f')
        self.assertEqual(c.menu.entries()[0][1], 'e')
        self.assertEqual(c.press(chr(10)), 'sample')

    def test_compact(self):
        self.c.win.getmaxyx.return_value = (8, 28)
        ui.draw(self.c.win, self.c, 48000, (0, 0), None, False)
        text = [a.args[2] for a in self.c.win.addnstr.call_args_list]
        self.assertIn('16-', text)
        self.assertIn('01-', text)

    def test_cc_notice(self):
        self.b.meter_enabled = True
        self.b.midi(SimpleNamespace(type='control_change', control=16, value=0))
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
        self.c.win.getch.return_value = curses.KEY_ENTER
        self.c.press(ui.terminal_key(self.c.win, True))
        self.assertEqual(self.c.mode, 'trim')
        self.assertFalse(self.b.recording)
        self.assertEqual(ui.terminal_key(self.c.win, False), chr(10))
