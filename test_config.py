import curses
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import audio_settings
import midi_settings
import preferences
import sampi_config
import sampler


class Config(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('hardware_setup.on_pi', return_value=False))
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.enterContext(patch('speaker_boot.CONFIG', self.root/'config.txt'))
        mock = patch.object(audio_settings, 'ROOT', self.root)
        mock.start()
        self.addCleanup(mock.stop)

    def save(self, **changes):
        old = preferences.read_all()
        preferences.save(dict(old, **changes), old)

    def launch(self, *flags, on_run=None):
        sd, ui, midi = MagicMock(), MagicMock(), MagicMock()
        ui.run.side_effect = on_run
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .01
        sd.RawInputStream.return_value.__enter__.return_value.latency = .01
        with patch.dict('sys.modules', sounddevice=sd, terminal_ui=ui, mido=midi), \
             patch('sys.argv', ['sampler.py', '--tui', *flags]), \
             patch('pathlib.Path.home', return_value=self.root):
            sampler.main()
        return ui.run.call_args.args

    def test_default_and_saved_font_size_reach_panel_on_launch(self):
        self.assertEqual(self.launch()[0].panel.options['screen_font'], 'Large')
        self.save(screen_font='Compact')
        self.assertEqual(self.launch()[0].panel.options['screen_font'], 'Compact')
        self.assertEqual(self.launch('--no-defaults')[0].panel.options['screen_font'], 'Large')
        with self.assertRaises(ValueError):
            self.save(screen_font='invalid')

    def test_tempo_steps_apply_on_launch_and_respect_no_defaults(self):
        self.assertEqual(self.launch()[0].tempo_steps, 'Cursor only')
        self.save(tempo_steps='Jump playback', seq_key_play='1')
        self.assertEqual(self.launch()[0].tempo_steps, 'Jump playback')
        self.assertEqual(self.launch('--no-defaults')[0].tempo_steps, 'Cursor only')
        with self.assertRaises(ValueError):
            self.save(tempo_steps='invalid')

    def test_launch_project_recall_before_cli_overrides(self):
        from bank import Bank
        import storage
        b = Bank(256, 64, 48000)
        b.lengths[:2] = [100, 100]
        b.set_key_layers(1, 0)
        b.chords.configure(b, dict(chord_enabled=True, chord_roll=47))
        b.sync = True
        b.output_gain = audio_settings.OutputLevel()
        b.output_gain.level = 32
        path = self.root/'Show.zip'
        storage.save(b, 48000, path)
        self.save(volume=65, chromatic=1)
        live = self.launch('--project', str(path), '--no-midi')[0]
        self.assertEqual((live.chromatic, live.layer_slot, live.output_gain.level), (1, 0, 32))
        self.assertTrue(live.chords.enabled and live.sync)
        live = self.launch('--project', str(path), '--no-sync', '--no-chords', '--key-mode', '1')[0]
        self.assertFalse(live.sync or live.chords.enabled)
        self.assertEqual((live.chromatic, live.layer_slot), (0, None))
        self.assertEqual((live.output_gain.level, audio_settings.volume()), (32, 65))

    def test_mix_wav_folder_is_separate_from_samples_and_can_be_reset(self):
        default = self.root / 'Sampi' / 'Performances'
        self.assertEqual(self.launch()[0].mix_writer.directory, default)
        self.save(mix_dir=str(self.root/'shows'), sample_dir=str(self.root/'clips'))
        b = self.launch()[0]
        self.assertEqual(b.mix_writer.directory, self.root/'shows')
        self.assertEqual(b.sample_dir, str(self.root/'clips'))
        self.assertFalse((self.root/'shows').exists())
        self.save(mix_dir='')
        self.assertEqual(self.launch()[0].mix_writer.directory, default)
        for path in ('relative', str(Path(__file__).absolute())):
            with self.assertRaisesRegex(ValueError, 'folder'):
                preferences.validate(dict(preferences.defaults(), mix_dir=path))

    def test_chord_settings_are_opt_in_and_respect_no_defaults(self):
        self.assertFalse(self.launch()[0].chords.enabled)
        self.assertTrue(self.launch('--chords')[0].chords.enabled)
        self.assertFalse(preferences.load()['chord_enabled'])
        self.save(chord_enabled=True, chord_preset='Korg', chord_tonic='D',
                  chord_scale='Dorian', chord_melody=0, chord_black=-7, chord_seventh=True)
        b = self.launch()[0]
        self.assertEqual(b.chords.status(), 'Korg D Dorian')
        self.assertTrue(b.chords.settings['chord_seventh'])
        self.assertEqual(b.chords.settings['chord_melody'], 0)
        self.assertEqual(b.chords.settings['chord_black'], -7)
        self.save(chord_preset='Scale Keys')
        self.assertEqual(self.launch()[0].chords.preset, 'Scale Keys')
        self.assertFalse(self.launch('--no-defaults')[0].chords.enabled)
        self.assertFalse(self.launch('--no-chords')[0].chords.enabled)
        self.assertTrue(preferences.load()['chord_enabled'])

    def test_global_chord_preset_leaves_flags_and_regular_defaults_in_control(self):
        import chord_presets as presets
        self.save(chord_tonic='D', chord_enabled=False, chord_scale='Bhairav')
        presets.set_default('Dorian Ninths', True)
        self.assertEqual(self.launch()[0].chords.settings, presets.factory('Dorian Ninths'))
        self.assertFalse(self.launch('--no-chords')[0].chords.enabled)
        self.assertFalse(self.launch('--no-defaults')[0].chords.enabled)
        self.assertEqual(preferences.load()['chord_tonic'], 'D')
        presets.set_default()
        self.assertEqual(self.launch('--chords')[0].chords.status(), 'Korg D Bhairav')

    def test_channel_split_saved_defaults_cli_and_invalid_channels(self):
        def routing(*argv):
            bank = self.launch(*argv)[0]
            return bank.channel_split, bank.pad_channel, bank.keyboard_channel
        self.assertEqual(routing(), (False, 10, 0))
        self.save(channel_split=True, pad_channel=4, keyboard_channel=2)
        self.assertEqual(routing(), (True, 4, 2))
        self.assertEqual(routing('--no-channel-split'), (False, 4, 2))
        self.assertEqual(routing('--no-defaults', '--channel-split'), (True, 10, 0))
        self.assertEqual(routing('--pad-channel', '16', '--keyboard-channel', '0'), (True, 16, 0))
        for args in [('--pad-channel', '2'), ('--pad-channel', '0'), ('--keyboard-channel', '17')]:
            with self.subTest(args=args), patch('sys.stderr'), self.assertRaises(SystemExit):
                routing(*args)
        with self.assertRaisesRegex(ValueError, 'different'):
            self.save(keyboard_channel=4)
        self.assertEqual(preferences.load()['keyboard_channel'], 2)

    def test_recording_library_opt_in_and_cli_overrides(self):
        import numpy as np
        import samples
        import wave

        def record(b, *args, **kwargs):
            self.assertFalse(b.autosave)
            self.assertEqual(b.sample_autosave, b.library_writer is not None)
            b.record(6)
            b.capture(np.full(11000, 1024, 'i2'), 1)
            b.release()

        def run(*flags):
            b = self.launch('--no-midi', *flags, on_run=record)[0]
            self.assertIsNone(b.library_writer)
            return samples.library_files(b)

        self.assertFalse(preferences.read_all()['sample_autosave'])
        self.save(sample_dir=str(self.root/'My samples'), normalize=True)
        self.assertEqual(run(), [])
        path, = run('--sample-autosave')
        self.assertFalse(preferences.load()['sample_autosave'])
        self.assertEqual(path.parent, self.root/'My samples'/'Recordings')
        with wave.open(str(path), 'rb') as wav:
            self.assertEqual(np.frombuffer(wav.readframes(500), '<i2')[200], 29204)
        self.save(sample_autosave=True)
        self.assertEqual(run('--no-sample-autosave'), [path])
        self.assertTrue(preferences.load()['sample_autosave'])
        self.assertEqual(len(run()), 2)
        with patch('bank.Bank.prepare_library') as start:
            self.launch('--no-defaults', '--no-midi')
            self.launch('--demo', '--no-midi')
            start.assert_not_called()

    def test_manual_rate_and_auto_override(self):
        audio_settings.save('defaults.json', '{"rate": 44100}')
        self.assertFalse(preferences.load()['auto_rate'])
        self.assertEqual(self.launch('--no-midi')[1], 44100)
        self.assertEqual(self.launch('--no-midi', '--rate', 'auto')[1], 48000)
        self.save(auto_rate=True)
        self.assertTrue(preferences.load()['auto_rate'])
        self.assertEqual(self.launch('--no-midi', '--rate', '32000')[1], 32000)

    def test_detect_common_rate(self):
        from types import SimpleNamespace
        args = SimpleNamespace(rate=48000, in_channels=1, out_channels=2,
                               demo=False, play_only=False, virtual_input=False,
                               mixed_input=False, input=1, output=2)
        sd = MagicMock(PortAudioError=RuntimeError)
        def mic(**opts):
            if opts['samplerate'] != 44100:
                raise RuntimeError('unsupported')
        sd.check_input_settings.side_effect = mic
        detect = audio_settings.detect_rate
        self.assertEqual(detect(sd, args, {'input': lambda: 5}), 44100)
        sd.check_input_settings.assert_called_with(device=5, channels=1, dtype='int16', samplerate=44100)
        args.virtual_input = True
        self.assertEqual(detect(sd, args, {}), 48000)
        args.mixed_input = True
        sd.check_output_settings.side_effect = ValueError('unsupported')
        with self.assertRaisesRegex(ValueError, 'No common'):
            detect(sd, args, {})

    def test_launcher_replaces_only_playback(self):
        with patch('sampi_quit.replace_session') as replace:
            self.launch('--replace-session', '--no-midi')
            replace.assert_called_once_with(False)
            with patch.dict('sys.modules', sounddevice=MagicMock(), mido=MagicMock()), \
                    patch('sys.argv', ['sampler.py', '--tui', '--replace-session', '--list']):
                sampler.main()
            replace.assert_called_once()

    def test_old_pad_actions(self):
        values = {'grid_1': 'Select pad 4', 'keypad_1': 'Select slot 8',
                  'extra_pads': [{'keys': {'1': 'Select slot 12'}}]}
        preferences.upgrade_pad_actions(values)
        self.assertEqual(values['grid_1'], 'Play slot 4')
        self.assertEqual(values['keypad_1'], 'Play slot 8')
        self.assertEqual(values['extra_pads'][0]['keys']['1'], 'Play slot 12')

    def test_existing_project_shortcuts_keep_working(self):
        import calculator
        import gamepad
        import grid_keys
        values = {calculator.field('Key A'): 'Save bank', gamepad.KEYS['Button TL']: 'Save bank',
                  'letter_g': 'Banks', 'extra_pads': [{'keys': {'1': 'Save bank'}}]}
        preferences.upgrade_pad_actions(values)
        for action in (values[calculator.field('Key A')], values[gamepad.KEYS['Button TL']],
                       values['extra_pads'][0]['keys']['1']):
            self.assertEqual(action, 'Save project')
            self.assertEqual(calculator.COMMANDS[action], 'k')
        self.assertEqual(preferences.FIELDS['letter_g'].label(values['letter_g']), 'Projects')
        self.assertEqual(grid_keys.COMMANDS[values['letter_g']], 'g')

    def test_startup_monitor(self):
        for mode, level in [('Live', 37), ('Record only', 37), ('Off', 0)]:
            self.save(monitor_default=mode, monitor_level=37)
            inputs = self.launch('--no-midi')[0].inputs
            self.assertEqual(inputs.level, level)
            self.assertEqual(inputs.record_only, mode == 'Record only')
            inputs.toggle_monitor()
            self.assertEqual(preferences.read_all()['monitor_default'], mode)

    def test_strip_with_matrix_lcd(self):
        self.save(lcd=True, joystick=True,
                  button_matrix=True, lcd_hold_ms=800, audio_report=True)
        with patch('hardware.LCD'), patch('button_matrix.Buttons'), patch('warning_monitor.SessionReport') as report:
            bank = self.launch('--no-midi', '--no-audio-report')[0]
            report.assert_not_called()
            self.assertIsNotNone(bank.joystick)
            self.assertIsNotNone(bank.lcd_menu)
            self.assertEqual(bank.lcd_hold_ms, 800)
            self.assertTrue(preferences.read_all()['audio_report'])

    def test_headless_joystick_without_lcd(self):
        self.save(joystick=True, lcd=False)
        sd = MagicMock()
        for stream in (sd.RawInputStream, sd.RawOutputStream):
            stream.return_value.__enter__.return_value.latency = .01

        def start(bank, matrix):
            self.assertFalse(matrix)
            self.assertIn('Level', bank.lcd_menu.display[1])
            for t, x in [(0, 512), (.1, 1023), (.15, 1023)]:
                bank.joystick.update(x, 512, t)
            return MagicMock()

        with patch('button_matrix.Buttons', side_effect=start) as buttons, patch.dict(
                'sys.modules', sounddevice=sd), patch('sys.argv', ['sampler.py', '--headless', '--no-midi']), patch(
                'pathlib.Path.home', return_value=self.root), patch('sampler.time.sleep', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                sampler.main()
            self.assertIn('Pitch', buttons.call_args.args[0].lcd_menu.display[1])

    def test_tui_joystick_drives_lcd(self):
        def navigate(bank, rate, active, *args, **kwargs):
            bank.select_slot(2)
            bank.joystick.events.extend([('up', False), ('right', False)])
            self.assertTrue(active())
            self.assertFalse(bank.lcd_menu.open)
            self.assertEqual(bank.levels[2], 105)
            self.assertEqual(bank.lcd_menu.display[0], 'Sample #3')
            self.assertIn('Pitch', bank.lcd_menu.display[1])
            self.assertFalse(bank.joystick.events)

        with patch('hardware.LCD'), patch('button_matrix.Buttons'), patch.dict(
                'sys.modules', terminal_ui=MagicMock(run=navigate), sounddevice=MagicMock()), patch(
                'sys.argv', ['sampler.py', '--tui', '--lcd', '--joystick', '--no-midi']), patch(
                'pathlib.Path.home', return_value=self.root):
            import sys
            sd = sys.modules['sounddevice']
            for stream in (sd.RawInputStream, sd.RawOutputStream):
                stream.return_value.__enter__.return_value.latency = .01
            sampler.main()

    def test_button_matrix_override(self):
        self.save(button_matrix=True)
        with patch('button_matrix.Buttons') as driver:
            bank = self.launch('--no-midi')[0]
            driver.assert_called_once_with(bank)
            self.launch('--no-midi', '--no-button-matrix')
            driver.assert_called_once()

    def test_sound_trigger(self):
        self.save(trigger_db=-30)
        b = self.launch('--no-midi')[0]
        b.record()
        self.assertTrue(b.armed)
        self.assertEqual(self.launch('--no-midi', '--trigger-db', '0')[0].trigger_level, 0)

    def test_record_settings(self):
        self.save(preroll_ms=150, trim_db=-60, rate=48000)
        bank = self.launch('--no-midi')[0]
        self.assertEqual((len(bank.history), bank.threshold), (7200, 33))
        bank = self.launch('--no-midi', '--preroll-ms', '0', '--trim-db', '0')[0]
        self.assertEqual((len(bank.history), bank.threshold), (0, 0))
        self.assertEqual(len(self.launch('--no-midi', '--raw')[0].history), 0)
        for changes in (dict(preroll_ms=251), dict(trim_db=-91)):
            with self.assertRaises(ValueError):
                self.save(**changes)

    def test_silence_stop_default_and_override(self):
        self.assertEqual(self.launch('--no-midi')[0].silence_ms, 0)
        self.save(silence_ms=750)
        self.assertEqual(self.launch('--no-midi')[0].silence_ms, 750)
        self.assertEqual(self.launch('--no-midi','--silence-ms','0')[0].silence_ms, 0)
        with self.assertRaises(ValueError):
            self.save(silence_ms=10001)

    def test_existing_settings(self):
        audio_settings.save('volume', 25)
        audio_settings.save('input', 'Mic')
        self.save(midi_play=32, volume=55, block=512, sync=True, route='usb')
        self.assertEqual(audio_settings.volume(), 55)
        self.assertEqual(midi_settings.load()['play'], 32)
        audio_settings.save('block', 128)
        values = preferences.read_all()
        self.assertEqual(values['block'], 128)
        self.assertEqual(values['input'], 'Mic')
        self.assertTrue(values['sync'])
        self.assertEqual(values['midi_sync'], midi_settings.DEFAULTS['sync'])

    def test_reject_before_write(self):
        for changes in (dict(sync=1), dict(volume=101), dict(midi_play=63),
                        dict(play_only=True, autosave=True), dict(gpio='13,13'),
                        dict(route='named'), dict(reconnect='bad'), dict(project='bank.wav')):
            with self.assertRaises(ValueError):
                self.save(**changes)
        self.assertFalse(list(self.root.iterdir()))

    def test_launch_and_cli(self):
        project = str(self.root / 'saved.zip')
        self.save(gain=140, seconds=2, rate=44100, auto_rate=False, sync=True, normalize=True,
                  project=project, route='usb', usb_filter='Keys', chromatic=3)
        bank, rate, _, _, path, _, inputs = self.launch()
        self.assertEqual(rate, 44100)
        self.assertEqual(bank.audio.shape[1], 88200)
        self.assertEqual(bank.input_gain, 140)
        self.assertTrue(bank.sync and bank.normalize)
        self.assertEqual(bank.chromatic, 2)
        self.assertEqual(inputs.usb_filter, 'Keys')
        self.assertEqual(str(path), project)
        bank, rate, _, _, _, _, inputs = self.launch('--no-sync', '--gain', '0', '--no-midi')
        self.assertFalse(bank.sync)
        self.assertEqual(bank.input_gain, 0)
        self.assertIsNone(inputs)

    def test_demos_do_not_use_recording_defaults(self):
        self.save(project=str(self.root / 'test.zip'), autosave=True, lcd=True,
                  gpio='17,27', route='ble', ble='Keys')
        with patch('hardware.LCD') as lcd:
            bank, _, _, _, path, _, inputs = self.launch('--demo')
            lcd.assert_called_once()
        self.assertTrue(bank.readonly)
        self.assertIsNone(path)
        self.assertEqual(inputs.ble, 'keys')

    def test_rgb_preferences(self):
        self.save(rgb=True, rgb_rotation=90, rgb_zigzag=True, rgb_mode='meter', rgb_brightness=8)
        with patch('rgb_matrix.Matrix') as matrix:
            bank = self.launch('--no-midi')[0]
            matrix.assert_called_once_with(bank, 90, True)
            self.assertEqual((bank.rgb_mode, bank.rgb_brightness), (1, 8))
            matrix.reset_mock()
            self.launch('--no-midi', '--no-rgb')
            matrix.assert_not_called()
        with self.assertRaises(ValueError):
            self.save(gpio='12,17')

    def test_pirate_display_worker_is_optional_and_failure_keeps_audio_running(self):
        self.save(pirate_audio=True, pirate_buttons='off')
        with patch('hardware.LCD') as lcd, patch('display_worker.pirate_screen') as screen:
            self.launch('--no-midi')
            screen.assert_called_once()
            screen.return_value.__enter__.return_value.assert_called_once()
            screen.return_value.__exit__.assert_called_once()
            lcd.assert_called_once()
            screen.reset_mock()
            self.launch('--no-midi', '--no-pirate-audio')
            screen.assert_not_called()
            screen.side_effect = RuntimeError('LCD unavailable')
            bank = self.launch('--no-midi')[0]
            self.assertIn('Pirate LCD',bank.hardware_status.faults)

    def test_lcd_view_override_only_changes_this_launch(self):
        self.save(lcd_view='text', pirate_audio=True, pirate_buttons='off')
        with patch('hardware.LCD'), patch('display_worker.pirate_screen'):
            self.assertEqual(self.launch('--no-midi', '--lcd-view', 'matrix')[0].lcd_view, 'matrix')
            self.assertEqual(self.launch('--no-midi')[0].lcd_view, 'text')
        self.assertEqual(preferences.load()['lcd_view'], 'text')

    def test_saved_lcd_and_override(self):
        self.save(lcd=True)
        with patch('hardware.LCD') as lcd:
            self.launch('--no-midi')
            lcd.assert_called_once()
            lcd.reset_mock()
            self.launch('--no-lcd', '--no-midi')
            lcd.assert_not_called()
            self.launch('--no-midi')
            lcd.assert_called_once()
        self.save(lcd=False)
        with patch('hardware.LCD') as lcd:
            self.launch('--no-midi')
            lcd.assert_not_called()

    def test_headless_virtual_loss_protects_the_bank_without_a_display(self):
        import time
        import numpy as np
        import samples
        from input_router import Inputs
        sd = MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .01
        argv = ['sampler.py', '--headless', '--bank', '--midi', 'auto', '--virtual-input',
                '--project', str(self.root/'set.zip'), '--autosave', '--rate', '48000', '--seconds', '1']
        ended = []
        class Finished(Exception):
            pass
        def tick(delay):
            router = factory.call_args.args[0]
            self.assertIsInstance(router, Inputs)
            b = router.bank
            if not ended:
                self.assertTrue(router.auto_retry)
                samples.put(b, 0, np.full(1024, 8000, np.int16), samples.Pad(), 100)
                samples.put(b, 1, np.full(1024, 3000, np.int16), samples.Pad(), 100)
                b.toggle_loop(1)
                b.record(0)
                router.capture(np.full(256, 2000, np.int16), 1)
                router.virtual.active = False
                ended.append(b)
                return
            self.assertFalse(b.recording)
            self.assertEqual(b.lengths[0], 1024)
            self.assertTrue(b.looping[1])
            block = np.empty((256, 2), np.int16)
            b.render(block, 2)
            self.assertTrue(block.any())
            raise Finished
        with patch.dict('sys.modules', sounddevice=sd, mido=MagicMock()), \
                patch('sys.argv', argv), patch('ble_midi.Inputs'), \
                patch('pathlib.Path.home', return_value=self.root), \
                patch('sampler.time', wraps=time) as timer, patch('virtual_input.VirtualInput') as factory:
            timer.sleep.side_effect = tick
            factory.return_value.__enter__.return_value.active = True
            with self.assertRaises(Finished):
                sampler.main()
        sd.RawInputStream.assert_not_called()
        self.assertTrue(ended[0].interrupted.path.is_file())

    def test_startup_uses_saved_lcd(self):
        self.save(lcd=True)
        sd = MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .01
        sd.RawInputStream.return_value.__enter__.return_value.latency = .01
        with patch.dict('sys.modules', sounddevice=sd, mido=MagicMock()), \
             patch('sys.argv', ['sampler.py', '--headless', '--bank', '--sync', '--midi', 'auto']), \
             patch('hardware.LCD') as lcd, patch('ble_midi.Inputs'), \
             patch('time.sleep', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                sampler.main()
            lcd.assert_called_once()

    def test_bypass_malformed_defaults(self):
        audio_settings.save('defaults.json', '{')
        self.assertEqual(self.launch('--no-defaults')[0].input_gain, 100)

    def test_save_and_cancel_menu(self):
        win = MagicMock()
        win.getmaxyx.return_value = (24, 80)
        def run(*keys):
            win.getch.side_effect = keys
            with patch('curses.curs_set'):
                sampi_config.menu(win)
        run(ord('1'),ord('1'),curses.KEY_DOWN,curses.KEY_DOWN,10,21,ord('8'),ord('5'),10,ord('s'),27,27)
        self.assertEqual(preferences.read_all()['gain'], 85)
        run(ord('1'),ord('1'),curses.KEY_DOWN,curses.KEY_DOWN,ord('d'),ord('q'),curses.KEY_END,10)
        self.assertEqual(preferences.read_all()['gain'], 85)

    def test_unchanged_files_preserved(self):
        original = preferences.read_all()
        audio_settings.save('volume', 19)
        preferences.save(dict(original, normalize=True), original)
        self.assertEqual(audio_settings.volume(), 19)
