"""Audio-domain checks for BGWxChords timing, including short HID gestures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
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
    def test_existing_timing_is_converted_once_and_new_defaults_survive_reload(self):
        import audio_settings
        with TemporaryDirectory() as root, patch.object(audio_settings, 'ROOT', Path(root)):
            path = Path(root) / 'defaults.json'
            old = dict(chord_timing='Humanize', chord_roll=93, chord_humanize_base=25, schema_version=1)
            path.write_text(json.dumps(old))
            original = preferences.read_all()
            self.assertEqual(original['chord_humanize_timing'], 23)
            self.assertEqual(original['chord_humanize'], 12)
            self.assertEqual(json.loads(path.read_text()), old)
            updated = dict(original, chord_roll=60, chord_humanize_timing=3, chord_humanize=2)
            preferences.save(updated, original)
            self.assertEqual(preferences.read_all(), updated)
            self.assertNotIn('chord_humanize_base', json.loads(path.read_text()))
            self.assertEqual(json.loads(next(Path(root).glob('backup-*/defaults.json')).read_text()), old)

    def test_strip_and_saved_controls_select_timing_without_resetting_amounts(self):
        from types import SimpleNamespace
        v = preferences.defaults()
        config_schema.set_value(v, 'chord_enabled', True)
        b = player(chord_timing='Off')
        b.chord_strip = True
        c = SimpleNamespace(bank=b, selected=0)
        for key, value, mode in [('roll', 22, 'Roll'), ('humanize_timing', 9, 'Roll'),
                                 ('humanize', 7, 'Humanize'), ('humanize_timing', 17, 'Humanize'),
                                 ('humanize', 0, 'Off'),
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
            self.assertEqual('chord_roll' in grid_keys.control_items(b), mode != 'Humanize')
            self.assertEqual('chord_sync' in grid_keys.control_items(b), mode != 'Humanize')
            self.assertEqual('chord_humanize_timing' in grid_keys.control_items(b), mode != 'Off')
        self.assertEqual(v['chord_roll'], 15)
        self.assertEqual(v['chord_humanize_timing'], 17)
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
        b = player(chord_timing='Humanize', chord_humanize_timing=6, chord_humanize=12, chord_bass=True)
        for times in ((0,0,15,17,27), (0,0,2,11,27), (0,0,14,17,25)):
            note(b, 61, 127)
            self.assertEqual([v[3].delay or 0 for v in b.voices.values()], [48*t for t in times])
            audio = render(b, 2400)[:,0]
            self.assertEqual(audio[0], 2000)
            self.assertEqual(audio[-1], 5000)
            note(b, 61, 0)
            self.assertFalse(b.voices)
        for i in range(1, 200):
            offsets = chords.timing(dict(b.chords.settings, chord_humanize_timing=0), 16, i)
            self.assertTrue(all(b >= a + 2 for a,b in zip(offsets, offsets[1:])))

    def test_subtle_humanize_and_roll_keep_independent_spacing(self):
        v = dict(chords.DEFAULTS, chord_timing='Humanize', chord_roll=93, chord_sync='1/8')
        self.assertEqual((v['chord_humanize_timing'], v['chord_humanize']), (3, 2))
        played = chords.timing(v, 5, 930)
        self.assertEqual(played, chords.timing(dict(v, chord_roll=1, chord_sync='Off'), 5, 930))
        self.assertLessEqual(played[-1], 14)
        v.update(chords.edit(v, 'chord_timing', 'Roll'))
        self.assertEqual(chords.timing(v, 3, 1), (0, 250, 500))
        v.update(chords.edit(v, 'chord_sync', 'Off'))
        self.assertEqual(chords.timing(v, 3, 1), (0, 93, 186))
        v.update(chords.edit(v, 'chord_timing', 'Humanize'))
        self.assertEqual(played, chords.timing(v, 5, 930))

    def test_synced_roll_follows_the_next_tempo_and_rounds_at_the_frame(self):
        b = player(44100, 127, pair=True, chord_timing='Off', chord_roll=93, chord_timed_release=True)
        for division, tempo, beats in [('1/16', 120, .25), ('1/8T', 137.5, 1/3),
                                       ('1/8T', 90, 1/3), ('1/32', 0, .125)]:
            with self.subTest(division=division, tempo=tempo):
                b.chords.configure(b, chords.edit(b.chords.settings, 'chord_sync', division))
                self.assertEqual(b.chords.settings['chord_timing'], 'Roll')
                b.tempo = tempo
                gap = b.sample_rate * 60 * beats / (tempo or 120)
                note(b, 61, 110)
                audio = render(b, round(3 * gap) + 1)[:,0]
                self.assertEqual(audio[0], 2000)
                self.assertEqual((np.flatnonzero(np.diff(audio)) + 1).tolist(),
                                 [round(i * gap) for i in range(1, 4)])
                note(b, 61, 0)
                tails = render(b, round(1.5 * gap) + 1)[:,0]
                self.assertEqual((np.flatnonzero(np.diff(tails)) + 1).tolist(),
                                 [round(i * gap / 2) for i in range(1, 4)])
                self.assertFalse(b.voices)

    def test_synced_roll_sequence_stores_whole_milliseconds(self):
        b = player(chord_sync='1/16T')
        b.tempo = 137.5
        b.seq.record(True)
        note(b, 61, 127)
        render(b, 12000)
        note(b, 61, 0)
        b.stop()
        delays = [item.delay_ms for notes in b.seq.notes.values() for item in notes]
        self.assertEqual(delays, [round(i * 10000 / 137.5) for i in range(4)])
        self.assertTrue(all(type(ms) is int for ms in delays))
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'timed.zip'
            storage.save(b, 48000, path)
            other = Bank(48000, 128, 48000)
            storage.load(other, 48000, path)
            self.assertEqual(other.seq.notes, b.seq.notes)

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

    def test_whole_chord_restarts_shared_notes_on_their_exact_frames(self):
        # A low first-frame marker lets us hear *each* attack without
        # confusing a held note, a gap or an extra voice for a retrigger.
        for timing in ('Off', 'Roll', 'Humanize'):
            for block, pair in ((1, False), (12, True), (17, False), (113, True)):
                with self.subTest(timing=timing, block=block, pair=pair):
                    b = player(1000, block, pair=pair, chord_timing=timing,
                               chord_retrigger='Whole chord')
                    for i in range(1+pair):
                        b.audio[i, 0] = 1300
                    note(b, 66, 100)  # E, G, B, D
                    render(b, 80)
                    note(b, 61, 110)  # C, E, G, B
                    self.assertEqual(pad_layout.grid(b).sounding(b)[1], {0, 4, 7, 11, 14})
                    times = chords.timing(b.chords.settings, 4, b.chords.timing_seed)
                    expected = np.full(50, 5000)
                    for frame in times:
                        expected[frame] += 300
                    np.testing.assert_array_equal(render(b, len(expected))[:, 0], expected*(1+pair))
                    self.assertEqual(b.key_group.count, 5*(1+pair))
                    self.assertEqual(b.key_voice_steals, 0)
                    note(b, 66, 0)
                    note(b, 61, 0)
                    self.assertFalse(b.voices or b.key_group.down)

    def test_new_notes_leaves_shared_pitches_ringing_with_timing_on(self):
        for timing in ('Roll', 'Humanize'):
            b = player(1000, 7, chord_timing=timing, chord_retrigger='New notes')
            b.audio[0, 0] = 1300
            note(b, 66, 100)
            render(b, 80)
            note(b, 61, 100)
            np.testing.assert_array_equal(render(b, 50)[:, 0], [5300] + [5000]*49)

    def test_synced_overlap_advances_playheads_and_does_not_restart_the_envelope_early(self):
        b = player(44100, 127, chord_sync='1/8T', chord_roll=17)
        b.tempo = 137.5
        gap = b.sample_rate*60/(3*b.tempo)
        note(b, 66, 100)
        render(b, 20000)
        note(b, 61, 110)
        duration = round(3*gap)+1
        self.assertTrue((render(b, duration) == 5000).all())
        self.assertEqual(sorted(v[3].age for v in b.voices.values() if v[3].velocity == 110),
                         sorted(duration-round(i*gap) for i in range(4)))

    def test_short_one_shot_can_end_before_its_next_attack(self):
        b = player(1000, 7, gate=False, chord_roll=12)
        b.lengths[0] = 100
        b.audio[0, 0] = 1300
        note(b, 66, 100)
        render(b, 79)
        note(b, 61, 110)
        wave = render(b, 45)[:, 0]
        # E ends at frame 80, before the next E. No stale playhead
        # may extend the clip or prevent a later start.
        self.assertEqual(list(np.flatnonzero(wave % 1000)), [0, 12, 24, 36])
        self.assertFalse(render(b, 250)[-1].any())
        self.assertFalse(b.voices)

    def test_releasing_a_rolled_chord_does_not_revive_expired_shared_one_shots(self):
        b = player(1000, 7, gate=False, chord_roll=12)
        b.lengths[0] = 50
        note(b, 66, 100)
        render(b, 100)
        self.assertFalse(b.voices)
        note(b, 61, 110)
        render(b, 1)
        note(b, 61, 0)
        # Only the C that has already started should finish playing.
        np.testing.assert_array_equal(render(b, 78)[:, 0], [1000]*49 + [0]*29)
        note(b, 66, 0)
        self.assertFalse(b.voices or b.key_group.down)

    def test_release_only_cancels_the_releasing_chords_pending_restarts(self):
        for release in (61, 66):
            b = player(1000, 7, chord_roll=12)
            b.audio[0, 0] = 1300
            note(b, 66, 100)
            render(b, 80)
            note(b, 61, 110)
            render(b, 12)  # Exactly before E restarts.
            note(b, release, 0)
            expected = np.full(40, 4000)
            if release == 66:
                expected[[0, 12, 24]] += 300
            np.testing.assert_array_equal(render(b, 40)[:, 0], expected)
            note(b, 61 if release == 66 else 66, 0)
            self.assertFalse(b.voices or b.key_group.down)

    def test_shared_held_pitches_keep_sounding_while_waiting_for_a_new_roll(self):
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
                    self.assertTrue(other.chords.enabled)
                    other.chords.configure(other, dict(chord_enabled=False))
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

    def test_sequencer_replays_overlapping_chords_and_cancelled_attacks(self):
        for timing in ('Roll', 'Humanize'):
            for duration in (2, 12, 25, 500):
                with self.subTest(timing=timing, duration=duration):
                    b = player(1000, 17, pair=True, chord_timing=timing)
                    b.tempo = 120
                    b.audio[0, 0] = b.audio[1, 0] = 1300
                    b.seq.record(True)
                    note(b, 66, 100)
                    parts = [render(b, 500)]
                    note(b, 61, 110)
                    parts.append(render(b, duration))
                    note(b, 61, 0)
                    parts.append(render(b, 750-duration))
                    note(b, 66, 0)
                    parts.append(render(b, 250))
                    self.assertFalse(b.seq.pending or b.voices)
                    b.stop()
                    b.seq.start()
                    np.testing.assert_array_equal(render(b, 1500), np.concatenate(parts))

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
