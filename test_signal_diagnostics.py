from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

import numpy as np

from bank import Bank
from input_router import Inputs, Queue
import samples
from virtual_input import VirtualInput
from warning_monitor import WarningMonitor


class Signals(unittest.TestCase):
    def setUp(self):
        self.b = Bank(2400, 100, 1000, preroll_ms=0)
        samples.put(self.b, 0, np.full(1200, 2400, np.int16), samples.Pad(), 100)
        self.m = WarningMonitor(1000, 100)
        self.m.bank = self.b
        self.r = self.b.inputs = Inputs(self.b, 100, 'Mix', None, None)

    def advance(self, count):
        for _ in range(count):
            out = np.empty((100, 2), np.int16)
            self.b.render(out, 2)
            self.m.observe_output(len(out), int(np.abs(out).max()))

    def test_silence_reasons_and_timeline_bound(self):
        b, m = self.b, self.m
        b.toggle_loop(0)
        b.mute.add(0)
        self.advance(40)
        self.assertIn('Muted or solo excluded | pads 1', ' '.join(m.lines()))
        b.mute.clear()
        b.levels[0] = 0
        self.advance(10)
        self.assertEqual(len(m.timeline), 32)
        self.assertEqual(m.expected_frames, 5000)
        self.assertEqual(m.silent_runs, 0)
        self.assertFalse(m.dropouts)
        b.levels[0] = 100
        b.audio[0, :1200] = 0
        self.advance(10)
        self.assertEqual(m.silent_runs, 1)
        self.assertEqual(len(m.dropouts), 1)
        m.reset()
        self.assertFalse(m.timeline)

    def test_entire_grid_wait_survives_without_incident(self):
        b, m = self.b, self.m
        b.set_sync(True)
        b.tempo = 30
        b.trim(0, 'trim_end', 200)
        b.toggle_loop(0)
        self.advance(16)
        self.assertIn('Grid wait | pads 1', ' '.join(m.lines()))
        self.assertEqual(m.silent_runs, 0)
        self.assertEqual(m.expected_frames, 1400)
        b.trigger(0)
        self.advance(1)
        self.assertEqual(b.grid_rests, 0)

    def test_queue_partial_and_burst_accounting(self):
        q = Queue()
        q.put(np.arange(6, dtype=np.int16))
        out = np.empty(3, np.int32)
        q.take(out)
        q.take(out)
        self.assertEqual(out.tolist(), [3, 4, 5])
        self.assertEqual(q.stats.missing, 0)
        r, m = self.r, self.m
        r.set_monitor(25)
        for n in range(6):
            r.feed(1, np.full(100, n, np.int16), 1)
        for n in range(6):
            r.feed(0, np.zeros(100, np.int16), 1)
        for n in range(6):
            r.render(np.zeros(100, np.int16), 1)
        text = ' '.join(m.lines())
        for name in ('Mix', 'Monitor'):
            self.assertIn(name+' frames | dropped 200 | zero-filled 200', text)
        self.assertEqual(list(m), [0, 0])
        r.set_monitor(0)
        self.assertEqual(r.listen.stats.missing, 200)
        m.reset()
        self.assertIn('Monitor frames | dropped 0 | zero-filled 0', ' '.join(m.lines()))

    def test_stalled_reader_versus_silent_pcm(self):
        router, b = self.r, self.b
        router.mode = 'Apps'
        v = router.virtual = VirtualInput(router, 1000, 100)
        v.thread = Mock()
        v.thread.is_alive.return_value = True
        v.last_pcm = 1.
        with patch('virtual_input.time.monotonic', return_value=6.):
            router.poll()
            self.assertTrue(router.stale)
            self.assertFalse(b.input_offline)
            v.last_pcm = 6.
            b.record(0)
            router.capture(bytes(200), 1)
            router.poll()
            self.assertTrue(b.recording)
            v.last_pcm = 1.
            router.poll()
            self.assertTrue(b.input_offline)
            self.assertEqual(b.lengths[0], 1200)
            self.assertIsNotNone(b.interrupted)

    def test_mixer_checks_channels_without_writing(self):
        import hardware_volume
        controls = "Simple mixer control 'Speaker',0"
        state = ("Capabilities: pvolume pswitch\n"
                 "Front Left: Playback 5 [50%] [-5.0dB] [off]\n"
                 "Front Right: Playback 7 [70%] [-3.0dB] [on]\n"
                 "Mono: Capture 3 [30%] [off]\n")
        with patch('hardware_volume.mixer', side_effect=[controls, state]) as read:
            self.assertEqual(hardware_volume.playback_status('USB DAC (hw:Sound,0)'),
                             'Sound Speaker 50% muted / 70%')
        self.assertEqual([x.args for x in read.call_args_list],
                         [('Sound', 'scontrols'), ('Sound', 'sget', 'Speaker')])
        with patch('hardware_volume.mixer', side_effect=OSError('card gone')):
            self.assertIn('card gone', hardware_volume.playback_status('sampihdmi'))

    def test_mixer_is_lazy_nonblocking_and_tracks_output_changes(self):
        from hardware_volume import MixerProbe
        from threading import Event
        started, release = Event(), Event()
        def blocked(name, override):
            started.set()
            release.wait(3)
            return name + ' ' + override + ' 70%'
        m = self.m
        m.mixer = probe = MixerProbe('Speaker')
        m.streams[1] = SimpleNamespace(cpu_load=0, latency=.005)
        m.names[1] = 'hw:First,0'
        with patch('hardware_volume.playback_status', side_effect=blocked) as read:
            m.record(1, SimpleNamespace(output_underflow=True))
            self.advance(1)
            read.assert_not_called()
            try:
                self.assertIn('Hardware mixer checking', ' '.join(m.lines(1.0)))
                self.assertTrue(started.wait(1))
                self.assertIn('Hardware mixer checking', ' '.join(m.lines(2.0)))
                read.assert_called_once()
            finally:
                release.set()
                probe.worker.join(1)
            self.assertIn('First,0 Speaker 70%', ' '.join(m.lines(2.5)))
            read.assert_called_once()
            m.names[1] = 'hw:Second,0'
            self.assertNotIn('First,0', ' '.join(m.lines(3.0)))
            probe.worker.join(1)
            self.assertIn('Second,0 Speaker 70%', ' '.join(m.lines(3.1)))
            self.assertEqual(read.call_count, 2)

    def test_recent_incident_history_survives_late_export(self):
        monitor = self.m
        t = monitor.start
        with patch('warning_monitor.time.monotonic', side_effect=[t+i/10 for i in range(90)]):
            for i in range(20):
                monitor.observe_output(100, i)
            monitor.incident(1, 'stream lost', t+2)
            for i in range(20,90):
                monitor.observe_output(100, i)
        self.assertIn(18, [row[4] for row in monitor.incident_window])
        self.assertIn(26, [row[4] for row in monitor.incident_window])
        self.assertNotIn(18, [row[4] for row in monitor.timeline])
        self.assertIn('Incident output snapshots', ' '.join(monitor.report()))
        monitor.reset()
        self.assertFalse(monitor.incident_window)

    def test_context_persists_when_playback_changes(self):
        m, b = self.m, self.b
        b.trigger(0, key=('controller', 1))
        self.advance(1)
        m.stats[1].timed(.13, 100, 1000, start=10., cpu=.006)
        m.incident(1, 'underflow', now=10.14)
        b.stop()
        text = ' '.join(m.report())
        for detail in ('Interval 140.00 ms', 'prior CPU 6.00 ms', 'deadline 100.00 ms',
                       'Pads 1', 'Last trigger controller', 'Recent output snapshots'):
            self.assertIn(detail, text)
