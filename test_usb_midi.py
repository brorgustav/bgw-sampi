import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from bank import Bank
from ble_midi import Inputs
import sampler
import storage
import usb_midi


class UsbHost(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bank = Bank(64, 16)

    def test_linux_cards(self):
        listing = """client 14: 'Midi Through' [type=kernel]
client 20: 'Keys' [type=kernel,card=1]
client 24: 'DIN' [type=kernel,card=2]
client 28: 'Pads' [type=kernel,UMP-MIDI1,card=3]
client 128: 'USB virtual' [type=user,pid=789]"""
        (self.root / 'card1').mkdir()
        (self.root / 'card1/usbid').touch()
        (self.root / 'card3').mkdir()
        (self.root / 'card3/device').symlink_to(self.root / 'usb2/2-1')
        clients = usb_midi.usb_clients(listing, self.root, self.root)
        self.assertEqual(clients, {'20', '28'})
        names = ['Keys:Port 20:0', 'DIN:Port 24:0', 'Pads:Port 28:1', 'USB virtual 128:0']
        with patch('usb_midi.usb_clients', return_value=clients), patch(
                'usb_midi.subprocess.run', return_value=SimpleNamespace(returncode=0, stdout=listing)):
            self.assertEqual(usb_midi.inputs(names), [names[0], names[2]])
            self.assertEqual(usb_midi.inputs(names, 'KEYS'), [names[0]])

    @patch('usb_midi.inputs', side_effect=lambda names, fragment: [n for n in names if 'Keys' in n])
    def test_record_and_reconnect(self, _scan):
        midi = MagicMock()
        midi.open_input.side_effect = lambda name, callback: SimpleNamespace(
            name=name, callback=callback, close=MagicMock(), closed=False)
        host = Inputs(midi, self.bank, None, 'all', usb_filter='')
        midi.get_input_names.return_value = ['Midi Through:0', 'Wireless 128:0']
        host.poll()
        self.assertFalse(host.ports)
        midi.get_input_names.return_value.append('Keys 20:0')
        host.poll()
        port = next(iter(host.ports.values()))
        port.callback(SimpleNamespace(type='control_change', control=64, value=127))
        note = SimpleNamespace(type='note_on', channel=0, note=48, velocity=100)
        port.callback(note)
        self.assertEqual(self.bank.target, 0)
        self.bank.capture(np.array([100, 200], dtype=np.int16), 1)
        midi.get_input_names.return_value = []
        host.poll()
        self.assertFalse(self.bank.recording)
        self.assertFalse(self.bank.pedal)
        port.close.assert_called_once()
        midi.get_input_names.return_value = ['Keys 24:0']
        host.poll()
        next(iter(host.ports.values())).callback(note)
        out = np.zeros(2, dtype=np.int16)
        self.bank.render(out, 1)
        self.assertEqual(out.tolist(), [100, 200])

    def test_all_note_boundaries(self):
        with patch.object(self.bank, 'play') as play, patch.object(self.bank, 'toggle_loop') as loop:
            for n in range(128):
                self.bank.midi(SimpleNamespace(type='note_on', note=n, velocity=100, channel=0))
                if 48 <= n <= 63:
                    play.assert_called_once_with(n - 48)
                    loop.assert_not_called()
                elif 64 <= n <= 79:
                    loop.assert_called_once_with(n - 64)
                    play.assert_not_called()
                else:
                    play.assert_not_called()
                    loop.assert_not_called()
                play.reset_mock()
                loop.reset_mock()

    @patch('hardware.select', return_value=None)
    @patch('sampler.output_device', return_value=None)
    def test_headless_saved_bank_without_mic(self, *_):
        path = self.root / 'bank.zip'
        storage.save(self.bank, 48000, path)
        sd = MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .005
        argv = ['sampler.py', '--headless', '--usb-midi', '--play-only', '--project', str(path)]
        with patch.dict('sys.modules', sounddevice=sd, mido=MagicMock()), patch('sys.argv', argv), \
             patch('ble_midi.Inputs') as inputs, patch('sampler.time.sleep', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                sampler.main()
        sd.RawInputStream.assert_not_called()
        self.assertTrue(inputs.call_args.args[1].readonly)
        self.assertEqual(inputs.call_args.args[-1], '')
