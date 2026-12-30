"""Exercise --safemode using the real sampler loop and simulated I/O."""
from contextlib import ExitStack, redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import audio_diagnostic
import audio_settings
from bank import Bank
import calculator
from controllers import Hub, profile
import preferences
import sampler
from samples import Pad, put
import startup_recovery
from terminal_ui import Controls


class AudioDiagnostic(unittest.TestCase):
    def setUp(self):
        stack = self.stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch('pathlib.Path.home', return_value=self.root))
        stack.enter_context(patch.object(audio_settings, 'ROOT', self.root/'config'))
        self.sd = sd = MagicMock(PortAudioError=OSError)
        self.devices = [
            dict(name='Mic', default_samplerate=48000, max_input_channels=2, max_output_channels=0),
            dict(name='DAC', default_samplerate=48000, max_input_channels=0, max_output_channels=2),
        ]
        sd.default.device = (0, 1)

        def query_devices(device=None, kind=None):
            if device is None and kind is None:
                return self.devices  # Pi HDMI discovery enumerates the whole list.
            return self.devices[int(kind == 'output') if device is None else device]

        sd.query_devices.side_effect = query_devices
        for i, factory in enumerate((sd.RawInputStream, sd.RawOutputStream)):
            factory.return_value.__enter__.return_value = SimpleNamespace(
                device=i, latency=.01, active=True)
        stack.enter_context(patch.dict('sys.modules',sounddevice=sd,mido=MagicMock()))
        self.midi = stack.enter_context(patch('ble_midi.Inputs'))
        self.hid = stack.enter_context(patch('controller_discovery.start_pads'))
        stack.enter_context(patch('controller_discovery.start'))
        self.text = StringIO()

    def launch(self, *args, tick=None):
        with patch('sys.argv',['sampler.py','--tui','--safemode',*args]), \
                patch('sampler.time.sleep',side_effect=tick or KeyboardInterrupt), \
                patch('os.isatty',return_value=True), redirect_stdout(self.text):
            with self.assertRaises(KeyboardInterrupt):
                startup_recovery.launch(sampler.main)

    def test_no_ui_no_writes_with_active_audio_and_midi(self):
        old = preferences.read_all()
        saved = dict(old, pirate_audio=True, lcd=True, oled=True, rgb=True,
                     alsa_start=True, alsa_link=True, auto_buffer=True, autosave=True, sample_autosave=True,
                     dropout_report=True, audio_report=True, volume=54, block=512,
                     bank_program='Numbered', first_screen='Pads')
        preferences.save(saved,old)
        files = {f:f.read_bytes() for f in self.root.rglob('*') if f.is_file()}
        disabled = [self.stack.enter_context(patch(name)) for name in (
            'curses.wrapper','terminal_ui.run','standalone.Panel','hardware.LCD',
            'display_worker.pirate_screen','graphic_display.outputs','rgb_matrix.Matrix',
            'pirate_speaker.configured',
            'pirate_buttons.buttons','button_matrix.Buttons','joystick.Stick',
            'physical_controls.Controls','hardware_volume.start','power_monitor.Monitor',
            'hardware_volume.DeviceVolume','boot_guard.launch','storage.Autosave','storage.save','sampi_quit.recover_interrupted',
            'audio_settings.save','warning_monitor.SessionReport','buffer_calibration.Calibration.poll',
            'midi_transport.Programs','sampler.remember_bank','session_restore.remember_audio',
            'audio_settings.OutputLevel.start')]
        def tick(delay):
            bank = self.midi.call_args.args[1]
            self.assertFalse(hasattr(bank, 'panel'))
            self.assertFalse(hasattr(bank, 'lcd_menu'))
            self.assertFalse(bank.sample_autosave)
            if not bank.trigger_count:
                put(bank,0,np.full(4096,4000,np.int16),Pad(mode='gate'),100)
                bank.midi(SimpleNamespace(type='note_on',channel=0,
                                          note=bank.mapping['play'],velocity=127))
                bank.midi(SimpleNamespace(type='control_change',channel=0,
                                          control=bank.mapping['master'],value=127))
                bank.midi(SimpleNamespace(type='control_change',channel=0,
                                          control=bank.mapping['panel_menu'],value=127))
                frames = self.sd.RawOutputStream.call_args.kwargs['blocksize']
                self.assertEqual(frames,512)
                data = np.zeros((frames,2),np.int16)
                self.sd.RawOutputStream.call_args.kwargs['callback'](
                    data,frames,None,SimpleNamespace(output_underflow=True))
                self.assertTrue(data.any())
                self.sd.RawInputStream.call_args.kwargs['callback'](
                    bytes(frames*4),frames,None,SimpleNamespace(input_overflow=True))
                return
            self.assertEqual(bank.output_gain.level,100)
            self.assertFalse(bank.strip_moves)
            raise KeyboardInterrupt
        self.launch('--no-auto-hid','--midi','all',tick=tick)
        self.midi.assert_called_once()
        for call in disabled:
            call.assert_not_called()
        self.assertEqual(files,{f:f.read_bytes() for f in self.root.rglob('*') if f.is_file()})
        text = self.text.getvalue()
        self.assertIn('512 frames',text)
        self.assertIn('Input overflows 1 | Output underflows 1',text)
        self.assertIn('Direct pad events 1',text)
        self.assertNotIn('1/4  Displays',text)

    def test_diagnose_normal_bank_even_with_unusable_display_settings(self):
        import json
        import storage
        bank = Bank(48000, 256, 48000)
        put(bank,3,np.full(1024,4300,np.int16),Pad(name='Test pad'),100)
        path = self.root/'normal.zip'
        storage.save(bank,48000,path)
        audio_settings.save('last-bank',path)
        audio_settings.save('defaults.json',json.dumps(dict(
            pirate_audio=True, joystick=True, first_screen='Invalid', route='all')))
        before = path.read_bytes()
        def tick(delay):
            playing = self.midi.call_args.args[1]
            self.assertEqual(playing.project,path)
            self.assertEqual(playing.pads[3].name,'Test pad')
            self.assertTrue(playing.edit(3, 'delete'))
            raise KeyboardInterrupt
        self.launch('--no-auto-hid',tick=tick)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(audio_settings.read('last-bank',''),str(path))
        self.assertEqual(len(list(self.root.rglob('*.zip'))),1)

    def test_report_separates_cpu_from_elapsed_time_and_stream_losses(self):
        from warning_monitor import WarningMonitor
        monitor = WarningMonitor(48000, 512)
        output = monitor.stats[1]
        output.timed(.025, 512, 48000, start=1., cpu=.002)
        output.timed(.001, 512, 48000, start=1.032, cpu=.0008)
        output.exceptions = 1
        output.last_error = 'ValueError'
        monitor.transition(1, 'lost')
        monitor.transition(1, 'restored')
        bank = Bank(2400, 512, 48000)
        bank.max_wait, bank.max_fx = .00125, .003
        with redirect_stdout(self.text):
            audio_diagnostic.summary(monitor, bank)
        text = self.text.getvalue()
        self.assertIn('Output slowest callback 25.00 ms (2.00 ms thread CPU)', text)
        self.assertIn('Output longest gap 32.00 ms | Gaps over 1.5 blocks 1', text)
        self.assertIn('Output last callback error ValueError', text)
        self.assertIn('Stream losses input/output 0/1 | Restored 0/1', text)
        self.assertIn('Peak render lock wait 1.250 ms | Peak FX time 3.000 ms', text)

    def test_output_only_comparison_uses_same_saved_bank(self):
        import storage
        bank = Bank(48000, 256, 48000)
        put(bank, 0, np.full(1200, 2400, np.int16), Pad(name='Original'), 100)
        path = self.root/'normal.zip'
        storage.save(bank, 48000, path)
        audio_settings.save('last-bank', path)
        defaults = preferences.read_all()
        preferences.save(dict(defaults, virtual_input=True, bluetooth_audio=True,
                              autosave=True), defaults)

        def tick(delay):
            playing = self.midi.call_args.args[1]
            self.assertTrue(playing.readonly)
            self.assertEqual(playing.pads[0].name, 'Original')
            raise KeyboardInterrupt

        self.launch('--play-only', '--no-auto-hid', tick=tick)
        self.sd.RawInputStream.assert_not_called()
        self.sd.RawOutputStream.assert_called_once()
        self.assertIn('Input off', self.text.getvalue())

    def test_hid_only_demo_dispatch_and_cleanup(self):
        with patch('controllers.Hub.poll', side_effect=[
                ('2', profile('/dev/input/event1', False), 'local'), None]), \
                patch.object(Hub,'close') as close, patch.object(Bank,'trigger') as play:
            self.launch('--demo','--no-midi','--auto-hid','--rgb','--pirate-audio',
                        '--button-matrix','--joystick','--gpio','9','10')
            self.assertEqual(play.call_args.args[0],1)
            self.hid.assert_called_once()
            self.assertTrue(self.hid.call_args.args[-1].all_keyboards)
            close.assert_called_once()
            self.midi.assert_not_called()
            self.sd.RawInputStream.assert_not_called()

    def test_hid_gate_record_volume_and_no_hidden_menu(self):
        b = Bank(2400,128,48000)
        put(b,0,np.full(1024,5000,np.int16),Pad(mode='gate'),100)
        c = Controls(b,SimpleNamespace(level=50))
        hub = Hub(c,'',False,[])
        pad = profile('/dev/input/event1', False)
        pad['keys'] = {'1':'Play slot 1','2':'Play slot 2','3':'Record / finish',
                       '4':'Volume up','5':'Save project','6':'Navigate Up','7':'Open menu',
                       '8':'Copy pad','9':'Paste pad'}
        def press(key):
            audio_diagnostic.dispatch(hub,(key,pad,'local'))
        press('1')
        self.assertEqual(b.gates[0],('local','1'))
        press(calculator.KeyUp('1'))
        self.assertIsNone(b.gates[0])
        press('3')
        press(calculator.KeyUp('3'))
        press('2')
        self.assertTrue(b.recording)
        b.capture(np.full(128,5000,np.int16),1)
        press(calculator.KeyUp('2'))
        self.assertFalse(b.recording)
        self.assertEqual(b.lengths[1],128)
        before = b.version
        for key in '456789':
            press(key)
        self.assertIsNone(b.clipboard)
        self.assertFalse(c.menu.open)
        self.assertEqual(c.gain.level,51)
        self.assertEqual(b.version,before)
        self.assertFalse(audio_settings.ROOT.exists())

    def test_no_controller_is_allowed_and_inspection_is_explicit(self):
        self.launch('--no-midi','--no-auto-hid','--demo')
        self.assertIn('MIDI off | HID off',self.text.getvalue())
        with redirect_stderr(StringIO()):
            for flag in ('--safe-mode','--devices','--optimize','--recovery','--gui','--line'):
                with self.subTest(flag=flag), patch('sys.argv',['sampler.py','--safemode',flag]):
                    with self.assertRaises(SystemExit) as ex:
                        startup_recovery.launch(sampler.main)
                    self.assertEqual(ex.exception.code,2)
