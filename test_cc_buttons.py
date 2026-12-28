from types import SimpleNamespace
import unittest

from bank import Bank
import live_controls as live


class ButtonTests(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64, 8)
        self.b.lengths[0] = 32

    def send(self, key, value, source='USB', channel=0):
        self.b.midi(SimpleNamespace(type='control_change', channel=channel,
                                    control=self.b.mapping[key], value=value), source)

    def state(self, key):
        if key == 'key_mode':
            return self.b.chromatic is not None
        return live.read(self.b, key)

    def test_key_mode_tap_waits_for_release(self):
        for value, expected in ((0, False), (2, False), (63, False), (127, False),
                                (1, True), (1, True), (2, True), (127, True), (0, False)):
            self.send('key_mode', value)
            self.assertEqual(self.state('key_mode'), expected, value)

    def test_press_and_release(self):
        for key in ('sync', 'normalize', 'velocity', 'mute', 'solo'):
            with self.subTest(key=key):
                for value, expected in ((0, False), (2, True), (63, True), (127, True), (1, True),
                                        (2, False), (64, False), (127, False), (63, False)):
                    self.send(key, value)
                    self.assertEqual(self.state(key), expected, value)

    def test_independent_inputs_and_reconnect(self):
        self.b.mapping = dict(self.b.mapping, mute=55)
        self.send('mute', 127)
        self.send('mute', 127, 'BLE')
        self.assertFalse(self.b.mute)
        self.send('mute', 127, channel=1)
        self.assertTrue(self.b.mute)
        self.b.disconnect('USB')
        self.send('mute', 127, 'BLE')
        self.assertTrue(self.b.mute)
        self.send('mute', 127)
        self.assertFalse(self.b.mute)

    def test_value_mode_and_pedal(self):
        self.send('pedal', 2)
        self.assertTrue(self.b.pedal)
        self.send('pedal', 1)
        self.assertFalse(self.b.pedal)
        self.b.cc_mode = 'value'
        for key in ('sync', 'key_mode', 'normalize', 'velocity', 'mute', 'solo'):
            for value in (127, 64, 63, 2, 1, 0):
                self.send(key, value)
                self.assertEqual(self.state(key), value >= 2, key)
