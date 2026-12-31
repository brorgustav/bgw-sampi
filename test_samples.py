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

    def test_clipboard_snapshot_repeat_and_undo(self):
        b = self.b
        self.settings(name='Kick', pitch=-5, fine=12, trim_start=2, trim_end=7)
        b.levels[0] = 65
        samples.copy_slot(b, 0)
        b.audio[0, 2] = 999
        self.settings(pitch=4)
        samples.edit(b, 1, 'paste', None)
        self.assertEqual((b.pads[1].pitch, b.pads[1].fine, b.levels[1]), (-5,12,65))
        self.assertEqual(b.audio[1, 2], 300)
        samples.edit(b, 0, 'paste_audio', None)
        self.assertEqual(b.audio[0,:5].tolist(), [300,400,500,600,700])
        self.assertEqual(b.bounds(0), (0,5))
        self.assertEqual(b.pads[0].pitch, 4)
        self.assertTrue(b.restore())
        self.assertEqual(b.audio[0,2], 999)
        self.assertEqual(b.bounds(0), (2,7))

    def test_library_wav_and_overwrite_guard(self):
        b = self.b
        b.sample_dir = str(self.root / 'Drum hits')
        self.settings(trim_start=1, trim_end=5)
        self.assertEqual(samples.library_files(b), [])
        path = samples.save_sample(b, 0, 'Kick.WAV')
        self.assertEqual(samples.library_files(b), [self.root/'Drum hits'/'Kick.wav'])
        with self.assertRaises(FileExistsError):
            samples.save_sample(b, 0, 'Kick')
        for bad in ('../escape', '/tmp/escape', '.wav', ''):
            with self.assertRaises(ValueError):
                samples.save_sample(b, 0, bad)
        samples.edit(b, 2, 'import', path)
        self.assertEqual(b.audio[2,:4].tolist(), [200,300,400,500])

    def test_editor_clipboard_and_library(self):
        from unittest.mock import MagicMock
        from terminal_ui import Controls
        import sampler_menu
        import curses
        b = self.b
        b.sample_dir = str(self.root)
        c = Controls(b, SimpleNamespace(level=50))
        win = MagicMock()
        win.getmaxyx.return_value = (16, 60)
        def run(keys):
            win.getch.side_effect = keys + [27]
            sampler_menu.edit_menu(win, c)
        run([ord('c'), ord('l'), curses.KEY_END, curses.KEY_UP, curses.KEY_UP, 10, 10])
        self.assertTrue((self.root/'Slot 01.wav').exists())
        c.selected = 1
        run([ord('v')])
        self.assertEqual(b.lengths[1],64)
        b.audio[1,0] = 20
        b.confirm_paste = True
        run([ord('v'),27])
        self.assertEqual(b.audio[1,0],20)
        c.selected = 2
        run([ord('l'), curses.KEY_END, 10])
        self.assertEqual(b.lengths[2],64)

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

    def test_native_mono_pcm_preserves_full_range_and_validates_partial_reads(self):
        path = self.root / 'Long.WAV'
        data = np.arange(2*65536 + 15, dtype='<i2')
        with wave.open(str(path), 'wb') as out:
            out.setparams((1, 2, 48000, len(data), 'NONE', ''))
            out.writeframes(data.tobytes())
        with wave.open(str(path), 'rb') as wav:
            wav.setpos(128)
            preview = samples.read_pcm(wav, 48000, 65539, excerpt=True)
            self.assertEqual(wav.tell(), 65539)
        np.testing.assert_array_equal(preview, data[:65539])
        np.testing.assert_array_equal(samples.read_wav(path, 48000, len(data)), data)
        path.write_bytes(path.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, 'Truncated WAV'):
            samples.read_wav(path, 48000, len(data))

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
        win.getch.side_effect = [curses.KEY_END, 10, 27]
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
