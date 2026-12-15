import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock
from bank import Bank
from ble_midi import Inputs


class BluetoothInputs(unittest.TestCase):
    def setUp(self):
        self.m = MagicMock()
        self.m.open_input.side_effect = lambda name, callback: SimpleNamespace(
            name=name, callback=callback, close=MagicMock(), closed=False)
        self.b = Bank(16, 8)
        self.inputs = Inputs(self.m, self.b, 'nanokey', 'auto')
        self.pedal = SimpleNamespace(type='control_change',control=64,value=127)
        self.note = SimpleNamespace(type='note_on',channel=0,note=36,velocity=90)

    def poll(self, *names):
        self.m.get_input_names.return_value = ['Midi Through:0', *names]
        self.inputs.poll()

    def test_disconnect_and_return(self):
        self.poll('USB')
        self.assertIn('waiting', self.inputs.status)
        self.poll('nanoKEY:0 12:0','USB')
        ble = self.inputs.ports['BLE']
        usb = self.inputs.ports['MIDI']
        ble.callback(self.pedal)
        ble.callback(self.note)
        self.b.capture(bytes(10),1)
        usb.callback(SimpleNamespace(type='control_change',control=64,value=0))
        usb.callback(SimpleNamespace(type='note_off',channel=0,note=36))
        self.assertTrue(self.b.recording)
        self.poll('USB')
        ble.close.assert_called_once()
        self.assertFalse(self.b.recording)
        self.assertFalse(self.b.pedal)
        self.poll('USB','nanoKEY:0 94:0')
        self.assertIs(self.inputs.ports['MIDI'], usb)
        self.inputs.ports['BLE'].callback(self.note)
        self.assertEqual(self.b.positions[0],0)

    def test_ambiguous(self):
        self.poll('nanoKEY:0','nanoKEY:1')
        self.assertIn('ambiguous',self.inputs.status)
        self.m.open_input.assert_not_called()

    def test_retry(self):
        self.m.open_input.side_effect = OSError('gone')
        self.poll('nanoKEY')
        self.assertIn('retrying',self.inputs.status)
        self.assertFalse(self.inputs.ports)
