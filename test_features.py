import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
import zipfile

import numpy as np
from bank import Bank
import hardware
import midi_settings
import storage
from ble_midi import Inputs
from ble_transport import decode
from terminal_ui import Controls


def note(i):
    return SimpleNamespace(type='note_on', note=i, velocity=100, channel=0)


class Features(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64,16)
        self.ui = Controls(self.b,SimpleNamespace(level=50))

    def take(self, data):
        self.b.record(0)
        self.b.capture(np.array(data,dtype=np.int16),1)
        self.b.release()

    def render(self,n):
        out = np.zeros(n,dtype=np.int16)
        self.b.render(out,1)
        return out.tolist()

    def test_edit_mix_undo(self):
        self.take([400,200,-200])
        self.b.change_level(0,-50)
        self.ui.press('x')
        self.ui.press('p')
        self.assertEqual(self.render(3),[-100,100,200])
        self.ui.press('d')
        self.assertEqual(self.b.lengths[0],3)
        self.ui.press('d')
        self.assertEqual(self.b.lengths[0],0)
        self.ui.press('u')
        self.ui.press('l')
        self.assertEqual(self.render(6),[-100,100,200]*2)

    def test_normalize_and_gain(self):
        self.b.input_gain = 200
        self.take([30000,-30000])
        self.assertEqual(self.b.audio[0,:2].tolist(),[32767,-32768])
        self.b.normalize = True
        self.take([10,100])
        self.assertEqual(self.b.audio[0,1],29204)
        self.take([0,0])
        self.assertEqual(self.b.audio[0,1],0)

    def test_pitch_and_stop(self):
        self.take([0,100,200,300])
        self.ui.press('c')
        self.b.midi(note(72))
        self.assertEqual(self.render(3),[0,200,0])
        self.b.midi(note(48))
        self.assertEqual(self.render(4),[0,50,100,150])
        self.ui.press('s')
        self.assertFalse(self.b.voices)

    def test_tap(self):
        self.take([1,2])
        self.b.tap(10)
        self.b.tap(10.5)
        self.b.toggle_loop()
        self.assertEqual(self.b.cycle,24000)
        self.assertFalse(self.b.tap(11))

    def test_save_compatibility(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'data.zip'
            with storage.Autosave(self.b,48000,p):
                self.take([5,6])
                self.b.change_level(0,20)
            other = Bank(64,16)
            storage.load(other,48000,p)
            self.assertEqual(other.levels[0],120)
            with zipfile.ZipFile(p,'a') as z:
                z.comment = b''
            storage.load(other,48000,p)
            self.assertEqual(other.levels[0],100)

    def test_mapped_and_multiple(self):
        self.take([12,23])
        self.b.mapping = midi_settings.validate(dict(midi_settings.DEFAULTS,play=12))
        with self.assertRaises(ValueError):
            midi_settings.validate(dict(self.b.mapping,loop=15))
        m = MagicMock()
        m.get_input_names.return_value = ['USB1','USB2']
        m.open_input.side_effect = lambda name,callback: SimpleNamespace(
            name=name,callback=callback,closed=False,close=MagicMock())
        inputs = Inputs(m,self.b,None,'all')
        inputs.poll()
        self.assertEqual(len(inputs.ports),2)
        m.get_input_names.return_value = ['USB2']
        inputs.poll()
        self.assertEqual(len(inputs.ports),1)
        next(iter(inputs.ports.values())).callback(note(12))
        self.assertEqual(self.render(2),[12,23])

    def test_ble_decode(self):
        self.assertEqual(list(decode([128,128,144,36,64,129,37,90,128,248,130,128,36,0])),
                         [[144,36,64],[144,37,90],[128,36,0]])
        self.assertEqual(list(decode([128,128,144,36])),[])

    def test_latency(self):
        pulse = np.random.default_rng(42).normal(size=1024)
        buf = np.zeros(48000)
        buf[1000:2024] = pulse
        self.assertAlmostEqual(hardware.estimate(buf,pulse,40,24000),40)
        with self.assertRaises(ValueError):
            hardware.estimate(buf*0,pulse,0,24000)

    @patch('hardware.settings.read',return_value='')
    def test_profiles(self,_):
        sd = MagicMock()
        sd.query_devices.return_value = [{'name':'USB Mic','max_output_channels':0,'max_input_channels':1},
                                          {'name':'HiFiBerry DAC','max_output_channels':2,'max_input_channels':0}]
        self.assertEqual(hardware.select(sd,'input',None,'usb'),0)
        self.assertEqual(hardware.select(sd,'output',None,'i2s'),1)
        self.assertEqual(hardware.bluetooth_profile('Raspberry Pi Zero 2 W')[1],12)

    @patch('hardware.settings.save')
    @patch('hardware.probe',side_effect=[(False,1),(True,6),(True,8),(True,9),(True,11)])
    def test_optimization(self,probe,save):
        hardware.optimize(None,None)
        save.assert_called_once_with('block',128)

    @patch('hardware.settings.read', return_value='Camera (hw:1,0)')
    def test_device_renumbering_and_ambiguity(self, _read):
        sd = MagicMock()
        names = [{'name': 'Camera (hw:3,0)', 'max_input_channels': 1}]
        sd.query_devices.return_value = names
        self.assertEqual(hardware.select(sd, 'input', None, 'auto'), 0)
        names.append({'name': 'Camera (hw:4,0)', 'max_input_channels': 1})
        with self.assertRaises(SystemExit):
            hardware.select(sd, 'input', None, 'auto')
        self.assertEqual(hardware.select(sd, 'input', 1, 'auto'), 1)

    @patch('hardware.settings.read', return_value='')
    def test_no_default(self, _read):
        sd = MagicMock()
        sd.default.device = (-1, 0)
        sd.query_devices.return_value = [{'max_input_channels': 0}, {'max_input_channels': 1}]
        self.assertEqual(hardware.select(sd, 'input', None, 'auto'), 1)
        self.assertIsNone(hardware.select(sd, 'input', None, 'system'))

    @patch('bluetooth_adapter.selected',return_value='')
    @patch('ble_midi.subprocess.run')
    def test_reconnect_only_when_disconnected(self, run, adapter):
        run.return_value.returncode = 0
        address = '00:00:00:00:00:01'
        for status, expected in [('yes', 1), ('no', 2)]:
            run.reset_mock()
            run.return_value.stdout = 'Connected: ' + status
            inputs = Inputs(MagicMock(), self.b, 'Keys', address=address)
            with patch.object(inputs.stop, 'wait', side_effect=lambda _: inputs.stop.set()):
                inputs.reconnect()
            self.assertEqual(run.call_count, expected)
            if expected == 2:
                self.assertEqual(run.call_args.args[0][-2:], ['connect', address])

    @patch('ble_transport.advertise')
    def test_peripheral_forwards_note(self, advertise):
        import ble_transport
        mido = MagicMock()
        advertise.side_effect = lambda receive: receive([128, 128, 144, 36, 100])
        with patch.dict('sys.modules', mido=mido):
            ble_transport.advertise_midi()
        mido.Message.from_bytes.assert_called_once_with([144, 36, 100])
        mido.open_output.return_value.__enter__.return_value.send.assert_called_once()
