from pathlib import Path
import io
import tempfile
import unittest
from unittest.mock import patch
import wave
import zipfile

import numpy as np
from bank import Bank
import storage


class Persistence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'bank.zip'
        self.bank = Bank(16, 8)
        for i in (0, 7, 15):
            self.bank.record(i)
            self.bank.capture(np.array([-32768, i, 32767], dtype='int16'), 1)
            self.bank.release()
        storage.save(self.bank, 48000, self.path)

    def test_empty_bank_names_and_exclusive_publication(self):
        for name in ('', ' ', '.hidden', '..', '../out', 'a/b', 'a\\b', 'x\ny', 'bank.ZIP'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                storage.new_bank_path(self.path, name)
        first = self.path.with_name('Bank 01.zip')
        next_path = storage.new_bank_path(first)
        self.assertEqual(next_path.name, 'Project 02.zip')
        self.assertEqual(storage.new_bank_path(self.path, '  Test.ZIP '), self.path.with_name('Test.zip'))
        next_path.write_bytes(b'created while the prompt was open')
        with self.assertRaises(FileExistsError):
            storage.create_empty(next_path, 48000)
        self.assertEqual(next_path.read_bytes(), b'created while the prompt was open')

    def test_new_bank_rechecks_source_and_cleans_up_if_loading_fails(self):
        b = self.bank
        b.project = self.path
        path = storage.new_bank_path(self.path)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Project changed'):
            storage.switch(b, 48000, path, create=True, expected=self.path.with_name('stale.zip'))
        with patch.object(storage, 'prepare_bank', side_effect=ValueError('bad file')):
            with self.assertRaisesRegex(ValueError, 'bad file'):
                storage.switch(b, 48000, path, create=True, expected=self.path)
        self.assertEqual(b.project, self.path)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(path.exists())
        self.assertTrue(b.lengths[7])

    def test_save_queued_before_switch_cannot_overwrite_previous_bank(self):
        original = self.path.read_bytes()
        self.bank.project = self.path
        current = self.path.with_name('other.zip')
        storage.switch(self.bank, 48000, current, create=True)
        self.bank.change_level(1, -30)
        with self.assertRaisesRegex(ValueError, 'Project changed'):
            storage.save_current(self.bank, 48000, self.path)
        self.assertNotEqual(self.bank.saved_version, self.bank.version)
        self.assertEqual(self.path.read_bytes(), original)
        storage.save_current(self.bank, 48000, current)
        self.assertEqual(self.bank.saved_version, self.bank.version)

    def test_save_as_preserves_existing_and_changes_project_on_success(self):
        target = self.path.parent / 'copy.zip'
        self.bank.project = self.path
        self.bank.levels[0] = 77
        self.bank.version += 1
        previous = self.bank.saved_version
        target.write_bytes(b'other')
        with self.assertRaises(FileExistsError):
            storage.save_as(self.bank, 48000, target)
        self.assertEqual(target.read_bytes(), b'other')
        self.assertEqual(self.bank.project, self.path)
        self.assertEqual(self.bank.saved_version, previous)
        target.unlink()
        storage.save_as(self.bank, 48000, target)
        self.assertEqual(self.bank.project, target)
        restored = Bank(16, 8)
        storage.load(restored, 48000, target)
        self.assertEqual(restored.levels[0], 77)

    def test_load_does_not_discard_take_processing_started_during_read(self):
        previous = self.bank.lengths.copy()
        original = zipfile.ZipFile.open
        token = object()
        def opening(archive, name, *args, **kwargs):
            if getattr(name, 'filename', name) == storage.name(15):
                self.bank.pending_take[1] = token
            return original(archive, name, *args, **kwargs)
        with patch.object(zipfile.ZipFile, 'open', opening):
            with self.assertRaisesRegex(ValueError, 'changed during load'):
                storage.load(self.bank, 48000, self.path)
        self.assertIs(self.bank.pending_take[1], token)
        self.assertEqual(self.bank.lengths, previous)

    def test_roundtrip(self):
        other = Bank(16, 8)
        storage.load(other, 48000, self.path)
        self.assertEqual(self.bank.lengths, other.lengths)
        self.assertEqual(other.positions, other.lengths)
        np.testing.assert_array_equal(other.audio, self.bank.audio)

    def test_streamed_wav_matches_previous_format_and_bounds_copies(self):
        size = 2 * storage._WAV_CHUNK + 3
        pcm = np.arange(size, dtype='i2').reshape(1, -1)
        buf = io.BytesIO()
        writes = []
        original = zipfile.ZipFile.open

        def watch(archive, entry, mode, *args, **kwargs):
            member = original(archive, entry, mode, *args, **kwargs)
            write = member.write
            def record(data):
                writes.append(len(data))
                return write(data)
            member.write = record
            return member

        with zipfile.ZipFile(buf, 'w') as archive, patch.object(zipfile.ZipFile, 'open', watch):
            for frames in (0, 1, storage._WAV_CHUNK, size):
                storage._write_wav(archive, f'{frames}.wav', pcm, 0, 44100, frames)
        self.assertEqual(max(writes), 2 * storage._WAV_CHUNK)
        with zipfile.ZipFile(buf) as archive:
            self.assertIsNone(archive.testzip())
            for info in archive.infolist():
                frames = int(info.filename.split('.')[0])
                previous = io.BytesIO()
                with wave.open(previous, 'wb') as wav:
                    wav.setparams((1, 2, 44100, frames, 'NONE', ''))
                    wav.writeframes(pcm[0, :frames].tobytes())
                self.assertEqual(archive.read(info), previous.getvalue())

    def test_failed_pcm_chunk_keeps_the_last_project(self):
        before = self.path.read_bytes()
        original = zipfile.ZipFile.open
        def fail(archive, entry, mode, *args, **kwargs):
            member = original(archive, entry, mode, *args, **kwargs)
            write = member.write
            def full(data):
                if len(data) != 44:
                    raise OSError('Disk full during PCM write')
                return write(data)
            member.write = full
            return member
        self.bank.change_level(0, 5)
        with patch.object(zipfile.ZipFile, 'open', fail):
            with self.assertRaisesRegex(OSError, 'Disk full during PCM write'):
                storage.save(self.bank, 48000, self.path)
        self.assertNotEqual(self.bank.saved_version, self.bank.version)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_failed_write(self):
        before = self.path.read_bytes()
        with patch('storage.os.replace', side_effect=OSError('Disk full')):
            with self.assertRaises(OSError):
                storage.save(self.bank, 48000, self.path)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_bad_last_pad(self):
        other = Bank(16, 8)
        other.record(2)
        other.capture(bytes([1, 2]), 1)
        other.release()
        other.play(2)
        old = other.audio.copy()
        with zipfile.ZipFile(self.path) as z:
            files = {key:z.read(key) for key in z.namelist()}
        files['pad-16.wav'] = b'broken'
        with zipfile.ZipFile(self.path, 'w') as z:
            for name, data in files.items():
                z.writestr(name, data)
        with self.assertRaises((EOFError, storage.wave.Error)):
            storage.load(other, 48000, self.path)
        np.testing.assert_array_equal(other.audio, old)
        self.assertEqual(other.positions[2], 0)
        self.assertEqual(other.lengths[2], 1)

    def test_rate(self):
        from samples import Pad
        self.bank.pads[0] = Pad(trim_start=1, trim_end=3, loop_start=1, loop_end=2, pitch=-5)
        storage.save(self.bank, 48000, self.path)
        before = self.path.read_bytes()
        storage.load(self.bank, 96000, self.path)
        self.assertEqual(self.bank.lengths[:2], [6, 0])
        self.assertEqual(self.bank.pads[0], Pad(trim_start=2, trim_end=6, loop_start=2, loop_end=4, pitch=-5))
        storage.load(self.bank, 8000, self.path)
        self.assertEqual(self.bank.loop_bounds(0), (0, 1))
        self.assertEqual(before, self.path.read_bytes())

    def test_recording(self):
        self.bank.record(3)
        with self.assertRaises(ValueError):
            storage.save(self.bank, 48000, self.path)

    def test_strip_autosave_waits_for_idle_and_bounds_continuous_edits(self):
        b = self.bank
        s = storage.Autosave(b, 48000, self.path)
        with patch('storage.publish', wraps=storage.publish) as publish:
            for tick in range(13):
                b.change_level(0, 1)
                s.poll(tick * .5)
            self.assertFalse(publish.called)
            s.poll(7.)
            self.assertEqual(publish.call_count, 1)
            for tick in range(21):
                b.change_level(0, 1)
                s.poll(8. + tick * .5)
            self.assertEqual(publish.call_count, 2)
            b.record(3)
            b.capture(np.array([1, 2, 3], 'i2'), 1)
            s.poll(18.5)
            self.assertEqual(publish.call_count, 2)
            b.release()
            s.poll(19.)
            self.assertEqual(publish.call_count, 3)
            self.assertEqual(b.saved_version, b.version)

    def test_checkpoint_retains_newer_edits_but_rejects_replaced_pcm(self):
        b = self.bank
        s = storage.Autosave(b, 48000, self.path)
        write = storage._write_wav
        def while_writing(*args):
            if args[1] == storage.name(1):
                b.change_level(0, 5)
            return write(*args)
        b.change_level(0, 5)
        with patch('storage._write_wav', side_effect=while_writing):
            s.flush(checkpoint=True)
        self.assertNotEqual(b.saved_version, b.version)
        restored = Bank(16, 8)
        storage.load(restored, 48000, self.path)
        self.assertEqual((restored.levels[0], b.levels[0]), (105, 110))
        before = self.path.read_bytes()
        def replace_audio(*args):
            if args[1] == storage.name(1):
                b.record(0)
                b.capture(np.array([100, 200], 'i2'), 1)
                b.release()
            return write(*args)
        with patch('storage._write_wav', side_effect=replace_audio):
            s.flush(checkpoint=True)
        self.assertEqual(before, self.path.read_bytes())
        s.flush()
        storage.load(restored, 48000, self.path)
        self.assertEqual(restored.lengths[0], 2)
        self.assertEqual(b.saved_version, b.version)

    def test_edit_during_publish_is_saved_next(self):
        import os
        import threading
        replace = os.replace
        finished = threading.Event()

        def change():
            self.bank.change_level(0, 5)
            finished.set()

        def publish(src, dest):
            worker = threading.Thread(target=change)
            worker.start()
            self.assertTrue(finished.wait(2), 'Audio lock held during file replacement')
            worker.join()
            replace(src, dest)

        with patch('storage.os.replace', side_effect=publish):
            storage.save(self.bank, 48000, self.path)
        self.assertNotEqual(self.bank.saved_version, self.bank.version)
        storage.Autosave(self.bank, 48000, self.path).flush()
        other = Bank(16, 8)
        storage.load(other, 48000, self.path)
        self.assertEqual(other.levels[0], 105)

    def test_autosave_skips_recording_and_flushes_on_exit(self):
        before = self.path.read_bytes()
        with storage.Autosave(self.bank, 48000, self.path) as saver:
            self.bank.record(1)
            self.bank.capture(np.array([2, 3], dtype=np.int16), 1)
            saver.flush()
            self.assertEqual(self.path.read_bytes(), before)
        other = Bank(16, 8)
        storage.load(other, 48000, self.path)
        self.assertEqual(other.audio[1, :2].tolist(), [2, 3])
