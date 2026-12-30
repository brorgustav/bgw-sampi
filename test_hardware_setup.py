"""Simulate installation on a Pi. No real command, bus, radio or boot file is used."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import audio_settings
import bluetooth_audio
import controllers
import hardware_setup as hw
import pi_setup
import preferences
import sampi_config
import speaker_boot


class Requirements(unittest.TestCase):
    def setUp(self):
        self.old = preferences.defaults()

    def want(self, **kw):
        return hw.requested(dict(self.old, **kw), self.old)

    def test_device_families(self):
        for key, value, feature in (
                ('button_matrix', True, 'spi'), ('joystick', True, 'spi'), ('rgb', True, 'rgb'),
                ('lcd', True, 'lcd'), ('oled', True, 'oled'), ('pirate_audio', True, 'pirate_audio'),
                ('gpio', '17,27', 'gpio'), ('led3', 26, 'gpio'), ('encoder2_a', 19, 'gpio'),
                ('footswitch', 21, 'gpio'), ('calculator', True, 'hid'), ('gamepad', 'on', 'hid'),
                ('route', 'usb', 'midi'), ('clock_output', 'Clock', 'midi'), ('ble', 'Keys', 'bluez'),
                ('alsa_start', True, 'alsa'), ('alsa_link', True, 'alsa'), ('audio', 'usb', 'usb'), ('audio', 'pirate-dac', 'pirate-dac'),
                ('audio', audio_settings.BONNET, audio_settings.BONNET), ('virtual_input', True, 'virtual')):
            with self.subTest(key=key, value=value):
                self.assertIn(feature, self.want(**{key: value}))
        self.assertEqual(self.want(button_matrix=True, joystick=True), {'spi'})
        self.assertEqual(self.want(gamepad='on', bluetooth_enabled=False), {'radio', 'hid'})
        self.assertNotIn('bluez', self.want(bluetooth_enabled=False, ble='Keys'))
        self.assertTrue({'server', 'virtual', 'bluez', 'receiver'} <= self.want(
            virtual_input=True, bluetooth_audio=True))

    def test_skip_removals_and_unrelated_maintenance(self):
        pad = controllers.profile('bt:00:11:22:33:44:55')
        self.assertEqual(self.want(extra_pads=[pad]), {'hid', 'bluez'})
        self.old.update(lcd=True, oled=True, button_matrix=True, rgb=True, virtual_input=True, extra_pads=[pad])
        with patch.object(hw, 'on_pi', side_effect=AssertionError('unexpected probe')):
            for change in (dict(volume=37), dict(rgb=False, oled=False, lcd=False, button_matrix=False),
                           dict(extra_pads=[dict(pad, name='New name')]), dict(extra_pads=[]),
                           dict(virtual_input=False), dict(screen_rotate=180)):
                self.assertFalse(hw.plan_changes(dict(self.old, **change), self.old).needed)
        with patch.object(hw, 'on_pi', return_value=False), patch.object(hw, 'inspect') as inspect:
            self.assertFalse(hw.plan_changes(dict(self.old, joystick=True), self.old).needed)
            inspect.assert_not_called()

    def test_shared_installer_and_minimal_dependencies(self):
        opts = pi_setup.options(self.old, pi_setup.parse(['--drivers', 'selected', '--oled',
            '--pirate-audio', '--ble', 'peripheral', '--bluetooth-audio']))
        apt = pi_setup.packages(opts)
        self.assertEqual(apt.count('python3-pil'), 1)
        self.assertEqual(apt.count('python3-spidev'), 1)
        self.assertFalse(set(hw.SERVER).intersection(apt))
        self.assertNotIn('pipewire-alsa', apt)
        self.assertTrue({'python3-gi','libspa-0.2-bluetooth','pulseaudio-utils'} <= set(apt))
        self.assertTrue({'bluezero', hw.ST7789, 'luma.oled'} <=
                        set(hw.packages(hw.installed_features(opts), 'pip')))
        self.assertEqual(hw.packages({'hid'}), ['python3-evdev'])
        self.assertEqual(hw.packages({'gpio'}), ['python3-gpiozero'])

    def test_dpkg_only_requests_missing(self):
        result = Mock(returncode=1, stdout='a installed\nc config-files\n')
        with patch('subprocess.run', return_value=result):
            self.assertEqual(hw.missing_packages(['a', 'b', 'c']), ['b', 'c'])
            result.returncode = 2
            result.stderr = 'dpkg database busy'
            with self.assertRaisesRegex(ValueError, 'database busy'):
                hw.missing_packages(['b'])


class SimulatedPi(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / 'config.txt'
        self.original = b'# Original\r\ndtparam=audio=on\r\n'
        self.config.write_bytes(self.original)
        overlay = self.root / 'overlays'
        overlay.mkdir()
        (overlay / 'spi0-2cs.dtbo').touch()
        (overlay / 'hifiberry-dac.dtbo').touch()
        (overlay / 'max98357a.dtbo').write_bytes(b'no-sdmode\0')
        self.enterContext(patch.object(speaker_boot, 'CONFIG', self.config))
        self.enterContext(patch.object(audio_settings, 'ROOT', self.root / 'settings'))
        self.enterContext(patch.object(bluetooth_audio, 'policy', return_value=self.root/'policy'))
        self.model = self.enterContext(patch('hardware.model', return_value='Raspberry Pi Zero 2 W'))
        self.enterContext(patch.object(hw, 'BUS_DEVICE', {k:self.root/k for k in ('spi','i2c')}))
        self.which = self.enterContext(patch('shutil.which', return_value='/usr/bin/command'))
        self.command = self.enterContext(patch('subprocess.run', side_effect=AssertionError('unexpected command')))
        self.packages = self.enterContext(patch.object(hw, 'missing_packages', return_value=[]))
        self.mod = self.enterContext(patch.object(hw, 'module_ready', return_value=True))
        self.version = self.enterContext(patch('importlib.metadata.version', return_value='1.0.1'))
        self.services = self.enterContext(patch.object(hw, 'service_ready', return_value=True))
        self.ok = self.enterContext(patch.object(hw, 'command_ok', return_value=True))
        self.run = self.enterContext(patch.object(hw, 'run_command', side_effect=self.simulate))
        self.old = preferences.read_all()
        self.enterContext(redirect_stdout(StringIO()))

    def simulate(self, *cmd, **kwargs):
        if cmd[:2] == ('sudo', 'cp'):
            Path(cmd[3]).write_bytes(Path(cmd[2]).read_bytes())
        elif cmd[:2] == ('sudo', 'tee'):
            Path(cmd[2]).write_bytes(kwargs['input'])
        elif cmd[:2] == ('sudo', 'mv'):
            Path(cmd[2]).replace(cmd[3])
        elif cmd[:2] == ('sudo', 'raspi-config'):
            hw.BUS_DEVICE[cmd[-2].removeprefix('do_')].touch()

    def cmds(self):
        return [call.args for call in self.run.call_args_list]

    def test_switch_speaker_and_repair_same_priority(self):
        # The LCD is independent. A saved MAX98357A override must survive
        # switching the boot driver to the Pirate board and back.
        cards = self.root/'cards'
        cards.write_text('0 [MAX98357A]: simple-card - MAX98357A\n1 [vc4hdmi]: vc4-hdmi')
        self.enterContext(patch.object(speaker_boot, 'CARDS', cards))
        self.enterContext(patch('os.geteuid', return_value=1000))
        old = dict(self.old, audio=audio_settings.BONNET, output='MAX98357A (hw:0,0)', pirate_audio=True)
        preferences.save(old, self.old)
        before = speaker_boot.plan(old['audio'], self.original.decode()).encode()
        self.config.write_bytes(before)
        with patch('builtins.input', return_value='n'), self.assertRaisesRegex(SystemExit, 'unchanged'):
            audio_settings.main('sampi-audio', ['pirate-dac'])
        self.assertEqual(preferences.read_all(), old)
        self.assertEqual(self.config.read_bytes(), before)
        self.run.assert_not_called()
        with patch('builtins.input', return_value='y') as ask:
            audio_settings.main('sampi-audio', ['pirate-dac'])
            ask.assert_called_once()
        expected = dict(old, audio='pirate-dac')
        self.assertEqual(preferences.read_all(), expected)
        self.assertIn(b'gpio=25=op,dh', self.config.read_bytes())
        self.assertNotIn(b'max98357a', self.config.read_bytes())
        self.assertEqual([cmd[1] for cmd in self.cmds()], ['cp', 'tee', 'mv'])
        self.run.reset_mock()
        staged = hw.inspect({'pirate-dac'})
        self.assertFalse(staged.needed)
        self.assertTrue(staged.reboot)
        self.assertIn('Reboot', staged.ready_message)
        cards.write_text('0 [sndrpihifiberry]: RPi-simple - snd_rpi_hifiberry_dac')
        with patch('builtins.input', side_effect=AssertionError('unexpected prompt')):
            audio_settings.main('sampi-audio', ['pirate-dac'])
            audio_settings.main('sampi-audio', [])
        self.run.assert_not_called()
        self.assertFalse(hw.inspect({'pirate-dac'}).reboot)
        # Reproduce a priority saved independently by an older command.
        self.config.write_bytes(before)
        with patch('builtins.input', return_value='yes'):
            audio_settings.main('sampi-audio', ['pirate-dac'])
        self.assertIn(b'hifiberry-dac', self.config.read_bytes())
        self.assertEqual(preferences.read_all(), expected)

    def test_speaker_conflicts_and_failed_install_keep_previous_priority(self):
        self.enterContext(patch('os.geteuid', return_value=1000))
        self.config.write_text('dtoverlay=iqaudio-dac\n')
        with self.assertRaisesRegex(ValueError, 'conflicting I2S'):
            audio_settings.select_priority('pirate-dac')
        self.config.write_bytes(self.original)
        audio_settings.save('defaults.json', '{"footswitch":25}')
        with self.assertRaisesRegex(ValueError, '25'):
            audio_settings.select_priority('pirate-dac')
        self.run.assert_not_called()
        audio_settings.save('defaults.json', '{}')
        self.run.side_effect = OSError('boot volume unavailable')
        with patch('builtins.input', return_value='yes'), self.assertRaises(OSError):
            audio_settings.select_priority('pirate-dac')
        self.assertEqual(preferences.read_all()['audio'], 'auto')
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_external_hardware_can_be_installed_while_usb_stays_selected(self):
        saved = dict(self.old, audio='pirate-dac', pirate_audio=True)
        usb = dict(saved, output='USB')
        self.assertEqual(hw.requested(usb, saved), {'alsa'})
        self.assertEqual(hw.requested(saved, usb), {'alsa', 'pirate-dac'})
        self.assertEqual(hw.requested(usb, dict(usb, audio='auto')), {'alsa', 'pirate-dac'})
        self.assertFalse(hw.requested(dict(saved, volume=42), saved))
        with self.assertRaisesRegex(ValueError, 'External hardware'):
            hw.speaker_features(self.old)

    def test_guard_works_in_either_setup_order_and_speaker_repair(self):
        both = dict(self.old, audio=audio_settings.BONNET, pirate_audio=True)
        bonnet = dict(both, pirate_audio=False)
        lcd = dict(both, audio='auto')
        self.assertNotIn('pirate_mute', hw.requested(bonnet))
        self.assertNotIn('pirate_mute', hw.requested(lcd))
        self.assertIn('pirate_mute', hw.requested(both, bonnet))
        self.assertIn('pirate_mute', hw.requested(both, lcd))
        self.assertNotIn('pirate_mute', hw.requested(dict(both, volume=42), both))
        self.assertEqual(hw.speaker_features(both), {audio_settings.BONNET, 'pirate_mute'})
        (self.root/'overlays'/'max98357a.dtbo').write_bytes(b'no-sdmode')
        self.config.write_text(speaker_boot.plan(audio_settings.BONNET, self.original.decode()))
        before = self.config.read_bytes()
        plan = hw.inspect(hw.speaker_features(both))
        self.assertEqual(self.config.read_bytes(), before)
        self.assertTrue(plan.reboot)
        self.assertIn('GPIO 25', ' '.join(plan.details()))
        hw.execute(plan)
        self.assertEqual(list(speaker_boot.amp_rules(self.config.read_text())), [speaker_boot.MUTE])
        self.assertTrue(self.config.read_bytes().startswith(before))
        self.assertFalse(hw.inspect(hw.speaker_features(both)).needed)

    def test_terminal_check_and_repair_never_change_preferences(self):
        self.mod.return_value = False
        with patch('os.geteuid', return_value=1000), patch('builtins.input', return_value='n') as ask, \
                patch.object(hw, 'execute') as apply, patch('preferences.save') as save:
            with patch('sys.argv', ['sampi-config', '--check-hardware']):
                sampi_config.main()
                ask.assert_not_called()
                apply.assert_not_called()
            with patch('sys.argv', ['sampi-config', '--install-hardware']):
                sampi_config.main()
                apply.assert_not_called()
                ask.return_value = 'y'
                sampi_config.main()
                apply.assert_called_once()
                self.assertIn('python3-evdev', apply.call_args.args[0].apt)
            save.assert_not_called()

    def test_combined_display_and_bonnet_once(self):
        new = dict(self.old, pirate_audio=True, oled=True, audio=audio_settings.BONNET)
        plan = hw.plan_changes(new, self.old)
        self.assertTrue(plan.reboot)
        self.assertEqual(plan.buses, ('i2c', 'spi'))
        self.assertEqual(self.config.read_bytes(), self.original)
        self.run.assert_not_called()
        hw.execute(plan)
        final = self.config.read_bytes()
        self.assertTrue(final.startswith(self.original))
        self.assertIn(b'dtoverlay=max98357a,no-sdmode', final)
        self.assertIn(hw.SPI_RULE.encode(), final)
        self.assertNotIn(b'\n', final.replace(b'\r\n', b''))
        backup, = self.root.glob('config.txt.sampi-*')
        self.assertEqual(backup.read_bytes(), self.original)
        self.assertEqual(sum(cmd[1] == 'cp' for cmd in self.cmds()), 1)
        self.assertEqual(len([c for c in self.cmds() if 'raspi-config' in c]), 2)
        self.run.reset_mock()
        again = hw.plan_changes(new)
        self.assertFalse(again.needed)
        hw.execute(again)
        self.run.assert_not_called()

    def test_crowpi_restores_only_sampi_owned_spi(self):
        self.config.write_bytes(hw.display_config(self.config, self.original, pirate=True))
        hw.execute(hw.inspect({'spi'}))
        self.assertNotIn(b'no_miso', self.config.read_bytes())
        self.assertTrue(self.config.read_bytes().startswith(self.original))
        self.config.write_text('dtoverlay=spi0-2cs,no_miso\n')
        with self.assertRaisesRegex(ValueError, 'Custom SPI0'):
            hw.inspect({'spi'})
        self.config.write_text('dtoverlay=spi0-1cs\n')
        with self.assertRaisesRegex(ValueError, 'Custom SPI0'):
            hw.inspect({'pirate_audio'})

    def test_abort_if_firmware_changes_between_review_and_install(self):
        plan = hw.inspect({'pirate_audio', 'pirate-dac'})
        self.config.write_bytes(b'other changes\n')
        with self.assertRaisesRegex(ValueError, 'changed'):
            hw.execute(plan)
        self.run.assert_not_called()

    def test_apt_pip_dedup_and_bus_backup(self):
        self.mod.return_value = False
        self.packages.side_effect = lambda packages: packages
        plan = hw.inspect({'oled', 'lcd', 'gpio', 'hid', 'peripheral'})
        self.assertEqual(plan.apt.count('i2c-tools'), 1)
        self.assertEqual(plan.buses, ('i2c',))
        with patch.object(sys, 'prefix', str(self.root)):
            hw.execute(plan)
        update, install, pip, bluezero, check, backup, bus = self.cmds()
        self.assertEqual(update, ('sudo','apt-get','update'))
        self.assertIn('--no-remove', install)
        self.assertIn('python3-evdev', install)
        self.assertIn('python3-gpiozero', install)
        self.assertEqual(pip[:4], (sys.executable,'-m','pip','install'))
        self.assertIn('RPLCD', pip)
        self.assertNotIn('bluezero', pip)
        self.assertEqual(bluezero[-2:], ('--no-deps','bluezero'))
        self.assertIn('gpiozero', check[-1])
        self.assertEqual(backup[:2], ('sudo', 'cp'))
        self.assertEqual(bus[-2:], ('do_i2c', '0'))
        self.assertFalse(plan.reboot)

    def test_rgb_service_skips_build_when_ready(self):
        self.assertFalse(hw.inspect({'rgb'}).needed)
        self.ok.assert_called_with('bash', 'install-rgb.sh', '--check')
        self.ok.return_value = False
        plan = hw.inspect({'rgb'})
        self.assertEqual(plan.services, ('rgb',))
        hw.execute(plan, background=True)
        self.assertEqual(self.cmds(), [('bash','install-rgb.sh','--packages-ready','--non-interactive')])
        self.model.return_value = 'Raspberry Pi 5'
        with self.assertRaisesRegex(ValueError, 'Pi 5'):
            hw.inspect({'rgb'})

    def test_receiver_preflight_precedes_packages_and_policy(self):
        self.services.return_value = False
        self.packages.side_effect = lambda packages: packages
        plan = hw.inspect({'receiver'})
        self.assertTrue(set(hw.SERVER) <= set(plan.apt))
        hw.execute(plan)
        preflight, update, install, bluetooth, setup = self.cmds()
        self.assertEqual(preflight[-2:], ('bluetooth_audio.py', 'preflight'))
        self.assertEqual(update[-1], 'update')
        self.assertIn('--no-install-recommends', install)
        self.assertNotIn('pipewire-alsa', install)
        self.assertIn('bluetooth.service', bluetooth)
        self.assertEqual(setup[-2:], ('bluetooth_audio.py', 'setup'))
        self.packages.side_effect = None
        self.services.return_value = True
        bluetooth_audio.policy().write_text(bluetooth_audio.RULE)
        self.assertFalse(hw.inspect({'receiver'}).needed)
        bluetooth_audio.policy().write_text('# custom')
        with self.assertRaisesRegex(ValueError, 'custom WirePlumber'):
            hw.inspect({'receiver'})

    def test_application_capture_keeps_existing_server(self):
        self.assertFalse(hw.inspect({'virtual'}).needed)
        self.ok.assert_called_once_with('pactl', 'info')
        self.ok.return_value = False
        self.which.return_value = None
        self.packages.side_effect = lambda packages: packages
        plan = hw.inspect({'virtual'})
        self.assertTrue(set(hw.SERVER) <= set(plan.apt))
        self.assertEqual(plan.services, ('server',))
        hw.execute(plan)
        self.assertTrue(any(c[:4] == ('systemctl','--user','enable','--now') for c in self.cmds()))
        self.assertNotIn('bluetooth', str(self.cmds()))

    def test_missing_python_driver_keeps_pip_in_venv(self):
        self.version.return_value = '0.0.1'
        plan = hw.inspect({'pirate_audio'})
        self.assertEqual(plan.pip, (hw.ST7789,))
        with patch.object(sys, 'prefix', sys.base_prefix), self.assertRaisesRegex(ValueError, 'virtual environment'):
            hw.execute(plan)
        self.run.assert_not_called()



class Headless(unittest.TestCase):
    @patch('subprocess.run')
    def test_background_sudo_has_no_prompt(self, run):
        run.side_effect = subprocess.CalledProcessError(1, ['sudo'], stderr=b'sudo: a password is required')
        with self.assertRaisesRegex(ValueError, 'sampi-config over SSH'):
            hw.run_command('sudo', 'apt-get', 'update', background=True)
        self.assertEqual(run.call_args.args[0][:2], ['sudo', '-n'])
        self.assertEqual(run.call_args.kwargs['stdin'], subprocess.DEVNULL)
