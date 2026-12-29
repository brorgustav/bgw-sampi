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
        self.assertEqual(list(self.stick.events), [('right', False)])

    def test_noise_and_bounce(self):
        s = self.stick
        for t, x, y in [(1, 900, 512), (1.1, 900, 512), (2, 1023, 512),
                        (2.03, 512, 512), (3, 1023, 990), (3.1, 1023, 990)]:
            s.update(x, y, t)
        self.assertFalse(s.events)
        for t, x in [(4, 1023), (4.06, 1023), (4.07, 512), (4.08, 1023), (4.2, 1023)]:
            s.update(x, 512, t)
        self.assertEqual(list(s.events), [('right', False)])

    def test_custom_threshold(self):
        s = Stick(90)
        for t, x in [(0, 512), (1, 950), (1.1, 950), (2, 1000), (2.1, 1000)]:
            s.update(x, 512, t)
        self.assertEqual(list(s.events), [('right', False)])
        self.assertAlmostEqual(s.threshold, 460.8)

    def test_key_mode_holds_one_step_until_neutral(self):
        from test_standalone import fixture
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        s = self.stick
        b.key_mode_button('hold', True)
        for t in (1, 1.05, 1.35, 1.5):
            s.update(512, 0, t)
        s.lcd(p)
        b.key_mode_button('hold', False)
        s.update(512, 0, 1.8)
        s.lcd(p)
        self.assertEqual((b.chromatic, b.pads[0].transpose, b.levels[0]), (None, 12, 100))
        for t in (2, 2.05):
            s.update(512, 512, t)
        for t in (3, 3.05, 3.35):
            s.update(512, 0, t)
        s.lcd(p)
        self.assertEqual(b.levels[0], 110)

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
            _, _, label, value = grid_keys.strip_parts(c)
            self.assertEqual(m.display, ('Sample #7', f'{label} {value}'))
            self.stick.events.append(('right', False))
            self.stick.lcd(m)
        c.press(curses.KEY_RIGHT)
        self.stick.events.append(('up', False))
        self.stick.lcd(m)
        self.assertEqual(b.pads[6].pitch, 1)
        self.assertIn('1 st', m.display[1])
        m.enter()
        self.stick.events.extend([('right', False), ('down', False)])
        self.stick.lcd(m)
        self.assertFalse(m.inside)
        self.assertEqual(m.group, 0)


class Calibration(unittest.TestCase):
    def calibrate_windows(self, windows, prompts):
        import joystick
        import json
        from unittest.mock import patch
        raw = iter(value for window in windows for pair in window for value in pair)
        with patch('time.sleep'), patch('builtins.input', side_effect=prompts) as ask, patch(
                'joystick.audio_settings.save') as save, patch('builtins.print'):
            joystick.calibrate(lambda channel: next(raw))
        return ask.call_count, json.loads(save.call_args.args[1])

    points = [[510, 512], [30, 512], [980, 512], [510, 20], [510, 980]]
    noisy = [[0, 0], [1023, 1023]] * 12 + [[512, 512]]

    def test_isolated_spikes(self):
        windows = [[p]*21 + [[0, 1023]]*4 for p in self.points]
        self.assertEqual(self.calibrate_windows(windows, ['']*5), (5, self.points))

    def test_retry_current_direction(self):
        windows = [[p]*25 for p in self.points]
        windows[2:2] = [self.noisy]*3
        self.assertEqual(self.calibrate_windows(windows, ['']*6), (6, self.points))

    def test_settles_without_reprompt(self):
        windows = [self.noisy] + [[p]*25 for p in self.points]
        self.assertEqual(self.calibrate_windows(windows, ['']*5), (5, self.points))


class OffsetRelease(unittest.TestCase):
    def test_crowpi_release_and_four_directions(self):
        import json
        from unittest.mock import patch
        points = [[509, 3], [774, 516], [249, 516], [508, 768], [509, 255]]
        with patch('joystick.audio_settings.read', return_value=json.dumps(points)):
            stick = Stick()
        stick.update(509, 3, 0)
        for t, point in enumerate(points[1:], 1):
            stick.update(*point, t)
            stick.update(*point, t+.05)
            stick.update(508, 8, t+.1)
            stick.update(509, 3, t+.8)
        self.assertEqual(list(stick.events), [(d, False) for d in ('left', 'right', 'up', 'down')])

    def test_released_instead_of_right_is_rejected(self):
        from joystick import axes
        with self.assertRaises(ValueError):
            axes([[509, 3], [773, 516], [508, 8], [508, 768], [509, 255]])
