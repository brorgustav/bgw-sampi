from contextlib import redirect_stdout
from io import StringIO
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from bank import Bank
import sampler
import terminal_ui
from warning_monitor import WarningMonitor


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.monitor = WarningMonitor(48000, 256)
        self.mic = SimpleNamespace(cpu_load=.15, latency=.008, device=1)
        self.out = SimpleNamespace(cpu_load=.40, latency=.012, device=2)
        self.sd = MagicMock()
        self.sd.query_devices.side_effect = lambda device: {'name': ['off','Mic','DAC'][device]}
        self.monitor.attach(self.sd, self.mic, self.out)

    def test_multiple_flags_and_priming(self):
        self.monitor.record(1, SimpleNamespace(priming_output=True))
        self.assertEqual(list(self.monitor), [0, 0])
        self.monitor.record(0, SimpleNamespace(input_overflow=True))
        self.monitor.record(1, SimpleNamespace(output_underflow=True, output_overflow=True))
        self.assertEqual(list(self.monitor), [1, 1])
        text = '\n'.join(self.monitor.lines())
        for part in ('Priming (info) 1', 'Output underflow 1  |  overflow 1',
                     'input overflow', '15%', '40%', '5.33 ms', 'DAC'):
            self.assertIn(part, text)

    def test_headless_flag_uses_the_prior_audio_callback_at_the_incident(self):
        m = self.monitor
        m.bank = Bank(512, 512)
        m.bank.out_peak = 0
        self.assertEqual(m.output_detail(), '')
        t = m.start
        m.stats[1].timed(.014, 512, 48000, start=t, cpu=.002)
        with patch('warning_monitor.time.monotonic', return_value=t+.016):
            m.record(1, SimpleNamespace(output_underflow=True))
        m.bank.out_peak = 24000
        m.stats[1].timed(.001, 256, 48000, start=t+.016, cpu=.0008)
        m.record(0, SimpleNamespace(input_overflow=True))
        self.assertEqual(m.output_detail(), 'output underflow | interval 16.00 ms | '
                         'prior callback 14.00 ms (CPU 2.00 ms) | deadline 10.67 ms')
        self.assertIn('prior PCM peak 0/32768', m.output_detail(metered=True))
        m.record(1, SimpleNamespace(output_underflow=True))
        self.assertIn('prior PCM peak 24000/32768', m.output_detail(metered=True))
        m.record(1, SimpleNamespace(output_overflow=True))
        self.assertEqual(m.output_detail(), 'output overflow')
        m.reset()
        m.record(1, SimpleNamespace(output_underflow=True))
        self.assertEqual(m.output_detail(), 'output underflow')

    def test_headless_underflow_explained_once_without_report_or_restart(self):
        sd = MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value = self.out
        self.out.active = True
        argv = ['sampler.py', '--headless', '--demo', '--no-midi', '--no-defaults',
                '--block', '512', '--rate', '48000']
        text = StringIO()
        ticks = iter([1, 2, 3])
        def advance(_):
            tick = next(ticks)
            if tick == 1:
                render = sd.RawOutputStream.call_args.kwargs['callback']
                render(bytearray(2048), 512, None, None)
                render(bytearray(2048), 512, None, SimpleNamespace(output_underflow=True))
            if tick == 3:
                raise KeyboardInterrupt
        with tempfile.TemporaryDirectory() as d, patch('pathlib.Path.home', return_value=Path(d)), \
                patch.dict('sys.modules', sounddevice=sd), patch('sys.argv', argv), \
                patch('hardware.select'), patch('sampler.output_device'), patch('controller_discovery.start'), \
                patch('controller_discovery.start_pads'), patch('sampler.time', wraps=time) as clock, \
                redirect_stdout(text):
            clock.sleep.side_effect = advance
            with self.assertRaises(KeyboardInterrupt):
                sampler.main()
        sd.RawOutputStream.assert_called_once()
        self.assertEqual(text.getvalue().count('audio warnings (in/out) 0 1 | output underflow'), 1)
        self.assertIn('deadline 10.67 ms', text.getvalue())
        self.assertNotIn('prior PCM peak', text.getvalue())

    def test_advice_tracks_actual_warnings_and_wait_time(self):
        self.assertEqual(self.monitor.advice(), [])
        self.monitor.record(0, SimpleNamespace(input_overflow=True))
        self.monitor.record(1, SimpleNamespace(output_underflow=True))
        self.monitor.stats[1].timed(.030, 256, 48000, start=1.0, cpu=.002, stream=self.out)
        advice = ' '.join(self.monitor.advice())
        self.assertIn('Input overflow', advice)
        self.assertIn('Output gaps', advice)
        self.assertIn('playback-only', advice)
        self.assertIn('waiting or descheduled', advice)
        self.monitor.reset()
        self.assertEqual(self.monitor.advice(), [])

    def test_advice_uses_actual_callback_size(self):
        stat = self.monitor.stats[1]
        # 15 ms exceeds the configured 256-frame deadline, but not the
        # 1024-frame callback's real deadline of 21.3 ms.
        stat.timed(.015, 1024, 48000, start=1.0, cpu=.001, stream=self.out)
        self.assertEqual(stat.over_budget, 0)
        self.assertNotIn('waiting or descheduled', ' '.join(self.monitor.advice()))
        # A shorter callback can miss its own deadline despite not being the
        # longest wall-clock callback.
        stat.timed(.007, 256, 48000, start=1.03, cpu=.001, stream=self.out)
        self.assertEqual(stat.over_budget, 1)
        self.assertEqual(stat.waiting_over_budget, 1)
        self.assertEqual(stat.longest_frames, 1024)
        self.assertIn('waiting or descheduled', ' '.join(self.monitor.advice()))

    def test_bounded_history_and_window(self):
        stat = self.monitor.stats[0]
        for i in range(1000):
            stat.record(SimpleNamespace(input_overflow=True), i)
        self.assertEqual(len(stat.events), 32)
        self.assertEqual(stat.total, 1000)
        self.assertEqual(stat.recent(999), 10)
        self.assertEqual(stat.recent(1010), 0)
        self.monitor.reset()
        self.assertEqual(sum(self.monitor), 0)
        self.assertIn('No audio warnings', self.monitor.lines()[-1])

    def test_export_without_mic(self):
        monitor = WarningMonitor(44100, 512)
        monitor.attach(self.sd, None, self.out)
        monitor.record(1, SimpleNamespace(output_underflow=True))
        with tempfile.TemporaryDirectory() as d:
            text = monitor.export(d).read_text()
            self.assertIn('Input      off', text)
            self.assertIn('output underflow', text)
            self.assertIn('44100 Hz', text)
            self.assertNotIn(str(Path.home()), text)

    def test_controls_during_recording(self):
        bank = Bank(16, 8)
        controls = terminal_ui.Controls(bank, SimpleNamespace(level=50))
        controls.press('r')
        controls.press('1')
        controls.press('W')
        self.assertTrue(controls.monitor)
        self.assertEqual(controls.press('z'), 'reset_warnings')
        self.assertEqual(controls.press('v'), 'save_warnings')
        self.assertTrue(bank.recording)
        controls.press('r')
        self.assertFalse(bank.recording)
        controls.press('w')
        self.assertFalse(controls.monitor)

    def test_callback_spacing_and_cpu(self):
        stat = self.monitor.stats[0]
        for start, n, wall, cpu, stream in [(0,480,.001,.001,self.mic),
                                             (.012,240,.030,.002,self.mic),
                                             (.052,480,.001,.001,self.mic),
                                             (1,480,.001,.001,self.out)]:
            stat.timed(wall,n,48000,start=start,cpu=cpu,stream=stream)
        self.assertEqual(stat.late_intervals, 1)
        self.assertAlmostEqual(stat.max_gap, .040)
        self.assertEqual(stat.longest_cpu, .002)
        report = '\n'.join(self.monitor.report())
        self.assertIn('In max gap 40.0 ms', report)
        self.assertIn('In worst 240 frames | CPU 2.00 ms | late/wait 1', report)
        self.monitor.reset()
        self.assertEqual(self.monitor.stats[0].late_intervals, 0)

    def test_warning_screen_scroll_keeps_monitor_open(self):
        import curses
        bank = Bank(64, 8)
        controls = terminal_ui.Controls(bank, SimpleNamespace(level=50))
        controls.win = MagicMock()
        controls.win.getmaxyx.return_value = (16, 80)
        controls.press('w')
        controls.press(curses.KEY_END)
        self.assertTrue(controls.monitor)
        terminal_ui.draw(controls.win, controls, 48000, self.monitor, None, False)
        self.assertLess(controls.monitor_offset, 1000000)
        self.assertGreater(controls.monitor_offset, 0)
        controls.press(curses.KEY_HOME)
        self.assertEqual(controls.monitor_offset, 0)
        controls.press(curses.KEY_DOWN)
        self.assertEqual(controls.monitor_offset, 1)
        self.assertEqual(controls.press('z'), 'reset_warnings')

    def test_callbacks_and_grid(self):
        sd, ui = MagicMock(), MagicMock()
        sd.RawInputStream.return_value.__enter__.return_value = self.mic
        sd.RawOutputStream.return_value.__enter__.return_value = self.out
        def during_stream(*args, **kwargs):
            sd.RawInputStream.call_args.kwargs['callback'](bytes(16), 8, None, SimpleNamespace(input_overflow=True))
            sd.RawOutputStream.call_args.kwargs['callback'](bytearray(32), 8, None, SimpleNamespace(output_underflow=True))
        ui.run.side_effect = during_stream
        with tempfile.TemporaryDirectory() as d, patch('pathlib.Path.home', return_value=Path(d)), \
             patch.dict('sys.modules', sounddevice=sd, terminal_ui=ui), \
             patch('sys.argv', ['sampler.py', '--tui', '--no-midi', '--no-defaults', '--audio-latency', 'high']):
            sampler.main()
        for factory in (sd.RawInputStream, sd.RawOutputStream):
            self.assertEqual(factory.call_args.kwargs['latency'], 'high')
        bank, rate, _, monitor = ui.run.call_args.args[:4]
        self.assertEqual(list(monitor), [1, 1])
        win = MagicMock()
        win.getmaxyx.return_value = (16, 60)
        controls = terminal_ui.Controls(bank, SimpleNamespace(level=50))
        controls.press('w')
        terminal_ui.draw(win, controls, rate, monitor, None, False)
        lines = [call.args[2] for call in win.addnstr.call_args_list]
        self.assertTrue(any('Output underflow 1' in line for line in lines))
