"""Audio output checks for idle, changing and long-running FX."""
from dataclasses import replace
import unittest
from unittest.mock import patch

import numpy as np

from bank import Bank
from effects import Bus, FX
import performance_cc
import samples


class EffectContinuity(unittest.TestCase):
    def instrument(self, **kwargs):
        bank = Bank(48000, 512, 48000)
        bank.set_effects(FX(**kwargs))
        samples.put(bank, 0, np.full(48, 12000, np.int16), samples.Pad(), 100)
        return bank

    def test_change_limiter_between_note_and_echo(self):
        for delay, wet, feedback, first, second in (
                (100, 40, 20, 4800, 960), (2000, 1, 50, 120, 60)):
            with self.subTest(delay=delay):
                bank = self.instrument(delay=wet, delay_ms=delay, feedback=feedback)
                frames = 48 * delay
                out = np.empty((2 * frames + 49, 2), np.int16)
                bank.play()
                bank.render(out[:512], 2)
                performance_cc.apply(bank, 'limiter', None, 121)
                performance_cc.flush(bank, None)
                self.assertEqual(bank.bus.fx.limiter, 95)
                bank.render(out[512:], 2)
                for start, amplitude in ((0, 12000), (frames, first), (2 * frames, second)):
                    self.assertTrue((out[start:start + 48] == amplitude).all())
                self.assertFalse(out[48:frames].any())
                self.assertFalse(out[frames + 48:2 * frames].any())

    def test_idle_only_after_room_tail_and_wake_on_first_hit(self):
        for wet in (1, 50):
            with self.subTest(wet=wet):
                bank = self.instrument(reverb=wet)
                idle = np.empty((100 * 512, 2), np.int16)
                with patch.object(bank.bus, 'process', wraps=bank.bus.process) as fx:
                    bank.render(idle, 2)
                    fx.assert_not_called()
                    self.assertFalse(idle.any())
                bank.play()
                bank.render(idle[:512], 2)
                self.assertEqual(idle[0, 0], 12000)
                self.assertTrue(bank.bus.has_tail)
                bank.set_effects(replace(bank.bus.fx, limiter=90))
                tail = np.empty((48000 * 5, 2), np.int16)
                bank.render(tail, 2)
                self.assertTrue(tail[10000:20000].any())
                self.assertFalse(tail[-48000:].any())
                self.assertFalse(bank.bus.has_tail)
                with patch.object(bank.bus, 'process', wraps=bank.bus.process) as fx:
                    bank.render(idle, 2)
                    fx.assert_not_called()
                bank.play()
                bank.render(idle, 2)
                self.assertEqual(idle[0, 0], 12000)
                self.assertTrue(idle[512:].any())

    def test_rebuild_only_changed_stages_and_clear_on_stop(self):
        bank = self.instrument(reverb=35, delay=20, delay_ms=200, compressor=25,
                               lowpass=8000, highpass=120)
        original = bank.bus
        bank.play()
        block = np.empty((512, 2), np.int16)
        bank.render(block, 2)
        bank.set_effects(original.fx)
        self.assertIs(bank.bus, original)
        bank.set_effects(replace(original.fx, delay_ms=350, reverb=12,
                                 compressor=30, highpass=130))
        for field in ('room', 'diffusers', 'scratch', 'dynamics', 'lp'):
            self.assertIs(getattr(bank.bus, field), getattr(original, field))
        self.assertIsNot(bank.bus.echo, original.echo)
        self.assertIsNot(bank.bus.hp, original.hp)
        self.assertTrue(bank.bus.has_tail)
        bank.stop()
        self.assertFalse(bank.bus.has_tail)
        self.assertIsNot(bank.bus.room, original.room)
        bank.render(block, 2)
        self.assertFalse(block.any())

    def test_wet_adjustment_ramps_across_subblocks(self):
        fx = FX(delay=20, delay_ms=10, feedback=0)
        first = Bus(fx, 10000, 16)
        first.process(np.full((200, 2), 1000, np.float32))
        edited = Bus(replace(fx, delay=80), 10000, 16, first)
        self.assertIs(edited.echo, first.echo)
        signal = np.full((64, 2), 1000, np.float32)
        edited.process(signal[:7])
        edited.process(signal[7:])
        np.testing.assert_allclose(signal[:30, 0], 1200 + np.arange(1, 31)*20, atol=.001)
        np.testing.assert_allclose(signal[30:], 1800)
        np.testing.assert_array_equal(signal[:, 0], signal[:, 1])
