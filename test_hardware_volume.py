"""Only simulated playback mixers. No commands run against the host."""
from pathlib import Path
import tempfile
from threading import Event, current_thread
import unittest
from unittest.mock import patch

import audio_settings
import hardware_volume as hw
import performance_cc
import preferences


def state(level):
    return (f'Capabilities: pvolume pswitch cvolume\n'
            f'Front Left: Playback 5 [{level}%] [off]\n'
            f'Front Right: Playback 5 [{level}%] [on]\n'
            'Mono: Capture 7 [95%] [on]')


class MasterLink(unittest.TestCase):
    def setUp(self):
        path = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(audio_settings, 'ROOT', Path(path)))
        self.command = self.enterContext(patch.object(hw, 'mixer'))
        self.settings = dict(preferences.defaults(), alsa_link=True)
        self.volume = hw.DeviceVolume(self.settings)
        self.volume.bind('Headphones (hw:USB,0)')

    def connect(self, current=40):
        self.command.side_effect = ["Simple mixer control 'Speaker',0", state(current)]
        self.volume.sync()
        self.command.side_effect = lambda *cmd: state(int(cmd[-1][:-1]))
        self.command.reset_mock()

    def test_follows_quieter_card_and_touches_playback_only(self):
        self.connect()
        self.assertTrue(self.volume.hardware_active)
        self.assertEqual((self.volume.level, audio_settings.volume()), (40, 40))
        self.volume.level = audio_settings.adjust('+', step=1)
        self.volume.sync()
        self.volume.sync()
        self.command.assert_called_once_with('USB', 'sset', 'Speaker', 'playback', '41%')
        self.assertEqual(self.volume.link_status, 'Device / USB Speaker')

    def test_quieter_master_and_startup_limit(self):
        self.settings.update(alsa_start=True, alsa_volume=80)
        self.volume = hw.DeviceVolume(self.settings)
        self.volume.bind('Headphones (hw:USB,0)')
        self.volume.level = 23
        self.command.side_effect = ["Simple mixer control 'PCM',0", state(90), state(23)]
        self.volume.sync()
        self.assertEqual(self.command.call_args.args, ('USB','sset','PCM','playback','23%'))
        self.assertTrue(self.volume.hardware_active)
        self.assertEqual(self.volume.level, 23)

    def test_startup_remember_and_close(self):
        self.settings.update(alsa_start=True, alsa_remember=True, alsa_volume=80)
        self.volume = hw.DeviceVolume(self.settings)
        self.volume.bind('Headphones (hw:USB,0)')
        audio_settings.save('last-hardware-volume', 32)
        self.command.side_effect = ["Simple mixer control 'PCM',0", state(18), state(32), state(55)]
        self.volume.sync()
        self.assertEqual(self.volume.level, 32)
        self.assertEqual(self.command.call_args.args, ('USB','sset','PCM','playback','32%'))
        with patch.object(self.volume.worker, 'join'):
            self.volume.close()
        self.assertEqual(audio_settings.read('last-hardware-volume', ''), '55')

    def test_startup_is_not_reapplied_after_reconnection(self):
        self.settings.update(alsa_start=True, alsa_volume=40)
        self.volume = hw.DeviceVolume(self.settings)
        self.volume.bind('Headphones (hw:USB,0)')
        self.connect(40)
        self.volume.level = audio_settings.adjust('v 70')
        self.volume.sync()
        self.volume.bind(None)
        self.volume.bind('Headphones (hw:USB,0)')
        self.connect(70)
        self.assertEqual(self.volume.level, 70)

    def test_custom_mixer_and_unreadable_write_result(self):
        self.settings['alsa_mixer'] = 'Speaker Out'
        self.volume.bind('plughw:CARD=USB,DEV=0')
        self.command.side_effect = ["Simple mixer control 'Speaker Out',0", state(100), 'no playback control']
        self.volume.sync()
        self.assertTrue(self.volume.hardware_active)
        self.volume.level = 31
        self.volume.sync()
        self.assertFalse(self.volume.hardware_active)
        self.assertIn('Software', self.volume.link_status)
        self.assertEqual(self.command.call_args.args, ('USB','sset','Speaker Out','playback','31%'))

    def test_no_capture_control_or_wrong_override(self):
        self.command.side_effect = ["Simple mixer control 'Master',0", 'Capabilities: cvolume cswitch']
        self.volume.sync()
        self.assertFalse(self.volume.hardware_active)
        self.assertIn('Software', self.volume.link_status)
        self.assertTrue(all('sset' not in call.args for call in self.command.call_args_list))
        self.settings['alsa_mixer'] = 'Speakers'
        self.volume.bind('HAT (hw:Pi,0)')
        self.command.side_effect = ["Simple mixer control 'Master',0"]
        self.volume.sync()
        self.assertFalse(self.volume.hardware_active)

    def test_alias_with_no_unique_card_is_software_only(self):
        self.volume.bind('default')
        with patch('audio_status.pcm_name', return_value='') as lookup:
            self.volume.sync()
            lookup.assert_called_once_with(1)
        self.assertFalse(self.volume.hardware_active)
        self.command.assert_not_called()
        self.volume.bind('default')
        with patch('audio_status.pcm_name', return_value='Card (hw:Realtek,0)'):
            self.connect(34)
        self.assertIn('Realtek Speaker', self.volume.link_status)

    def test_no_retry_storm_after_write_failure_and_rebind(self):
        self.connect()
        self.command.side_effect = OSError('card gone')
        self.volume.level = 37
        for _ in range(50):
            self.volume.sync()
        self.command.assert_called_once()
        self.assertFalse(self.volume.hardware_active)
        self.assertIn('card gone', self.volume.link_status)
        self.volume.bind(None)
        self.assertIn('waiting', self.volume.link_status)
        self.volume.bind('Other (hw:DAC,0)')
        self.connect(37)
        self.assertTrue(self.volume.hardware_active)
        self.assertIn('DAC Speaker', self.volume.link_status)

    def test_late_probe_cannot_apply_to_new_card(self):
        def changed(*args):
            self.volume.bind('New (hw:New,0)')
            return 'Old', 'Master', state(20)
        with patch.object(hw, 'inspect_mixer', side_effect=changed):
            self.volume.sync()
        self.assertFalse(self.volume.hardware_active)
        self.assertEqual(self.volume.output.name, 'New (hw:New,0)')
        self.assertEqual(audio_settings.volume(), 100)
        self.command.assert_not_called()

    def test_midi_burst_coalesces_before_mixer_write(self):
        from bank import Bank
        bank = Bank(128, 16)
        self.connect(33)
        for master in range(2, 91):
            bank.pending_cc['master'] = master
        performance_cc.flush(bank, self.volume)
        self.assertEqual(self.volume.level, 90)
        self.command.assert_not_called()
        self.volume.sync()
        self.command.assert_called_once_with('USB','sset','Speaker','playback','90%')

    def test_ignored_volume_write_never_bypasses_software_gain(self):
        hw.verify_level('Limits: Playback -10 - 10\n' + state(45), 43)
        self.connect(75)
        self.command.side_effect = [state(75)]
        self.volume.level = 15
        self.volume.sync()
        self.assertFalse(self.volume.hardware_active)
        self.assertIn('returned 75%', self.volume.link_status)

    def test_external_volume_file_and_controller_share_one_worker(self):
        first, second = Event(), Event()
        calls = []
        self.connect(65)
        def record(*args):
            calls.append((args, current_thread()))
            (first if len(calls) == 1 else second).set()
            return state(int(args[-1][:-1]))
        self.command.side_effect = record
        self.volume.start()
        self.addCleanup(self.volume.close)
        self.volume.level = audio_settings.adjust('v 39')
        self.assertTrue(first.wait(2))
        audio_settings.save('volume', 19)
        self.assertTrue(second.wait(2))
        self.assertEqual([cmd[-1] for cmd, thread in calls], ['39%', '19%'])
        self.assertTrue(all(thread == self.volume.worker for cmd, thread in calls))
