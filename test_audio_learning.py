from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

import audio_settings
from buffer_calibration import Calibration, identify
from warning_monitor import WarningMonitor, SessionReport, write_dropout


class Learning(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        patcher = patch.object(audio_settings, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.monitor = WarningMonitor(48000, 256)

    def test_lost_stream_without_underflow_is_reported(self):
        auto = SessionReport(self.monitor,self.root,session=False,capture=True)
        self.monitor.transition(1,'lost','callback stalled')
        auto.close()
        report, = self.root.glob('dropout-*.txt')
        text = report.read_text()
        self.assertIn('out stream lost',text)
        self.assertIn('output lost callback stalled',text)
        self.assertEqual(self.monitor.stats[1].total,0)

    def test_digital_silence_labels_are_distinct_and_ignore_master_mute(self):
        from bank import Bank
        m = self.monitor
        m.bank = Bank(64,8)
        m.bank.active_voices = 1
        m.bank.output_gain = SimpleNamespace(level=0)
        m.observe_output(48000,0)
        self.assertFalse(m.dropouts)
        m.observe_output(32,3)
        m.bank.output_gain.level = 100
        m.observe_output(48000,0)
        m.observe_output(48000,0)
        self.assertEqual(len(m.dropouts),1)
        self.assertIn('may be intentional',' '.join(m.report()))

    def test_burst_does_not_schedule_a_stale_report(self):
        m = self.monitor
        m.start = 100
        auto = SessionReport(m,self.root,session=False,capture=True)
        with patch('warning_monitor.time.monotonic',return_value=102):
            m.incident(1,'stream lost')
            auto.poll()
            auto.incident.result(2)
            m.incident(1,'stream lost',103)
        with patch('warning_monitor.time.monotonic',return_value=170):
            auto.close()
        self.assertEqual(len(list(self.root.glob('dropout-*.txt'))),1)

    def test_bad_windows_only_affect_the_next_matching_launch(self):
        learner = Calibration('A', 256)
        with patch('buffer_calibration.time.monotonic', side_effect=[0, 10, 20, 30, 40]):
            learner.poll(self.monitor)
            for total in (3, 3, 6, 9):
                self.assertEqual(Calibration('A', 256).block, 256)
                stats = self.monitor.stats[1]
                stats.callbacks += 100
                stats.counts[2] = total
                learner.poll(self.monitor)
        self.assertEqual(self.monitor.block, 256)
        self.assertEqual(Calibration('A', 256).block, 512)
        self.assertEqual(Calibration('B', 256).block, 256)

    def test_stream_changes_break_the_streak(self):
        learner = Calibration('A', 256)
        with patch('buffer_calibration.time.monotonic', side_effect=[0, 10, 20, 30]):
            learner.poll(self.monitor)
            for total in (3, 6, 9):
                stats = self.monitor.stats[0]
                stats.callbacks += 100
                stats.over_budget = total
                if total == 6:
                    stats.last_stream = object()
                learner.poll(self.monitor)
        self.assertFalse(learner.done)

    def test_waiting_mic_learns_output_only_and_separates_mix_from_duplex(self):
        sd = Mock(PortAudioError=RuntimeError)
        sd.query_devices.side_effect = lambda device, side: dict(
            name='MAX98357A (hw:3,0)' if side == 'output' else 'USB Mic (hw:1,0)', hostapi=0)
        args = SimpleNamespace(play_only=False, input=None, output=3, rate=48000, block=256,
                               in_channels=1, out_channels=2, mixed_input=True,
                               audio_latency='low', voices=8, virtual_input=True)
        missing = Mock(side_effect=FileNotFoundError('unplugged'))
        self.assertIsNone(identify(sd, args, {'output': missing}))
        key, waiting = identify(sd, args, {'input': missing})
        self.assertTrue(waiting)
        other, waiting_too = identify(sd, args, {})
        self.assertFalse(waiting_too)
        self.assertNotEqual(other, key)
        m = self.monitor
        m.reconnecting = 'input'
        learner = Calibration(key, 256, waiting_for_mic=waiting)
        with patch('buffer_calibration.time.monotonic', side_effect=range(0, 60, 10)):
            learner.poll(m)
            for gaps in (0, 0, 3, 3):
                for stats in m.stats:
                    stats.callbacks += 100
                m.stats[0].counts[0] += 10
                m.stats[1].counts[2] += gaps
                self.assertFalse(learner.done)
                learner.poll(m)
        self.assertEqual(m.block, 256)
        self.assertEqual(Calibration(key, 256).block, 512)
        self.assertEqual(Calibration(other, 256).block, 256)

    def test_returning_mic_and_lost_output_do_not_train_offline_route(self):
        m = self.monitor
        learner = Calibration('no mic', 256, waiting_for_mic=True)
        with patch('buffer_calibration.time.monotonic', side_effect=range(0, 60, 10)):
            for retry in ('input', 'input', 'input, output', 'input', ''):
                m.reconnecting = retry
                if not retry:
                    m.streams[0] = object()
                m.stats[1].callbacks += 100
                m.stats[1].counts[2] += 3
                learner.poll(m)
        self.assertTrue(learner.done)
        self.assertEqual(Calibration('no mic', 256).block, 256)

    def test_spaced_output_gaps_require_separate_windows_and_a_stable_stream(self):
        for label, sequence, expect in (
                ('burst', (12, 0, 0, 2, 0, 0), 256),
                ('expired', (2, 0, 2) + (0,)*15 + (2,), 256),
                ('lost', (2, 0, 2, None, 2, 2), 256),
                ('recurring', (2, 0, 2, 0, 0, 2), 512)):
            with self.subTest(label=label), patch('buffer_calibration.time.monotonic',
                                                 side_effect=range(0, 220, 10)):
                learner = Calibration(label, 256)
                m = self.monitor
                learner.poll(m)
                for gaps in sequence:
                    if gaps is None:
                        m.losses[1] += 1
                    m.stats[1].callbacks += 100
                    m.stats[1].counts[2] += gaps or 0
                    learner.poll(m)
                self.assertEqual(Calibration(label, 256).block, expect)

    def test_intermittent_bonnet_underruns_while_waiting_for_usb_mic(self):
        # Relative gaps from the Pi 4 trace, rounded to seconds. The clusters
        # shouldn't have to land on one particular side of a poll boundary.
        times = (10, 19, 53, 69, 169, 172, 173, 175, 176, 178, 195, 196)
        for offset in range(10):
            with self.subTest(offset=offset), patch('buffer_calibration.time.monotonic') as clock:
                key = str(offset)
                learner = Calibration(key, 256, waiting_for_mic=True)
                m = self.monitor
                m.reconnecting = 'input'
                for tick in range(offset, 220, 10):
                    clock.return_value = tick
                    m.stats[1].callbacks += 1875
                    m.stats[1].counts[2] = sum(t <= tick for t in times)
                    learner.poll(m)
                self.assertEqual(Calibration(key, 256).block, 512)
                self.assertEqual(m.block, 256)

    def test_long_pause_discards_stale_windows(self):
        learner = Calibration('suspend', 256)
        m = self.monitor
        with patch('buffer_calibration.time.monotonic', side_effect=(0, 10, 20, 200, 210)):
            for gaps in (0, 2, 4, 10, 12):
                m.stats[1].callbacks += 100
                m.stats[1].counts[2] = gaps
                learner.poll(m)
        self.assertFalse(learner.done)

    def test_calibration_identity_ignores_only_alsa_card_index(self):
        sd = Mock(PortAudioError=RuntimeError)
        args = SimpleNamespace(play_only=True, output=None, rate=48000, block=256,
                               in_channels=1, out_channels=2, mixed_input=False,
                               audio_latency='low', voices=4, virtual_input=False)
        sd.query_devices.side_effect = [dict(name=f'DAC (hw:{card},0)') for card in (1,5,5)]
        key = identify(sd, args, {})
        self.assertEqual(key, identify(sd, args, {}))
        args.rate = 44100
        self.assertNotEqual(key, identify(sd, args, {}))

    def test_incident_only_keeps_manual_reports_and_never_writes_clean_session(self):
        auto = SessionReport(self.monitor, self.root, session=False, capture=True)
        auto.close()
        self.assertFalse(list(self.root.iterdir()))
        manual = self.monitor.export(self.root)
        unrelated = self.root/'dropout-notes.txt'
        unrelated.touch()
        for _ in range(9):
            write_dropout(['old'], self.root)
        auto = SessionReport(self.monitor, self.root, session=False, capture=True)
        self.monitor.record(0, SimpleNamespace(input_overflow=True))
        auto.poll()
        auto.incident.result(3)
        self.monitor.record(1, SimpleNamespace(output_underflow=True))
        auto.close()
        recent = sorted(self.root.glob('dropout-2*.txt'))
        self.assertEqual(len(recent), 8)
        self.assertIn('input overflow', recent[-1].read_text())
        self.assertNotIn('output underflow', recent[-1].read_text())
        self.assertTrue(manual.exists() and unrelated.exists())
