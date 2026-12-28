"""Audio-domain checks for overloads after pads, FX and the input return."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
from bank import Bank
from effects import FX
from input_router import Inputs
from samples import Pad, put
from sequencer import Hit


def render(bank, count, channels=1):
    out = np.empty((count, channels), 'i2')
    bank.render(out, channels)
    return out.astype(np.int32)


class MixGain(unittest.TestCase):
    def test_monitor_on_top_of_loud_keys(self):
        for mode in ('Mic', 'Apps', 'Bluetooth', 'Mix', 'Mix + BT'):
            with self.subTest(mode=mode):
                b = Bank(48000, 256, 48000)
                t = np.arange(48000) / 48000
                put(b, 0, (28000*np.sin(2*np.pi*220*t)).astype('i2'), Pad(mode='gate'), 100)
                b.key_mode(True)
                for k in (60, 64, 67):
                    b.midi(SimpleNamespace(type='note_on', channel=0, note=k, velocity=127), 'USB')
                r = b.inputs = Inputs(b, 256, mode, None, None)
                r.set_monitor(50)
                mic = (20000*np.sin(2*np.pi*93*t)).astype('i2')
                blocks = []
                for i in range(0, 25600, 256):
                    if mode.startswith('Mix'):
                        r.feed(1, mic[i:i+256], 1)
                    r.feed(int(mode in ('Apps','Bluetooth')), mic[i:i+256], 1)
                    blocks.append(render(b, 256, 2))
                out = np.concatenate(blocks)
                self.assertEqual(np.abs(out).max(), 32766)
                np.testing.assert_array_equal(out[:, 0], out[:, 1])
                self.assertTrue(b.gain_label(short=True).startswith('GR'))
                self.assertEqual(b.gain_label(now=b.reduction_until+1), '')
                self.assertEqual((r.listen.stats.missing, r.listen.stats.dropped), (0, 0))
                self.assertEqual((b.levels[0], b.input_gain, r.level), (100, 100, 50))

    def test_idle_oversize_monitor_and_unmodified_recording(self):
        b = Bank(1024, 17)
        r = b.inputs = Inputs(b, 17, 'Mic', None, None)
        r.set_monitor(25)
        b.record(0)
        data = np.arange(1, 62, dtype='i2')*400
        r.feed(0, data, 1)
        np.testing.assert_array_equal(render(b, len(data))[:, 0], data//4)
        self.assertEqual(b.gain_label(), '')
        b.release()
        np.testing.assert_array_equal(b.audio[0, :len(data)], data)
        r.set_monitor(0)
        self.assertFalse(render(b, 10).any())

    def test_record_only_idle_skips_mixing_and_next_take_is_clean(self):
        for side, mode in enumerate(('Mic','Bluetooth')):
            with self.subTest(mode=mode):
                b = Bank(48000, 256, 48000, trim_db=0, preroll_ms=0)
                b.set_effects(FX(reverb=50))
                r = b.inputs = Inputs(b, 256, mode, None, None)
                r.set_monitor(50, record_only=True)
                b.record(0)
                r.feed(side, np.full(256, 12000, 'i2'), 1)
                self.assertTrue((render(b, 64) == 6000).all())
                b.release()
                with patch.object(b.bus, 'process', wraps=b.bus.process) as fx:
                    self.assertFalse(render(b, 256).any())
                    fx.assert_not_called()
                b.record(1)
                self.assertFalse(render(b, 256).any())
                r.feed(side, np.full(256, -4000, 'i2'), 1)
                self.assertTrue((render(b, 256) == -2000).all())
                b.release()
                put(b, 2, np.array([12000], 'i2'), Pad(), 100)
                b.play(2)
                render(b, 256)
                self.assertTrue(b.bus.has_tail)
                self.assertTrue(render(b, 4096).any())

    def test_one_pcm_round_trip_and_new_pad_after_stop(self):
        b = Bank(256, 9)
        data = np.array([32767, -32768, -10, 0, 123, -2345], dtype='i2')
        put(b, 0, data, Pad(), 100)
        put(b, 1, data, Pad(), 100)
        b.play(0)
        np.testing.assert_array_equal(render(b, 6)[:,0], data)
        b.play(0)
        b.play(1)
        both = render(b, 6)
        np.testing.assert_allclose(both[:,0], data*float(32766)/32768, atol=1)
        self.assertEqual(b.gain_label(), 'GR 6dB')
        b.stop()
        b.play(1)
        np.testing.assert_array_equal(render(b, 6)[:,0], data)
        self.assertFalse(b.gain_label())

    def test_fx_sequence_loops_and_monitor_share_final_guard(self):
        b = Bank(24000, 128, 48000)
        for i in range(2):
            put(b, i, np.full(24000, 22000, 'i2'), Pad(), 100)
        b.toggle_loop(1)
        b.seq.bars[0][0][0] = Hit()
        b.seq.start()
        b.set_effects(FX(delay=100, delay_ms=20, reverb=25))
        r = b.inputs = Inputs(b, 128, 'Bluetooth', None, None)
        r.set_monitor(50)
        samples = []
        for _ in range(40):
            r.feed(1, np.full(128, 12000, 'i2'), 1)
            samples.append(render(b, 128, 2))
        out = np.concatenate(samples)
        self.assertLessEqual(np.abs(out).max(), 32766)
        self.assertTrue((out > 0).all())
        self.assertLess(b.output_guard.gain, .65)

    def test_resampling_is_protected_but_excludes_listen_return_and_click(self):
        for level in (3000, 24000):
            b = Bank(2048, 64)
            for i in (0, 1):
                put(b, i, np.full(1024, level, 'i2'), Pad(), 100)
                b.play(i)
            r = b.inputs = Inputs(b, 64, 'Apps', None, None)
            r.set_monitor(100)
            b.seq.metronome = True
            b.seq.start()
            slot = b.record_empty('resample', 1)
            r.feed(1, np.full(64, 9000, 'i2'), 1)
            out = render(b, 64, 2)
            b.release('resample')
            expected = min(32766, 2*level)
            np.testing.assert_allclose(b.audio[slot, :64], expected, atol=1)
            self.assertLessEqual(np.abs(out).max(), 32766)
            if level == 3000:
                self.assertGreater(out.max(), expected+9000)
