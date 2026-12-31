"""Recording exports use the finished audio even if playback/editing continues."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, current_thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np

from bank import Bank
from input_router import Inputs
import interface
import samples
from take_library import Draft
from terminal_ui import Controls


def read(path, rate=48000):
    with wave.open(str(path), 'rb') as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, rate)
        return np.frombuffer(wav.readframes(wav.getnframes()), '<i2')


class RecordingLibrary(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / 'My library'

    def bank(self, capacity=24000, rate=0, **kwargs):
        b = Bank(capacity, 128, rate, **kwargs)
        b.sample_dir = str(self.root)
        self.addCleanup(b.close_library)
        b.set_sample_autosave(True)
        return b

    def test_layer_b_exports_under_its_pad_number_and_only_links_to_b(self):
        from sound_layers import B_OFFSET
        b = self.bank(rate=48000, preroll_ms=0, pad_ab=True)
        original = samples.Pad(name='Keep')
        samples.put(b, 4, np.full(1200, 1000, 'i2'), original, 75)
        b.select_layer('B')
        b.record(4)
        b.capture(np.full(980, 3500, 'i2'), 1)
        b.release()
        b.select_layer('A')
        b.close_library()
        path, = samples.library_files(b)
        self.assertIn('Pad 05B', path.name)
        self.assertEqual((b.pads[4], b.levels[4]), (original, 75))
        self.assertEqual(b.pads[B_OFFSET+4].library_file, 'Recordings/'+path.name)
        np.testing.assert_array_equal(read(path), b.audio[B_OFFSET+4])

    def test_inactive_cost_and_unfinished_takes(self):
        b = Bank(128, 16)
        b.sample_dir = str(self.root)
        self.assertFalse(b.sample_autosave)
        b.record()
        b.capture(bytes(256), 1)
        self.assertIsNone(b.library_buffer)
        self.assertIsNone(b.library_writer)
        self.assertFalse(self.root.exists())
        b = self.bank()
        b.trigger_level = 100
        b.record()
        b.capture(bytes(256), 1)
        b.release()  # armed, never triggered
        b.trigger_level = 0
        b.record()
        b.release()  # empty
        for pad in (0, 0):
            b.input_changed(True)
            b.record(pad)
            b.capture(np.full(128, 300, 'i2'), 1)
            b.input_changed(False)  # partial, first with empty pad then occupied
        b.input_changed(True)
        b.record(2)
        b.capture(np.full(128, 400, 'i2'), 1)
        b.close_library()  # session interrupted
        b.stop()
        self.assertFalse(self.root.exists())
        self.assertIsNone(b.library_notice)

    def test_completed_audio_matches_trim_fade_gain_and_preroll(self):
        b = self.bank(rate=48000, preroll_ms=10)
        b.normalize = True
        b.input_gain = 150
        b.capture(np.zeros(777, 'i2'), 1)
        b.record(4, 'pedal')
        b.capture(np.tile(np.array([900, -888], 'i2'), 1000), 2)
        b.capture(np.zeros(1200, 'i2'), 1)
        b.release('other')
        self.assertTrue(b.recording)
        self.assertFalse(self.root.exists())
        b.release('pedal')
        b.release('pedal')
        b.close_library()
        path, = samples.library_files(b)
        self.assertEqual(path.parent, self.root / 'Recordings')
        self.assertIn('Pad 05', path.name)
        self.assertEqual(b.pads[4].library_file, f'Recordings/{path.name}')
        self.assertEqual(b.lengths[4], 144+1000+960)
        self.assertAlmostEqual(int(b.audio[4].max()), 29204, delta=1)
        np.testing.assert_array_equal(read(path), b.audio[4])
        self.assertEqual(b.library_missed, 0)
        self.assertEqual(b.save_error, '')

    def test_silence_stop_on_all_routes(self):
        for mode in ('Mic', 'Apps', 'Bluetooth', 'Mix'):
            with self.subTest(mode=mode):
                b = self.bank(rate=44100, preroll_ms=0, silence_ms=50)
                b.sample_dir = str(self.root / mode)
                inputs = Inputs(b, 128, mode, None, None)
                b.record()
                side = int(mode in ('Apps', 'Bluetooth'))
                inputs.feed(side, np.full(128, 4000, 'i2'), 1)
                inputs.feed(side, bytes(2*2205), 1)
                self.assertFalse(b.recording)
                b.close_library()
                path, = samples.library_files(b)
                np.testing.assert_array_equal(read(path, 44100), b.audio[0])

    def test_mix_timed_capacity_and_disable(self):
        b = self.bank(128)
        samples.put(b, 0, np.arange(64, dtype='i2')*100, samples.Pad(), 100)
        b.trigger(0)
        b.record_empty('resample', 0)
        b.render(bytearray(64), 2)
        b.release('resample')
        b.record(2, ('bar-take', 7))
        b.capture(np.full(20, 200, 'i2'), 1)
        b.record(3)
        b.capture(np.full(130, 300, 'i2'), 1)
        self.assertFalse(b.recording)
        b.set_sample_autosave(False)
        b.record(4)
        b.capture(np.full(128, 400, 'i2'), 1)
        b.close_library()
        paths = samples.library_files(b)
        self.assertEqual(len(paths), 3)
        for i, size in enumerate((16, 7, 128), 1):
            path, = [p for p in paths if f'Pad {i+1:02}' in p.name]
            np.testing.assert_array_equal(read(path), b.audio[i, :size])

    def test_async_normalization_after_pad_replaced(self):
        b = self.bank(rate=48000, preroll_ms=0, trim_db=0)
        b.normalize = True
        ready = Event()
        with ThreadPoolExecutor(1) as b.processing:
            b.processing.submit(ready.wait, 5)
            try:
                for value in (1024, -2048):
                    b.record()
                    b.capture(np.full(11000, value, 'i2'), 1)
                    b.release()
                self.assertTrue(any(b.pending_take))
            finally:
                ready.set()
        b.close_library()
        first, second = samples.library_files(b)
        self.assertEqual(b.pads[0].library_file, f'Recordings/{second.name}')
        self.assertEqual(read(first)[100], 29204)
        self.assertEqual(read(second)[100], -29204)
        np.testing.assert_array_equal(read(second), b.audio[0])
        self.assertFalse(any(b.pending_take))

    def test_stalled_drive_is_bounded_and_does_not_lock_playback(self):
        b = self.bank(128)
        writer = b.library_writer
        capacity = len(writer.free)
        started, unblock = Event(), Event()
        save = Draft.save
        threads = []

        def stall(job):
            threads.append(current_thread())
            started.set()
            unblock.wait(5)
            return save(job)

        with patch.object(Draft, 'save', stall):
            try:
                for value in range(1, capacity + 2):
                    b.record()
                    b.capture(np.full(128, value, 'i2'), 1)
                    self.assertTrue(started.wait(1))
                self.assertEqual(threads, [writer.worker])
                self.assertEqual(len(writer.free), 0)
                self.assertEqual(b.library_missed, 1)
                self.assertEqual(b.library_notice[2], 'Storage busy')
                b.trigger(0)
                out = np.empty((32, 2), 'i2')
                b.render(out, 2)
                self.assertTrue(out.any())
                self.assertEqual(b.audio[0, 0], capacity+1)
            finally:
                unblock.set()
                b.close_library()
        self.assertFalse(writer.worker.is_alive())
        self.assertEqual(len(writer.free), capacity)
        self.assertEqual(b.library_notice[2], 'Storage busy')
        self.assertEqual(b.pads[0].library_file, '')
        self.assertEqual(sorted(read(p)[0] for p in samples.library_files(b)),
                         list(range(1, capacity + 1)))

    def test_file_collision_and_worker_survives_write_error(self):
        b = self.bank(32)
        with patch('take_library.time.time_ns', return_value=1700000000000000000), \
                patch('durable.os.fsync', side_effect=[OSError('Disk full'), None, None]):
            for value in (2000, 3000, 4000):
                b.record()
                b.capture(np.full(32, value, 'i2'), 1)
            b.close_library()
        files = samples.library_files(b)
        self.assertEqual(sorted(read(p)[0] for p in files), [3000, 4000])
        self.assertEqual(set(files), set((self.root / 'Recordings').iterdir()))
        self.assertEqual(b.library_missed, 1)
        self.assertIn('Disk full', b.library_error)
        self.assertEqual(b.save_error, '')

    def test_unusable_library_warns_and_preserves_playable_pad(self):
        b = self.bank()
        self.root.mkdir()
        (self.root / 'Recordings').symlink_to(self.root, target_is_directory=True)
        b.record(3)
        b.capture(np.full(64, 5000, 'i2'), 1)
        b.release()
        b.close_library()
        self.assertFalse(samples.library_files(b))
        self.assertEqual(b.lengths[3], 64)
        self.assertEqual(b.audio[3, 0], 5000)
        self.assertEqual(b.library_missed, 1)
        c = Controls(b, SimpleNamespace(level=100))
        interface.update(c, None)
        self.assertIn('WAV not saved 04', c.notice)
        self.assertIn('shortcut', c.notice)
        c.say('Next action')
        interface.update(c, None)
        self.assertEqual(c.notice, 'Next action')
