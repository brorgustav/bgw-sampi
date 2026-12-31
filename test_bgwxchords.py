"""BGWxChords pitch parity and the sampler's live voice ownership paths."""
from dataclasses import replace
from math import log2
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import numpy as np

from bank import Bank
import bgwxchords as bgw
import calculator
import config_schema
import controllers
import midi_settings
import pad_layout
import preferences
import rgb_matrix
import samples
import storage
from pad_navigation import Router
from terminal_ui import Controls
from test_key_voices import instrument
from test_sequence_notes import note, render, sample


def harmony(note, preset='Scale Keys', **changes):
    return bgw.harmony(note, dict(bgw.DEFAULTS, chord_preset=preset, **changes)).notes


def pitches(bank, slot=0, source=None):
    return sorted(bank.mapping['root'] + round(12*log2(speed/bank.pads[i].speed))
                  for key, (i, _, speed, env) in bank.voices.items()
                  if i == slot and (source is None or key[0] == source) and env.release_at is None)


def cc(bank, name, raw, source='USB', ch=0, profile=None):
    msg = SimpleNamespace(type='control_change', channel=ch, control=bank.mapping[name], value=raw)
    bank.midi(msg, source, profile)


class PitchSets(unittest.TestCase):
    def test_scale_keys_snap_down_on_ties_and_choose_quality(self):
        self.assertEqual(harmony(61), (60, 64, 67))
        self.assertEqual(harmony(62), (62, 65, 69))
        self.assertEqual(harmony(71), (71, 74, 77))
        self.assertEqual(harmony(60, chord_scale='Natural Minor'), (60, 63, 67))
        self.assertEqual(harmony(60, chord_tonic='C#'), (60, 63, 66))
        self.assertEqual(harmony(61, chord_tonic='D'), (61, 64, 67))
        self.assertEqual(harmony(0, chord_tonic='D#'), (0, 3, 7))
        self.assertEqual(harmony(127), (127,))
        self.assertEqual(harmony(-1), ())
        self.assertEqual(harmony(128), ())

    def test_korg_two_rows_wrap_by_musical_degree(self):
        white = [60, 62, 64, 65, 67, 69, 71, 72]
        self.assertEqual([harmony(n, 'Korg', chord_scale='Major Pentatonic')[0] for n in white],
                         [60, 62, 64, 67, 69, 72, 74, 76])
        self.assertEqual(harmony(59, 'Korg', chord_scale='Major Pentatonic'), (57,))
        self.assertEqual(harmony(60, 'Korg', chord_melody=-12, chord_tonic='G'), (55,))
        self.assertEqual(harmony(61, 'Korg'), (60, 64, 67, 71))
        self.assertEqual(harmony(63, 'Korg'), (62, 65, 69, 72))
        self.assertEqual(harmony(61, 'Korg', chord_scale='Whole Tone'), (60, 62, 64, 68))
        self.assertEqual(harmony(61, 'Korg', chord_scale='Bass Line'), (60, 67, 70))
        self.assertEqual(harmony(61, 'Korg', chord_scale='5th Interval'), (60, 67))
        self.assertEqual(harmony(127, 'Korg'), (127,))
        self.assertEqual(harmony(127, 'Korg', chord_melody=12), ())

    def test_default_korg_transposes_rows_after_selecting_the_chord(self):
        self.assertEqual(bgw.DEFAULTS['chord_preset'], 'Korg')
        self.assertFalse(bgw.DEFAULTS['chord_enabled'])
        self.assertEqual((bgw.DEFAULTS['chord_melody'], bgw.DEFAULTS['chord_black']), (0, 0))
        self.assertEqual(harmony(60, 'Korg'), (60,))
        self.assertEqual(harmony(60, 'Korg', chord_melody=12), (72,))
        options = dict(bgw.DEFAULTS, chord_bass=True, chord_double=True, chord_inversion=1)
        shifted = dict(options, chord_melody=-12, chord_black=7)
        for root in range(57, 76):
            base, tuned = (bgw.harmony(root, s) for s in (options, shifted))
            delta = -12 if bgw.melody_key(root) else 7
            self.assertEqual(tuned.suffix, base.suffix)
            self.assertEqual(tuned.root, base.root + delta)
            self.assertEqual(tuned.notes, tuple(n + delta for n in base.notes))
        for preset in bgw.PRESETS[:-1]:
            self.assertEqual(harmony(61, preset), harmony(61, preset, chord_melody=-12, chord_black=7))

    def test_every_scale_and_tonic_stays_unique_and_in_range(self):
        self.assertEqual(len(bgw.SCALES), 17)
        for preset in bgw.SCALED:
            for scale in bgw.SCALES:
                for tonic in bgw.TONICS:
                    for n in (0, 1, 59, 60, 61, 123, 127):
                        chord = harmony(n, preset, chord_scale=scale, chord_tonic=tonic,
                                        chord_ninth=True, chord_bass=True, chord_double=True)
                        self.assertEqual(chord, tuple(sorted(set(chord))))
                        self.assertTrue(all(0 <= p <= 127 for p in chord))

    def test_fixed_shapes_extensions_bass_and_range(self):
        self.assertEqual(harmony(60, 'Keys', chord_shape='Min7'), (60, 63, 67, 70))
        self.assertEqual(harmony(60, 'Keys', chord_shape='Dim', chord_seventh=True,
                                 chord_sixth=True), (60, 63, 66, 69))
        self.assertEqual(harmony(60, 'Keys', chord_shape='Sus4', chord_ninth=True),
                         (60, 62, 65, 67))
        self.assertEqual(harmony(60, chord_seventh=True), (60, 64, 67, 71))
        self.assertEqual(harmony(62, chord_seventh=True), (62, 65, 69, 72))
        self.assertEqual(harmony(60, chord_inversion=1), (64, 67, 72))
        self.assertEqual(harmony(60, 'Keys', chord_shape='Maj7', chord_inversion=3),
                         (71, 72, 76, 79))
        self.assertEqual(harmony(60, chord_bass=True, chord_double=True),
                         (48, 60, 64, 67, 72, 76, 79))
        self.assertEqual([bgw.voicing(n) for n in (0, 64, 127)], [-12, 0, 12])
        self.assertEqual(harmony(60, chord_voicing=-5), (55, 60, 64))
        self.assertEqual(harmony(60, chord_voicing=6), (67, 72, 76))


class Player(unittest.TestCase):
    def test_capacity_counts_pitches_in_paired_chords_and_clears(self):
        from sound_layers import B_OFFSET
        b = self.b
        b.pad_ab = True
        b.ensure_b()
        samples.put(b, B_OFFSET, b.audio[0, :b.lengths[0]].copy(), b.pads[0], 100)
        self.set(chord_preset='Korg')
        for limit, double, expected in ((4, False, '2/4'), (5, True, '2/8'),
                                        (8, False, ''), (8, True, '4/8'), (16, True, '')):
            b.max_voices = limit
            self.set(chord_double=double)
            note(b, 61, 110)
            self.assertEqual(self.player.capacity, expected)
            if expected:
                self.assertIn(f'Cmaj7 · {expected} notes', b.key_status())
            self.assertEqual(b.key_voice_steals, 0)
            note(b, 61, 0)
            self.assertFalse(self.player.capacity)
        b.max_voices = 2
        for i in (0, B_OFFSET):
            b.pads[i] = replace(b.pads[i], key_voice='mono')
        note(b, 61, 110)
        self.assertFalse(self.player.capacity)
        b.stop()

    def setUp(self):
        self.b = instrument()
        self.player = self.b.chords
        self.set(chord_enabled=True, chord_preset='Scale Keys')

    def set(self, **kw):
        self.player.configure(self.b, kw)

    def silent(self):
        b = self.b
        self.assertFalse(b.voices or b.key_group.down or b.key_group.held)
        self.assertFalse(self.player.playing or self.player.owners or b.seq.pending)

    def test_disabled_pad_and_slice_routes_are_unchanged(self):
        b = self.b
        self.set(chord_enabled=False)
        note(b, 61, 90)
        self.assertEqual(pitches(b), [61])
        self.assertEqual(b.key_note, 'C#4')
        note(b, 61, 0)
        self.set(chord_enabled=True)
        b.key_mode(False)
        note(b, 48, 90)
        self.assertFalse(b.voices)
        self.assertTrue(render(b, 50).any())
        note(b, 48, 0)
        b.key_mode(True)
        b.slice_count = 4
        note(b, 60, 90)
        self.assertFalse(b.voices or self.player.held)
        self.assertEqual(b.auditions[0], (0, 1000))
        note(b, 60, 0)
        self.assertEqual(b.trigger_count, 3)

    def test_midi_repeated_note_and_shared_pitch_ownership(self):
        b = self.b
        note(b, 60, 80)
        note(b, 61, 77)   # Two different physical keys snap to the same C.
        self.assertEqual(pitches(b), [60, 64, 67])
        self.assertEqual(b.key_note, 'Cmaj')
        note(b, 60, 0)
        self.assertEqual(pitches(b), [60, 64, 67])
        note(b, 64, 119)
        self.assertEqual(pitches(b), [60, 64, 67, 71])
        self.assertEqual(b.key_note, 'Em')
        self.assertTrue(render(b, 32).any())
        note(b, 64, 0)
        self.assertEqual(b.key_note, 'Cmaj')
        note(b, 61, 93)
        b.midi(SimpleNamespace(type='note_off', channel=0, note=61, velocity=0), 'USB')
        self.silent()
        self.assertEqual(b.trigger_count, 4)
        self.assertFalse(render(b, 100).any())

    def test_held_chord_changes_keep_common_notes_and_release_the_real_pitches(self):
        b = self.b
        note(b, 60, 100)
        render(b, 32)
        self.set(chord_scale='Natural Minor')
        self.assertEqual(pitches(b), [60, 63, 67])
        self.assertEqual(sum(v[1] > 0 for v in b.voices.values()), 2)
        cc(b, 'chord_voicing', 127)
        self.assertEqual(pitches(b), [72, 75, 79])
        cc(b, 'chord_voicing', 64)
        self.assertEqual(pitches(b), [60, 63, 67])
        note(b, 60, 0)
        self.silent()

    def test_sustain_shared_tones_trim_and_repeated_note(self):
        b = self.b
        b.pedal_action = 'Sustain'
        note(b, 60, 100)
        note(b, 64, 100)
        cc(b, 'pedal', 127)
        note(b, 60, 0)
        self.assertEqual(len(b.key_group.down), 3)
        note(b, 64, 0)
        self.assertFalse(b.key_group.down)
        self.assertEqual(len(b.voices), 4)
        self.set(chord_voicing=1)
        self.assertFalse(b.key_group.down)
        note(b, 60, 100)
        cc(b, 'pedal', 0)
        self.assertEqual(pitches(b), [64, 67, 72])
        self.assertEqual(len(b.key_group.down), 3)
        self.assertFalse(b.deferred_off)
        note(b, 60, 0)
        self.silent()

    def test_korg_mono_keeps_the_white_melody_and_restores_the_previous_chord(self):
        b = self.b
        self.set(chord_preset='Korg', chord_mono=True)
        for n in (60, 61, 62, 63):
            note(b, n, 90)
        # Melody and chord share D4, then C4. Releasing either chord
        # must leave both held melody notes sounding.
        self.assertEqual(pitches(b), [60, 62, 65, 69, 72])
        note(b, 63, 0)
        self.assertEqual(pitches(b), [60, 62, 64, 67, 71])
        note(b, 61, 0)
        self.assertEqual(pitches(b), [60, 62])
        note(b, 60, 0)
        note(b, 62, 0)
        self.silent()

    def test_korg_release_does_not_recall_another_device_or_a_finished_one_shot(self):
        b = self.b
        self.set(chord_preset='Korg')
        b.max_voices = 4
        note(b, 61, 110, 'first')
        note(b, 63, 110, 'other')
        note(b, 63, 0, 'other')
        self.assertFalse(b.voices)
        note(b, 61, 0, 'first')
        b.apply_pad_settings(0, replace(b.pads[0], mode='one-shot', key_loop=False))
        note(b, 61, 110)
        render(b, b.lengths[0]+1)
        self.assertFalse(b.voices)
        note(b, 63, 110)
        note(b, 63, 0)
        self.assertFalse(b.chords.owners or b.key_group.down)
        note(b, 61, 0)

    def test_presets_and_panic_cancel_sounding_notes(self):
        b = self.b
        for change in (lambda: self.set(chord_preset='Korg'), lambda: b.key_mode(False),
                       lambda: self.set(chord_enabled=False), b.stop):
            self.set(chord_enabled=True, chord_preset='Scale Keys')
            b.key_mode(True)
            note(b, 60, 127)
            self.assertEqual(len(b.voices), 3)
            change()
            self.silent()
            note(b, 60, 0)
            self.silent()

    def test_tui_toggle_and_piano_lights_include_all_sounding_pitches(self):
        b = self.b
        b.pad_layout = 'Piano'
        c = Controls(b, None)
        c.press('z')
        self.assertEqual(pad_layout.grid(b).sounding(b), (0, {0, 4, 7}))
        self.assertEqual({i for i,state in rgb_matrix.snapshot(b, 0).pads if state == '>'}, {0,4,7})
        c.press('z')
        self.silent()
        self.set(chord_preset='Korg')
        c.press('s')
        self.assertEqual(pad_layout.grid(b).sounding(b), (1, {0, 4, 7, 11}))
        c.press('s')
        self.silent()

    def test_one_shot_keeps_chord_label_and_input_focus_after_key_up(self):
        b = self.b
        b.pad_layout = 'Piano'
        b.apply_pad_settings(0, replace(b.pads[0], mode='one-shot'))
        c = Controls(b, None)
        c.press('z')
        self.assertFalse(self.player.held)
        self.assertEqual(b.key_note, 'Cmaj')
        self.assertEqual(pad_layout.grid(b).sounding(b), (0, {0, 4, 7}))
        note(b, 62, 92)
        note(b, 62, 0)
        self.assertEqual(b.key_note, 'Dm')
        self.assertEqual(pad_layout.grid(b).sounding(b), (2, {0, 2, 4, 5, 7, 9}))

    def test_terminal_tap_explains_cc_gate_and_can_latch_with_cc_hold(self):
        c = Controls(self.b, None, True)
        c.keymap['+'] = 'Chord minor'
        self.set(chord_preset='CC Gate')
        note(self.b, 60, 110)
        c.pad('+')
        self.assertIn('CC Hold', c.notice)
        self.assertFalse(self.player.buttons)
        self.silent()
        self.set(chord_preset='CC Hold')
        note(self.b, 60, 110)
        c.pad('+')
        self.assertEqual(pitches(self.b), [60, 63, 67])
        self.assertFalse(self.player.buttons)
        c.keymap['-'] = 'Stop chords'
        c.pad('-')
        self.silent()

    def test_hid_root_and_button_release_while_menu_open(self):
        b = self.b
        c = Controls(b, None, True)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled':True}, headless=True)
        pad = controllers.profile('test', True)
        pad['keys'].update({'0':'Chord minor', '+':'Chord add 7', '1':'Page pad 1',
                            '*':'Chord generator', '-':'Next chord preset'})
        def press(k, down=True):
            router.handle((k if down else calculator.KeyUp(k), pad, 'pad:x'), 1)
        press('0')
        press('1')
        self.assertEqual(pitches(b), [60, 63, 67])
        press('0', False)
        press('+')
        self.assertEqual(pitches(b), [60, 63, 67, 71])
        press('+', False)
        c.menu.open = True
        press('1', False)
        self.silent()
        c.menu.open = False
        press('-')
        self.assertEqual(self.player.preset, 'Korg')
        press('-', False)
        press('*')
        press('*', False)
        self.assertFalse(self.player.enabled)

    def test_cc_gate_and_hold_are_separate_from_root_release(self):
        b = self.b
        for mode in ('CC Gate', 'CC Hold'):
            self.set(chord_preset=mode)
            cc(b, 'chord_minor', 127)
            self.assertFalse(b.voices)
            cc(b, 'chord_minor', 0)
            note(b, 60, 95)
            note(b, 60, 0)
            self.assertFalse(b.voices)
            cc(b, 'chord_minor', 2)
            self.assertEqual(pitches(b), [60, 63, 67])
            render(b, 16)
            cc(b, 'chord_minor', 100)
            self.assertTrue(all(v[1] for v in b.voices.values()))
            cc(b, 'chord_seventh', 127)
            cc(b, 'chord_minor', 0)
            self.assertEqual(pitches(b), [60, 63, 67, 70])
            cc(b, 'chord_seventh', 1)
            if mode == 'CC Hold':
                self.assertEqual(len(b.voices), 4)
                cc(b, 'chord_stop', 127)
                cc(b, 'chord_stop', 0)
            self.silent()
            cc(b, 'chord_major', 127)
            self.assertEqual(pitches(b), [60, 64, 67])
            b.disconnect('USB')
            self.silent()
            self.assertIsNone(self.player.last)

    def test_chord_button_and_matching_midi_note_have_independent_releases(self):
        b = self.b
        self.set(chord_preset='CC Gate')
        note(b, 36, 100)
        cc(b, 'chord_major', 127)
        note(b, 36, 0)
        self.assertEqual(pitches(b), [36, 40, 43])
        cc(b, 'chord_major', 0)
        self.silent()

    def test_chord_stop_does_not_cut_a_pad_or_leave_a_one_shot(self):
        b = self.b
        b.apply_pad_settings(0, replace(b.pads[0], mode='one-shot'))
        samples.put(b, 1, np.full(1000, 1000, 'i2'), samples.Pad(), 100)
        b.play(1)
        note(b, 60, 127)
        note(b, 60, 0)
        self.assertTrue(b.voices)
        cc(b, 'chord_stop', 127)
        self.silent()
        self.assertTrue(render(b, 26).any())
        self.assertEqual(b.positions[1], 26)

    def test_controls_respect_edges_profiles_and_the_learn_editor(self):
        b = self.b
        self.set(chord_enabled=False)
        cc(b, 'chord_enabled', 2)
        cc(b, 'chord_enabled', 127)
        self.assertTrue(self.player.enabled)
        cc(b, 'chord_next', 127)
        cc(b, 'chord_next', 127)
        self.assertEqual(self.player.preset, 'Korg')
        cc(b, 'chord_next', 0)
        cc(b, 'chord_next', 127)
        self.assertEqual(self.player.preset, 'Keys')
        cc(b, 'chord_preset', 77)
        cc(b, 'chord_tonic', 127)
        cc(b, 'chord_scale', 127)
        self.assertEqual(self.player.status(), 'Scale Keys B 5th Interval')
        with midi_settings.Editor(b) as editor:
            editor.arm('chord_major')
            cc(b, 'chord_preset', 0)
            self.assertEqual(editor.take(), ('chord_major', 27))
        self.assertEqual(self.player.preset, 'Scale Keys')
        b.device_maps = True
        profile = dict(alias='Keys', role='Controls only', channel=1, mapping=dict(b.mapping, chord_scale=58))
        cc(b, 'chord_scale', 0, profile=profile)
        self.assertEqual(self.player.settings['chord_scale'], '5th Interval')
        b.midi(SimpleNamespace(type='control_change', channel=0, control=58, value=0), 'USB', profile)
        self.assertEqual(self.player.settings['chord_scale'], 'Major')

    def test_two_layers_share_pitch_but_keep_their_own_tuning_and_budget(self):
        b = self.b
        samples.put(b, 1, b.audio[0, :4000].copy(), samples.Pad(mode='gate', transpose=12), 100)
        b.set_key_layers(0, 1)
        for limit in (8, 7, 5, 2):
            b.max_voices = limit
            note(b, 60, 127)
            expected = [60, 64, 67][:limit//2]
            self.assertEqual(pitches(b), expected)
            self.assertEqual(pitches(b, 1), [n+12 for n in expected])
            render(b, 50)
            self.assertTrue(all(v[1] > 0 for v in b.voices.values()))
            b.trim(0, 'trim_start', b.pads[0].trim_start + 40, preview=True)
            self.assertTrue(all(v[1] == 0 for v in b.voices.values()))
            note(b, 62, 86)
            self.assertLessEqual(len(b.voices), limit)
            note(b, 60, 0)
            self.assertEqual(pitches(b), [62, 65, 69][:limit//2])
            self.assertEqual(pitches(b, 1), [n+12 for n in pitches(b)])
            note(b, 62, 0)
            self.silent()

    def test_split_target_and_keyboard_identity_survive_pad_changes(self):
        b = self.b
        samples.put(b, 1, b.audio[0, :4000].copy(), samples.Pad(mode='gate'), 100)
        b.configure_split(True)
        def pad(index):
            for velocity in (100, 0):
                b.midi(SimpleNamespace(type='note_on', channel=9, note=48+index, velocity=velocity), 'USB')
        pad(0)
        note(b, 60, 100)
        self.assertEqual(pitches(b), [60, 64, 67])
        pad(1)
        note(b, 64, 100)
        self.assertEqual(pitches(b), [60, 64, 67])
        self.assertEqual(pitches(b, 1), [64, 67, 71])
        note(b, 60, 0)
        self.assertEqual(pitches(b), [])
        self.assertEqual(pitches(b, 1), [64, 67, 71])
        note(b, 64, 0)
        self.silent()

    def test_two_sources_have_independent_bend_sustain_and_disconnect(self):
        b = self.b
        b.bend_range = 12
        b.pedal_action = 'Sustain'
        for source in ('USB', 'BLE'):
            note(b, 60, 100, source)
        b.midi(SimpleNamespace(type='pitchwheel', channel=0, pitch=8191), 'USB')
        render(b, 24)
        self.assertEqual(len(b.voices), 6)
        for key, (_, pos, speed, _) in b.voices.items():
            self.assertAlmostEqual(pos / speed, 48 if key[0] == 'USB' else 24)
        cc(b, 'pedal', 127)
        note(b, 60, 0)
        b.disconnect('USB')
        self.assertEqual(pitches(b, source='BLE'), [60, 64, 67])
        self.assertFalse(b.deferred_off)
        self.assertFalse(pitches(b, source='USB'))
        note(b, 60, 0, 'BLE')
        self.silent()

    def test_replacing_a_sample_cannot_resurrect_a_chord_on_the_new_audio(self):
        b = self.b
        note(b, 60, 100)
        samples.put(b, 0, np.full(1200, 1000, 'i2'), samples.Pad(mode='gate'), 100)
        self.set(chord_scale='Lydian')
        self.silent()
        note(b, 60, 0)
        self.silent()

    def test_mono_and_legato_pads_play_a_single_root(self):
        for style in ('mono', 'legato'):
            b = self.b
            b.apply_pad_settings(0, replace(b.pads[0], key_voice=style))
            note(b, 61, 110)
            self.assertEqual(pitches(b), [60])
            note(b, 66, 100)
            self.assertEqual(pitches(b), [65])
            note(b, 66, 0)
            self.assertEqual(pitches(b), [60])
            note(b, 61, 0)
            self.silent()

    def test_recorded_notes_play_once_and_survive_a_bank_round_trip(self):
        b = sample(velocity=True, transpose=-12, pitch=3, release=5)
        b.key_mode(True)
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Scale Keys', chord_seventh=True))
        b.seq.record(True)
        note(b, 62, 92)
        recorded = render(b, 3000, 2)
        note(b, 62, 0)
        tail = render(b, 516, 2)
        self.assertFalse(b.seq.pending or b.voices)
        self.assertTrue(recorded.any())
        self.assertEqual([(n.pitch,n.amount) for n in b.seq.notes[0,0,0]],
                         [(2,92), (5,92), (9,92), (12,92)])
        b.stop()
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'test.zip'
            storage.save(b, 48000, path)
            other = Bank(48000, 127, 48000)
            storage.load(other, 48000, path)
            self.assertTrue(other.chords.enabled)
            self.assertEqual(other.chords.preset, 'Scale Keys')
            other.chords.configure(other, dict(chord_enabled=True, chord_preset='Korg'))
            other.seq.start()
            replay = render(other, 3516, 2)
            np.testing.assert_allclose(np.concatenate((recorded, tail)), replay, atol=1)
            self.assertFalse(other.chords.playing or other.seq.keys)

    def test_type_overlaps_edit_the_sounding_chord_and_choose_the_next_type(self):
        b = self.b
        self.set(chord_preset='Keys')
        note(b, 60, 127)
        cc(b, 'chord_minor', 127)
        cc(b, 'chord_sus', 127)
        cc(b, 'chord_sus', 0)
        cc(b, 'chord_seventh', 127)
        self.assertEqual(pitches(b), [60, 65, 67, 70])
        cc(b, 'chord_seventh', 0)
        cc(b, 'chord_minor', 0)
        note(b, 60, 0)
        note(b, 64, 100)
        self.assertEqual(pitches(b), [64, 67, 71])
        cc(b, 'chord_stop', 127)
        self.silent()
        cc(b, 'chord_major', 127)
        self.assertEqual(pitches(b), [64, 68, 71])
        note(b, 64, 0)
        self.silent()

    def test_voice_budget_is_reserved_before_starting_any_extra_voices(self):
        b = self.b
        b.max_voices = 8
        self.set(chord_double=True, chord_bass=True, chord_ninth=True, chord_seventh=True)
        for n in range(32):
            note(b, 48+n, 100, 'key'+str(n))
            self.assertLessEqual(len(b.voices), 8)
            self.assertLessEqual(len(self.player.owners), 8)
        before = b.key_voice_steals
        for n in (0, 127, 13, 64):
            cc(b, 'chord_voicing', n)
            self.assertEqual(len(b.voices), 8)
        self.assertEqual(before, b.key_voice_steals)
        # Releasing an unrelated stolen chord cannot restart its neighbours.
        note(b, 79, 0, 'key31')
        self.assertEqual(len(self.player.held), 31)
        self.assertFalse(b.voices or b.key_group.down or self.player.owners)
        for n in range(31):
            note(b, 48+n, 0, 'key'+str(n))
        self.silent()

    def test_unplugging_a_controller_cannot_resurrect_stolen_chords(self):
        b = self.b
        b.max_voices = 3
        note(b, 60, 110, 'first')
        note(b, 62, 110, 'second')
        self.assertEqual(pitches(b), [62, 65, 69])
        b.disconnect('second')
        self.assertFalse(b.voices or b.key_group.down or self.player.owners)
        b.disconnect('unrelated')
        self.assertFalse(b.voices or b.key_group.down or self.player.owners)
        note(b, 60, 0, 'first')
        self.silent()

    def test_help_tracks_learned_controls_and_search_can_toggle_chords(self):
        import grid_keys
        c = Controls(self.b, None)
        self.b.mapping['chord_major'] = 58
        c.help_page = list(grid_keys.HELP).index('Chords')
        rows = []
        grid_keys.draw_help(c, lambda y,x,s,*a: rows.append(s), 60, 80)
        self.assertTrue(any('CC58' in row and 'Chord major' in row for row in rows))
        for key in '?chord generator':
            c.press(key)
        c.press(chr(10))
        self.assertFalse(self.player.enabled)
        self.assertFalse(self.player.buttons)
        for key in '?chord settings':
            c.press(key)
        self.assertEqual(c.press(chr(10)), 'chord_settings')

    def test_legacy_mappings_take_priority_over_new_buttons(self):
        old = {k:v for k,v in midi_settings.DEFAULTS.items() if k not in bgw.CC}
        old.update(strip_left=36, seq_undo=47, input_gain=25)
        upgraded = midi_settings.upgrade(old.copy())
        self.assertEqual({k:upgraded[k] for k in old}, old)
        self.assertNotEqual(upgraded['chord_major'], 36)
        self.assertNotEqual(upgraded['chord_voicing'], 25)
        self.assertNotEqual(upgraded['chord_mono'], 47)
        self.assertEqual(len({upgraded[k] for k in midi_settings.CC_KEYS}), len(midi_settings.CC_KEYS))

    def test_all_modes_and_fields_are_in_the_shared_live_menu(self):
        page = next(p for p in config_schema.MENU['Sampler'] if p.title == 'Chords')
        settings = preferences.defaults()
        self.assertEqual(page.visible(settings), ['chord_enabled'])
        self.assertLessEqual(set(page.keys), config_schema.LIVE)
        settings['chord_enabled'] = True
        shown = set()
        for preset in bgw.PRESETS:
            settings['chord_preset'] = preset
            visible = page.visible(settings)
            shown.update(visible)
            self.assertEqual('chord_tonic' in visible, preset in bgw.SCALED)
            self.assertEqual('chord_shape' in visible, preset not in bgw.SCALED)
            self.assertEqual('chord_melody' in visible, preset == 'Korg')
            self.assertEqual('chord_black' in visible, preset == 'Korg')
            self.assertTrue(all(bgw.hint(k, settings) for k in visible))
            preferences.validate(settings)
        self.assertNotIn('chord_timed_release', shown)
        settings.update(chord_timing='Humanize', chord_timed_release=True)
        shown.update(page.visible(settings))
        self.assertEqual(shown, set(bgw.OPTIONS))
        with self.assertRaises(ValueError):
            preferences.validate(dict(settings, chord_scale='Not a scale'))
