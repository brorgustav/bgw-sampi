import curses
import unittest
from unittest.mock import Mock, patch

import ble_picker as picker


class Picker(unittest.TestCase):
    def setUp(self):
        self.one = picker.Device('00:00:00:00:00:01', 'Keys', True, True, False, True)
        self.two = picker.Device('00:00:00:00:00:02', 'Pads', True, False, False, True)
        self.other = picker.Device('00:00:00:00:00:03', 'Other', False, False, False, False)

    def choose(self, keys, devices=None):
        win = Mock()
        win.getmaxyx.return_value = (24,80)
        win.getch.side_effect = keys
        with patch('curses.curs_set'):
            return picker.choose(win, devices if devices is not None else [self.one,self.two,self.other])

    def test_select_and_filter(self):
        self.assertEqual(self.choose([curses.KEY_DOWN,10]), ('connect', self.two))
        self.assertEqual(self.choose([ord('2'),ord('p')]), ('pair', self.two))
        self.assertEqual(self.choose([ord('a'),ord('3'),ord('d')]), ('disconnect',self.other))
        self.assertIsNone(self.choose([ord('3'),10,27]))
        self.assertEqual(self.choose([ord('r')], []), ('scan',None))
        self.assertIsNone(self.choose([ord('q')], []))

    @patch('ble_picker.ctl')
    def test_scan(self, ctl):
        ctl.side_effect = [f'[CHG] Device {self.one.address} RSSI: -45',
                           f'Device {self.other.address} Other\nDevice {self.one.address} Unknown',
                           'Connected: no',
                           f'Name: Keys\nUUID: MIDI ({picker.MIDI_UUID.upper()})\nPaired: yes']
        self.assertEqual(picker.scan(), [self.one,self.other])

    @patch('ble_picker.subprocess.run')
    @patch('ble_picker.ctl')
    def test_previously_paired(self, ctl, run):
        ctl.side_effect = ['Paired: yes\nConnected: no','ok','Connected: yes']
        self.assertTrue(picker.apply('pair', self.one))
        run.assert_not_called()
        ctl.assert_any_call('--timeout','20','connect',self.one.address,seconds=25)

    @patch('ble_picker.subprocess.run')
    @patch('ble_picker.ctl', return_value='Paired: no')
    def test_pair_requires_confirmation(self, ctl, run):
        with patch('builtins.input', return_value='n'):
            self.assertFalse(picker.apply('pair', self.two))
        run.assert_not_called()

    @patch('ble_picker.subprocess.run')
    @patch('ble_picker.ctl')
    def test_confirm_pair(self, ctl, run):
        ctl.side_effect = ['Paired: no','Paired: yes\nConnected: yes','Connected: yes']
        with patch('builtins.input', return_value='y'):
            self.assertTrue(picker.apply('pair',self.two))
        self.assertEqual(run.call_args.args[0][-2:], ['pair', self.two.address])
