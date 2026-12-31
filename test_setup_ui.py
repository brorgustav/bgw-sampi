import curses
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import audio_settings
import preferences
import sampi_config
import setup_ui


class Setup(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('hardware_setup.on_pi', return_value=False))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        mock = patch.object(audio_settings, 'ROOT', self.root)
        mock.start()
        self.addCleanup(mock.stop)
        self.sd = MagicMock()
        self.sd.PortAudioError = OSError
        self.sd.query_devices.return_value = [
            dict(name='Mic', max_input_channels=1, max_output_channels=0),
            dict(name='DAC', max_input_channels=0, max_output_channels=2)]
        self.win = MagicMock()
        self.win.getmaxyx.return_value = (18, 60)
        self.v = preferences.defaults()

    def test_import_old_numpad_profile_keeps_shared_keys_only(self):
        import json
        old = dict(self.v, keypad_plus='Navigate Down', nav_keypad_plus='Back',
                   nav_keypad_5='OK', nav_keypad_hid_up='Home')
        path = self.root / 'profile.json'
        path.write_text(json.dumps(old))
        report = setup_ui.profile_file(self.win, self.v, MagicMock(return_value=1), 1, str(path))
        self.assertIn('Imported', report)
        self.assertEqual(self.v['keypad_plus'], 'Navigate Down')
        self.assertFalse(any(k.startswith('nav_keypad_') for k in self.v))
        self.assertEqual(json.loads(path.read_text()), old)
        path.write_text(json.dumps(dict(old, unknown=True)))
        self.assertIn('do not match', setup_ui.profile_file(self.win, self.v, None, 1, str(path)))

    def test_getting_started_returns_to_setup(self):
        choose = MagicMock(side_effect=[3, None, None])
        before = self.v.copy()
        self.assertEqual(setup_ui.guided(self.win, self.v, choose), '')
        self.assertEqual(self.v, before)
        self.assertEqual(choose.call_args_list[1].args[1], 'Getting started')

    def test_first_run_stages_or_cancels(self):
        before = self.v.copy()
        message = setup_ui.first_run(self.win, self.v, MagicMock(side_effect=[1, 1, None]))
        self.assertIn('cancelled', message)
        self.assertEqual(self.v, before)
        message = setup_ui.first_run(self.win, self.v, MagicMock(side_effect=[1, 1, 1, 6]))
        self.assertIn('Press S', message)
        self.assertTrue(self.v['calculator'])
        self.assertFalse(self.v['lcd'])
        self.assertFalse(self.v['pirate_audio'])
        self.assertFalse(self.v['oled'])

    def test_guided_hid_disable_and_reenable(self):
        for choice in (2, 1):
            setup_ui.first_run(self.win, self.v, MagicMock(side_effect=[1, choice, 0, 6]))
            self.assertEqual(self.v['calculator'], choice == 1)
            self.assertEqual(self.v['all_keyboards'], choice == 1)

    def test_first_run_selects_input_and_dedicated_keypad(self):
        with patch('calculator.devices', return_value=['/dev/input/by-id/usb-pad-event-kbd']), \
             patch('calculator.stable_device', return_value=True):
            result = setup_ui.first_run(self.win, self.v,
                      MagicMock(side_effect=[3, 3, 0, 1, 0, 6]))
        self.assertIn('Press S', result)
        self.assertTrue(self.v['virtual_input'])
        self.assertTrue(self.v['bluetooth_audio'])
        self.assertEqual(self.v['keypad_device'], '/dev/input/by-id/usb-pad-event-kbd')
        self.assertTrue(self.v['exclusive_numpad'])

    def test_install_starter_sounds_is_opt_in_and_preserves_existing(self):
        values = dict(self.v, project=str(self.root/'bank.zip'), sample_dir=str(self.root/'Samples'))
        with patch.object(Path, 'home', return_value=self.root):
            cancelled = sampi_config.install_starter_sounds(self.win, values, MagicMock(return_value=0))
            self.assertIn('not installed', cancelled)
            self.assertFalse((self.root/'Pocket Orchestra.zip').exists())
            message = sampi_config.install_starter_sounds(self.win, values, MagicMock(return_value=1))
            self.assertIn('3 projects', message)
            self.assertIn('48 WAVs', message)
            bank = self.root/'Pocket Orchestra.zip'
            bank.write_bytes(b'custom')
            message = sampi_config.install_starter_sounds(self.win, values, MagicMock(return_value=1))
            self.assertIn('0 projects', message)
            self.assertEqual(bank.read_bytes(), b'custom')

    def test_first_run_audio_then_cancel_does_not_save_tested_profile(self):
        self.win.getch.return_value = 10
        with patch.dict('sys.modules', sounddevice=self.sd), patch('hardware.model', return_value='Pi'):
            result = setup_ui.first_run(self.win, self.v, MagicMock(side_effect=[0, 0, 0, None]))
        self.assertIn('cancelled', result)
        self.assertFalse((self.root / setup_ui.LAST).exists())
        self.assertEqual(self.v, preferences.defaults())

    def test_first_run_selects_midi_port(self):
        midi = MagicMock()
        midi.get_input_names.return_value = ['Midi Through:0', 'USB Keys 20:0']
        with patch.dict('sys.modules', mido=midi):
            result = setup_ui.first_run(self.win, self.v,
                      MagicMock(side_effect=[1, 4, 2, 0, 0, 0, 6]))
        self.assertIn('Press S', result)
        self.assertEqual((self.v['route'], self.v['port']), ('named', 'USB Keys 20:0'))

    def test_first_run_bluetooth_pair_and_starter_preview_are_opt_in(self):
        with patch('sampi_config.run_tool') as run, \
             patch('sampi_config.install_starter_sounds', return_value='Installed') as install:
            choose = MagicMock(side_effect=[1, 5, 1, 0, 0, 5, 3, 0, 6])
            result = setup_ui.first_run(self.win, self.v, choose)
        self.assertIn('Press S', result)
        run.assert_called_once_with(self.win, ('ble_midi.py', 'scan'))
        install.assert_called_once()
        labels = [str(c.kwargs.get('message', '')) for c in choose.call_args_list]
        self.assertTrue(any('Pairing persists' in label for label in labels))
        self.assertTrue(any('persist if setup is cancelled' in label for label in labels))

    def test_formats(self):
        def check(**kw):
            if kw['samplerate'] != 44100 or kw['channels'] != 1:
                raise OSError()
        self.sd.check_output_settings.side_effect = check
        self.assertEqual(setup_ui.formats(self.sd, 0,1,48000),
                         dict(rate=44100,in_channels=1,out_channels=1))

    def test_cancel_no_writes(self):
        self.win.getch.return_value = 27
        setup_ui.probe(self.win, self.v, MagicMock(return_value=0),self.sd)
        self.assertEqual(self.v, preferences.defaults())
        self.assertFalse(list(self.root.iterdir()))

    def test_probe_restore_and_tone(self):
        self.win.getch.side_effect = [ord('t'), 10]
        with patch('hardware.model', return_value='Pi Zero 2 W'):
            setup_ui.probe(self.win, self.v, MagicMock(return_value=0),self.sd)
        self.assertEqual(self.v['block'],512)
        self.assertEqual(self.v['output'],'DAC')
        self.assertFalse((self.root/'output').exists())
        self.sd.RawOutputStream.return_value.__enter__.return_value.write.assert_called_once()

    def test_test_audio_tone_and_accept_by_direction(self):
        self.win.getch.side_effect = [ord('-'), curses.KEY_RIGHT, ord('+'), curses.KEY_RIGHT]
        self.assertTrue(setup_ui.test_streams(self.win, self.sd, 0, 1,
                        dict(rate=48000, in_channels=1, out_channels=2), 256))
        self.sd.RawOutputStream.return_value.__enter__.return_value.write.assert_called_once()
        other = preferences.defaults()
        setup_ui.guided(self.win, other, MagicMock(return_value=1))
        self.assertEqual(other, self.v)

    def test_busy_audio_keeps_settings(self):
        self.sd.RawInputStream.side_effect = OSError('busy')
        with patch.dict('sys.modules', sounddevice=self.sd):
            message = setup_ui.guided(self.win, self.v, MagicMock(side_effect=[0,0,0,1]))
        self.assertIn('kept', message)
        self.assertEqual(self.v, preferences.defaults())

    def test_export_import(self):
        profile = self.root/'test.json'
        with patch('setup_ui.prompt', return_value=str(profile)):
            setup_ui.profiles(self.win, dict(self.v, gain=125), MagicMock(return_value=0))
            setup_ui.profiles(self.win,self.v,MagicMock(return_value=1))
        self.assertEqual(self.v['gain'],125)
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)

    def test_advanced(self):
        self.win.getch.side_effect = [9, curses.KEY_END, curses.KEY_RIGHT, curses.KEY_END, curses.KEY_RIGHT, 27]
        sampi_config.edit(self.win, 'Sound and devices', self.v)
        self.assertEqual(self.v['out_channels'],1)
