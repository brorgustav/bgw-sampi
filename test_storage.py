from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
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

    def test_roundtrip(self):
        other = Bank(16, 8)
        storage.load(other, 48000, self.path)
        self.assertEqual(self.bank.lengths, other.lengths)
        self.assertEqual(other.positions, other.lengths)
        np.testing.assert_array_equal(other.audio, self.bank.audio)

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
        with self.assertRaisesRegex(ValueError, '48000'):
            storage.load(self.bank, 44100, self.path)

    def test_recording(self):
        self.bank.record(3)
        with self.assertRaises(ValueError):
            storage.save(self.bank, 48000, self.path)
