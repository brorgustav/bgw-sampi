import curses
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

import audio_settings
from bank import Bank
import calculator
import preferences
import sampi_config
import terminal_ui as ui


class Calculator(unittest.TestCase):
    def setUp(self):
        self.bank = Bank(16, 8)
        self.bank.lengths[:] = [8]*16
        self.bank.positions[:] = [8]*16
        self.controls = ui.Controls(self.bank, SimpleNamespace(level=50))

    def test_gate_pad_retriggers(self):
        import numpy as np
        from samples import Pad
        c, b = self.controls, self.bank
        b.pads[0] = Pad(mode='gate')
        b.audio[0, :8] = 2000
        out = np.empty(2, dtype='i2')
        for calc, key in [(False, '1'), (False, curses.KEY_F1), (True, '1')]:
            c.calculator = calc
            for _ in range(6):
                c.press(key)
                b.render(out, 1)
                self.assertTrue(out.any(), (calc, key))
                if key == '1':
                    c.press(key)
                    b.render(out, 1)
                    self.assertFalse(out.any())
                    continue
                self.assertEqual(b.positions[0], 2)
            if key != '1':
                c.press('p')
            b.render(out, 1)
            self.assertFalse(out.any())
        self.assertEqual(b.trigger_count, 18)

    def test_function_selection(self):
        for i in range(12):
            self.controls.press('d')
            self.controls.press(curses.KEY_F1+i)
            self.assertEqual(self.controls.selected, i)
            self.assertEqual(self.controls.mode, '')
        self.assertEqual(self.bank.positions, self.bank.lengths)
        self.controls.press('r')
        self.controls.press(curses.KEY_F1)
        self.assertEqual(self.bank.target, 0)
        self.controls.press('r')
        self.assertFalse(self.bank.recording)

    def test_layout_function_play(self):
        c, b = self.controls, self.bank
        for calc in (False, True):
            c.calculator = calc
            for layout, start in [('3x3',9), ('4x2',8), ('4x3',12), ('3x4',12), ('4x4',0)]:
                b.pad_layout = layout
                c.select(0)
                c.press('0')
                self.assertEqual(c.selected, start)
                c.press('2')
                self.assertEqual(c.selected, start+1)
                b.stop()
                for n in range(12):
                    c.press(curses.KEY_F1+n)
                    self.assertEqual(c.selected, n)
                    self.assertEqual(b.positions[n], 0)
                    b.stop()

    def test_four_by_three_extra_page_keys_and_short_last_page(self):
        self.check_twelve_pad_page('4x3', 15)

    def test_three_by_four_extra_page_keys_and_short_last_page(self):
        self.check_twelve_pad_page('3x4', 14)

    def check_twelve_pad_page(self, layout, target):
        c, b = self.controls, self.bank
        b.pad_layout = layout
        c.calculator = True
        for n, key in enumerate('/*-', 10):
            action = f'Page pad {n}'
            self.assertIn(action, calculator.ACTIONS)
            c.keymap[key] = action
            c.pad(key)
            self.assertEqual((c.selected, b.positions[n-1]), (n-1, 0))
        c.press('0')
        self.assertEqual(c.selected, target)
        for key in '/*-56789':
            c.pad(key)
        self.assertEqual((c.selected, b.trigger_count), (target, 3))
        for n, key in enumerate('1234', 12):
            c.press(key)
            self.assertEqual((c.selected, b.positions[n]), (n, 0))
        c.press('0')
        self.assertEqual((c.selected, b.trigger_count), (3, 7))

    def test_pages(self):
        press = self.controls.press
        press('4')
        self.assertEqual(self.controls.selected, 3)
        press(curses.KEY_F1)
        press('j')
        for n in range(9):
            press(str(n+1))
            self.assertEqual(self.controls.selected, n)
            self.assertEqual(self.bank.positions[n], 0)
        press('0')
        self.assertEqual(self.controls.selected, 15)
        self.assertEqual(self.bank.positions[15], 8)
        for n in range(7):
            press(str(n+1))
            self.assertEqual(self.controls.selected, 9+n)
            self.assertEqual(self.bank.positions[9+n], 0)
        press(chr(27))
        press('8')
        self.assertEqual(self.controls.selected, 15)
        self.assertEqual(self.bank.positions, self.bank.lengths)
        press('0')
        self.assertEqual(self.controls.selected, 6)
        press('0')
        press('9')
        self.assertEqual(self.controls.selected, 15)
        self.assertEqual(self.bank.positions, self.bank.lengths)
        self.controls.keymap['9'] = 'Play slot 9'
        press('9')
        self.assertEqual(self.controls.selected, 8)
        self.assertEqual(self.bank.positions[8], 0)
        press(curses.KEY_F12)
        press('1')
        self.assertEqual(self.controls.selected, 9)
        press('.')
        self.assertTrue(self.bank.looping[9])
        press(',')
        self.assertFalse(self.bank.looping[9])
        press('/')
        self.assertEqual(self.bank.chromatic, 9)
        press('/')
        self.assertIsNone(self.bank.chromatic)
        press('*')
        self.assertTrue(self.bank.sync)
        # Typed signs navigate even in Numpad mode. The device keeps its map.
        self.bank.audio[9,:8] = list(range(8))
        level = self.bank.levels[9]
        press('+')
        self.assertGreater(self.bank.levels[9], level)
        press('-')
        self.assertEqual(self.bank.levels[9], level)
        self.assertFalse(self.bank.taps)
        self.assertEqual(self.bank.audio[9,:8].tolist(), list(range(8)))
        self.controls.pad('+')
        self.assertEqual(len(self.bank.taps), 1)
        self.controls.pad('-')
        self.assertEqual(self.bank.audio[9,:8].tolist(), list(reversed(range(8))))
        press(chr(10))
        press('1')
        self.assertEqual(self.bank.target, 9)
        press(chr(13))
        self.assertFalse(self.bank.recording)
        press('j')
        press('.')
        self.assertEqual(self.bank.input_gain, 110)

    def test_three_columns(self):
        c = self.controls
        c.press('j')
        c.press(curses.KEY_RIGHT)
        self.assertEqual(self.bank.strip_index, 1)
        c.press(curses.KEY_UP)
        self.assertEqual(self.bank.pads[0].pitch, 1)
        self.assertEqual(c.selected, 0)
        c.press('0')
        c.press('7')
        self.assertEqual(c.selected, 15)
        win = MagicMock()
        win.getmaxyx.return_value = (16, 60)
        ui.draw(win,c,48000,(0,0),None,False)
        labels = {(a.args[0],a.args[1]): a.args[2] for a in win.addnstr.call_args_list}
        self.assertIn('[16]', labels[4,0])
        self.assertIn(' 10 ', labels[8,0])
        self.assertIn(' 12 ', labels[8,38])
        self.assertNotIn((4,19),labels)
        self.assertNotIn((4,38),labels)

    def test_custom_map(self):
        press = self.controls.press
        press('J')
        self.controls.keymap.update({'0': 'Play slot 16', '1': 'Play slot 3',
                                     'Enter': 'Next slot', '/': 'Disabled',
                                     '2': 'Gain up', '.': 'Record / finish'})
        press('0')
        self.assertEqual(self.controls.selected, 15)
        self.assertEqual(self.bank.positions[15], 0)
        press(chr(10))
        self.assertEqual(self.controls.selected, 0)
        press('1')
        self.assertEqual(self.bank.positions[2], 0)
        press('/')
        self.assertFalse(any(self.bank.looping))
        press('2')
        self.assertEqual(self.bank.input_gain, 110)
        self.assertFalse(self.bank.recording)

    def test_terminal_codes(self):
        for sequence, expected in [([curses.KEY_F12], curses.KEY_F12),
                                   ([curses.KEY_ENTER], 'Enter'),
                                   ([27, ord('O'), ord('q')], '1'),
                                   ([27, ord('O'), ord('k')], '+'),
                                   ([27, -1], chr(27)), ([-1], None)]:
            window = MagicMock()
            window.getch.side_effect = sequence
            self.assertEqual(ui.terminal_key(window, True), expected)

    def test_application_keypad_signs_also_work_without_calculator_mode(self):
        window = MagicMock(spec=curses.window)
        for suffix, sign in (('k', '+'), ('m', '-')):
            window.getch.side_effect = [27, ord('O'), ord(suffix)]
            self.assertEqual(ui.terminal_key(window, False), sign)
        window.getch.side_effect = [27, -1]
        self.assertEqual(ui.terminal_key(window, False), chr(27))
        window.getch.side_effect = [27, ord('p')]
        with patch('curses.ungetch') as put_back:
            self.assertEqual(ui.terminal_key(window, False), chr(27))
            put_back.assert_called_once_with(ord('p'))

    def test_saved_menu(self):
        win = MagicMock()
        win.getmaxyx.return_value = (16, 60)
        with tempfile.TemporaryDirectory() as d, patch.object(audio_settings, 'ROOT', Path(d)):
            values = preferences.read_all()
            steps = calculator.ACTIONS.index('Play slot 15') - calculator.ACTIONS.index('Page pad 1')
            win.getch.side_effect = [10, curses.KEY_DOWN, curses.KEY_DOWN, 10,
                                     *([curses.KEY_DOWN] * steps), 10, ord('s')]
            self.assertEqual(sampi_config.edit(win, 'Calculator controls', values), 'save')
            preferences.save(values, preferences.defaults())
            saved = preferences.read_all()
            self.assertTrue(saved['calculator'])
            self.assertEqual(saved['keypad_1'], 'Play slot 15')
            with self.assertRaises(ValueError):
                preferences.validate(dict(saved, keypad_1='bad action'))
            with self.assertRaises(ValueError):
                preferences.validate(dict(saved, keypad_device='/etc/passwd'))

    def test_isolation(self):
        path = '/dev/input/by-id/usb-Pad-event-kbd'
        pad = calculator.LocalPad(path, exclusive=True)
        evdev = MagicMock()
        device = evdev.InputDevice.return_value
        device.read.side_effect = [BlockingIOError(), [], OSError('gone'), []]
        with patch.dict('sys.modules', evdev=evdev):
            pad.poll()
            evdev.InputDevice.assert_called_once_with(path)
            device.grab.assert_called_once()
            self.assertEqual(pad.status, 'USB isolated')
            pad.discard()
            device.ungrab.assert_not_called()
            pad.poll()
            device.ungrab.assert_called_once()
            pad.retry = 0
            pad.poll()
            self.assertEqual(device.grab.call_count, 2)
            pad.close()
            self.assertEqual(device.ungrab.call_count, 2)
        self.controls.press('j')
        self.controls.press('2', physical=False)
        self.assertEqual(self.controls.selected, 1)
        self.controls.press('3')
        self.assertEqual(self.controls.selected, 2)

    def test_isolation_requires_stable_path(self):
        with patch.dict('sys.modules', evdev=MagicMock()) as modules:
            pad = calculator.LocalPad('/dev/input/event5', exclusive=True)
            pad.poll()
            modules['evdev'].InputDevice.assert_not_called()
        with self.assertRaises(ValueError):
            preferences.validate(dict(preferences.defaults(), exclusive_numpad=True))

    def test_trusted_pad_retry(self):
        import threading
        identity = 'bt:AA:BB:CC:DD:EE:FF'
        stop = threading.Event()
        with patch('ble_picker.ctl') as ctl:
            ctl.return_value = 'Paired: yes\nTrusted: no\nConnected: no'
            calculator.reconnect_pad(identity, stop)
            ctl.assert_called_once_with('info', identity[3:], seconds=4)
            ctl.return_value = 'Paired: yes\nTrusted: yes\nConnected: no'
            calculator.reconnect_pad(identity, stop)
            ctl.assert_called_with('connect', identity[3:], seconds=10)
            stop.set()
            calculator.reconnect_pad(identity, stop)
            self.assertEqual(ctl.call_count, 4)

    def test_bluetooth_reconnect_by_identity(self):
        identity = 'bt:AA:BB:CC:DD:EE:FF'
        preferences.validate(dict(preferences.defaults(), keypad_device=identity, exclusive_numpad=True))
        self.assertFalse(calculator.valid_device('bt:00'))
        evdev = MagicMock()
        codes = list(calculator.KEYS.values()) + [f'KEY_F{n}' for n in range(1,13)]
        evdev.ecodes = SimpleNamespace(**{key: i for i,key in enumerate(codes)})
        def device(address):
            d = MagicMock()
            d.info.bustype = 5
            d.uniq = address
            d.capabilities.return_value = {1: [evdev.ecodes.KEY_KP1]}
            d.read.side_effect = [[SimpleNamespace(type=1, value=1, code=3)], OSError('gone')]
            return d
        wrong = device('11:22:33:44:55:66')
        first, second = device(identity[3:]), device(identity[3:])
        first.close.side_effect = OSError('unplugged')
        evdev.InputDevice.side_effect = [wrong, first, second]
        pad = calculator.LocalPad(identity, exclusive=True)
        with patch.dict('sys.modules', evdev=evdev), patch('calculator.bluetooth_nodes') as nodes:
            nodes.return_value = [(identity, 'event1'), (identity, 'event3')]
            self.assertEqual(pad.poll(), '3')
            wrong.grab.assert_not_called()
            first.grab.assert_called_once()
            self.assertIsNone(pad.poll())
            self.assertFalse(pad.grabbed)
            nodes.return_value = [(identity, 'event8')]
            pad.retry = 0
            self.assertEqual(pad.poll(), '3')
            evdev.InputDevice.assert_called_with('event8')
            second.grab.assert_called_once()
            pad.close()

    def test_menu_key_roundtrip(self):
        with tempfile.TemporaryDirectory() as d, patch.object(audio_settings, 'ROOT', Path(d)):
            before = preferences.defaults()
            prefs = dict(before, keypad_plus='Open menu', keypad_decimal='Escape',
                         keypad_escape='Play selected', nav_enabled=False)
            preferences.save(prefs, before)
            loaded = preferences.read_all()
            for key in ('keypad_plus','keypad_decimal','keypad_escape','nav_enabled'):
                self.assertEqual(loaded[key], prefs[key])

    def test_mapped_escape(self):
        c = self.controls
        c.calculator = True
        c.keymap['.'] = 'Escape'
        self.bank.toggle_loop(0)
        c.menu.open = True
        c.menu.group = 'Pad'
        c.press('.')
        self.assertIsNone(c.menu.group)
        self.assertTrue(c.menu.open)
        c.pad('Escape')
        self.assertFalse(c.menu.open)
        c.press('.')
        self.assertTrue(self.bank.looping[0])
        preferences.validate(dict(preferences.defaults(), keypad_decimal='Escape',
                                  keypad_escape='Play selected'))

    def test_pi_pad_hotplug(self):
        evdev = MagicMock()
        codes = list(calculator.KEYS.values()) + [f'KEY_F{n}' for n in range(1,13)]
        evdev.ecodes = SimpleNamespace(**{key: i for i,key in enumerate(codes)})
        pad = calculator.LocalPad('/dev/input/by-id/usb-Pad-event-kbd')
        def event(code, value=1):
            return SimpleNamespace(type=1, value=value, code=code)
        device = evdev.InputDevice.return_value
        device.read.side_effect = [
            [event(999), event(3, 0), event(3, 2), event(3), event(evdev.ecodes.KEY_F12), event(evdev.ecodes.KEY_ESC), event(evdev.ecodes.KEY_BACKSPACE)],
            OSError('unplugged'), [event(4)]]
        with patch.dict('sys.modules', evdev=evdev):
            self.assertEqual(pad.poll(), '3')
            self.assertEqual(pad.poll(), 'F12')  # Remappable. Its default action is still slot 12.
            self.assertEqual(pad.poll(), 'Escape')
            self.assertEqual(pad.poll(), 'Backspace')
            self.assertIsNone(pad.poll())
            device.close.assert_called_once()
            pad.retry = 0
            self.assertEqual(pad.poll(), '4')
            pad.close()
            self.assertFalse(pad.pending)
