import curses
from types import SimpleNamespace
import unittest

from bank import Bank
from joystick import Stick
from lcd_menu import Menu


class Navigation(unittest.TestCase):
    def setUp(self):
        self.stick = Stick()
        self.stick.update(512, 512, 0)

    def test_tap_and_hold_are_distinct(self):
        s = self.stick
        s.update(1023, 512, 1)
        s.update(512, 512, 1.15)
        self.assertEqual(s.key(), curses.KEY_RIGHT)
        s.update(1023, 512, 2)
        s.update(1023, 512, 2.7)
        s.update(1023, 512, 3)
        s.update(512, 512, 4)
        self.assertEqual(s.key(), 10)
        self.assertIsNone(s.key())

    def test_lcd_slot_without_matrix(self):
        b = Bank(64, 16)
        m = Menu(b, SimpleNamespace(level=50), None)
        for t, (x, y) in enumerate([(1023,512),(512,1023),(1023,512),(1023,512),(512,0)]):
            self.stick.update(x, y, t)
            self.stick.update(512,512,t+.1)
            self.stick.lcd(m)
        self.assertEqual(b.selected, 1)
        self.assertFalse(any(b.lengths))
        self.assertIn('Slot', m.display[0])
