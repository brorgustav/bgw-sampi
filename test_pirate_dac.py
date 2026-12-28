import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import numpy as np
import audio_settings
import hardware
import pi_setup
import preferences


class Speaker(unittest.TestCase):
    def test_select(self):
        sd = Mock()
        sd.query_devices.return_value = [
            dict(name='USB Audio (hw:0,0)', max_output_channels=2, max_input_channels=1),
            dict(name='snd_rpi_hifiberry_dac: HiFiBerry DAC (hw:3,0)', max_output_channels=2,
                 max_input_channels=0)]
        with patch.object(audio_settings, 'read', side_effect=lambda k,d: 'USB Audio (hw:0,0)' if k=='input' else d):
            self.assertEqual(hardware.select(sd, 'output', None, 'pirate-dac'), 1)
            self.assertEqual(hardware.select(sd, 'input', None, 'pirate-dac'), 0)
            self.assertEqual(hardware.select(sd, 'output', 0, 'pirate-dac'), 0)
            sd.query_devices.return_value.pop()
            with self.assertRaises(SystemExit):
                hardware.select(sd, 'output', None, 'pirate-dac')

    def test_mix(self):
        pcm = np.array([[32767,32767],[-32768,-32768],[0,2000],[2000,0]], np.int16)
        audio_settings.speaker_mix(3)(pcm)
        self.assertEqual(pcm.tolist(), [[n,n] for n in (32767,-32768,1000,1000)])

    def test_profile(self):
        with patch.object(audio_settings, 'read', side_effect=lambda key, default: default):
            p = pi_setup.options(preferences.defaults(), pi_setup.parse(['--pirate-dac']))
        self.assertEqual(p['audio'], 'pirate-dac')
        self.assertFalse(p['pirate_audio'])
        p['gpio'] = '25,26'
        with self.assertRaisesRegex(ValueError, 'Pirate DAC'):
            pi_setup.validate(p)

    def test_overlay(self):
        with tempfile.TemporaryDirectory() as d, patch('pi_setup.run') as run:
            config = Path(d)/'config.txt'
            config.write_text('dtparam=audio=on\n')
            (config.parent/'overlays').mkdir()
            (config.parent/'overlays/hifiberry-dac.dtbo').touch()
            def stage(*cmd, **kwargs):
                if cmd[1] == 'cp':
                    Path(cmd[3]).write_bytes(Path(cmd[2]).read_bytes())
                if cmd[1] == 'tee':
                    Path(cmd[2]).write_bytes(kwargs['input'])
                if cmd[1] == 'mv':
                    Path(cmd[2]).replace(cmd[3])
            run.side_effect = stage
            pi_setup.pirate_dac_overlay(config)
            self.assertEqual(run.call_args_list[0].args[:2], ('sudo','cp'))
            text = config.read_text()
            self.assertIn('dtparam=audio=on', text)
            self.assertIn('dtoverlay=hifiberry-dac', text)
            self.assertIn('gpio=25=op,dh', text)
            self.assertNotIn('spi0', text)
            run.reset_mock()
            pi_setup.pirate_dac_overlay(config)
            run.assert_not_called()
            config.write_text('dtoverlay=hifiberry-dacplus\n')
            with self.assertRaises(ValueError):
                pi_setup.pirate_dac_overlay(config)
