import unittest
from unittest.mock import Mock
import numpy as np
from audio_recovery import AudioStreams
from bank import Bank
from button_matrix import Buttons
from effects import FX, Bus
from input_router import Inputs
from performance import reverb_probe
from test_audio_recovery import stream
from warning_monitor import WarningMonitor


class ReverbPlayback(unittest.TestCase):
    def test_muted_pad_not_masked_by_other_voices_or_tail(self):
        with unittest.mock.patch.object(Bank, 'audible', lambda bank, i: i != 2):
            missed, _ = reverb_probe(48000, 512, 50, 16)
        self.assertEqual(missed, 4)

    def test_sizes_and_midi(self):
        for block, wet in ((512, 0), (512, 1), (512, 50), (1024, 50), (2048, 50)):
            with self.subTest(block=block, wet=wet):
                missed, samples = reverb_probe(48000, block, wet, 80)
                self.assertEqual(missed, 0)
                self.assertTrue(np.all(np.isfinite(samples)))

    def test_buffers_and_chunking(self):
        x = np.random.default_rng(42).normal(size=(12009, 2)).astype('f')
        y = x.copy()
        fx = FX(reverb=77, delay=39, delay_ms=10)
        bus = Bus(fx, 48000, 128)
        wet, scratch = bus.wet, bus.scratch
        bus.process(x)
        Bus(fx, 48000, 2048).process(y)
        np.testing.assert_array_equal(x, y)
        self.assertIs(bus.wet, wet)
        self.assertIs(bus.scratch, scratch)

    def test_buttons_retrigger_and_fx_changes(self):
        b = Bank(2048, 256)
        buttons = Buttons(b)
        r = Inputs(b, 256, 'Mic', Mock(), lambda bt: Mock(active=True))
        b.audio[0] = 1000
        b.positions[0] = b.lengths[0] = 2048
        out = np.empty((256, 2), np.int16)
        for wet, mode in ((1,'Mic'), (50,'Bluetooth'), (0,'Apps'), (80,'Mic')):
            r.switch(mode)
            b.set_effects(FX(reverb=wet))
            for _ in range(32):
                for pad in (None, 0):
                    for _ in range(3):
                        buttons.update(pad)
                r.capture(np.zeros(256, np.int16), 1)
                b.render(out, 2)
                self.assertEqual(b.positions[0], 256)
                self.assertTrue(out.any())
        b.trigger(1)
        self.assertEqual((b.trigger_count, b.rejected, b.active_voices), (129, 1, 1))

    def test_timing_and_failure(self):
        monitor = WarningMonitor(48000, 512)
        stats = monitor.stats[1]
        for n in range(1, 101):
            stats.timed(n/1000, 512, 48000)
        self.assertIn('p95 95.000 p99 99.000', stats.timing_line('Out'))
        self.assertEqual(stats.over_budget, 90)
        audio = AudioStreams(Mock(spec=[], PortAudioError=RuntimeError), monitor)
        self.addCleanup(audio.close)
        factory = Mock(return_value=stream())
        audio.start('output', factory, callback=Mock(side_effect=ValueError()))
        with self.assertRaises(ValueError):
            factory.call_args.kwargs['callback'](None, 512, None, None)
        self.assertEqual((stats.exceptions, stats.last_error), (1, 'ValueError'))
