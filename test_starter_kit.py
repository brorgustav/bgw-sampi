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

    def test_loop_bank_resamples_and_preserves_existing_bank(self):
        import numpy as np
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path, created, count = install(folder, folder/'Samples', 44100, 'Slow Glass')
            self.assertTrue(created)
            self.assertEqual(count, 16)
            bank = Bank(44100*4, 512, 44100)
            storage.load(bank, 44100, path)
            self.assertEqual(bank.lengths[3], 165375)
            self.assertEqual((bank.pads[3].attack, bank.pads[3].release), (2, 3))
            out = np.empty(bank.lengths[3] + 512, np.int16)
            bank.trigger(3)
            bank.render(out, 1)
            self.assertEqual(out[0], 0)
            self.assertLess(abs(int(out[bank.lengths[3]-1])), 100)
            before = path.read_bytes()
            self.assertEqual(install(folder, folder/'Samples', 44100, 'Slow Glass'), (path, False, 0))
            self.assertEqual(path.read_bytes(), before)

    def test_loops_repeat_and_stop(self):
        import numpy as np
        for kit, bpm in [('Tape Cuts', 96), ('Slow Glass', 64)]:
            with self.subTest(kit=kit), TemporaryDirectory() as tmp:
                folder = Path(tmp)
                path, created, count = install(folder, folder / 'Samples', 48000, kit)
                self.assertEqual((created, count), (True, 16))
                bank = Bank(192000, 512, 48000)
                storage.load(bank, 48000, path)
                self.assertEqual(bank.tempo, bpm)
                frames = 48000 * 240 // bpm
                for i in range(16):
                    self.assertEqual(bank.lengths[i], frames)
                    self.assertEqual(bank.pads[i].mode, 'one-shot')
                    self.assertEqual((bank.pads[i].attack, bank.pads[i].release), (2, 3))
                    bank.trigger(i)
                    self.assertFalse(bank.looping[i])
                    out = np.empty(frames + 2048, np.int16)
                    bank.render(out, 1)
                    self.assertEqual(out[0], 0)
                    self.assertLess(abs(int(out[frames-1])), 100)
                    self.assertFalse(out[frames:].any())
                    self.assertTrue(bank.toggle_loop(i))
                    bank.render(out, 1)
                    self.assertTrue(bank.looping[i])
                    self.assertGreater(np.abs(out).max(), 1000)
                    np.testing.assert_array_equal(out[512:2048], out[frames+512:])
                    bank.toggle_loop(i)
                    self.assertFalse(bank.looping[i])
                if kit == 'Tape Cuts':
                    for i in (0, 8, 1, 9):
                        bank.toggle_loop(i)
                    self.assertEqual([i for i in range(16) if bank.looping[i]], [1, 9])
