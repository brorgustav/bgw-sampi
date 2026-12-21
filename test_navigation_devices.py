import unittest
from unittest.mock import MagicMock
from types import SimpleNamespace
import calculator
from bank import Bank
import controllers
from controller_setup import port_id, validate
from pad_navigation import Router
from terminal_ui import Controls
import preferences


class Devices(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64,8)
        self.c = Controls(self.b, None, True)
        self.c.win = MagicMock()
        self.c.win.getmaxyx.return_value = (24,80)
        self.hub = controllers.Hub(self.c, '', False, [])
        self.router = Router(self.hub, {'nav_enabled':True})
        self.pad = controllers.profile('test', True)

    def send(self, key, now, source='pad:a'):
        return self.router.handle((key, self.pad, source), now)

    def test_tap_hold_and_other_pad(self):
        self.send('0', 0)
        self.send(calculator.KeyUp('0'), .1)
        self.assertEqual(self.c.selected, 9)
        self.send('0', 1)
        self.router.tick(1.6)
        self.assertTrue(self.c.menu.open)
        self.send('2', 2)
        self.assertEqual(self.c.menu.row, 1)
        self.send('1', 2.1, 'pad:b')
        self.assertTrue(self.c.menu.open)
        self.assertEqual(self.c.menu.row, 1)
        self.router.tick(2.5)
        self.assertEqual(self.c.menu.row, 2)
        self.hub.on_disconnect('pad:a')
        self.assertIsNone(self.router.owner)
        self.assertIsNone(self.router.repeat)

    def test_double_and_timeout(self):
        self.router.options.update(nav_double=True, nav_timeout=10)
        for t in (1,1.15):
            self.send('0', t)
            self.send(calculator.KeyUp('0'), t+.05)
        self.assertTrue(self.c.menu.open)
        self.router.tick(12)
        self.assertFalse(self.c.menu.open)
        self.assertEqual(self.c.selected, 0)

    def test_navigation_play_key_triggers_on_press(self):
        self.b.positions[0] = self.b.lengths[0] = 8
        self.router.options.update(nav_hold='1', nav_double=True)
        self.send('1', 1)
        self.assertEqual(self.b.trigger_count, 1)
        self.assertEqual(self.b.positions[0], 0)
        self.send(calculator.KeyUp('1'), 1.1)
        self.router.tick(1.5)
        self.assertEqual(self.b.trigger_count, 1)

    def test_panic(self):
        self.b.lengths[0] = 8
        self.b.toggle_loop(0)
        self.send('0', 1)
        self.send('Enter', 1.1)
        self.assertFalse(any(self.b.looping))

    def test_midi_profile(self):
        self.assertEqual(port_id('Keys 20:0'), port_id('Keys 34:0'))
        self.assertNotEqual(port_id('Keys 20:0'), port_id('Keys 20:1'))
        profile = dict(alias='Kit', role='Pads', channel=2, mapping=dict(self.b.mapping, play=24))
        validate({'Keys':profile})
        self.b.lengths[0] = self.b.positions[0] = 8
        msg = SimpleNamespace(type='note_on', note=24, channel=0, velocity=100)
        self.b.midi(SimpleNamespace(type='note_on', note=48, channel=0, velocity=100), 'Keys', profile)
        self.assertEqual(self.b.positions[0], 0)
        self.b.stop()
        self.b.device_maps = True
        self.b.midi(msg, 'Keys', profile)
        self.assertEqual(self.b.positions[0], 8)
        msg.channel = 1
        self.b.midi(msg, 'Keys', profile)
        self.assertEqual(self.b.positions[0], 0)
        self.assertEqual(self.b.mapping['play'], 48)

    def test_invalid_navigation(self):
        prefs = preferences.defaults()
        prefs.update(nav_enabled=True, nav_keypad_8='Disabled')
        with self.assertRaises(ValueError):
            preferences.validate(prefs)

    def test_disconnect_leaves_nested_prompt_without_accepting(self):
        from pad_navigation import Window, NavigationLost
        self.router.open('pad:a', 1)
        win = Window(self.c.win, self.router, lambda: True)
        self.hub.poll = lambda: self.hub.on_disconnect('pad:a')
        with self.assertRaises(NavigationLost):
            win.getch()
        self.c.win.getch.assert_not_called()
        self.assertFalse(self.c.menu.open)
        self.assertIsNone(self.router.owner)
