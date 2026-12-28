from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np
from bank import Bank
from effects import Bus, FX
from performance_wave import PerformanceWave
from warning_monitor import WarningMonitor
import samples
import storage


class PerformanceTools(unittest.TestCase):
    def test_record_history(self):
        bank = Bank(128, 16)
        for value in (10, 20, 30):
            bank.record(1)
            bank.capture(np.full(16, value, np.int16), 1)
            bank.release()
        for value in (20, 10):
            self.assertTrue(bank.restore())
            self.assertEqual(bank.audio[1, 0], value)
        for value in (20, 30):
            self.assertTrue(bank.redo())
            self.assertEqual(bank.audio[1, 0], value)

    def test_locked_bank(self):
        bank = Bank(128, 16)
        samples.put(bank, 0, [100]*20, samples.Pad(locked=True, random_pitch=20), 100)
        bank.set_effects(FX(crusher=30, saturation=40))
        with TemporaryDirectory() as folder:
            path = Path(folder)/'bank.zip'
            storage.save(bank, 48000, path)
            restored = Bank(128, 16)
            storage.load(restored, 48000, path)
            restored.record(0)
            self.assertFalse(restored.recording)
            self.assertFalse(restored.edit(0, 'delete'))
            self.assertEqual(restored.pads[0], bank.pads[0])
            self.assertEqual(restored.bus.fx, bank.bus.fx)

    def test_time_and_pitch(self):
        rate = 48000
        tone = (np.sin(np.arange(rate)*440*2*np.pi/rate)*12000).astype(np.int16)
        for length in (24000, 72000, 96000):
            result = samples.time_stretch(tone, rate, length)
            self.assertEqual(len(result), length)
            peak = np.argmax(abs(np.fft.rfft(result)))
            self.assertAlmostEqual(peak*rate/length, 440, delta=3)

    def test_wave_capture(self):
        with TemporaryDirectory() as folder:
            writer = PerformanceWave(48000, 2, Path(folder))
            writer.start()
            block = bytearray(b'1234'*64)
            writer.capture(block)
            block[:] = bytes(len(block))
            writer.close()
            with wave.open(str(writer.path)) as output:
                self.assertEqual(output.getnchannels(), 2)
                self.assertEqual(output.readframes(64), b'1234'*64)

    def test_record_mix_preserves_linked_levels_without_changing_playback(self):
        with TemporaryDirectory() as folder:
            writer = PerformanceWave(48000, 1, Path(folder))
            writer.start()
            block = bytearray(np.array([1200, -1600], np.int16).tobytes())
            writer.capture(block, 25)
            writer.capture(block, 50)
            writer.close()
            self.assertEqual(np.frombuffer(block, np.int16).tolist(), [1200, -1600])
            with wave.open(str(writer.path)) as output:
                self.assertEqual(np.frombuffer(output.readframes(4), np.int16).tolist(),
                                 [300,300,-400,-400,600,600,-800,-800])

    def test_variation_and_fx(self):
        bank = Bank(128, 16)
        samples.put(bank, 0, [1000]*64, samples.Pad(random_pitch=100, random_velocity=50), 100)
        with patch('bank.random.uniform', return_value=100), patch('bank.random.random', return_value=.5):
            bank.trigger(0)
            self.assertGreater(bank.variation[0], 1)
            self.assertEqual(bank.envelopes[0].velocity, 95)
        for fx in (FX(crusher=80), FX(saturation=30)):
            signal = np.full((16,2), 1234, np.float32)
            Bus(fx, 48000).process(signal)
            self.assertFalse(np.all(signal == 1234))

    def test_reconnect_only_trusted_peer(self):
        import bluetooth_audio as bt
        with TemporaryDirectory() as folder, patch.object(bt, 'reconnect_path', return_value=Path(folder)/'peer'), \
                patch.object(bt, 'query') as query, patch.object(bt, 'request_audio_profile') as connect:
            address = '00:11:22:33:44:55'
            bt.reconnect_path().write_text(address)
            query.return_value = 'Paired: yes\nTrusted: no'
            bt.reconnect_audio()
            connect.assert_not_called()
            query.return_value = 'Paired: yes\nTrusted: yes\nConnected: no'
            bt.reconnect_audio()
            connect.assert_called_once_with(address)

    def test_dropout_context(self):
        monitor = WarningMonitor(48000, 512)
        monitor.bank = Bank(128, 16)
        monitor.record(1, SimpleNamespace(output_underflow=True))
        self.assertEqual(len(monitor.dropouts), 1)
