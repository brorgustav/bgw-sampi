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
