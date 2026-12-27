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

    def test_trigger_diagnostics_distinguish_silent_events(self):
        from samples import Pad
        b = Bank(256, 64, 48000)
        b.audio[0, :128] = 1000
        b.lengths[0] = b.positions[0] = 128
        b.trigger(1)  # Empty sample.
        b.mute.add(0)
        b.trigger(0)
        self.assertEqual((b.trigger_count, b.rejected, b.inaudible_triggers), (2, 1, 1))
        b.mute.clear()
        b.levels[0] = 0
        b.trigger(0)
        self.assertEqual(b.zero_level_triggers, 1)
        b.levels[0] = 100
        b.pads[0] = Pad(mode='loop')
        b.stop()
        b.trigger(0)
        b.trigger(0)
        self.assertEqual(b.loop_stop_events, 1)
        self.assertFalse(b.looping[0])
        b.key_mode(True)
        b.max_voices = 1
        b.trigger(0, key=('USB', 0, 48))
        b.trigger(1, key=('USB', 0, 49))
        self.assertEqual(b.key_voice_steals, 1)
        b.slice_count = 4
        b.trigger(9, key=('USB', 0, 57))
        self.assertEqual(b.rejected, 2)
        monitor = WarningMonitor(48000, 64)
        monitor.bank = b
        report = '\n'.join(monitor.lines())
        self.assertIn('Muted/solo-suppressed 1', report)
        self.assertIn('loop stops 1', report)
        self.assertIn('Pad level zero 1', report)
        self.assertIn('Key Mode voice steals 1', report)

    def test_midi_loop_and_pad_counters_track_the_events(self):
        from types import SimpleNamespace
        b = Bank(256, 64, 48000)
        b.audio[0, :128] = 1000
        b.positions[0] = b.lengths[0] = 128
        def note(number, velocity=127):
            b.midi(SimpleNamespace(type='note_on', channel=0, note=number,
                                   velocity=velocity), 'USB')
        note(b.mapping['loop'])
        self.assertTrue(b.looping[0])
        note(b.mapping['loop'])
        self.assertFalse(b.looping[0])
        self.assertEqual(b.loop_stop_events, 1)
        b.mute.add(0)
        note(b.mapping['play'])
        self.assertEqual(b.inaudible_triggers, 1)
        note(b.mapping['play'], 0)
        self.assertEqual(b.trigger_count, 3)
        note(b.mapping['loop'] + 1)
        self.assertEqual(b.rejected, 1)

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
