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
            bank.chords.configure(bank, {'chord_enabled': True, 'chord_scale': 'Bhairav'})
            bank.set_sync(True)
            storage.load(bank, 44100, path)
            self.assertTrue(bank.sync)
            self.assertTrue(bank.chords.settings['chord_enabled'])
            self.assertEqual(bank.chords.settings['chord_scale'], 'Bhairav')
            self.assertTrue(all(bank.lengths[:16]))
            self.assertEqual(bank.pads[15].name, 'Triangle')
            self.assertEqual([p.mode for p in bank.pads], ['one-shot'] * 16)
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

    def test_copy_tape_cuts_keeps_an_existing_kit_and_library(self):
        from unittest.mock import patch
        import preferences
        import starter_kit
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            settings = dict(preferences.defaults(), rate=44100,
                            project=str(folder/'Custom.zip'), sample_dir=str(folder/'Library'))
            original = folder / 'Tape Cuts.zip'
            original.write_bytes(b'older edited bank')
            wav = folder / 'Library' / 'Tape Cuts 01 Dust Break.wav'
            wav.parent.mkdir()
            wav.write_bytes(b'existing library sound')
            with patch('preferences.read_all', return_value=settings):
                starter_kit.main(['--copy', 'Tape Cuts'])
            self.assertEqual(original.read_bytes(), b'older edited bank')
            self.assertEqual(wav.read_bytes(), b'existing library sound')
            self.assertEqual(len(list(folder.glob('*.zip'))), 2)
            bank = Bank(44100*4, 512, 44100)
            storage.load(bank, 44100, folder/'Tape Cuts 2.zip')
            self.assertEqual([p.mode for p in bank.pads], ['gate'] * 16)
            self.assertFalse(any(bank.looping))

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
                    self.assertEqual(bank.pads[i].mode, 'gate' if kit == 'Tape Cuts' else 'one-shot')
                    if kit == 'Tape Cuts':
                        key = ('numpad', i)
                        bank.trigger(i, key=key)
                        self.assertEqual(bank.gates[i], key)
                        # Pad 6 has an intentional rest before the first hit.
                        held = np.empty(frames // 2, np.int16)
                        bank.render(held, 1)
                        self.assertTrue(held.any())
                        bank.release_gate(key)
                        bank.render(held, 1)
                        self.assertIsNone(bank.gates[i])
                        self.assertEqual(bank.positions[i], frames)
                        self.assertFalse(held[144:].any())  # 3 ms release at 48 kHz.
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
