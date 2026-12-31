"""Auto format selection with simulated PortAudio device capabilities."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

import audio_settings as audio
import preferences
import sampler
import setup_ui
import speaker_boot
import terminal_demo


class Formats(unittest.TestCase):
    def test_headless_virtual_input_offline_reaches_control_poll(self):
        import time
        class Polled(Exception):
            pass

        with patch('sampler.time', wraps=time) as timer, patch('ble_midi.Inputs'), \
                patch.dict('sys.modules', mido=MagicMock()), patch('virtual_input.VirtualInput') as source, \
                patch('controller_discovery.start_pads'), patch('controller_discovery.start'):
            source.return_value.__enter__.side_effect = RuntimeError('server offline')
            timer.sleep.side_effect = Polled
            with self.assertRaises(Polled):
                self.launch('--headless', '--bank', '--virtual-input')
            router = source.call_args.args[0]
            self.assertTrue(router.auto_retry and router.bank.input_offline)
            self.assertEqual(router.mode, 'Apps')
            self.sd.RawOutputStream.assert_called_once()
            self.sd.RawInputStream.assert_not_called()

    def test_virtual_start_offline_keeps_controls_and_recovers_once(self):
        import threading
        import samples
        from terminal_ui import Controls
        ready, resume = threading.Event(), threading.Event()
        recovered = MagicMock(active=True, stalled=False, virtual_name='BT input')

        def reconnect(*args):
            ready.set()
            if not resume.wait(2):
                raise RuntimeError('Test timed out')
            return recovered

        def during(bank, rate, active, monitor, project, gain, *args, **kwargs):
            r = bank.inputs
            self.assertTrue(bank.input_offline and r.auto_retry)
            self.assertEqual(r.mode, 'Bluetooth')
            self.assertIn('offline', r.error)
            samples.put(bank, 0, np.full(1024, 2000, 'i2'), samples.Pad(), 100)
            r.retry_at = 0
            try:
                active()
                self.assertTrue(ready.wait(1))
                for _ in range(3):
                    active()
                Controls(bank, gain).press('1')
                out = np.zeros((64, 2), 'i2')
                bank.render(out, 2)
                self.assertTrue(out.any())
                bank.record(0)
                self.assertFalse(bank.recording)
                self.assertEqual(bank.lengths[0], 1024)
                with self.assertRaisesRegex(ValueError, 'reconnecting'):
                    r.switch(r.mode)
            finally:
                resume.set()
            r.retry_job.result(timeout=2)
            active()
            self.assertIs(bank.virtual_source, recovered)
            self.assertFalse(bank.input_offline or r.error)
            self.assertEqual(r.mode, 'Bluetooth')
            self.assertEqual(monitor.names[0], 'BT input')
            bank.record(1)
            self.assertTrue(bank.recording)
            bank.release()
            recovered.active = False
            active()
            self.assertTrue(bank.input_offline)

        with patch('virtual_input.VirtualInput') as factory:
            first, second = MagicMock(), MagicMock()
            first.__enter__.side_effect = RuntimeError('server offline')
            second.__enter__.side_effect = reconnect
            factory.side_effect = [first, second]
            self.ui.run.side_effect = during
            self.launch('--bluetooth-audio')
            self.assertEqual(factory.call_count, 2)
            self.assertTrue(all(call.kwargs['bluetooth'] for call in factory.call_args_list))
            second.__exit__.assert_called_once()
            self.sd.RawInputStream.assert_not_called()

    def test_warning_on_first_block_after_project_switch(self):
        from types import SimpleNamespace
        import pad_layout
        import samples
        import storage
        from bank import Bank
        from sound_layers import B_OFFSET

        def during(bank, rate, active, monitor, project, *args, **kwargs):
            small, large = Path.home() / 'small.zip', Path.home() / 'large.zip'
            storage.save(bank, rate, small)
            other = Bank(rate, 256, rate, pad_ab=True)
            other.pad_layout = pad_layout.PIANO
            other.ensure_b()
            samples.put(other, B_OFFSET + 18, np.full(4096, 1000, 'i2'),
                        samples.Pad(mode='gate'), 100)
            storage.save(other, rate, large)
            render = self.sd.RawOutputStream.call_args.kwargs['callback']
            buf = bytearray(4 * 64)
            storage.switch(bank, rate, large)
            bank.trigger(18, key=('usb', 18))
            render(buf, 64, None, None)
            self.assertTrue(any(buf))
            self.assertEqual(bank.rendered_pads, 1 << 18)
            for path, count in ((small, 16), (large, 19)):
                storage.switch(bank, rate, path)
                self.assertEqual(bank.slot_count, count)
                self.assertFalse(bank.rendered_pads or bank.grid_rests or bank.active_voices)
                # Also exercise a stale selection and a partially folded mask.
                bank.rendered_pads = (1 << 18) | (1 << (B_OFFSET + 18))
                monitor.record(0, SimpleNamespace(input_overflow=True))
                render(buf, 64, None, SimpleNamespace(output_underflow=True))
                self.assertFalse(any(buf))
                self.assertFalse(bank.rendered_pads or bank.active_voices)
            self.assertEqual(list(monitor), [2, 2])
            self.assertEqual([s.exceptions for s in monitor.stats], [0, 0])

        audio.save('defaults.json', '{"pad_ab": true}')
        self.ui.run.side_effect = during
        self.launch()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = Path(directory.name)
        self.enterContext(patch.object(speaker_boot, 'CONFIG', home/'config.txt'))
        self.enterContext(patch.object(speaker_boot, 'CARDS', home/'cards'))
        for p in (patch.object(audio, 'ROOT', home/'prefs'), patch('pathlib.Path.home', return_value=home)):
            p.start()
            self.addCleanup(p.stop)
        self.sd = sd = MagicMock(PortAudioError=RuntimeError)
        self.ui = MagicMock()
        self.devices = {'output': (1, 0), 'input': (0, 0)}
        self.speakers = {(48000, 2)}
        self.mic = {(48000, 1)}
        self.defaults = [44100, 48000]
        self.output_name = 'USB DAC'
        sd.default.device = (0, 1)
        sd.query_devices.side_effect = self.query
        sd.check_input_settings.side_effect = lambda **kw: self.check(self.mic, 0, **kw)
        sd.check_output_settings.side_effect = lambda **kw: self.check(self.speakers, 1, **kw)
        for index, factory in enumerate((sd.RawInputStream, sd.RawOutputStream)):
            stream = factory.return_value.__enter__.return_value
            stream.device, stream.latency = index, .01

    def query(self, device=None, side=None):
        rows = [dict(name='USB Mic', max_input_channels=2, max_output_channels=0,
                     default_samplerate=self.defaults[0]),
                dict(name=self.output_name, max_input_channels=0, max_output_channels=2,
                     default_samplerate=self.defaults[1])]
        if device is None and side:
            device = int(side == 'output')
        return rows if device is None else rows[device]

    def check(self, supported, index, *, device, channels, dtype, samplerate):
        self.assertIn(device, (None, index))
        self.assertEqual(dtype, 'int16')
        if (samplerate, channels) not in supported:
            raise RuntimeError('unsupported format')

    def launch(self, *args):
        with patch.dict('sys.modules', sounddevice=self.sd, terminal_ui=self.ui), patch(
                'sys.argv', ['sampler.py', '--tui', '--no-midi', '--seconds', '1', *args]):
            sampler.main()
        return self.ui.run.call_args.args[0]

    def test_numbered_pads_are_the_default_for_normal_and_demo_sessions(self):
        self.assertFalse(self.launch().pad_ab)
        audio.save('defaults.json', '{"pad_ab": true}')
        self.assertTrue(self.launch().pad_ab)
        self.assertTrue(self.launch('--demo').pad_ab)
        self.assertFalse(self.launch('--no-defaults').pad_ab)

    def test_all_rates_and_channel_pairs(self):
        expected = {8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000,
                    64000, 88200, 96000, 128000, 176400, 192000}
        self.assertTrue(expected.issubset(audio.AUTO_RATES))
        for hz in expected:
            for n in (1, 2):
                for m in (1, 2):
                    with self.subTest(rate=hz, mic=n, output=m):
                        self.mic, self.speakers = {(hz, n)}, {(hz, m)}
                        fmt = dict(rate=hz, in_channels=n, out_channels=m)
                        self.assertEqual(audio.choose_format(self.sd, self.devices), fmt)
                        self.assertEqual(setup_ui.formats(self.sd, 0, 1, 48000, auto_rate=True), fmt)

    def test_rate_has_priority_over_channel_preferences(self):
        self.speakers = {(48000, 1), (44100, 2)}
        self.mic = {(48000, 2), (44100, 1)}
        self.assertEqual(audio.choose_format(self.sd, self.devices),
                         dict(rate=48000, in_channels=2, out_channels=1))
        self.sd.query_devices.assert_not_called()
        self.assertEqual(self.sd.check_output_settings.call_count, 2)
        self.assertEqual(self.sd.check_input_settings.call_count, 2)
        self.devices['input'] = (0, 1)
        self.assertEqual(audio.choose_format(self.sd, self.devices),
                         dict(rate=44100, in_channels=1, out_channels=2))

    def test_native_rate_and_saved_fallback_validated_once(self):
        self.mic, self.speakers = {(37800, 1)}, {(37800, 2)}
        self.defaults = [37800.0, 37800.0]
        self.assertEqual(audio.choose_format(self.sd, self.devices)['rate'], 37800)
        probes = [tuple(c.kwargs.items()) for c in self.sd.check_output_settings.call_args_list]
        self.assertEqual(len(probes), len(set(probes)))
        self.sd.query_devices.reset_mock()
        self.assertEqual(audio.choose_format(self.sd, self.devices, 37800)['rate'], 37800)
        self.sd.query_devices.assert_not_called()

    def test_bad_defaults_or_disjoint_devices_do_not_guess(self):
        self.mic = {(24000, 1)}
        for hz in [None, -1, 384000, float('inf'), float('nan'), 8000.5]:
            self.defaults = [hz, hz]
            with self.assertRaisesRegex(ValueError, 'No common'):
                audio.choose_format(self.sd, self.devices)
        self.assertTrue(all(c.kwargs['samplerate'] in audio.AUTO_RATES
                            for c in self.sd.check_output_settings.call_args_list))

    def test_manual_rate_kept_and_channels_independent(self):
        self.speakers = {(48000, 2), (24000, 2), (24000, 1)}
        self.mic = {(48000, 1), (24000, 2)}
        b = self.launch('--rate', '24000', '--out-channels', '1')
        self.assertEqual(b.sample_rate, 24000)
        self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['channels'], 1)
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['channels'], 2)
        self.assertTrue(all(c.kwargs['samplerate'] == 24000
                            for c in self.sd.check_input_settings.call_args_list))
        with self.assertRaisesRegex(ValueError, 'No common'):
            audio.choose_format(self.sd, {'input': (0, 1)}, 24000, auto_rate=False)

    def test_old_channel_overrides_and_temporary_auto(self):
        audio.save('defaults.json', '{"in_channels": 2, "out_channels": 1}')
        self.mic.add((48000, 2))
        self.speakers.add((48000, 1))
        self.launch()
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['channels'], 2)
        self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['channels'], 1)
        b = self.launch('--rate', 'auto', '--in-channels', 'auto', '--out-channels', 'auto')
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['channels'], 1)
        self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['channels'], 2)
        self.assertEqual(b.launch_settings['in_channels'], 0)
        self.assertEqual(b.launch_settings['out_channels'], 0)
        self.assertEqual(preferences.load()['in_channels'], 2)
        self.assertEqual(preferences.load()['out_channels'], 1)

    def test_mixed_uses_selected_microphone_and_one_common_rate(self):
        self.mic, self.speakers = {(24000, 2)}, {(24000, 1), (48000, 2)}
        audio.save('input', 'USB Mic')
        audio.save('defaults.json', '{"virtual_input": true, "mixed_input": true}')
        with patch('virtual_input.VirtualInput') as factory:
            b = self.launch()
        self.assertEqual(b.sample_rate, 24000)
        self.assertEqual(factory.call_args.args[1], 24000)
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['device'], 0)
        self.assertTrue(all(c.kwargs['device'] == 0 for c in self.sd.check_input_settings.call_args_list))
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['channels'], 2)
        self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['channels'], 1)

    def test_pirate_priority_with_bonnet_driver_explains_repair_and_keeps_cli_override(self):
        audio.save('audio', 'pirate-dac')
        self.output_name = 'MAX98357A: bcm2835-i2s-HiFi HiFi-0 (hw:0,0)'
        issue = speaker_boot.SpeakerIssue('Pirate DAC setup', 'Audio > Speaker', 'Run sampi-audio pirate-dac.')
        with patch.object(speaker_boot, 'diagnose', return_value=issue) as probe:
            b = self.launch()
            self.sd.RawOutputStream.assert_not_called()
            self.assertEqual(self.ui.run.call_args.args[3].speaker_issue, issue)
            self.assertIn(issue.title, b.panel.detail[1])
            self.launch('--output', '1')
            self.assertIsNone(self.ui.run.call_args.args[3].speaker_issue)
            probe.assert_called_once_with('pirate-dac')
        self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['device'], 1)
        self.assertEqual(audio.read('output', ''), '')

    def test_saved_usb_overrides_speaker_driver_channels_and_mono_mix(self):
        audio.save('volume', 100)
        self.output_name = 'Realtek USB2.0 Audio: Audio (hw:3,0)'
        audio.save('output', self.output_name.replace('3,0', '2,0'))
        for profile in audio.SPEAKER_PROFILES:
            audio.save('audio', profile)
            with self.subTest(profile=profile), patch.object(speaker_boot, 'diagnose') as probe:
                self.speakers = {(48000, 2)}
                def play(bank, *args, **kwargs):
                    left_only = np.tile(np.array([1200, 0], np.int16), 32).tobytes()
                    def render(data, channels, silence):
                        data[:] = left_only
                    out = bytearray(len(left_only))
                    with patch.object(bank, 'render', side_effect=render):
                        self.sd.RawOutputStream.call_args.kwargs['callback'](out, 32, None, False)
                    self.assertEqual(bytes(out), left_only)
                self.ui.run.side_effect = play
                self.launch()
                self.ui.run.side_effect = None
                options = self.sd.RawOutputStream.call_args.kwargs
                monitor = self.ui.run.call_args.args[3]
                self.assertEqual(options['device'], 1)
                self.assertIsNone(monitor.speaker_profile)
                self.assertIn('speakers', monitor.automatic)
                self.assertNotIn('output', monitor.automatic)
                terminal_demo.run('sampi-demo', ['--stereo-test'], self.sd)
                self.speakers = {(48000, 1)}
                self.launch()
                self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['channels'], 1)
                probe.assert_not_called()

    def test_pirate_speaker_keeps_stereo_bus_even_when_mono_is_available(self):
        audio.save('audio', 'pirate-dac')
        self.speakers.add((48000, 1))
        with patch('hardware.select', side_effect=lambda sd, side, requested, profile: int(side == 'output')):
            self.launch('--out-channels', '1')
        self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['channels'], 2)
        self.assertTrue(all(c.kwargs['channels'] == 2 for c in self.sd.check_output_settings.call_args_list))

    def test_auto_buffer_with_disconnected_saved_mic_and_working_bonnet(self):
        audio.save('audio', audio.BONNET)
        audio.save('input', 'Disconnected USB mic')
        audio.save('defaults.json', '{"auto_buffer": true, "performance": "balanced"}')
        self.output_name = 'MAX98357A: bcm2835-i2s-HiFi HiFi-0 (hw:3,0)'
        with patch('buffer_calibration.Calibration') as factory:
            factory.return_value.block = 512
            self.launch()
            self.assertTrue(factory.call_args.kwargs['waiting_for_mic'])
            self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['blocksize'], 512)
            self.sd.RawInputStream.assert_not_called()
            factory.reset_mock()
            self.launch('--block', '256')
            factory.assert_not_called()
            self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['blocksize'], 256)

    def test_paired_speaker_follows_open_output_and_keeps_screen_buttons_and_volume(self):
        from test_pirate_speaker import BONNET, PIRATE, USB, Line, VALUES
        audio.save('defaults.json', '{"pirate_audio":true,"pirate_buttons":"standard","alsa_link":true}')
        for profile, name, override, enabled in (
                (audio.BONNET, BONNET, '', False),
                ('pirate-dac', PIRATE, '', True),
                ('pirate-dac', USB, USB, False)):
            audio.save('audio', profile)
            audio.save('output', override)
            self.output_name = name
            speaker_boot.CONFIG.write_text(speaker_boot.plan(profile, 'dtparam=spi=on\n'))
            line = Line()

            def during(bank, rate, active, monitor, project, gain, *args, **kwargs):
                self.assertEqual(monitor.pirate_amp.enabled, enabled)
                self.assertFalse(line.released)
                self.assertEqual(gain.output.name, name)
                self.assertEqual(line.levels, [0, 1] if enabled else [0])

            self.ui.run.side_effect = during
            with self.subTest(name=name), patch('pirate_speaker.request_line', return_value=(line, VALUES)), \
                    patch('hardware.LCD'), patch('display_worker.pirate_screen') as lcd, \
                    patch('pirate_buttons.buttons') as buttons, patch('hardware_volume.DeviceVolume.sync'):
                self.launch()
                lcd.assert_called_once()
                buttons.assert_called_once()
                self.assertEqual(buttons.call_args.args[0], 'standard')
                self.assertTrue(line.released)
                self.assertEqual(line.levels[-1], 0)

    def test_linked_playback_unscaled_once_and_digital_mute(self):
        from hardware_volume import DeviceVolume
        import audio_status
        audio.save('defaults.json', '{"alsa_link": true}')
        audio.save('volume', 25)
        self.output_name = 'Sound card (hw:USB,0)'
        def play(bank, rate, active, monitor, *args, **kwargs):
            gain = bank.output_gain
            self.assertIsInstance(gain, DeviceVolume)
            self.assertEqual(gain.output.name, self.output_name)
            gain.sync()
            self.assertTrue(any('Device / USB PCM' in x for x in audio_status.route(bank, monitor)))
            render = self.sd.RawOutputStream.call_args.kwargs['callback']
            pcm = np.full((32,2), 1600, np.int16).tobytes()
            def signal(data, channels, silence):
                data[:] = pcm
            def check(expected):
                buf = bytearray(len(pcm))
                render(buf, 32, None, False)
                self.assertEqual(np.frombuffer(buf,np.int16).tolist(), [expected]*64)
            with patch.object(bank, 'render', side_effect=signal):
                check(1600)  # Hardware is applying 25 percent.
                gain.level = 0
                check(0)
                gain.bind(None)
                gain.level = 25
                check(400)   # Software fallback during reconnect.
        self.ui.run.side_effect = play
        with patch.object(DeviceVolume, 'start'), patch.object(DeviceVolume, 'close'), \
                patch('hardware_volume.inspect_mixer', return_value=('USB','PCM','Playback 25 [25%]')), \
                patch('hardware_volume.mixer') as mixer:
            self.launch()
            mixer.assert_not_called()

    def test_bonnet_stereo_survives_the_actual_output_callback(self):
        audio.save('audio', audio.BONNET)
        audio.save('volume', 100)
        self.output_name = 'MAX98357A: i2s-hifi (hw:4,0)'
        self.speakers = {(44100, 2), (48000, 1)}
        self.mic = {(44100, 1), (48000, 1)}
        def play(bank, rate, active, monitor, *args, **kwargs):
            options = self.sd.RawOutputStream.call_args.kwargs
            self.assertEqual((options['device'], options['channels'], rate), (1, 2, 44100))
            self.assertNotIn('output', monitor.automatic)
            self.assertNotIn('speakers', monitor.automatic)
            left_only = np.tile(np.array([1200, 0], np.int16), 32).tobytes()
            def render(data, channels, silence):
                self.assertEqual(channels, 2)
                data[:] = left_only
            out = bytearray(len(left_only))
            with patch.object(bank, 'render', side_effect=render):
                options['callback'](out, 32, None, False)
            self.assertEqual(bytes(out), left_only)
        self.ui.run.side_effect = play
        self.launch('--out-channels', '1')
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['channels'], 1)
        self.assertEqual(audio.read('output', ''), '')

    def test_bonnet_setup_and_virtual_capture(self):
        audio.save('audio', audio.BONNET)
        self.output_name = 'MAX98357A: HiFi (hw:6,0)'
        values = dict(preferences.defaults(), audio=audio.BONNET, output='Saved USB DAC', out_channels=1)
        choose = MagicMock(return_value=0)
        with patch('setup_ui.test_streams', return_value=True) as test:
            setup_ui.probe(MagicMock(), values, choose, self.sd)
        self.assertEqual(choose.call_count, 2)
        self.assertIn('Default', choose.call_args.args[2][0])
        self.assertEqual(test.call_args.args[3], 1)
        self.assertEqual(test.call_args.args[4]['out_channels'], 2)
        self.assertEqual((values['output'], values['out_channels']), ('', 1))
        with patch('virtual_input.VirtualInput') as capture:
            self.launch('--bluetooth-audio')
        capture.assert_called_once()
        self.sd.RawInputStream.assert_not_called()
        self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['device'], 1)

    def test_wizard_can_select_usb_with_a_missing_hat(self):
        values = dict(preferences.defaults(), audio='pirate-dac', out_channels=1)
        self.speakers = {(48000, 1)}
        with patch('setup_ui.test_streams', return_value=True) as test:
            setup_ui.probe(MagicMock(), values, MagicMock(side_effect=[0, 1]), self.sd)
        self.assertEqual(test.call_args.args[3], 1)
        self.assertEqual(test.call_args.args[4]['out_channels'], 1)
        self.assertEqual((values['output'], values['audio']), ('USB DAC', 'pirate-dac'))

    def test_bonnet_demo_and_one_launch_output_override(self):
        audio.save('audio', audio.BONNET)
        self.output_name = 'MAX98357A: HiFi (hw:6,0)'
        mic = self.sd.RawInputStream.return_value.__enter__.return_value
        mic.read.side_effect = lambda n: (np.full(n, 200, np.int16).tobytes(), False)
        terminal_demo.run('sampi-demo-full', ['1', '--out-channels', '1'], self.sd)
        self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['channels'], 2)
        self.speakers = {(48000, 1)}
        self.output_name = 'USB DAC'
        self.launch('--output', '1')
        self.assertEqual(self.sd.RawOutputStream.call_args.kwargs['channels'], 1)
        self.assertEqual(audio.read('audio', ''), audio.BONNET)

    def test_bonnet_stereo_test_never_opens_input_and_follows_volume(self):
        audio.save('audio', audio.BONNET)
        audio.save('volume', 50)
        self.output_name = 'MAX98357A: HiFi (hw:3,0)'
        self.speakers = {(44100, 2)}
        terminal_demo.run('sampi-demo', ['--stereo-test'], self.sd)
        self.sd.RawOutputStream.assert_called_once_with(device=1, samplerate=44100, channels=2, dtype='int16')
        self.sd.RawInputStream.assert_not_called()
        writes = self.sd.RawOutputStream.return_value.__enter__.return_value.write.call_args_list
        self.assertEqual(len(writes), 2)
        for i, call in enumerate(writes):
            data = np.frombuffer(call.args[0], 'i2').reshape(-1, 2)
            self.assertFalse(data[:, 1-i].any())
            self.assertGreater(np.abs(data[:, i]).max(), 700)
            self.assertLessEqual(np.abs(data[:, i]).max(), 800)
            self.assertFalse(data[22050:].any())

    def test_virtual_only_does_not_probe_mic_until_switch(self):
        self.mic = {(48000, 2)}
        def play(bank, *args, **kwargs):
            self.sd.check_input_settings.assert_not_called()
            self.sd.RawInputStream.assert_not_called()
            bank.inputs.switch('Mic')
        self.ui.run.side_effect = play
        with patch('virtual_input.VirtualInput'):
            self.launch('--virtual-input')
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['channels'], 2)
        self.assertEqual(self.sd.RawInputStream.call_args.kwargs['samplerate'], 48000)

    def test_switch_from_app_capture_preserves_recovered_or_waiting_output(self):
        from types import SimpleNamespace
        import audio_status
        for output in (None, SimpleNamespace(channels=2, device=1)):
            def play(bank, rate, active, monitor, *args, **kwargs):
                monitor.streams[1] = output
                monitor.names[1] = 'Recovered DAC'
                bank.inputs.switch('Mic')
                self.assertIs(monitor.streams[1], output)
                rows = audio_status.route(bank, monitor)
                self.assertIn('Input: USB Mic (Auto)', rows)
                self.assertIn('Output: ' + ('Recovered DAC' if output else 'Waiting') + ' (Auto)', rows)
            self.ui.run.side_effect = play
            with self.subTest(waiting=output is None), patch('virtual_input.VirtualInput'):
                self.launch('--virtual-input')

    def test_setup_tests_actual_counts_and_keeps_auto(self):
        self.mic, self.speakers = {(12000, 2)}, {(12000, 1)}
        values = preferences.defaults()
        with patch('setup_ui.test_streams', return_value=True) as test:
            setup_ui.probe(MagicMock(), values, MagicMock(return_value=0), self.sd)
        self.assertEqual(test.call_args.args[4], dict(rate=12000, in_channels=2, out_channels=1))
        self.assertEqual((values['in_channels'], values['out_channels']), (0, 0))
        values.update(auto_rate=False, rate=48000)
        with patch('setup_ui.test_streams') as test:
            setup_ui.probe(MagicMock(), values, MagicMock(return_value=0), self.sd)
        test.assert_not_called()
        self.assertEqual(values['rate'], 48000)

    def test_demo_captures_left_and_plays_to_mono_output(self):
        self.mic, self.speakers = {(11025, 2)}, {(11025, 1)}
        stream = self.sd.RawInputStream.return_value.__enter__.return_value
        stream.read.side_effect = lambda n: (np.tile(np.array([101, -75], 'i2'), n).tobytes(), False)
        terminal_demo.run('sampi-demo-full', ['1', '--rate', 'auto'], self.sd)
        out = self.sd.RawOutputStream.return_value.__enter__.return_value
        data = np.frombuffer(b''.join(c.args[0] for c in out.write.call_args_list), 'i2')
        self.assertEqual(len(data), 11025)
        self.assertTrue(np.all(data == 101))
