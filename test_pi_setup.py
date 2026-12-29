"""Check setup choices in a temporary home. Never run privileged commands."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audio_settings
import pi_setup
import preferences


class Installer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        root = patch.object(audio_settings, 'ROOT', self.root)
        root.start()
        self.addCleanup(root.stop)
        commands = patch.object(pi_setup, 'run')
        self.run = commands.start()
        self.addCleanup(commands.stop)

    def launch(self, *args):
        with redirect_stdout(io.StringIO()):
            pi_setup.main(list(args))

    def commands(self):
        return [c.args for c in self.run.call_args_list]

    @patch('pi_setup.pirate_overlay')
    def test_displays(self, overlay):
        self.launch('--pirate-audio', '--oled', '--drivers', 'selected')
        overlay.assert_called_once()
        settings = preferences.read_all()
        self.assertTrue(settings['pirate_audio'] and settings['oled'])
        self.assertFalse(settings['lcd'])
        self.assertIn('python3-pil', self.commands()[1])
        self.assertTrue(any('st7789==1.0.1' in c and 'luma.oled' in c for c in self.commands()))
        for flags in (['--joystick'], ['--button-matrix'], ['--gpio', '2,17'], ['--gpio', '13,17']):
            with self.assertRaises(ValueError):
                self.launch(*flags)

    def test_confirmed_installer_rechecks_existing_speaker_but_updates_leave_it_alone(self):
        audio_settings.save('audio', 'pirate-dac')
        with patch.object(pi_setup, 'install') as install, patch.object(pi_setup, 'wizard', return_value=True):
            self.launch('--wizard')
            self.assertTrue(install.call_args.kwargs['configure_dac'])
            self.launch('--non-interactive')
            self.assertFalse(install.call_args.kwargs['configure_dac'])

    def test_button_matrix(self):
        self.launch('--button-matrix', '--drivers', 'selected', '--startup', 'headless', '--midi', 'off')
        self.assertIn('python3-spidev', self.commands()[1])
        self.assertTrue(preferences.read_all()['button_matrix'])
        with self.assertRaises(ValueError):
            self.launch('--gpio', '7,17')

    def test_headless_waits_for_usb_without_midi_or_saved_keyboard(self):
        self.launch('--startup','headless','--midi','off','--drivers','selected')
        self.assertIn('python3-evdev',self.commands()[1])
        self.assertTrue(preferences.read_all()['all_keyboards'])

    def test_headless_gamepad_only(self):
        self.launch('--gamepad','--startup','headless','--midi','off',
                    '--drivers','selected','--no-auto-hid','--no-calculator')
        self.assertIn('python3-evdev', self.commands()[1])
        self.assertIn('bluez', self.commands()[1])
        self.assertIn(('sudo', 'systemctl', 'enable', '--now', 'bluetooth.service'), self.commands())
        current = preferences.read_all()
        self.assertEqual(current['gamepad'], 'on')
        self.assertFalse(current['all_keyboards'])
        self.assertFalse(current['calculator'])
        self.assertEqual(current['route'], 'off')

    def test_headless_additional_bluetooth_pad(self):
        import controllers
        values = preferences.defaults()
        values.update(calculator=True, extra_pads=[controllers.profile('bt:AA:BB:CC:DD:EE:FF')])
        preferences.save(values, preferences.defaults())
        self.launch('--startup', 'headless', '--midi', 'off', '--ble', 'off')
        self.assertIn(('sudo', 'systemctl', 'enable', '--now', 'bluetooth.service'), self.commands())

    def test_preview_cancel_and_conflicts(self):
        self.launch('--plan', '--rgb', '--ble', 'all')
        with patch('builtins.input', side_effect=['5','q']), self.assertRaises(SystemExit):
            self.launch('--menu')
        for flags in (['--gpio','12,13','--rgb'], ['--gpio','2,6','--lcd'],
                      ['--exclusive-numpad'], ['--startup','headless','--midi','off','--no-auto-hid']):
            with self.assertRaises(ValueError):
                self.launch(*flags)
        self.run.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_menu_and_reuse(self):
        with patch('builtins.input', side_effect=['4','5','5','6','11','3','i']):
            self.launch('--menu')
        self.assertIn(('bash', 'install-rgb.sh', '--packages-ready'), self.commands())
        self.assertIn(('bash', 'enable-startup.sh', 'tui'), self.commands())
        self.assertTrue(any('bluezero' in c for c in self.commands()))
        self.assertTrue(preferences.read_all()['rgb'])
        self.assertTrue(preferences.read_all()['lcd'])
        self.run.reset_mock()
        with patch.dict('os.environ', SAMPI_UPDATE='1'), patch('sys.stdin.isatty', return_value=True), \
                patch('builtins.input', side_effect=AssertionError):
            self.launch()
        self.assertIn('bluez', self.commands()[1])
        self.assertIn('swig', self.commands()[1])
        self.assertFalse(any('enable-startup.sh' in cmd or 'unittest' in cmd for cmd in self.commands()))

    @patch.dict('os.environ', SAMPI_UPDATE='development')
    def test_dev_update_skips_refresh_and_installed_packages(self):
        with patch('pi_setup.subprocess.run') as query:
            query.return_value.returncode = 0
            query.return_value.stdout = 'git installed\npython3-venv installed\n'
            with patch('pi_setup.packages', return_value=['git', 'python3-venv']):
                self.launch()
                self.assertFalse(any('apt-get' in cmd for cmd in self.commands()))
                self.assertIn(('sh', 'install-commands.sh'), self.commands())
                self.assertIn((pi_setup.PYTHON, 'launch_flags.py'), self.commands())
                self.run.reset_mock()
                query.return_value.returncode = 1
                query.return_value.stdout = 'git installed\n'
                self.launch()
                self.assertEqual([cmd for cmd in self.commands() if 'apt-get' in cmd],
                                 [('sudo','apt-get','install','-y','python3-venv')])

    def test_small_install_and_full_tests(self):
        self.launch('--drivers','selected','--tests','full','--audio','hdmi','--midi','usb','--no-auto-hid')
        packages = self.commands()[1]
        self.assertIn('usbutils', packages)
        for name in ('python3-evdev','python3-gpiozero','pulseaudio-utils','bluez','swig'):
            self.assertNotIn(name, packages)
        self.assertFalse(any('RPLCD' in c for c in self.commands()))
        self.assertTrue(any('unittest' in c for c in self.commands()))
        self.assertEqual(preferences.read_all()['route'], 'usb')
        self.assertEqual(audio_settings.read('audio',''), 'hdmi')

    def test_extras_and_other_defaults(self):
        orig = preferences.read_all()
        preferences.save(dict(orig, gain=150), orig)
        self.launch('--drivers','selected','--virtual-input','--gpio','17,27',
                    '--lcd','crowpi2','--numpad','/dev/input/by-id/usb-Pad-event-kbd')
        for name in ('python3-evdev','python3-gpiozero','pulseaudio-utils','i2c-tools'):
            self.assertIn(name, self.commands()[1])
        self.assertTrue(any('RPLCD' in c for c in self.commands()))
        self.assertEqual(preferences.read_all()['gain'], 150)
        self.assertTrue(preferences.read_all()['calculator'])

    def test_helper_failure_does_not_save_or_start(self):
        def fail(*cmd, **kwargs):
            if 'install-rgb.sh' in cmd:
                raise OSError('failed')
        self.run.side_effect = fail
        with self.assertRaises(OSError):
            self.launch('--rgb', '--startup', 'headless')
        self.assertFalse(preferences.read_all()['rgb'])
        self.assertFalse(any('enable-startup.sh' in c for c in self.commands()))

    def test_keypad_change_clears_grab(self):
        first = '/dev/input/by-id/usb-first-event-kbd'
        second = '/dev/input/by-id/usb-second-event-kbd'
        self.launch('--numpad', first, '--exclusive-numpad')
        self.launch('--numpad', second)
        self.assertFalse(preferences.read_all()['exclusive_numpad'])

    def test_receiver_is_explicit(self):
        self.launch('--bluetooth-audio', '--drivers', 'selected')
        apt = next(cmd for cmd in self.commands() if 'apt-get' in cmd and 'install' in cmd)
        for package in ('--no-remove','--no-install-recommends','bluez','pipewire','pipewire-pulse',
                        'wireplumber','libspa-0.2-bluetooth','pulseaudio-utils'):
            self.assertIn(package, apt)
        self.assertNotIn('pipewire-alsa', apt)
        self.assertTrue(any('bluetooth_audio.py' in cmd and 'setup' in cmd for cmd in self.commands()))
        self.run.reset_mock()
        self.launch('--non-interactive')
        self.assertFalse(any('bluetooth_audio.py' in cmd for cmd in self.commands()))
