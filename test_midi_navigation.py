from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_standalone import fixture


class Navigation(unittest.TestCase):
    def setUp(self):
        self.panel = fixture()
        self.addCleanup(self.panel.close)
        self.bank = self.panel.b
        clock = patch('bank_midi.time')
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.monotonic.return_value = 0

    def send(self, cc, value, source='USB'):
        self.bank.midi(SimpleNamespace(type='control_change', channel=0,
                                       control=cc, value=value), source)

    def poll(self, now):
        self.clock.monotonic.return_value = now
        self.bank.poll_navigation(self.panel)

    def tap(self, cc):
        self.send(cc,2)
        self.send(cc,1)
        self.bank.poll_navigation(self.panel)

    def test_tap_and_hold(self):
        self.send(99,2)
        self.poll(.599)
        self.assertEqual(self.bank.strip_index,0)
        self.send(99,127)
        self.poll(.6)
        self.assertTrue(self.panel.open)
        self.send(99,1)
        self.poll(.8)
        self.assertFalse(self.panel.inside)
        self.tap(99)
        self.assertTrue(self.panel.inside)
        self.tap(100)
        self.assertEqual(self.panel.row,1)
        self.tap(101)
        self.assertEqual(self.panel.row,0)
        self.tap(98)
        self.assertFalse(self.panel.inside)
        self.tap(99)
        self.send(98,2)
        self.poll(1.41)
        self.assertFalse(self.panel.modal)
        self.send(98,0)
        self.poll(2)
        self.assertEqual(self.bank.strip_index,0)
        self.tap(99)
        self.assertEqual(self.bank.strip_index,1)
        self.tap(98)
        self.assertEqual(self.bank.strip_index,0)

    def test_release_before_poll_does_not_confirm(self):
        self.panel.action('Copy')
        self.bank.select_slot(6)
        self.panel.action('Paste')
        self.assertTrue(self.panel.confirm)
        self.send(99,127)
        self.clock.monotonic.return_value = .6
        self.send(99,0)
        self.poll(1)
        self.assertFalse(self.bank.lengths[6])
        self.assertIsNone(self.panel.confirm)
        self.assertTrue(self.panel.open)
        self.tap(99)
        self.tap(68)
        self.assertFalse(self.panel.modal)

    def test_repeat_accelerates_and_stops(self):
        self.send(100,2)
        self.poll(0)
        self.assertEqual(self.bank.levels[0],95)
        self.poll(.59)
        self.assertEqual(self.bank.levels[0],95)
        self.poll(.6)
        self.poll(.7)
        self.assertEqual(self.bank.levels[0],90)
        self.poll(3)
        self.poll(3.07)
        self.assertEqual(self.bank.levels[0],80)
        self.send(100,1)
        self.poll(4)
        self.assertEqual(self.bank.levels[0],80)

    def test_remap_disconnect_and_stop(self):
        self.bank.mapping = dict(self.bank.mapping,right=20)
        self.send(20,2,'BLE')
        self.send(101,2)
        self.poll(0)
        self.bank.disconnect('BLE')
        self.poll(1)
        self.assertFalse(self.panel.open)
        self.assertEqual(self.bank.levels[0],110)
        self.bank.stop()
        self.poll(2)
        self.assertEqual(self.bank.levels[0],110)
        self.tap(20)
        self.assertEqual(self.bank.strip_index,1)
