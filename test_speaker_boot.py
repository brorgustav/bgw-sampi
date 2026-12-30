"""Only use synthetic firmware files and simulated privileged commands."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import audio_settings
from audio_settings import BONNET
import pi_setup
import physical_controls
import preferences
import speaker_boot as boot


class Firmware(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / 'config.txt'
        self.config.write_bytes(b'dtparam=audio=on\r\n[all]\r\ndtoverlay=spi0-2cs,no_miso\r\n')
        self.overlays = self.root / 'overlays'
        self.overlays.mkdir()
        (self.overlays / 'max98357a.dtbo').write_bytes(b'no-sdmode\0')
        (self.overlays / 'hifiberry-dac.dtbo').touch()
        for setting in (patch.object(boot, 'CONFIG', self.config),
                        patch.object(audio_settings, 'ROOT', self.root / 'user'),
                        patch.dict(os.environ, {'SAMPI_UPDATE': ''})):
            setting.start()
            self.addCleanup(setting.stop)
        self.commands = []

    def simulate(self, *cmd, **kwargs):
        self.commands.append(cmd)
        if cmd[:2] == ('sudo', 'cp'):
            Path(cmd[3]).write_bytes(Path(cmd[2]).read_bytes())
        elif cmd[:2] == ('sudo', 'tee'):
            Path(cmd[2]).write_bytes(kwargs['input'])
        elif cmd[:2] == ('sudo', 'mv'):
            Path(cmd[2]).replace(cmd[3])
        elif cmd[:2] == ('sudo', 'unlink'):
            Path(cmd[2]).unlink()

    def test_switch_managed_dac_only_and_restore_exactly(self):
        original = self.config.read_bytes()
        boot.configure(boot.PIRATE, self.simulate)
        before = self.config.read_bytes() + b'# User preference\r\ngpu_mem=64\r\n'
        self.config.write_bytes(before)
        boot.configure(BONNET, self.simulate)
        after = self.config.read_bytes()
        self.assertTrue(after.startswith(original))
        self.assertTrue(after.endswith(b'# User preference\r\ngpu_mem=64\r\n'))
        self.assertEqual(after.count(b'dtoverlay=max98357a,no-sdmode'), 1)
        self.assertNotIn(b'hifiberry', after)
        self.assertNotIn(b'gpio=25', after)
        self.assertEqual({p.read_bytes() for p in self.root.glob('config.txt.sampi-dac-*')},
                         {original, before})
        self.commands.clear()
        boot.configure(BONNET, self.simulate)
        self.assertFalse(self.commands)
        boot.configure(boot.PIRATE, self.simulate)
        self.assertEqual(self.config.read_bytes(), before)

    def test_compatible_existing_overlays_are_untouched(self):
        for line in ('dtoverlay = max98357a', 'dtoverlay=max98357a,no-sdmode # manual',
                     'dtoverlay=googlevoicehat-soundcard'):
            text = '# My config\n' + line + '\n'
            self.assertEqual(boot.plan(BONNET, text), text)
        text = 'dtoverlay=hifiberry-dac,24db_digital_gain\ngpio=25=op,dh\n'
        self.assertEqual(boot.plan(boot.PIRATE, text), text)

    def test_paired_bonnet_drives_only_gpio25_low_and_switches_back_exactly(self):
        for nl in ('\n', '\r\n'):
            with self.subTest(newline=nl):
                initial = nl.join(('gpio=0=op,dl', '[all]', 'dtoverlay=spi0-2cs,no_miso', ''))
                pirate = boot.plan(boot.PIRATE, initial)
                paired = boot.plan(BONNET, pirate, mute_pirate=True)
                self.assertTrue(paired.startswith(initial))
                self.assertEqual(list(boot.amp_rules(paired)), [boot.MUTE])
                self.assertIn('dtoverlay=max98357a,no-sdmode', paired)
                self.assertNotIn('gpio=4=', paired)
                self.assertNotIn('hifiberry', paired)
                self.assertEqual(boot.plan(BONNET, paired, mute_pirate=True), paired)
                self.assertEqual(boot.plan(BONNET, paired), paired)
                self.assertEqual(boot.plan(boot.PIRATE, paired), pirate)
                self.assertEqual(boot.plan(BONNET, paired, mute_pirate=False), boot.plan(BONNET, initial))
                self.assertEqual(boot.plan(boot.PIRATE, paired + '# user' + nl), pirate + '# user' + nl)

    def test_custom_gpio25_declarations_and_edited_mute_are_never_overwritten(self):
        for line in ('gpio=25=op,dh', 'gpio=25=ip', 'gpio = 4,25 = op,dh',
                     'gpio=22-27=ip,pu', 'dtoverlay=gpio-shutdown,gpio_pin=25'):
            self.config.write_text(line + '\n')
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, 'GPIO 25'):
                boot.configure(BONNET, self.simulate, mute_pirate=True)
            self.assertEqual(self.config.read_text(), line + '\n')
        guarded = boot.plan(BONNET, '', mute_pirate=True)
        for bad in (guarded.replace(boot.MUTE, 'gpio=25=ip'), guarded + '\n' + guarded):
            with self.assertRaisesRegex(ValueError, 'GPIO 25'):
                boot.plan(boot.PIRATE, bad)
        self.assertFalse(self.commands)

    def test_install_pair_preserves_inputs_lcd_buttons_and_skips_boot_changes_on_update(self):
        before = dict(preferences.defaults(), pirate_audio=True, pirate_buttons='legacy',
                      output='USB DAC', input='Mic', virtual_input=True, mixed_input=True)
        preferences.save(before, preferences.defaults())
        original = self.config.read_bytes()
        with patch.object(pi_setup, 'run', self.simulate), redirect_stdout(StringIO()):
            pi_setup.main(['--adafruit-bonnet', '--plan'])
            self.assertEqual(self.config.read_bytes(), original)
            self.assertFalse(self.commands)
            pi_setup.main(['--adafruit-bonnet'])
            self.assertEqual(preferences.read_all(), dict(before, audio=BONNET))
            self.assertEqual(list(boot.amp_rules(self.config.read_text())), [boot.MUTE])
            self.assertTrue(self.config.read_bytes().startswith(original))
            self.assertEqual([p.read_bytes() for p in self.root.glob('config.txt.sampi-dac-*')], [original])
            self.commands.clear()
            pi_setup.main(['--adafruit-bonnet'])
            with patch.object(boot, 'prepare', side_effect=AssertionError('unexpected boot edit')):
                pi_setup.main(['--non-interactive'])
            self.assertFalse(any(c[:2] in (('sudo', 'cp'), ('sudo', 'tee'), ('sudo', 'mv')) for c in self.commands))

    def test_custom_or_ambiguous_audio_fails_before_installing(self):
        for lines in ('dtoverlay = hifiberry-dac # manual',
                      'dtoverlay=hifiberry-dacplus', 'dtoverlay=iqaudio-dac',
                      '[all]\n# Sampi Pirate Audio Speaker DAC\ndtoverlay=hifiberry-dac\ngpio=25=ip',
                      'dtoverlay=max98357a\ndtoverlay=googlevoicehat-soundcard'):
            self.config.write_text(lines)
            with self.subTest(lines=lines), patch.object(pi_setup, 'run', self.simulate), \
                    redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, 'conflicting I2S'):
                pi_setup.main(['--adafruit-bonnet'])
            self.assertEqual(self.config.read_text(), lines)
            self.assertFalse(self.commands)
            self.assertFalse(audio_settings.ROOT.exists())

    def test_firmware_errors_leave_config_alone(self):
        original = self.config.read_bytes()
        overlay = self.overlays / 'max98357a.dtbo'
        overlay.write_bytes(b'old overlay')
        with self.assertRaisesRegex(ValueError, 'no-sdmode'):
            boot.configure(BONNET, self.simulate)
        overlay.unlink()
        with self.assertRaisesRegex(ValueError, 'Missing max98357a'):
            boot.configure(BONNET, self.simulate)
        self.assertFalse(self.commands)
        self.assertEqual(self.config.read_bytes(), original)

    def test_bad_backup_aborts_before_staging(self):
        def bad_copy(*cmd, **kwargs):
            self.assertEqual(cmd[:2], ('sudo', 'cp'))
            Path(cmd[3]).write_bytes(b'truncated')
        before = self.config.read_bytes()
        with self.assertRaisesRegex(ValueError, 'verify the boot backup'):
            boot.configure(BONNET, bad_copy)
        self.assertEqual(self.config.read_bytes(), before)

    def test_incomplete_stage_or_concurrent_edit_never_replaces_config(self):
        for concurrent in (False, True):
            before = self.config.read_bytes()
            def writer(*cmd, **kwargs):
                self.simulate(*cmd, **kwargs)
                if cmd[1] == 'tee':
                    (self.config if concurrent else Path(cmd[2])).write_bytes(b'other contents')
            with self.assertRaisesRegex(ValueError, 'changed during setup'):
                boot.configure(BONNET, writer)
            self.assertEqual(self.config.read_bytes(), b'other contents' if concurrent else before)
            self.assertFalse(list(self.root.glob('*.tmp')))
            self.assertNotIn('mv', [cmd[1] for cmd in self.commands])

    def test_installer_preserves_devices_and_does_not_reedit_on_updates(self):
        original = dict(preferences.defaults(), output='USB DAC', input='USB Mic', oled=True,
                        bluetooth_audio=True, virtual_input=True, route='all')
        preferences.save(original, preferences.defaults())
        with patch.object(pi_setup, 'run', self.simulate), redirect_stdout(StringIO()):
            pi_setup.main(['--adafruit-bonnet', '--plan'])
            self.assertFalse(self.commands)
            self.assertEqual(preferences.read_all(), original)
            pi_setup.main(['--adafruit-bonnet'])
            self.assertEqual(preferences.read_all(), dict(original, audio=BONNET))
            self.assertIn('dtoverlay=max98357a,no-sdmode', self.config.read_text())
            self.assertFalse(any('bluetooth_audio.py' in cmd for cmd in self.commands))
            self.commands.clear()
            pi_setup.main(['--audio', BONNET])
            with patch.object(boot, 'prepare', side_effect=AssertionError('unexpected boot edit')):
                pi_setup.main(['--non-interactive'])
            self.assertFalse(any(c[:2] in (('sudo', 'cp'), ('sudo', 'tee'), ('sudo', 'mv')) for c in self.commands))

    def test_preset_and_pin_conflicts(self):
        p = pi_setup.options(preferences.defaults(), pi_setup.parse(['--preset', BONNET]))
        self.assertEqual(p['audio'], BONNET)
        self.assertFalse(p['pirate_audio'])
        with patch.object(physical_controls, 'bonnet_shutdown_pins', return_value=()):
            pi_setup.validate(dict(p, gpio='4,25'))
        for pin in (18, 19, 20, 21):
            for override in (dict(gpio=f'{pin},17'), dict(footswitch=pin), dict(led1=pin)):
                with self.subTest(override=override), self.assertRaisesRegex(ValueError, 'Adafruit'):
                    pi_setup.validate(dict(p, **override))

    def test_existing_driver_extra_shutdown_gpio(self):
        meta = self.root / 'device-tree'
        for node, pin in (('max98357a', 4), ('voicehat-codec', 16)):
            tree = meta / node
            (tree / node).mkdir(parents=True)
            data = b'\x00\x00\x00\x01' + pin.to_bytes(4, 'big') + bytes(4)
            (tree / node / 'sdmode-gpios').write_bytes(data)
            pins = physical_controls.bonnet_shutdown_pins(tree)
            self.assertEqual(pins, (pin,))
            with patch.object(physical_controls, 'bonnet_shutdown_pins', return_value=pins):
                with self.assertRaisesRegex(ValueError, 'Bonnet'):
                    preferences.validate(dict(preferences.defaults(), audio=BONNET, led1=pin))

    def test_setup_preview_before_any_packages_are_installed(self):
        result = subprocess.run([sys.executable, '-B', '-S', 'pi_setup.py', '--adafruit-bonnet', '--plan'],
                                cwd=Path(pi_setup.__file__).parent, env=dict(os.environ, HOME=str(self.root)),
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Adafruit Speaker Bonnet', result.stdout)
        self.assertFalse((self.root / '.config').exists())
