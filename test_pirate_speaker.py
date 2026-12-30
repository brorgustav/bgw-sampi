"""Synthetic Pi firmware, GPIO and PortAudio. Never touch real pins in tests."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

import audio_settings as settings
from audio_recovery import AudioStreams
import audio_status
import physical_controls
import pirate_speaker as speaker
import speaker_boot as boot
from warning_monitor import WarningMonitor


PIRATE = 'snd_rpi_hifiberry_dac: HiFiBerry DAC HiFi-0 (hw:3,0)'
BONNET = 'MAX98357A: bcm2835-i2s-HiFi HiFi-0 (hw:3,0)'
USB = 'Realtek USB2.0 Audio: Audio (hw:1,0)'
VALUES = SimpleNamespace(ACTIVE=1, INACTIVE=0)


class Line:
    def __init__(self):
        self.levels = [0]
        self.released = False

    def get_value(self, pin):
        assert pin == 25 and not self.released
        return self.levels[-1]

    def set_value(self, pin, value):
        assert pin == 25 and not self.released
        self.levels.append(value)

    def release(self):
        self.released = True


class Speaker(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.config = root / 'config.txt'
        self.config.write_text('gpio=0=op,dl\ndtoverlay=spi0-2cs,no_miso\n')
        self.enterContext(patch.object(boot, 'CONFIG', self.config))
        self.enterContext(patch.object(boot, 'CARDS', root / 'cards'))
        self.enterContext(patch.object(settings, 'ROOT', root / 'prefs'))
        self.enterContext(patch.object(settings, 'safe_mode', False))
        self.line = Line()
        self.request = self.enterContext(patch.object(speaker, 'request_line', return_value=(self.line, VALUES)))
        self.sd = Mock(PortAudioError=RuntimeError)
        self.sd.query_devices.return_value = dict(name=PIRATE)

    def test_require_known_pirate_and_never_derive_from_an_lcd_alone(self):
        self.assertIsNone(speaker.configured(settings.BONNET))
        self.assertIsNone(speaker.configured('auto', True))
        settings.save('defaults.json', '{"pirate_audio":true}')
        self.assertIsNotNone(speaker.configured(settings.BONNET))
        boot.CARDS.write_text('3 [MAX98357A]: simple-card - MAX98357A')
        self.assertIsNotNone(speaker.configured('auto'))
        self.assertIsNotNone(speaker.configured('usb'))
        boot.CARDS.write_text('0 [sndrpihifiberry]: RPi-simple - snd_rpi_hifiberry_dac')
        self.assertIsNotNone(speaker.configured('hdmi'))
        settings.safe_mode = True
        self.assertIsNone(speaker.configured(boot.PIRATE, True))
        self.request.assert_not_called()

    def test_boot_probe_is_read_only_and_distinguishes_runtime_mute(self):
        settings.save('defaults.json', '{"pirate_audio":true}')
        self.assertIn('sampi-audio adafruit-bonnet', speaker.describe(settings.BONNET))
        text = boot.plan(settings.BONNET, self.config.read_text(), mute_pirate=True)
        self.config.write_text(text)
        self.assertIn('boot mute configured', speaker.describe(settings.BONNET))
        self.assertEqual(self.config.read_text(), text)
        self.request.assert_not_called()

    def test_only_confirmed_pirate_output_enables_amplifier(self):
        for name in (None, '', BONNET, 'googlevoicehat (hw:0,0)', USB, 'sampihdmi',
                     'HifiBerry DAC+', 'HifiBerry DAC Pro (plughw:0,0)',
                     'USB HiFiBerry DAC (hw:1,0)', 'HiFiBerry DACplus (hw:0,0)'):
            self.assertFalse(speaker.pirate_output(name), name)
        self.assertTrue(speaker.pirate_output(PIRATE))
        boot.CARDS.write_text(' 3 [sndrpihifiberry]: RPi-simple - snd_rpi_hifiberry_dac')
        with patch.object(audio_status, 'pcm_name', return_value='sndrpihifiberry (hw:3,0)') as pcm:
            self.assertTrue(speaker.pirate_output('default'))
            pcm.return_value = 'sndrpihifiberry (hw:0,0)'
            self.assertFalse(speaker.pirate_output('default'))
            pcm.return_value = ''
            self.assertFalse(speaker.pirate_output('default'))

    def test_line_lifetime_and_status(self):
        amp = speaker.configured(settings.BONNET, True)
        amp.acquire()
        m = WarningMonitor(48000, 256)
        m.pirate_amp = amp
        bank = SimpleNamespace(sample_rate=48000)
        for name in (BONNET, USB, 'sampihdmi', None):
            amp.bind(name)
            self.assertIn('Pirate amp Muted', audio_status.route(bank, m, compact=True))
        self.assertEqual(self.line.levels, [0])
        amp.bind(PIRATE)
        amp.bind(PIRATE)
        self.assertIn('Pirate speaker (GPIO 25): On', audio_status.route(bank, m))
        amp.bind(None)
        amp.bind(PIRATE)
        amp.close()
        self.assertEqual(self.line.levels, [0, 1, 0, 1, 0])
        self.assertTrue(self.line.released)
        self.request.assert_called_once_with()

    def test_busy_or_unverified_line_blocks_shared_bus_but_allows_usb(self):
        self.request.side_effect = OSError('busy')
        amp = speaker.configured(settings.BONNET, True)
        with redirect_stderr(StringIO()) as errors:
            amp.acquire()
            self.sd.query_devices.return_value = dict(name=BONNET)
            with self.assertRaisesRegex(FileNotFoundError, 'GPIO 25'):
                amp.before_open(self.sd, 0)
            self.sd.query_devices.return_value = dict(name=USB)
            amp.before_open(self.sd, 1)
            self.assertEqual(errors.getvalue().count('busy'), 1)
        self.assertIn('busy', amp.error)
        self.request.side_effect = None
        amp.before_open(self.sd, 0)
        self.assertFalse(amp.error)
        amp.close()

    def test_conflicting_boot_pin_or_sampi_controls_never_get_overridden(self):
        self.config.write_text('gpio=24-26=op,dh\n')
        amp = speaker.configured(settings.BONNET, True)
        with redirect_stderr(StringIO()), self.assertRaisesRegex(FileNotFoundError, 'conflicting'):
            amp.acquire()
            amp.before_open(self.sd, 1)
        self.request.assert_not_called()
        for options, gpio in (({'led2': 25}, ()), ({'encoder_b': 25}, ()), ({}, (25, 16))):
            with self.assertRaisesRegex(ValueError, 'GPIO 25'):
                physical_controls.check_amplifier(options, gpio)
        with patch.object(physical_controls, 'bonnet_shutdown_pins', return_value=(25,)):
            with self.assertRaisesRegex(ValueError, 'GPIO 25'):
                physical_controls.check_amplifier({}, ())

    def test_bad_readback_returns_low_and_never_reenables(self):
        amp = speaker.configured(boot.PIRATE)
        amp.acquire()
        with patch.object(self.line, 'get_value', return_value=0), redirect_stderr(StringIO()):
            amp.bind(PIRATE)
            amp.bind(PIRATE)
        self.assertEqual(self.line.levels.count(1), 1)
        self.assertEqual(self.line.levels[-1], 0)
        self.assertIn('level', amp.error)
        amp.close()

    def test_output_recovery_remutes_and_preserves_volume_notifications(self):
        amp = speaker.configured(boot.PIRATE)
        amp.acquire()
        self.addCleanup(amp.close)
        monitor = WarningMonitor(48000, 256)
        audio = AudioStreams(self.sd, monitor)
        audio.amplifier = amp
        changes = []
        audio.output_changed = changes.append
        old, new = MagicMock(), MagicMock()
        old.__enter__.return_value = old
        new.__enter__.return_value = new
        old.active, new.active = False, True
        old.device = new.device = 0
        card = dict(name=PIRATE, hostapi=0, max_output_channels=2)
        self.sd.query_devices.side_effect = lambda i=None: [card] if i is None else card
        try:
            audio.start('output', Mock(side_effect=[old, new]), device=0, channels=2)
            self.assertTrue(amp.enabled)
            audio.poll()
            self.assertFalse(amp.enabled)
            audio.pending['output'].result(2)
            audio.poll()
            self.assertTrue(amp.enabled)
            self.assertEqual(changes, [PIRATE, None, PIRATE])
        finally:
            audio.close()
        self.assertEqual(self.line.levels, [0, 1, 0, 1, 0])

    def test_demo_exception_releases_muted_and_plain_bonnet_ignores_gpio25(self):
        settings.save('audio', settings.BONNET)
        self.sd.RawOutputStream.return_value = MagicMock()
        self.sd.query_devices.return_value = dict(name=BONNET)
        with speaker.output_stream(self.sd, device=0):
            self.request.assert_not_called()
        settings.save('defaults.json', '{"pirate_audio":true}')
        with self.assertRaisesRegex(ValueError, 'demo stopped'), speaker.output_stream(self.sd, device=0):
            self.assertEqual(self.line.levels, [0])
            raise ValueError('demo stopped')
        self.assertTrue(self.line.released)


class Header(unittest.TestCase):
    def test_exclusive_header_request_starts_low_and_refuses_a_kernel_consumer(self):
        lib = MagicMock()
        chip = lib.Chip.return_value.__enter__.return_value
        chip.get_info.return_value.label = 'pinctrl-bcm2711'
        info = chip.get_line_info.return_value
        info.name, info.used = 'GPIO25', False
        lines = SimpleNamespace(Direction=SimpleNamespace(OUTPUT='output'), Value=VALUES)
        with patch.dict('sys.modules', {'gpiod': lib, 'gpiod.line': lines}), \
                patch.object(Path, 'glob', return_value=[Path('/dev/gpiochip4')]):
            speaker.request_line()
            self.assertEqual(lib.LineSettings.call_args.kwargs, dict(direction='output', output_value=0))
            self.assertEqual(tuple(chip.request_lines.call_args.kwargs['config']), (25,))
            info.used, info.consumer = True, 'kernel'
            with self.assertRaisesRegex(ValueError, 'kernel'):
                speaker.request_line()
            self.assertEqual(chip.request_lines.call_count, 1)
