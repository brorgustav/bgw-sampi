"""Audio-domain checks for overlapping live keys, with no audio device."""
from types import SimpleNamespace
import unittest

import numpy as np

from bank import Bank
from effects import FX, PeakGuard
from samples import Pad, put


def render(bank, frames, channels=1):
    out = np.empty((frames, channels), np.int16)
    bank.render(out, channels)
    return out.astype(np.int32)


def note(bank, source, number=60, velocity=127):
    bank.midi(SimpleNamespace(type='note_on', channel=0, note=number, velocity=velocity), source)


class KeyLevels(unittest.TestCase):
    def test_new_note_does_not_reset_a_loud_background_mix(self):
        for block in (64, 128, 256, 512, 1024):
            with self.subTest(block=block):
                b = Bank(48000, block, 48000)
                wave = np.full(48000, 24500, 'i2')
                wave[2*block:] = 4000
                pad = Pad(mode='gate', attack=5, release=5)
                for i in range(1, 7):
                    put(b, i, wave, pad, 100)
                    b.trigger(i)
                put(b, 0, np.full(48000, 1000, 'i2'), pad, 100)
                b.select_slot(0)
                b.key_mode(True)
                bed = render(b, block*3)
                self.assertLess(b.output_guard.gain, .5)
                note(b, 'USB')
                hit = render(b, block)
                self.assertLess(abs(hit[0,0] - bed[-1,0]), 100)

    def test_polyphony_limit_smooths_the_replacement_on_both_layers(self):
        for pair in (False, True):
            for limit in (4, 8, 16):
                with self.subTest(pair=pair, limit=limit):
                    b = Bank(48000, 512, 48000)
                    for i in range(1 + pair):
                        put(b, i, np.full(48000, 18000, 'i2'), Pad(mode='gate', attack=5), 100)
                    b.set_key_layers(0, 1 if pair else None)
                    b.max_voices = limit
                    for j in range(limit // (1 + pair)):
                        note(b, str(j))
                    before = render(b, 512)
                    note(b, 'extra')
                    self.assertEqual(b.key_group.count, limit)
                    self.assertEqual(b.key_voice_steals, 1 + pair)
                    after = render(b, 512)
                    self.assertLess(abs(after[0,0] - before[-1,0]), 750)
                    self.assertFalse(b.key_group.transitions)
                    b.stop()
                    self.assertFalse(render(b, 512).any())

    def test_simultaneous_pads_preserve_the_attack_shape(self):
        b = Bank(2048, 512, 48000)
        for i in range(16):
            put(b, i, np.full(2048, 32000, 'i2'), Pad(attack=5), 100)
            b.trigger(i)
        attack = render(b, 512, 2)
        expected = np.minimum(np.arange(512) / 240, 1) * 32766
        np.testing.assert_allclose(attack[:,0], expected, atol=1)
        np.testing.assert_array_equal(attack[:,0], attack[:,1])

    def test_unison_preserves_shape_and_quiet_notes(self):
        # The same MIDI key can be held by independent controllers.
        phase = np.arange(1024) * (2*np.pi / 128)
        for amplitude in (1000, 29000):
            wave = np.rint(amplitude*np.cos(phase)).astype(np.int16)
            for count in (1, 2, 4, 8, 16):
                with self.subTest(amplitude=amplitude, count=count):
                    b = Bank(len(wave), 128, 48000)
                    put(b, 0, wave, Pad(pan=-50), 100)
                    b.key_mode(True)
                    for k in range(count):
                        note(b, str(k))
                    out = render(b, len(wave), 2)
                    peak = min(amplitude*count, 29204)
                    expected = wave.astype(float) * (peak/amplitude)
                    np.testing.assert_allclose(out[:, 0], expected, atol=1)
                    np.testing.assert_allclose(out[:, 1], expected/2, atol=1)
                    self.assertFalse(b.voices)
                    self.assertEqual((b.levels[0], b.version, b.trigger_count), (100, 0, count))

    def test_counting_voices_does_not_replace_velocity_or_lower_a_backing_pad(self):
        b = Bank(1024, 128, 48000)
        put(b, 0, np.full(1024, 16000, 'i2'), Pad(pan=-100, velocity=True), 75)
        put(b, 1, np.full(1024, 12000, 'i2'), Pad(pan=100), 100)
        b.toggle_loop(1)
        b.select_slot(0)
        b.key_mode(True)
        note(b, 'USB', velocity=64)
        note(b, 'BLE')
        out = render(b, 128, 2)
        np.testing.assert_allclose(out[:, 0], 12000*(1+64/127), atol=1)
        note(b, 'HID')
        note(b, 'GPIO')
        loud = render(b, 384, 2)
        self.assertEqual(loud[:, 0].max(), 29204)
        self.assertTrue(np.all(loud[:, 1] == 12000))
        self.assertEqual(b.positions[1], 512)

    def test_adding_and_releasing_a_key_across_blocks_is_smooth(self):
        for block in (17, 128, 512, 2048):
            with self.subTest(block=block):
                b = Bank(12000, block, 48000)
                put(b, 0, np.full(12000, 29000, 'i2'), Pad(mode='gate', attack=5, release=5), 100)
                b.key_mode(True)
                note(b, 'USB')
                held = render(b, 600)
                note(b, 'BLE')
                both = render(b, 1200)
                note(b, 'BLE', velocity=0)
                released = render(b, 7200)
                self.assertEqual((held[-1, 0], released[-1, 0]), (29000, 29000))
                self.assertLessEqual(both.max(), 29204)
                self.assertGreater(both.max(), 29000)
                output = np.concatenate((held, both, released))[:, 0]
                self.assertLess(np.abs(np.diff(output)).max(), 150)
                self.assertEqual(b.key_headroom.gain, 1.)
                self.assertEqual(b.voices['USB', 0, 60][1], len(output))

    def test_sustained_korg_chord_does_not_pump_between_peaks(self):
        for block, freq, paired in ((128,220,False), (512,45,False), (512,220,True),
                                    (2048,220,False)):
            with self.subTest(block=block, freq=freq, layers=1+paired):
                b = Bank(96000, block, 48000)
                b.pad_layout, b.piano_start = 'Piano', 57
                wave = (29204*np.sin(np.arange(96000)*(2*np.pi*freq/48000))).astype('i2')
                pad = Pad(mode='gate', key_loop=True, attack=5, release=5)
                put(b, 0, wave, pad, 100)
                if paired:
                    put(b, 1, wave, pad, 100)
                    b.set_key_layers(0,1)
                else:
                    b.key_mode(True)
                b.chords.configure(b, dict(chord_enabled=True,chord_preset='Korg'))
                b.trigger(4, key=('pad',4))  # C#4 above A3
                gains = []
                for frame in range(0,48000,block):
                    audio = render(b,block,2)
                    self.assertLessEqual(np.abs(audio).max(), 32766 if paired else 29204)
                    if frame >= 4800:
                        gains.append(b.key_guards[0].gain * b.output_guard.gain)
                self.assertEqual(len(b.voices), 8 if paired else 4)
                self.assertLess(max(gains)/min(gains), 1.2)
                b.release_gate(('pad',4))
                self.assertFalse(render(b,9600,2)[-1].any())
                self.assertFalse(b.voices)

    def test_chord_protection_releases_on_quiet_material(self):
        guard = PeakGuard(512, 29204.)
        guard.apply(np.full(512, 110000, 'f'), 48000, polyphonic=True)
        self.assertLess(guard.gain, .3)
        for _ in range(200):
            quiet = np.full(512, 1200, 'f')
            guard.apply(quiet, 48000, polyphonic=True)
        self.assertEqual(guard.gain, 1.)
        self.assertTrue(np.all(quiet == 1200))

    def test_overlapping_notes_and_wet_fx_fit_both_output_channels(self):
        for rate, block, channels in ((44100, 127, 1), (48000, 512, 2), (96000, 2048, 2)):
            with self.subTest(rate=rate, block=block, channels=channels):
                # Exercise a full second of delay and reverb. With a stable
                # chord gain the loudest overlap can be later than 200 ms.
                b = Bank(3*rate, block, rate)
                t = np.arange(3*rate) / rate
                source = (29204*np.cos(2*np.pi*440*t)).astype(np.int16)
                put(b, 0, source, Pad(mode='gate', pan=30, attack=5, release=5), 150)
                put(b, 1, (10000*np.cos(2*np.pi*90*t)).astype(np.int16), Pad(), 100)
                b.toggle_loop(1)
                b.select_slot(0)
                b.key_mode(True)
                fx = FX(reverb=50, delay=50, delay_ms=20)
                b.set_effects(fx)
                for k, number in enumerate((48, 48, 52, 55, 60, 67, 72, 76)):
                    note(b, str(k), number)
                out = render(b, rate+3, channels)
                self.assertGreater(np.abs(out).max(), 32000)
                self.assertLessEqual(np.abs(out).max(), 32766)
                self.assertTrue(out.any(axis=0).all())
                self.assertEqual(b.bus.fx, fx)
                self.assertEqual(b.levels[0], 150)
                self.assertEqual(len(b.voices), 8)

    def test_no_gain_leaks_to_the_next_pad_or_instrument(self):
        for action in ('stop', 'exit', 'new note'):
            with self.subTest(action=action):
                b = Bank(1024, 128, 48000)
                put(b, 0, np.full(1024, 32000, 'i2'), Pad(mode='gate'), 150)
                put(b, 1, np.full(1024, 10000, 'i2'), Pad(), 100)
                b.key_mode(True)
                note(b, 'USB')
                self.assertEqual(render(b, 128)[0, 0], 32766)
                if action == 'stop':
                    b.stop()
                    b.play(1)
                elif action == 'exit':
                    b.key_mode(False)
                    b.trigger(1)
                else:
                    note(b, 'USB', velocity=0)
                    b.levels[0] = 50
                    note(b, 'USB')
                self.assertTrue(np.all(render(b, 128) == (16000 if action == 'new note' else 10000)))

    def test_peak_guard_links_stereo_and_reuses_scratch(self):
        guard = PeakGuard(512, 32766, stereo=True)
        scratch = guard.work, guard.channels
        rng = np.random.default_rng(42)
        for n in (1, 2, 128, 5, 512, 64, 333, 7):
            left = rng.uniform(-100000, 100000, n).astype(np.float32)
            signal = np.column_stack((left, -2*left))
            guard.apply(signal, 48000)
            self.assertLessEqual(np.abs(signal).max(), 32766.01)
            np.testing.assert_array_equal(signal[:, 1], -2*signal[:, 0])
        self.assertIs(guard.work, scratch[0])
        self.assertIs(guard.channels, scratch[1])
