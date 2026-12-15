from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import wave
import zipfile

import numpy as np

from bank import Bank
from effects import FX
import samples
import storage


def note(num=48, velocity=127):
    return SimpleNamespace(type='note_on', note=num, channel=0, velocity=velocity)


class Samples(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.b = Bank(128, 64)
        self.b.sample_rate = 1000
        self.b.record()
        self.b.capture(np.arange(1, 65, dtype=np.int16)*100, 1)
        self.b.release()

    def render(self, frames, channels=1):
        output = np.empty((frames, channels), dtype=np.int16)
        self.b.render(output, channels)
        return output[:, 0] if channels == 1 else output

    def settings(self, **kw):
        samples.edit(self.b, 0, 'settings', kw)

    def test_move_and_copy_restore(self):
        self.settings(name='Keys', pan=25, velocity=True, mode='gate')
        self.b.change_level(0, -25)
        samples.edit(self.b, 0, 'copy', 15)
        self.assertEqual(self.b.pads[0], self.b.pads[15])
        self.assertEqual(self.b.levels[15], 75)
        with self.assertRaises(ValueError):
            samples.edit(self.b, 0, 'move', 15)
        self.b.restore()
        self.assertEqual(self.b.lengths[15], 0)
        samples.edit(self.b, 0, 'move', 3)
        self.assertEqual(self.b.pads[3].name, 'Keys')
        self.assertEqual(self.b.lengths[0], 0)
        self.b.restore()
        self.assertEqual(self.b.lengths[3], 0)
        self.assertEqual(self.b.pads[0].name, 'Keys')
        self.assertEqual(self.b.levels[0], 75)

    def test_trim_undo(self):
        self.b.toggle_loop()
        samples.edit(self.b, 0, 'trim', (1, 4))
        self.assertFalse(self.b.looping[0])
        self.b.play()
        self.assertEqual(self.render(4).tolist(), [200, 300, 400, 0])
        with self.assertRaises(ValueError):
            samples.edit(self.b, 0, 'trim', (2, 1))
        self.b.restore()
        self.assertEqual(self.b.lengths[0], 64)

    def test_wav_roundtrip(self):
        path = self.root / 'Snare.wav'
        samples.export_wav(self.b, 0, path)
        with self.assertRaises(FileExistsError):
            samples.export_wav(self.b, 0, path)
        samples.edit(self.b, 2, 'import', path)
        self.assertEqual(self.b.pads[2].name, 'Snare')
        np.testing.assert_array_equal(self.b.audio[0], self.b.audio[2])
        with self.assertRaises(ValueError):
            samples.read_wav(path, 1000, 60)

    def test_pcm_widths(self):
        path = self.root / 'pcm.wav'
        for width in range(1, 5):
            with wave.open(str(path), 'wb') as f:
                f.setparams((2, width, 2000, 0, 'NONE', ''))
                def encode(v):
                    if width == 1:
                        return bytes([128+v])
                    return (v << (8*(width-1))).to_bytes(width, 'little', signed=True)
                f.writeframes(b''.join(encode(v) for v in [-20, 10, 0, 0, 40, 20, 0, 0]))
            self.assertEqual(samples.read_wav(path, 1000, 128).tolist(), [-1280, 7680])

    def test_modes(self):
        self.b.midi(note())
        self.b.midi(note(velocity=0))
        self.assertEqual(self.render(2).tolist(), [100, 200])
        self.settings(mode='gate')
        self.b.midi(note(), 'USB')
        self.b.midi(note(velocity=0), 'BLE')
        self.assertEqual(self.render(2).tolist(), [100, 200])
        self.b.disconnect('USB')
        self.assertFalse(self.render(2).any())
        self.settings(mode='loop')
        self.b.midi(note())
        self.b.midi(note(velocity=0))
        self.render(64)
        self.assertEqual(self.render(2).tolist(), [100, 200])
        self.b.midi(note())
        self.assertFalse(self.render(2).any())

    def test_pan_velocity_and_envelope(self):
        self.b.audio[0, :64] = 12700
        self.settings(velocity=True, pan=-100, attack=2, release=4, mode='gate')
        self.b.midi(note(velocity=60))
        self.assertEqual(self.render(3, 2).tolist(), [[0, 0], [3000, 0], [6000, 0]])
        self.b.midi(note(velocity=0))
        self.assertEqual(self.render(5).tolist(), [6000, 4500, 3000, 1500, 0])
        self.assertFalse(self.render(2).any())

    def test_chromatic_gate(self):
        self.settings(mode='gate', velocity=True, pan=100)
        self.b.chromatic = 0
        self.b.midi(note(72, 64))
        self.assertEqual(self.render(2, 2).tolist(), [[0, 50], [0, 151]])
        self.b.midi(note(72, 0))
        self.assertFalse(self.render(2).any())

    def test_named_banks_and_autosave(self):
        old = self.root / 'original.zip'
        new = self.root / 'second.zip'
        self.settings(name='Bass', pan=-25, release=4, mode='gate')
        self.b.set_effects(FX(delay=50, limiter=90))
        with self.assertRaises(ValueError):
            storage.switch(self.b, 1000, new, create=True)
        self.assertFalse(new.exists())
        storage.save(self.b, 1000, old)
        original = old.read_bytes()
        with storage.Autosave(self.b, 1000, old):
            storage.switch(self.b, 1000, new, create=True)
            self.assertEqual(self.b.lengths, [0]*16)
            self.assertEqual(self.b.bus.fx, FX())
            self.settings(name='Other')
        self.assertEqual(old.read_bytes(), original)
        storage.switch(self.b, 1000, old)
        self.assertEqual(self.b.pads[0].name, 'Bass')
        self.assertEqual(self.b.pads[0].pan, -25)
        self.assertEqual(self.b.bus.fx.delay, 50)
        storage.switch(self.b, 1000, new)
        self.assertEqual(self.b.pads[0].name, 'Other')
        with self.assertRaises(FileExistsError):
            storage.switch(self.b, 1000, old, create=True)

    def test_old_bank_and_malformed_settings(self):
        path = self.root / 'old.zip'
        storage.save(self.b, 1000, path)
        with zipfile.ZipFile(path, 'a') as z:
            z.getinfo(storage.name(0)).comment = b''
            z.comment = b''
        storage.load(self.b, 1000, path)
        self.assertEqual(self.b.pads[0], samples.Pad())
        with zipfile.ZipFile(path, 'a') as z:
            z.getinfo(storage.name(0)).comment = b'Sampi-v2:{}'
            z.comment = b''
        with self.assertRaises(ValueError):
            storage.load(self.b, 1000, path)
        self.assertEqual(self.b.lengths[0], 64)

    def test_terminal_gate_and_menu(self):
        from terminal_ui import Controls
        import sampler_menu
        from unittest.mock import MagicMock
        controls = Controls(self.b, SimpleNamespace(level=50))
        self.assertEqual(controls.press('e'), 'sample')
        win = MagicMock()
        win.getmaxyx.return_value = (16, 60)
        win.getch.side_effect = [10, ord('A'), 10, 27]
        sampler_menu.edit_menu(win, controls)
        self.assertEqual(self.b.pads[0].name, 'A')
        self.settings(mode='gate')
        controls.press('p')
        self.assertTrue(self.render(3).any())
        controls.press('p')
        self.assertFalse(self.render(3).any())
        controls.press('p')
        self.render(64)
        controls.press('p')
        self.assertTrue(self.render(3).any())

    def test_effect_menu_and_bypass(self):
        from terminal_ui import Controls
        import sampler_menu
        from unittest.mock import MagicMock
        import curses
        controls = Controls(self.b, SimpleNamespace(level=50))
        self.assertEqual(controls.press('y'), 'effects')
        win = MagicMock()
        win.getmaxyx.return_value = (16, 60)
        win.getch.side_effect = [10, 21, ord('4'), ord('0'), 10, 27]
        sampler_menu.edit_menu(win, controls, master=True)
        self.assertEqual(self.b.bus.fx.reverb, 40)
        win.getch.side_effect = [curses.KEY_UP, 10, 27]
        sampler_menu.edit_menu(win, controls, master=True)
        self.assertEqual(self.b.bus.fx, FX())

    def test_import_chunk_boundaries(self):
        path = self.root / 'long.wav'
        source = np.random.default_rng(42).integers(-30000, 30000, size=13000, dtype='<i2')
        for rate in (44100, 48000, 96000):
            with wave.open(str(path), 'wb') as f:
                f.setparams((1, 2, rate, 0, 'NONE', ''))
                f.writeframes(source.tobytes())
            data = samples.read_wav(path, 48000, 20000)
            self.assertEqual(len(data), round(len(source) * 48000 / rate))
            expected = np.interp(np.arange(len(data)) * (rate / 48000), np.arange(len(source)), source)
            np.testing.assert_array_equal(data, np.rint(expected))
