from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from starter_kit import install, Bank, storage


class StarterKit(unittest.TestCase):
    def test_roundtrip_and_preserve_existing(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            library = folder / 'Samples'
            path, created, count = install(folder, library, 44100)
            self.assertTrue(created)
            self.assertEqual(count, 16)
            bank = Bank(44100 * 4, 256, 44100)
            storage.load(bank, 44100, path)
            self.assertTrue(all(bank.lengths[:16]))
            self.assertEqual(bank.pads[15].name, 'Triangle')
            self.assertEqual([p.choke for p in bank.pads[:4]], [0, 0, 1, 1])
            hit = next(library.glob('*.wav'))
            for file in (hit, path):
                file.write_bytes(b'custom')
            self.assertEqual(install(folder, library, 44100), (path, False, 0))
            for file in (hit, path):
                self.assertEqual(file.read_bytes(), b'custom')
