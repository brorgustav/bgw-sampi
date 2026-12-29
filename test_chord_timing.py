"""Audio-domain checks for BGWxChords timing, including short HID gestures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

import numpy as np

from bank import Bank
import bgwxchords as chords
import config_schema
import grid_keys
import pad_layout
import preferences
from samples import Pad, put
from sequence_notes import Note, UNITS
from sequencer import Hit
import storage
from test_sequence_notes import note, render


def player(rate=48000, block=113, *, pair=False, gate=True, **settings):
    b = Bank(rate, block, rate)
    b.pad_layout = 'Piano'
    for i in range(1+pair):
        pad = Pad(mode='gate' if gate else 'one-shot', key_loop=gate, attack=0, release=0)
        put(b, i, np.full(rate, 1000, 'i2'), pad, 100)
    b.set_key_layers(0, 1 if pair else None)
    b.chords.configure(b, dict(chord_enabled=True, chord_timing='Roll') | settings)
    return b


class Timing(unittest.TestCase):
    def test_strip_and_saved_controls_select_timing_without_resetting_amounts(self):
        from types import SimpleNamespace
        v = preferences.defaults()
        config_schema.set_value(v, 'chord_enabled', True)
        b = player(chord_timing='Off')
        b.chord_strip = True
        c = SimpleNamespace(bank=b, selected=0)
        for key, value, mode in [('roll', 22, 'Roll'), ('humanize', 7, 'Humanize'),
                                 ('roll', 0, 'Humanize'), ('humanize', 0, 'Off'),
                                 ('roll', 15, 'Roll'), ('timing', 'Off', 'Off')]:
            k = 'chord_' + key
            config_schema.set_value(v, k, value)
            b.strip_index = grid_keys.control_items(b).index(k)
            if k == 'chord_timing':
                grid_keys.set_strip_value(c, 0)
            else:
                grid_keys.adjust_strip(c, value-b.chords.settings[k])
            self.assertEqual(v['chord_timing'], mode)
            self.assertEqual(b.chords.settings, {k:v[k] for k in chords.OPTIONS})
            self.assertEqual('chord_humanize_base' in grid_keys.control_items(b), mode == 'Humanize')
        self.assertEqual(v['chord_roll'], 15)
        self.assertEqual([chords.knob('chord_roll', x) for x in (0,1,64,127)], [0,1,32,127])

    def test_frame_accurate_roll_and_release_across_callbacks_both_layers(self):
        for rate, block, pair in ((44100,127,False), (48000,576,True), (48000,2048,True), (96000,256,False)):
            with self.subTest(rate=rate, block=block, layers=1+pair):
                b = player(rate, block, pair=pair, chord_timed_release=True)
                note(b, 61, 110)
                self.assertEqual(pad_layout.grid(b).sounding(b)[1], {0})
                attacks = render(b, rate//20, 2)
                self.assertEqual(pad_layout.grid(b).sounding(b)[1], {0,4,7,11})
                note(b, 61, 0)
                tails = render(b, rate//20, 2)
                for audio, interval, release in ((attacks, 12, False), (tails, 6, True)):
                    expected = np.zeros(len(audio), dtype=int)
                    for n in range(4):
                        frame = round(rate * n * interval / 1000)
                        expected[:frame] += int(release)
                        expected[frame:] += int(not release)
                    for channel in audio.T:
                        np.testing.assert_array_equal(channel, expected*1000*(1+pair))
                self.assertFalse(b.voices or b.chords.held or b.key_group.down)

    def test_humanize_matches_arduino_times_and_bass_does_not_consume_a_step(self):
        b = player(chord_timing='Humanize', chord_bass=True)
        for times in ((0,0,15,17,27), (0,0,2,11,27), (0,0,14,17,25)):
            note(b, 61, 127)
            self.assertEqual([v[3].delay or 0 for v in b.voices.values()], [48*t for t in times])
            audio = render(b, 2400)[:,0]
            self.assertEqual(audio[0], 2000)
            self.assertEqual(audio[-1], 5000)
            note(b, 61, 0)
            self.assertFalse(b.voices)
        for i in range(1, 200):
            offsets = chords.timing(dict(b.chords.settings, chord_roll=0), 16, i)
            self.assertTrue(all(b >= a + 2 for a,b in zip(offsets, offsets[1:])))

    def test_release_cancels_pending_tones_and_repress_replaces_scheduled_off(self):
        b = player(chord_timed_release=True)
        note(b, 61, 127)
        render(b, 576)
        note(b, 61, 0)  # Exactly on the boundary, before the next tone.
        self.assertFalse(b.voices)
        note(b, 60, 127)
        self.assertTrue((render(b, 3000) == 1000).all())
        note(b, 60, 0)
        note(b, 61, 127)
        render(b, 2300)
        note(b, 61, 0)
        b.chords.configure(b, {'chord_timing':'Off'})
        note(b, 61, 127)
        self.assertTrue((render(b, 2000) == 4000).all())
        b.stop()
        self.assertFalse(render(b, 3000).any())

    def test_shared_held_pitches_never_wait_again_for_a_new_roll(self):
        b = player(pair=True)
        b.max_voices = 8
        note(b, 61, 127)
        render(b, 2000)
        note(b, 66, 127)  # F#4 -> Em7 shares E, G and B.
        self.assertEqual(render(b, 1)[0,0], 6000)
        note(b, 66, 0)
        self.assertTrue((render(b, 2400) == 8000).all())
        note(b, 61, 0)
        self.assertFalse(b.voices)

    def test_timing_edits_preserve_scheduled_voices_and_muted_offsets(self):
        b = player()
        note(b, 61, 127)
        b.mute.add(0)
        self.assertFalse(render(b, 600).any())
        b.chords.configure(b, {'chord_timing':'Off'})
        b.mute.clear()
        self.assertEqual(render(b, 1)[0,0], 2000)
        b.disconnect('USB')
        self.assertFalse(render(b,3000).any())
        note(b, 61, 127)
        self.assertEqual(render(b, 1)[0,0], 4000)

    def test_terminal_one_shot_keeps_its_strum_without_a_physical_release(self):
        b = player(gate=False)
        b.trigger(1, key=('terminal', 's'))
        self.assertFalse(b.chords.held)
        wave = render(b, 2000)
        self.assertEqual((wave[0,0],wave[-1,0]), (1000,4000))

    def test_recorded_early_release_and_timing_replay_with_generator_off(self):
        with TemporaryDirectory() as folder:
            for timing, duration in (('Roll', 576), ('Roll', 900), ('Roll', 3200),
                                      ('Humanize', 1550), ('Off', 3100)):
                with self.subTest(mode=timing, duration=duration):
                    b = player(chord_timing=timing, chord_timed_release=True)
                    b.seq.record(True)
                    note(b, 61, 127)
                    a = render(b, duration)
                    note(b, 61, 0)
                    wave = np.concatenate((a, render(b, 2100)))
                    b.stop()
                    path = Path(folder)/'roll.zip'
                    storage.save(b, 48000, path)
                    other = Bank(48000,77,48000)
                    storage.load(other, 48000, path)
                    self.assertFalse(other.chords.enabled)
                    self.assertEqual(other.seq.notes, b.seq.notes)
                    other.seq.start()
                    np.testing.assert_array_equal(render(other, len(wave)), wave)
                    self.assertFalse(other.seq.keys or other.seq.ends)

    def test_sequencer_keeps_guard_for_sub_block_keyboard_tap(self):
        b = player(chord_timing='Off')
        b.seq.record(True)
        b.trigger(1, key=('pad:x', 'Key S'))
        b.release_gate(('pad:x', 'Key S'))
        wave = render(b, 1000)
        b.stop()
        b.seq.start()
        self.assertTrue(wave.any())
        np.testing.assert_array_equal(render(b, 1000), wave)

    def test_dense_timing_extra_preserves_legacy_fields_and_rejects_missing_chunk(self):
        for slots in (16,19):
            with self.subTest(slots=slots), TemporaryDirectory() as folder:
                b = Bank(800, 37, 800)
                if slots == 19:
                    b.pad_layout = 'Piano'
                b.seq.lengths = [64]*4
                chord = tuple(Note(j, 127, 127, 1., UNITS, 127*j) for j in range(16))
                for pattern in range(4):
                    for step in range(64):
                        for i in range(slots):
                            b.seq.bars[pattern][step][i] = Hit(127, 100, 15)
                            b.seq.notes[pattern, step, i] = chord
                path = Path(folder)/'dense.zip'
                storage.save(b, 800, path)
                other = Bank(800, 37, 800)
                storage.load(other, 800, path)
                self.assertEqual(other.seq.notes, b.seq.notes)
                with zipfile.ZipFile(path, 'a') as archive:
                    self.assertEqual(len(archive.infolist()), slots)
                    self.assertIsNone(archive.testzip())
                    metadata = json.loads(archive.getinfo(storage.name(1)).comment.split(b':',1)[1])
                    self.assertIn('chord_times_v1', metadata)
                    entries = [e for e in archive.infolist() if e.extra.startswith(b'Sd')]
                    self.assertGreater(len(entries), 1)
                    entries[-1].extra = b''
                    archive.comment = archive.comment
                original = other.seq
                with self.assertRaisesRegex(ValueError, 'chord timing'):
                    storage.load(other,800,path)
                self.assertIs(other.seq, original)
