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

    def test_hold_browses_once_without_confirming(self):
        for t in (1, 1.1, 2, 3):
            self.stick.update(1023, 512, t)
        self.stick.update(512, 512, 4)
        self.assertEqual(list(self.stick.events), ['right'])

    def test_shared_strip(self):
        import grid_keys
        from terminal_ui import Controls
        b = Bank(64, 16)
        c = Controls(b, SimpleNamespace(level=50))
        m = Menu(b, c.gain, None)
        c.selected = 3
        b.select_slot(6)
        for key in grid_keys.STRIP:
            m.poll()
            _, slot, label, value = grid_keys.strip_parts(c)
            self.assertEqual(m.display, (f'{slot:02} {label}', f'< >  {value}'))
            self.stick.events.append('right')
            self.stick.lcd(m)
        c.press(curses.KEY_RIGHT)
        self.stick.events.append('up')
        self.stick.lcd(m)
        self.assertEqual(b.pads[3].pitch, 1)
        self.assertIn('1 st', m.display[1])
        m.enter()
        self.stick.events.extend(['right', 'down'])
        self.stick.lcd(m)
        self.assertFalse(m.inside)
        self.assertEqual(m.group, 0)
