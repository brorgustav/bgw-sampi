from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import audio_settings
import boot_guard
import config_web
import hardware
import pi_setup
import preferences
import sampler
import session_restore
from test_standalone import fixture


class PlugPlay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for mock in (patch.object(audio_settings, 'ROOT', self.root), patch('pathlib.Path.home', return_value=self.root)):
            mock.start()
            self.addCleanup(mock.stop)

    def test_missing_devices_then_connected(self):
        sd, ui = MagicMock(), MagicMock()
        sd.PortAudioError = OSError
        sd.default.device = [-1, -1]
        devices = []
        sd.query_devices.side_effect = lambda i=None: devices if i is None else devices[i]
        for i, factory in enumerate((sd.RawInputStream, sd.RawOutputStream)):
            factory.return_value.__enter__.return_value = SimpleNamespace(device=i, active=True)
        def run(bank, rate, active, monitor, *args, **kw):
            self.assertTrue(bank.input_offline)
            self.assertFalse(sd.RawOutputStream.called)
            def check(expected, **kw):
                self.assertEqual(kw['samplerate'], rate)
                if kw['channels'] != expected:
                    raise OSError('unsupported layout')
            sd.check_input_settings.side_effect = lambda **kw: check(2, **kw)
            sd.check_output_settings.side_effect = lambda **kw: check(1, **kw)
            devices.extend([dict(name='USB Mic', max_input_channels=2, max_output_channels=0),
                            dict(name='USB DAC', max_input_channels=0, max_output_channels=1)])
            import time
            for _ in range(100):
                active()
                if not monitor.reconnecting:
                    break
                time.sleep(.005)
            self.assertFalse(bank.input_offline)
            self.assertEqual([x.device for x in monitor.streams], [0,1])
            mic, out = sd.RawInputStream.call_args.kwargs, sd.RawOutputStream.call_args.kwargs
            self.assertEqual((mic['channels'], out['channels']), (2, 1))
            self.assertEqual(bank.mix_writer.channels, 1)
            bank.panel.page = 'Mixer'
            mic['callback'](bytes(4 * 64), 64, None, None)
            out['callback'](bytearray(2 * 64), 64, None, None)
            self.assertEqual(bank.panel.meter_block.shape[1], 1)
        ui.run.side_effect = run
        with patch.dict('sys.modules', sounddevice=sd, terminal_ui=ui), patch('sys.argv', ['sampler.py','--tui','--no-midi']):
            sampler.main()
        self.assertEqual(audio_settings.read('working-output',''), 'USB DAC')

    def test_record_mix_exports_the_actual_output_and_does_not_change_pads(self):
        import wave
        import numpy as np
        import samples
        from terminal_ui import Controls
        sd = MagicMock(PortAudioError=OSError)
        sd.default.device = [0, 1]
        devices = [dict(name='Mic', max_input_channels=1, max_output_channels=0, default_samplerate=48000),
                   dict(name='DAC', max_input_channels=0, max_output_channels=2, default_samplerate=48000)]
        sd.query_devices.side_effect = lambda i=None: devices if i is None else devices[i]
        for i, factory in enumerate((sd.RawInputStream, sd.RawOutputStream)):
            factory.return_value.__enter__.return_value = SimpleNamespace(device=i, active=True, latency=.01)
        target = self.root / 'Export' / 'Mix WAV'
        old = preferences.read_all()
        preferences.save(dict(old, mix_dir=str(target), volume=78), old)
        expected = bytearray()

        def run(bank, rate, active, monitor, project, gain, *args, **kw):
            panel = bank.panel
            c = panel.controls = Controls(bank, gain, True, {'+':'Record mix to WAV'})
            out = sd.RawOutputStream.call_args.kwargs
            self.assertEqual(out['channels'], 2)
            samples.put(bank, 0, np.full(1200, 8000, np.int16), samples.Pad(), 100)
            generation = bank.version
            c.pad('+')
            self.assertTrue(bank.mix_writer.active)
            self.assertFalse(bank.recording)
            bank.trigger(0)
            for _ in range(4):
                data = bytearray(256*4)
                out['callback'](data, 256, None, None)
                expected.extend(data)
            self.assertTrue(any(expected))
            panel.enter()
            panel.group = tuple(panel.groups).index('Record')
            panel.navigate('B')
            panel.row = panel.groups['Record'].index('Capture mix')
            panel.navigate('B')
            panel.row = panel.groups['Record'].index('mix_wave')
            self.assertEqual(panel.title(panel.key), 'Stop mix WAV')
            panel.navigate('B')
            self.assertFalse(panel.modal or bank.mix_writer.active)
            bank.mix_writer.worker.join(3)
            active()
            self.assertIn('Saved ', c.notice)
            self.assertEqual(bank.version, generation)

        with patch.dict('sys.modules', sounddevice=sd), patch('terminal_ui.run', side_effect=run), \
                patch('sys.argv', ['sampler.py', '--tui', '--no-midi', '--block', '256']):
            sampler.main()
        files = list(target.glob('*.wav'))
        self.assertEqual(len(files), 1)
        self.assertFalse(list(target.glob('*.part')))
        with wave.open(str(files[0])) as output:
            self.assertEqual(output.getnchannels(), 2)
            self.assertEqual(output.getframerate(), 48000)
            self.assertEqual(output.readframes(output.getnframes()), expected)

    def test_headless_missing_saved_card_navigate_and_reconnect_inside_output_settings(self):
        import time
        import calculator
        import controllers
        from panel_view import snapshot
        sd = MagicMock(PortAudioError=OSError)
        sd.default.device = [-1, -1]
        devices = []
        sd.query_devices.side_effect = lambda i=None: devices if i is None else devices[i]
        for factory in (sd.RawInputStream, sd.RawOutputStream):
            factory.return_value.__enter__.return_value = SimpleNamespace(device=0, active=True, latency=.01)
        saved = preferences.read_all()
        card = 'USB DAC (hw:1,0)'
        preferences.save(dict(saved, input=card, output=card, audio='usb', calculator=True,
                              all_keyboards=True, keypad_0='Key Mode', keypad_plus='Navigate Right',
                              keypad_minus='Navigate Down', keypad_decimal='Navigate Left'), saved)
        device = controllers.profile('usb', True)
        events = iter(event for key in '++-+-+' for event in (key, calculator.KeyUp(key)))
        pages = []
        connected = False
        deadline = time.monotonic() + 4

        def read(hub, **kw):
            nonlocal connected
            panel = hub.controls.bank.panel
            pages.append(snapshot(panel, time.monotonic()).menu[0])
            event = next(events, None)
            if event is not None:
                if len(pages) == 1:
                    self.assertEqual(panel.display, ('Audio offline', 'Right opens menu'))
                return event, device, 'pad:a'
            self.assertEqual(panel.detail[0], 'Output')
            self.assertIn('Audio output', panel.detail[1][0])
            if not devices:
                devices.append(dict(name='USB DAC (hw:2,0)', max_input_channels=2, max_output_channels=2))
            if panel.monitor.reconnecting:
                self.assertLess(time.monotonic(), deadline)
                panel.b.hardware_status.audio.retry_now()
                return
            self.assertEqual([s.device for s in panel.monitor.streams], [0, 0])
            self.assertEqual(panel.tool.page.title, 'Output')
            self.assertTrue(panel.modal)
            connected = True
            raise KeyboardInterrupt

        with patch.dict('sys.modules', sounddevice=sd), patch('sys.argv',
                ['sampler.py', '--tui', '--headless', '--no-midi']), patch('controller_discovery.start'), \
                patch('controller_discovery.start_pads'), patch.object(controllers.Hub, 'poll', read):
            with self.assertRaises(KeyboardInterrupt):
                sampler.main()
        self.assertTrue(connected)
        self.assertEqual(pages[:13:2], ['Audio offline', 'Sampi menu', 'Settings', 'Settings', 'Audio', 'Audio', 'Output'])
        self.assertEqual(preferences.read_all()['output'], card)

    def test_tui_fallback(self):
        import sys
        with patch.dict('os.environ', SAMPI_TTY_BOOT='1', XDG_RUNTIME_DIR=str(self.root)), patch.object(
                sys,'argv',['sampler.py','--tui']), patch.object(audio_settings,'safe_mode',False):
            for _ in range(3):
                marker = boot_guard.launch()
            self.assertIn('--no-defaults',sys.argv)
            self.assertIn('--tui',sys.argv)
            self.assertTrue(audio_settings.safe_mode)
            boot_guard.ready(marker)
            self.assertFalse(marker.exists())

    def test_board_identity(self):
        from plug_detect import preset
        f = self.root/'proc/device-tree/hat/product'
        f.parent.mkdir(parents=True)
        for label, expected in [('Pirate Audio Speaker','pirate-audio'),('CrowPi2','crowpi2'),
                                ('Pirate Audio Headphones',None)]:
            f.write_text(label)
            self.assertEqual(preset(self.root),expected)

    def test_mount_is_read_only(self):
        import json
        import usb_bank
        disk = dict(name='sdb',type='disk',tran='usb',fstype='exfat',mountpoints=[None])
        def result(points):
            return SimpleNamespace(stdout=json.dumps(dict(blockdevices=[dict(disk,mountpoints=points)])))
        with patch('usb_bank.shutil.which',return_value='/bin/udisksctl'), patch(
                'usb_bank.subprocess.run',side_effect=[result([]),None,result(['/media/kit'])]) as run:
            self.assertEqual(usb_bank.volumes(), [Path('/media/kit')])
            self.assertIn('ro,nosuid,nodev,noexec',run.call_args_list[1].args[0])

    def test_media_filter(self):
        from usb_bank import mount_candidates
        part = dict(name='sda1',fstype='vfat',mountpoints=[None])
        disk = dict(type='disk',tran='usb',children=[part])
        self.assertEqual(mount_candidates(disk),['sda1'])
        self.assertFalse(mount_candidates(dict(disk,tran='sata')))
        disk['children'].append(dict(mountpoints=['/']))
        self.assertFalse(mount_candidates(disk))

    def test_connection_status_does_not_claim_missing_output_is_ready(self):
        from types import SimpleNamespace
        from plug_detect import connections
        bank = SimpleNamespace()
        monitor = SimpleNamespace(streams=[None, None], reconnecting='')
        self.assertEqual(connections(bank, monitor)[0], 'Output unavailable')
        monitor.streams[1] = object()
        self.assertEqual(connections(bank, monitor)[0], 'Audio ready')
        monitor.reconnecting = 'output'
        self.assertEqual(connections(bank, monitor)[0], 'Retry output')

    def test_card_renumber(self):
        audio_settings.save('working-output','USB (hw:3,0)')
        sd = MagicMock()
        sd.query_devices.return_value = [dict(name=n,max_output_channels=2) for n in ('HDMI','USB (hw:4,0)')]
        self.assertEqual(hardware.select(sd,'output',None,'auto'),1)
        self.assertEqual(hardware.select(sd,'output',0,'auto'),0)

    def test_resume_scoped_to_bank(self):
        panel = fixture()
        self.addCleanup(panel.close)
        b = panel.b
        b.selected, b.strip_index, panel.base = 13, 3, 'Mixer'
        session_restore.remember(b, self.root/'a')
        b.selected, b.strip_index, panel.base = 0, 0, 'Pads'
        session_restore.restore(b, self.root/'b', panel)
        self.assertEqual(b.selected, 0)
        session_restore.restore(b, self.root/'a', panel)
        self.assertEqual((b.selected,b.strip_index,panel.base),(13,3,'Mixer'))

    def test_resume_custom_loop_after_key_mode_does_not_start_playback(self):
        import grid_keys
        panel = fixture()
        self.addCleanup(panel.close)
        b = panel.b
        b.strip = ('level', 'loop', 'menu')
        b.key_mode(True)
        b.strip_index = grid_keys.control_items(b).index('key_loop')
        session_restore.remember(b, self.root/'a')
        b.key_mode(False)
        b.strip_index = 0
        session_restore.restore(b, self.root/'a', panel)
        self.assertEqual(grid_keys.strip_key(b), 'loop')
        self.assertFalse(b.looping[0])

    def test_attempts(self):
        path = self.root/'attempts'
        self.assertEqual([boot_guard.begin(path,t) for t in (1,9,15,200)], [False,False,True,False])
        boot_guard.ready(path)
        self.assertFalse(path.exists())

    def test_shutdown_guard(self):
        panel = fixture()
        self.addCleanup(panel.close)
        with patch('hardware.model', return_value='Raspberry Pi'), patch('subprocess.run') as power:
            panel.action('Shutdown')
            panel.navigate('A')
            panel.action('Shutdown')
            panel.navigate('B')
            power.assert_not_called()
            panel.b.saved_version = panel.b.version
            panel.action('Shutdown')
            panel.navigate('B')
            power.assert_called_once()

    def test_presets(self):
        for preset in pi_setup.PRESETS:
            p = pi_setup.options(preferences.read_all(), pi_setup.parse(['--preset',preset,'--no-oled']))
            pi_setup.validate(p)
            self.assertEqual(p['pirate_audio'], preset == 'pirate-audio')
            self.assertEqual(p['joystick'], preset == 'crowpi2')

    def test_web(self):
        self.assertIn('Monitoring at startup',config_web.page('token'))
        values = preferences.read_all()
        form = {k:[str(values[k])] for k in config_web.KEYS}
        for token,gain in [('wrong','50'),('ok','800')]:
            with self.assertRaises(ValueError):
                config_web.save(dict(form,token=[token],gain=[gain]),'ok')
        config_web.save(dict(form,token=['ok'],gain=['80']),'ok')
        self.assertEqual(preferences.read_all()['gain'],80)
