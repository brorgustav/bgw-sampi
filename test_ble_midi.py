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
        self.note = SimpleNamespace(type='note_on',channel=0,note=48,velocity=90)

    def poll(self, *names):
        self.m.get_input_names.return_value = ['Midi Through:0', *names]
        self.inputs.poll()

    def test_auto_does_not_follow_its_own_clock(self):
        self.b.clock_out = SimpleNamespace(target='Virtual: Sampi Clock')
        self.poll('RtMidi Output Client:Sampi Clock 128:0','USB piano 24:0')
        self.assertEqual(self.inputs.ports['MIDI'].name,'USB piano 24:0')

    def test_advertiser_alongside_usb(self):
        from unittest.mock import patch
        self.inputs.usb, self.inputs.usb_filter = 'all', ''
        name = 'RtMidi Output Client:Sampi BLE 129:0'
        with patch('usb_midi.inputs', return_value=['Keyboard']):
            self.poll(name, 'Keyboard')
        self.assertEqual(self.m.open_input.call_count, 2)
        callback = next(call.kwargs['callback'] for call in self.m.open_input.call_args_list
                        if call.args == (name,))
        callback(self.note)
        self.assertEqual(self.inputs.last_note, 48)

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
        usb.callback(SimpleNamespace(type='note_off',channel=0,note=48))
        self.assertTrue(self.b.recording)
        self.poll('USB')
        ble.close.assert_called_once()
        self.assertFalse(self.b.recording)
        self.assertFalse(self.b.pedal)
        self.poll('USB','nanoKEY:0 94:0')
        self.assertIs(self.inputs.ports['MIDI'], usb)
        self.inputs.ports['BLE'].callback(self.note)
        self.assertEqual(self.b.positions[0],0)

    def test_unplug_close_error_and_stale_callback(self):
        self.poll('Keys 20:0')
        old = self.inputs.ports['MIDI']
        old.callback(self.pedal)
        old.close.side_effect = OSError('gone')
        self.poll('Keys 24:0')
        old.callback(self.pedal)
        self.assertFalse(self.b.pedal)
        self.inputs.ports['MIDI'].callback(self.pedal)
        self.assertTrue(self.b.pedal)

    def test_watchdog_only_expires_sensing_ports(self):
        self.poll('Keys')
        port = self.inputs.ports['MIDI']
        self.poll('Keys')
        port.close.assert_not_called()
        from unittest.mock import patch
        with patch('ble_midi.time.monotonic',return_value=1):
            port.callback(SimpleNamespace(type='active_sensing'))
        with patch('ble_midi.time.monotonic',return_value=6):
            self.poll('Keys')
        port.close.assert_called_once()
        self.assertIsNot(self.inputs.ports['MIDI'],port)

    def test_ambiguous(self):
        self.poll('nanoKEY:0','nanoKEY:1')
        self.assertIn('ambiguous',self.inputs.status)
        self.m.open_input.assert_not_called()

    def test_retry(self):
        self.m.open_input.side_effect = OSError('gone')
        self.poll('nanoKEY')
        self.assertIn('retrying',self.inputs.status)
        self.assertFalse(self.inputs.ports)

    def test_hotplug_all_with_note_feedback(self):
        self.inputs = Inputs(self.m, self.b, None, 'all')
        self.poll()
        self.assertFalse(self.inputs.ports)
        self.poll('nanoKEY:0', 'USB')
        self.assertIn('nanoKEY', str(self.inputs))
        self.b.lengths[0] = self.b.positions[0] = 4
        self.inputs.ports['port:nanoKEY:0'].callback(self.note)
        self.assertEqual(self.b.positions[0], 0)
        self.assertIn('Note 48', str(self.inputs))
        self.poll()
        self.assertFalse(self.inputs.ports)

    def test_scan_race_keeps_working_inputs_and_recovers(self):
        self.poll('Keys')
        usb = self.inputs.ports['MIDI']
        self.m.get_input_names.side_effect = [
            ValueError('MidiOutAlsa::getPortName'), ['Keys', 'nanoKEY']]
        self.inputs.poll()
        self.assertIn('retrying', self.inputs.status)
        usb.close.assert_not_called()
        usb.callback(self.note)
        self.assertEqual(self.inputs.last_note, 48)
        self.inputs.poll()
        self.assertIs(self.inputs.ports['MIDI'], usb)
        self.assertIn('BLE', self.inputs.ports)

    def test_invalid_port_on_open_and_close(self):
        create = self.m.open_input.side_effect
        self.m.open_input.side_effect = ValueError('Invalid port')
        self.poll('Keys')
        self.assertFalse(self.inputs.connections)
        self.m.open_input.side_effect = create
        self.poll('Keys')
        port = self.inputs.ports['MIDI']
        port.callback(self.pedal)
        port.close.side_effect = ValueError('Invalid port')
        self.poll('New keys')
        self.assertFalse(self.b.pedal)
        self.assertEqual(self.inputs.ports['MIDI'].name, 'New keys')
