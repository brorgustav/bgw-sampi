import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import numpy as np
import audio_settings as audio


class Settings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = patch.object(audio, 'ROOT', Path(tmp.name))
        root.start()
        self.addCleanup(root.stop)

    def test_profile_labels_preserve_saved_choices_and_explain_overrides(self):
        import preferences
        import pi_setup
        field = preferences.FIELDS['audio']
        self.assertEqual(field.title, 'External hardware')
        self.assertEqual(pi_setup.FIELDS['audio'][0], field.title)
        self.assertEqual(field.choices, ('auto','system','hdmi','usb','i2s','pirate-dac','adafruit-bonnet'))
        for profile in field.choices:
            values = dict(audio=profile, input='', output='')
            self.assertTrue(audio.route_hint('audio', values))
            self.assertEqual(field.label(profile), audio.output_label(values))
            values['output'] = 'USB speakers'
            self.assertEqual(audio.output_label(values), 'USB speakers')
            self.assertIn('External hardware', audio.route_hint('output', values))
            self.assertIn('Audio output', audio.route_hint('audio', values))

    def test_explicit_output_beats_every_profile_and_waits_for_the_named_card(self):
        import hardware
        sd = MagicMock()
        sd.default.device = (0, 0)
        audio.save('output', 'Realtek USB2.0 Audio: Audio (hw:2,0)')
        audio.save('working-output', 'HiFiBerry DAC (hw:0,0)')
        boards = ['HiFiBerry DAC (hw:0,0)', 'MAX98357A (hw:1,0)', 'sampihdmi', 'Other USB (hw:2,0)']
        for profile in audio.PROFILES:
            with self.subTest(profile=profile):
                audio.save('audio', profile)
                sd.query_devices.return_value = [dict(name=name, max_output_channels=2) for name in boards]
                with self.assertRaisesRegex(SystemExit, 'Realtek'):
                    hardware.select(sd, 'output', None, profile)
                sd.query_devices.return_value.append(
                    dict(name='Realtek USB2.0 Audio: Audio (hw:5,0)', max_output_channels=2))
                selected = hardware.select(sd, 'output', None, profile)
                self.assertEqual(audio.output_device(sd, selected), 4)
                self.assertEqual(hardware.select(sd, 'output', 0, profile), 0)
                self.assertFalse(audio.uses_speaker(profile, 0))

    def test_adafruit_output_requires_one_real_stereo_card(self):
        import hardware
        from unittest.mock import Mock, patch
        sd = Mock()
        def card(name, count=2):
            return dict(name=name, max_output_channels=count, max_input_channels=1)
        saved = 'USB Audio (hw:1,0)'
        other = [card(saved), card('HiFiBerry DAC (hw:2,0)'), card('MAX98357A (plughw:3,0)'),
                 card('MAX98357A (hw:3,1)', 1), card('sampihdmi')]
        audio.save('input', saved)
        audio.save('audio', audio.BONNET)
        with patch.object(sd, 'query_devices', return_value=other):
            with self.assertRaisesRegex(SystemExit, '--adafruit-bonnet'):
                hardware.select(sd, 'output', None, audio.BONNET)
            for name in ('MAX98357A: HiFi (hw:7,0)', 'snd_rpi_googlevoicehat_soundcard (hw:2,0)'):
                sd.query_devices.return_value = other + [card(name)]
                selected = hardware.select(sd, 'output', None, audio.BONNET)
                self.assertEqual(selected, len(other))
                self.assertEqual(audio.output_device(sd, selected), selected)
                self.assertEqual(hardware.select(sd, 'input', None, audio.BONNET), 0)
                self.assertEqual(hardware.select(sd, 'output', 0, audio.BONNET), 0)
            sd.query_devices.return_value.append(card('MAX98357A (hw:8,0)'))
            with self.assertRaisesRegex(SystemExit, 'ambiguous'):
                hardware.select(sd, 'output', None, audio.BONNET)

    def test_device_picker_preserves_the_pcm_and_avoids_ambiguous_names(self):
        choices = ['', 'DAC (hw:3,0)', 'DAC (hw:3,1)']
        self.assertEqual(audio.saved_device_index(choices, 'DAC (hw:1,1)'), 2)
        self.assertIsNone(audio.saved_device_index(choices, 'Mic (hw:3,0)'))
        choices.append('DAC (hw:4,0)')
        self.assertIsNone(audio.saved_device_index(choices, 'DAC (hw:1,0)'))
        self.assertEqual(audio.saved_device_index(choices, 'DAC (hw:3,0)'), 1)

    def test_grid_master(self):
        from bank import Bank
        from terminal_ui import Controls
        audio.adjust('v 99')
        c = Controls(Bank(16, 8), MagicMock())
        # Typed signs now adjust the highlighted strip item. Explicitly put
        # Master first here so this test continues to exercise 1% changes.
        c.bank.strip = ('master', 'menu')
        for key, level in [('-', 98), ('=', 99), ('+', 100), ('+', 100)]:
            c.press(key)
            self.assertEqual((c.gain.level, audio.volume()), (level, level))
        self.assertEqual(c.bank.levels[0], 100)

    def test_gain(self):
        source = np.array([-30000, 0, 10000], dtype=np.int16).tobytes()
        self.assertEqual(audio.adjust('v 30'), 30)
        self.assertEqual(np.frombuffer(audio.playback_bytes(source), dtype=np.int16).tolist(),
                         [-9000, 0, 3000])
        self.assertEqual(audio.adjust('+'), 35)
        self.assertEqual(audio.adjust('-'), 30)
        with self.assertRaises(ValueError):
            audio.adjust('v 101')
        self.assertEqual(audio.volume(), 30)
        audio.adjust('v 0')
        self.assertEqual(audio.playback_bytes(source), bytes(6))

    @patch.dict(os.environ, ALSA_CONFIG_PATH='custom')
    def test_profiles(self):
        sd = MagicMock()
        sd.query_devices.return_value = [{'name':'USB'}, {'name':'vc4-hdmi: audio'},
                                         {'name':'sampihdmi', 'max_output_channels':2}]
        sd.default.device = (0, 1)
        self.assertEqual(audio.output_device(sd, None), 2)
        self.assertEqual(audio.output_device(sd, 0), 0)
        audio.save('audio', 'system')
        self.assertIsNone(audio.output_device(sd, None))
        audio.save('audio', 'hdmi')
        sd.default.device = (0, 0)
        self.assertEqual(audio.output_device(sd, None), 2)
        self.assertEqual(audio.output_device(sd, 'USB'), 'USB')
