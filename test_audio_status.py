"""Audio status must describe what opened, never change the selected hardware."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import audio_settings
import audio_status
import speaker_boot
import preferences
import sampi_config
from warning_monitor import WarningMonitor


class Route(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mock = patch.object(audio_settings, 'ROOT', self.root)
        mock.start()
        self.addCleanup(mock.stop)
        self.args = SimpleNamespace(input=None, output=None, in_channels=0, out_channels=0,
                                    auto_rate=True, auto_buffer=False)
        self.bank = SimpleNamespace(sample_rate=44100, inputs=SimpleNamespace(mode='Mic'))
        self.monitor = m = WarningMonitor(44100, 512)
        m.names = ['USB mic', 'USB DAC']
        m.streams = [SimpleNamespace(channels=1, latency=.01), SimpleNamespace(channels=2, latency=.02)]
        m.automatic = audio_status.automatic(self.args, 'auto')
        m.audio_profile = 'auto'
        m.performance = 'economy (Auto)'

    def test_speaker_mismatch_reboot_recovery_and_busy_card(self):
        b, m = self.bank, self.monitor
        config, cards = self.root/'config.txt', self.root/'cards'
        self.enterContext(patch.object(speaker_boot, 'CONFIG', config))
        self.enterContext(patch.object(speaker_boot, 'CARDS', cards))
        config.write_text(speaker_boot.plan(audio_settings.BONNET, 'dtparam=spi=on\n'))
        cards.write_text('0 [MAX98357A]: simple-card - MAX98357A')
        stream, m.streams[1] = m.streams[1], None
        m.audio_profile = 'pirate-dac'
        # --output overrides the HAT. Do not prescribe a boot repair.
        audio_status.refresh(b, m)
        self.assertIsNone(m.speaker_issue)
        m.speaker_profile = 'pirate-dac'
        with patch.object(speaker_boot, 'diagnose', wraps=speaker_boot.diagnose) as probe:
            for _ in range(10):
                audio_status.refresh(b, m)
            probe.assert_called_once_with('pirate-dac')
            issue = m.speaker_issue
            self.assertIn('Bonnet driver active', issue.message)
            self.assertIn('sampi-audio pirate-dac', issue.message)
            self.assertIn(issue.message, audio_status.route(b, m))
            self.assertIn(issue.hint, audio_status.route(b, m, compact=True))
            self.assertFalse((self.root/'last-audio').exists())
            config.write_text(speaker_boot.plan('pirate-dac', config.read_text()))
            with patch('audio_status.time.monotonic', return_value=m._speaker_check + 1):
                audio_status.refresh(b, m)
            self.assertTrue(m.speaker_issue.reboot)
            m.streams[1] = stream
            audio_status.refresh(b, m)
            self.assertIsNone(m.speaker_issue)
            self.assertEqual(probe.call_count, 2)
        cards.write_text('0 [sndrpihifiberry]: RPi-simple - snd_rpi_hifiberry_dac')
        m.streams[1] = None
        audio_status.refresh(b, m)
        self.assertIsNone(m.speaker_issue)  # Audio may be in use by another application.

    def test_auto_actual_format_and_default_devices(self):
        b, m = self.bank, self.monitor
        audio_status.refresh(b, m)
        live = sampi_config.audio_overview(preferences.defaults(), SimpleNamespace(bank=b, glitches=m))
        offline = sampi_config.audio_overview(preferences.defaults())
        for line in ('Input: USB mic (Auto)', 'Output: USB DAC (Auto)',
                     'Mic channels: Mono (Auto)', 'Output channels: Stereo (Auto)',
                     'Engine: 44100 Hz (Auto) / 512 frames', 'Performance: economy (Auto)'):
            self.assertIn(line, live)
            self.assertIn(line, offline[:offline.index('Next launch')])
        self.assertIn('External hardware: auto', live)
        self.assertIn('External hardware: auto', offline[offline.index('Next launch'):])
        self.assertIn('Rate: Auto at startup', offline)
        compact = audio_status.route(b, m, compact=True)
        self.assertIn('Hardware auto', compact)
        self.assertIn('44100 Hz Auto', compact)
        self.assertIn('Out USB DAC Auto', compact)
        self.assertEqual(list(self.root.iterdir()), [self.root/'last-audio'])

    def test_compact_priority_fits_character_lcd(self):
        for choice in audio_settings.PROFILES:
            self.monitor.audio_profile = choice
            rows = audio_status.route(self.bank, self.monitor, compact=True)
            line, = [row for row in rows if row.startswith('Hardware ')]
            self.assertLessEqual(len(line), 16)
            self.assertIn('External hardware: ' + choice, audio_status.route(self.bank, self.monitor))

    def test_manual_overrides_and_live_routing(self):
        audio_settings.save('input', 'USB mic')
        self.args.output = 0
        self.args.out_channels = 2
        self.args.auto_rate = False
        m = self.monitor
        m.automatic = audio_status.automatic(self.args, 'system')
        self.assertEqual(m.automatic, {'mic'})
        self.bank.inputs.mode = 'Bluetooth'
        audio_status.refresh(self.bank, m)
        self.assertIn('Input: Sampi-Input', audio_status.previous())
        self.assertIn('Output: USB DAC', audio_status.previous())
        self.assertNotIn('USB mic', ' '.join(audio_status.previous()))
        self.bank.inputs.mode = 'Mix + BT'
        audio_status.refresh(self.bank, m)
        self.assertIn('Input: USB mic + Sampi-Input', audio_status.previous())
        m.streams[1] = None
        audio_status.refresh(self.bank, m)
        self.assertIn('Output: Waiting', audio_status.route(self.bank, m))
        self.assertIn('Output: USB DAC', audio_status.previous())
        m.streams[1] = SimpleNamespace(channels=1)
        m.names[1] = 'New DAC'
        with patch.object(audio_settings, 'save', wraps=audio_settings.save) as save:
            for _ in range(10):
                audio_status.refresh(self.bank, m)
            save.assert_called_once()
        self.assertIn('Output: New DAC', audio_status.previous())

    def test_default_pcm_requires_unambiguous_direction(self):
        fds = self.root/'self/fd'
        fds.mkdir(parents=True)
        card = self.root/'asound/card1'
        card.mkdir(parents=True)
        (card/'id').write_text('Realtek')
        (fds/'11').symlink_to('/dev/snd/pcmC1D0p')
        (fds/'12').symlink_to('/dev/snd/pcmC2D0c')
        self.assertEqual(audio_status.pcm_name(1, self.root), 'Realtek (hw:1,0)')
        (fds/'13').symlink_to('/dev/snd/pcmC0D0p')
        self.assertFalse(audio_status.pcm_name(1, self.root))
        self.monitor.names[1] = 'default'
        with patch.object(audio_status, 'pcm_name', return_value='Realtek (hw:1,0)'):
            audio_status.refresh(self.bank, self.monitor, False)
        self.assertIn('Output: Realtek (hw:1,0) via default (Auto)',
                      audio_status.route(self.bank, self.monitor))
        self.assertFalse((self.root/'last-audio').exists())

    def test_previous_priority_label_is_updated_only_for_display(self):
        for label in ('Audio profile', 'Audio device priority'):
            snapshot = f'["Output: USB DAC", "{label}: usb"]'
            audio_settings.save('last-audio', snapshot)
            self.assertEqual(audio_status.previous(), [
                'Last opened by Sampi', 'Output: USB DAC', 'External hardware: usb'])
            self.assertEqual(audio_settings.read('last-audio', ''), snapshot)

    def test_old_or_corrupt_snapshot(self):
        audio_settings.save('working-output', 'Older DAC')
        self.assertIn('Last output: Older DAC', audio_status.previous())
        audio_settings.save('last-audio', 'broken')
        self.assertIn('Start Sampi', audio_status.previous()[0])
