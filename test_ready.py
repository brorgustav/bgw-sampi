import curses
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import controller_discovery as discovery
import interface
import panel_view
import rgb_matrix
from startup_status import Status
from terminal_ui import Controls
from test_standalone import fixture


class Ready(unittest.TestCase):
    def setUp(self):
        self.panel = fixture()
        self.addCleanup(self.panel.close)
        self.bank = self.panel.b

    def test_only_trusted_controllers(self):
        addresses = [f'00:00:00:00:00:0{i}' for i in range(6)]
        flags = 'Paired: yes\nTrusted: yes\nConnected: no\n'
        profiles = [discovery.MIDI_UUID, 'Name: Numpad\n'+discovery.HID[0],
                    'Name: Keyboard\n'+discovery.HID[0], 'Audio Sink', discovery.MIDI_UUID, discovery.MIDI_UUID]
        calls = []
        def ctl(command, *args, **kwargs):
            if command == 'devices':
                return '\n'.join('Device '+a+' Controller' for a in addresses)
            if command == 'info':
                i = addresses.index(args[0])
                return (flags if i != 4 else 'Connected: no\n') + profiles[i]
            calls.append(args[-1])
        with patch.object(discovery, 'ctl', ctl):
            discovery.reconnect(threading.Event(), True, True, {addresses[5]})
        self.assertEqual(calls, addresses[:2])

    def test_numpad_opt_in(self):
        v = dict(keypad_device='', extra_pads=[])
        path = '/dev/input/by-id/usb-Pad-event-kbd'
        choose = Mock(side_effect=[None,1])
        self.assertFalse(discovery.offer(None,v,choose,[path]))
        self.assertTrue(discovery.offer(None,v,choose,[path]))
        self.assertTrue(v['exclusive_numpad'] and v['calculator'])
        self.assertFalse(discovery.offer(None,v,choose,[path]))

    def test_quick_settings(self):
        c = Controls(self.bank, self.panel.gain)
        self.bank.panel = self.panel
        c.open_strip_menu()
        self.assertEqual(self.panel.category, 'Pad')
        c.press(curses.KEY_UP)
        c.press(curses.KEY_UP)
        c.press(chr(10))
        c.press(chr(10))
        self.assertEqual(self.panel.section, 'Shortcuts')
        self.assertTrue(self.panel.inside)
        self.assertEqual(self.panel.key,'volume')
        c.press(curses.KEY_LEFT)
        interface.update(c,None)
        self.assertEqual(self.panel.key, 'Shortcuts')
        c.press(curses.KEY_LEFT)
        self.assertTrue(self.panel.at_root)
        self.assertNotIn('shutdown', self.panel.shortcuts)
        self.panel.set_quick({'quick_shutdown': 9})
        self.panel.open_quick()
        self.panel.row = self.panel.groups[self.panel.category].index('shutdown')
        self.panel.navigate('B')
        self.assertEqual(self.panel.confirm[0], 'shutdown')
        self.panel.navigate('A')
        self.assertIsNone(self.panel.confirm)

    @patch('startup_status.time.monotonic',return_value=1)
    def test_splash_and_recovery(self, clock):
        b = self.bank
        b.panel = self.panel
        state = Status(b)
        state.progress(2,'Audio output')
        self.assertEqual(panel_view.snapshot(self.panel,1).page,'Startup')
        self.assertEqual(sum(bool(x) for x in rgb_matrix.snapshot(b,1).pixels),32)
        state.attempt('OLED', Mock(side_effect=OSError('missing')))
        audio = SimpleNamespace(specs={'input','output'},streams={'output':1})
        state.ready(audio)
        self.assertIn('OLED: missing',state.checks)
        self.assertIn('input waiting', [s.lower() for s in state.checks])
        clock.return_value = 4
        state.poll(audio)
        audio.streams['input'] = 1
        clock.return_value = 7
        state.poll(audio)
        self.assertEqual(state.message,'Mic connected')
        clock.return_value = 10
        state.poll(audio)
        self.assertIsNone(state.lines(10))
