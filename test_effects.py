import unittest
import numpy as np
from effects import FX, Bus


class Effects(unittest.TestCase):
    def run_fx(self, fx, signal, block=64):
        bus = Bus(fx, 48000)
        data = np.column_stack((signal, signal)).astype(np.float32)
        for i in range(0, len(data), block):
            bus.process(data[i:i+block])
        return data[:, 0]

    def test_echo(self):
        pulse = np.zeros(1500)
        pulse[0] = 10000
        result = self.run_fx(FX(delay_ms=10, delay=50, feedback=50), pulse, 1024)
        self.assertEqual(result[::480].tolist(), [10000, 5000, 2500, 1250])

    def test_reverb_decay(self):
        pulse = np.zeros(48000)
        pulse[0] = 10000
        result = self.run_fx(FX(reverb=100), pulse)
        self.assertGreater(np.linalg.norm(result[1000:5000]), 1000)
        self.assertLess(np.linalg.norm(result[-4000:]), 10)

    def test_filter_response(self):
        signal = np.ones(4096) * 1000
        high = self.run_fx(FX(highpass=200), signal)
        self.assertLess(abs(high[-1]), 1)
        signal[::2] *= -1
        low = self.run_fx(FX(lowpass=500), signal)
        self.assertLess(np.max(np.abs(low[-200:])), 50)

    def test_continuity(self):
        data = np.random.default_rng(42).normal(size=6000) * 3000
        fx = FX(reverb=30, delay=40, delay_ms=25, highpass=70, lowpass=6000)
        np.testing.assert_allclose(self.run_fx(fx, data), self.run_fx(fx, data, 512), atol=.02)

    def test_dynamics(self):
        data = np.full(128, 40000)
        dry = self.run_fx(FX(), data)
        self.assertEqual(dry.max(), 40000)
        self.assertLess(self.run_fx(FX(compressor=70), data).max(), 20000)
        self.assertLessEqual(self.run_fx(FX(limiter=80), data).max(), 26214)
