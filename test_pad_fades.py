"""Play, save and control the short attack/release range."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import zipfile

import numpy as np

from bank import Bank
import grid_keys
import live_controls as live
import midi_pickup
import panel_strip
import panel_tools
import samples
import storage
from test_standalone import fixture


class PadFades(unittest.TestCase):
    def test_recording_uses_five_ms_without_changing_pcm(self):
        for rate in (1000, 44100, 48000, 96000):
            with self.subTest(rate=rate):
                b = Bank(rate, 37, rate, preroll_ms=0, trim_db=0)
                data = np.full(rate//5, 12000, np.int16)
                b.record()
                b.capture(data, 1)
                b.release()
                self.assertEqual((b.pads[0].attack, b.pads[0].release), (5, 5))
                source = b.audio[0, :len(data)].copy()
                b.trigger(0)
                out = np.empty_like(data)
                b.render(out, 1)
                width = round(.005 * rate)
                frames = np.arange(len(data))
                expected = source * np.minimum(1, np.minimum(frames, len(data)-frames) / width)
                np.testing.assert_allclose(out, expected, atol=1)
                np.testing.assert_array_equal(b.audio[0, :len(data)], source)
                self.assertEqual(b.positions[0], len(data))

    def test_gate_release_uses_actual_ms_and_can_stop_immediately(self):
        b = Bank(128, 3, 1000)
        for ms in range(11):
            samples.put(b, 0, np.full(128, 10000, 'i2'), samples.Pad(mode='gate', release=ms), 100)
            b.key_mode(True)
            key = ('test', 0)
            b.trigger(0, key=key)
            b.render(bytearray(20), 1)
            b.release_gate(key)
            out = np.empty(12, np.int16)
            b.render(out, 1)
            expected = 10000 * np.maximum(0, ms-np.arange(12)) / max(1, ms)
            np.testing.assert_allclose(out, expected, atol=1)
            self.assertFalse(b.voices)

    def test_new_and_imported_pads_legacy_and_saved_zero(self):
        b = Bank(2048, 64, 48000)
        raw = Bank(2048, 64)
        self.assertEqual((raw.pads[0].attack, raw.pads[0].release), (0, 0))
        with TemporaryDirectory() as folder:
            root = Path(folder)
            b.project = root/'old.zip'
            storage.switch(b, 48000, root/'new.zip', create=True)
            self.assertEqual(b.pads[0], samples.Pad(attack=5, release=5))
            samples.put(b, 0, np.full(1000, 100, 'i2'), samples.Pad(attack=0, release=9), 100)
            samples.export_wav(b, 0, root/'hat.wav')
            samples.edit(b, 1, 'import', root/'hat.wav')
            self.assertEqual((b.pads[1].attack, b.pads[1].release), (5, 5))
            panel_tools.split(b, 0, 2, 2, b.version)
            self.assertEqual((b.pads[2].attack, b.pads[3].release), (5, 5))
            storage.save(b, 48000, b.project)
            storage.load(b, 48000, b.project)
            self.assertEqual((b.pads[0].attack, b.pads[0].release), (0, 9))
            self.assertEqual((b.pads[1].attack, b.pads[1].release), (5, 5))
            b.edit(0, 'delete')
            self.assertEqual(b.pads[0], b.default_pad)
            # Old plain WAV banks have no envelope metadata.
            legacy = root/'legacy.zip'
            with zipfile.ZipFile(b.project) as src, zipfile.ZipFile(legacy, 'w') as dst:
                for name in src.namelist():
                    dst.writestr(name, src.read(name))
            storage.load(b, 48000, legacy)
            self.assertEqual((b.pads[0].attack, b.pads[0].release), (0, 0))

    def test_control_steps_and_absolute_knob_cover_short_times(self):
        for key in ('attack', 'release'):
            spec = live.SLOTS[key]
            values = [spec.decode(i) for i in range(128)]
            self.assertEqual(values[:11], list(range(11)))
            self.assertEqual(values[-1], 5000)
            self.assertTrue(all(x < y for x, y in zip(values, values[1:])))
            for raw, value in enumerate(values):
                self.assertEqual(spec.curve_position(value), raw)
            for ms in range(10):
                self.assertEqual(spec.step(ms, 1), ms+1)
                self.assertEqual(spec.step(ms+1, -1), ms)
            self.assertEqual([spec.step(ms, 1) for ms in (10, 50, 400, 5000)], [12, 60, 410, 5000])
            self.assertEqual(spec.step(0, -1), 0)
            self.assertEqual(spec.step(2500, -1, fine=True), 2499)

    def test_direct_and_strip_cc_use_the_same_curve_with_pickup(self):
        panel = fixture()
        self.addCleanup(panel.close)
        b = panel.b
        b.knob_pickup = True
        def send(key, value):
            b.midi(SimpleNamespace(type='control_change', channel=0,
                                   control=b.mapping[key], value=value), 'usb')
            b.poll_navigation(panel)
        for key in ('attack', 'release'):
            b.strip_index = grid_keys.STRIP.index(key)
            send(key, 0)
            self.assertEqual(live.read(b, key), 5)
            self.assertEqual(midi_pickup.target(b, key)[1], 5)
            send(key, 5)
            send(key, 9)
            self.assertEqual(live.read(b, key), 9)
            send('strip_knob', 0)
            self.assertEqual(live.read(b, key), 9)
            send('strip_knob', 9)
            send('strip_knob', 127)
            self.assertEqual(live.read(b, key), 5000)
            panel.adjust(key, -1)
            self.assertEqual(live.read(b, key), 4990)
            grid_keys.reset_strip(panel)
            self.assertEqual(live.read(b, key), 5)

    def test_short_fade_guide_magnifies_only_the_selected_edge(self):
        b = Bank(48000, 64, 48000)
        for key in ('attack', 'release'):
            for ms in range(11):
                b.pads[0] = replace(b.default_pad, **{key: ms})
                guide = panel_strip.guide(b, 0, key, 48000)
                self.assertEqual(guide.window_ms, 20)
                pos = .1 if key == 'attack' else .9
                self.assertAlmostEqual(guide.detail_gain(pos), min(1., 2/max(1, ms)))
                self.assertEqual(guide.gain(pos), 1.)
            self.assertEqual(panel_strip.guide(b, 0, key, 480).window_ms, 0)
