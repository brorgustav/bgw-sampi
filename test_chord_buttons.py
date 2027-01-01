"""Play gestures through Sampi's MIDI, local keyboard and project paths."""
from dataclasses import replace
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import audio_settings
import bgwxchords as chords
import calculator
import chord_presets
import config_schema
import controllers
import key_strip
from pad_navigation import Router
import preferences
import project_settings
import slot_presets
import storage
from terminal_ui import Controls
from test_bgwxchords import cc, pitches
from test_chord_timing import player
from test_sequence_notes import note, render


def setup(mode='Keys', **settings):
    return player(rate=1000, block=17, chord_preset=mode, **({'chord_timing':'Off'} | settings))


def voices(b):
    return {k: v[3] for k, v in b.voices.items()}


class ChordButtons(unittest.TestCase):
    def test_type_press_changes_only_new_pitches_on_both_layers(self):
        for option in ('New notes', 'Whole chord'):
            b = setup(chord_retrigger=option, pair=True)
            note(b, 60, 127)
            render(b, 20)
            before = voices(b)
            cc(b, 'chord_minor', 127)
            for slot in (0, 1):
                self.assertEqual(pitches(b, slot), [60, 63, 67])
            after = voices(b)
            self.assertEqual(sum(v is before.get(k) for k,v in after.items()), 4 if option == 'New notes' else 0)
            cc(b, 'chord_minor', 60)  # a held CC sends another high value
            self.assertEqual(after, voices(b))
            cc(b, 'chord_minor', 0)
            note(b, 60, 0)
            self.assertFalse(b.voices or b.chords.owners)

    def test_next_keys_preserves_captured_type_during_later_edits(self):
        b = setup(chord_buttons='Next keys')
        note(b, 60, 100)
        first = voices(b)
        cc(b, 'chord_minor', 127)
        note(b, 72, 100)
        self.assertEqual(pitches(b), [60, 64, 67, 72, 75, 79])
        self.assertTrue(all(voices(b)[k] is v for k,v in first.items()))
        cc(b, 'chord_minor', 0)
        b.chords.configure(b, {'chord_bass':True})
        self.assertEqual(pitches(b), [48, 60, 64, 67, 72, 75, 79])

    def test_plain_keys_only_transform_roots_that_are_still_plain(self):
        b = setup(chord_buttons='Plain keys')
        note(b, 60, 82)
        self.assertEqual(pitches(b), [60])
        cc(b, 'chord_minor', 100)
        cc(b, 'chord_minor', 0)
        note(b, 72, 92)
        cc(b, 'chord_major', 100)
        self.assertEqual(pitches(b), [60, 63, 67, 72, 76, 79])
        note(b, 48, 80)
        self.assertEqual(pitches(b), [48, 52, 55, 60, 63, 67, 72, 76, 79])

    def test_release_modes_own_the_latest_physical_trigger(self):
        for preset, mode in product(('Keys', 'Scale Keys', 'CC Gate', 'CC Hold'),
                                    ('Keep chord', 'Stop chord', 'Restore root')):
            with self.subTest(preset=preset, mode=mode):
                b = setup(preset, chord_release=mode)
                note(b, 60, 96)
                cc(b, 'chord_minor', 100, 'A', 1)
                cc(b, 'chord_major', 100, 'B', 2)
                cc(b, 'chord_minor', 0, 'A', 1)
                cc(b, 'chord_major', 0, 'B', 3)
                # CC Hold combines overlapping type presses, including the
                # minor third. Lifting A must leave B's whole voicing intact.
                active = [60, 63, 64, 67] if preset == 'CC Hold' else [60, 64, 67]
                self.assertEqual(pitches(b), active)
                cc(b, 'chord_major', 0, 'B', 2)
                expected = {'Keep chord':active, 'Stop chord':[], 'Restore root':[60]}
                self.assertEqual(pitches(b), expected[mode])
                cc(b, 'chord_minor', 127, 'A', 1)
                self.assertEqual(pitches(b), [60,63,67])
                note(b, 60, 0)
                cc(b, 'chord_minor', 0, 'A', 1)
                if mode == 'Keep chord' and preset in chords.TRIGGERED:
                    cc(b, 'chord_stop', 127)
                self.assertFalse(b.voices or b.key_group.down or b.chords.owners)

    def test_root_restore_uses_input_pitch_before_snap_inversion_and_bass(self):
        b = setup('Scale Keys', chord_release='Restore root', chord_double=True,
                  chord_inversion=1, chord_bass=True)
        note(b, 61, 93)
        cc(b, 'chord_minor', 127)
        self.assertNotIn(61, pitches(b))
        cc(b, 'chord_minor', 0)
        self.assertEqual(pitches(b), [61])
        note(b, 61, 0)
        self.assertFalse(b.voices)

    def test_restoring_a_common_root_keeps_its_attack_and_play_position(self):
        b = setup('CC Hold', chord_release='Restore root', pair=True)
        note(b, 60, 96)
        cc(b, 'chord_minor', 100)
        render(b, 50)
        before = voices(b)
        cc(b, 'chord_minor', 0)
        self.assertEqual(len(b.voices), 2)
        self.assertTrue(all(before[k] is env and env.age == 50 for k,env in voices(b).items()))
        note(b, 60, 0)
        self.assertFalse(b.voices)
        cc(b, 'chord_minor', 127)  # recalled root has no key held to restore
        self.assertEqual(pitches(b), [60,63,67])
        cc(b, 'chord_minor', 0)
        self.assertFalse(b.voices)

    def test_korg_common_pitches_hold_during_legato_and_melody_stays_independent(self):
        b = setup('Korg', chord_retrigger='New notes', chord_release='Stop chord')
        note(b, 61, 100)
        render(b, 17)
        first = voices(b)
        note(b, 66, 100)
        self.assertEqual(sum(v is first.get(k) for k,v in voices(b).items()),4)
        note(b, 72, 90)
        cc(b, 'chord_minor', 100)
        cc(b, 'chord_minor', 0)
        self.assertIn(72, pitches(b))
        note(b, 61, 0)
        note(b, 66, 0)
        self.assertEqual(pitches(b), [72])
        note(b, 72, 0)
        self.assertFalse(b.voices)

    def test_hid_button_release_inside_menu_restores_the_original_root(self):
        b = setup(chord_release='Restore root')
        c = Controls(b, None, True)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled':True}, headless=True)
        pad = controllers.profile('test', True)
        pad['keys'].update({'Key M':'Chord minor', 'Key Z':'Play slot 1'})
        def send(key):
            router.handle((key, pad, 'pad:test'), 1)
        send('Key Z')
        send('Key M')
        self.assertEqual(pitches(b), [60,63,67])
        c.menu.open = True
        send(calculator.KeyUp('Key M'))
        self.assertEqual(pitches(b), [60])
        send(calculator.KeyUp('Key Z'))
        self.assertFalse(b.voices or b.chords.buttons)

    def test_repeated_taps_can_remove_an_extension_and_stop_a_latched_chord(self):
        b = setup('CC Hold', chord_repeat_stops=True, chord_repeat_removes=True)
        note(b, 60, 100)
        note(b, 60, 0)
        cc(b, 'chord_minor', 100)
        cc(b, 'chord_seventh', 100)
        cc(b, 'chord_seventh', 0)
        self.assertEqual(pitches(b), [60,63,67,70])
        envs = voices(b)
        cc(b, 'chord_seventh', 127)
        self.assertEqual(pitches(b), [60,63,67])
        self.assertTrue(all(envs[k] is env for k,env in voices(b).items()))
        cc(b, 'chord_seventh', 0)
        cc(b, 'chord_minor', 90)
        self.assertEqual(pitches(b), [60,63,67])
        cc(b, 'chord_minor', 0)
        cc(b, 'chord_minor', 90)
        self.assertFalse(b.voices or b.chords.owners)

    def test_extension_retrigger_uses_the_physical_type_button(self):
        for choice, held in product(chords.OPTIONS['chord_ext_retrigger'][2], (True, False)):
            with self.subTest(choice=choice, held=held):
                b = setup(chord_ext_retrigger=choice)
                note(b, 60, 100)
                cc(b, 'chord_minor', 127)
                if not held:
                    cc(b, 'chord_minor', 0)
                render(b, 33)
                first = voices(b)
                cc(b, 'chord_seventh', 127)
                self.assertEqual(pitches(b), [60,63,67,70])
                whole = choice in ('Whole chord', 'Type held' if held else 'Type up')
                self.assertTrue(all((voices(b)[k] is v) != whole for k,v in first.items()))
                second = voices(b)
                cc(b, 'chord_seventh', 34)
                self.assertEqual(second, voices(b))

    def test_extension_removal_respects_overlaps_and_fixed_extensions(self):
        b = setup(chord_ext_release='Remove', chord_ext_retrigger='New notes', chord_sixth=True)
        note(b, 60, 100)
        first = voices(b)
        cc(b, 'chord_seventh', 100, 'USB')
        cc(b, 'chord_seventh', 100, 'BLE')
        cc(b, 'chord_sixth', 100, 'USB')
        cc(b, 'chord_sixth', 0, 'USB')
        cc(b, 'chord_seventh', 0, 'BLE')
        self.assertEqual(pitches(b), [60,64,67,69,70])
        cc(b, 'chord_seventh', 0, 'USB')
        self.assertEqual(first, voices(b))

    def test_standalone_add_owns_cc_gate_but_a_modifier_keeps_the_type_gate(self):
        b = setup('CC Gate', chord_release='Stop chord')
        note(b, 60, 100)
        cc(b, 'chord_ninth', 100)
        self.assertEqual(pitches(b), [60,62,64,67])
        cc(b, 'chord_ninth', 0)
        self.assertFalse(b.voices)
        cc(b, 'chord_minor', 100)
        cc(b, 'chord_ninth', 100)
        cc(b, 'chord_ninth', 0)
        self.assertEqual(pitches(b), [60,63,67])
        cc(b, 'chord_minor', 0)
        self.assertFalse(b.voices)

    def test_disconnect_of_an_add_controller_drops_only_its_own_notes(self):
        b = setup('CC Hold', chord_release='Keep chord', chord_ext_release='Remove')
        note(b, 60, 100, 'Keys')
        cc(b, 'chord_minor', 127, 'Types')
        note(b, 72, 100, 'Keys')
        cc(b, 'chord_seventh', 127, 'Extra')
        self.assertEqual(pitches(b), [60,63,67,70,72,75,79,82])
        b.disconnect('Extra')
        self.assertEqual(pitches(b), [60,63,67])
        b.disconnect('Types')
        self.assertFalse(b.voices or b.chords.playing)
        self.assertEqual(len(b.chords.held), 2)

    def test_latched_extension_is_a_trigger_even_when_modifiers_are_removed(self):
        b = setup('CC Hold', chord_ext_release='Remove')
        note(b, 60, 80)
        cc(b, 'chord_seventh', 127)
        cc(b, 'chord_seventh', 0)
        self.assertEqual(pitches(b), [60,64,67,70])
        cc(b, 'chord_stop', 127)
        self.assertFalse(b.voices)

    def test_new_notes_mode_preserves_pending_roll_and_records_only_added_notes(self):
        b = setup(chord_ext_retrigger='New notes', chord_timing='Roll', chord_roll=20)
        b.seq.record(True)
        note(b, 60, 100)
        render(b, 5)
        first = voices(b)
        delays = {k:v.delay for k,v in first.items()}
        cc(b, 'chord_seventh', 100)
        self.assertTrue(all(voices(b)[k] is v and v.delay == delays[k] for k,v in first.items()))
        self.assertEqual(len(b.seq.pending), 4)
        render(b, 80)
        note(b, 60, 0)
        self.assertFalse(b.voices or b.seq.pending)
        self.assertEqual(len(b.seq.notes[0,0,0]), 4)

    def test_changing_gesture_controls_does_not_restart_a_held_chord(self):
        b = setup()
        note(b, 60, 100)
        render(b, 20)
        first = voices(b)
        for key in chords.BUTTON_OPTIONS:
            self.assertIn(key, key_strip.chord_items(b))
            key_strip.adjust(b, key, 1)
            self.assertNotEqual(b.chords.settings[key], chords.DEFAULTS[key])
            self.assertEqual(first, voices(b))
        self.assertEqual(set(chords.BUTTON_OPTIONS), set(chords.BUTTON_OPTIONS).intersection(config_schema.LIVE))
        for key in chords.BUTTON_OPTIONS:
            key_strip.adjust(b, key, reset=True)
            self.assertEqual(b.chords.settings[key], chords.DEFAULTS[key])
        self.assertEqual(first, voices(b))


class ChordStorage(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio_settings, 'ROOT', self.root))
        self.custom = dict(chords.DEFAULTS, chord_enabled=True, chord_preset='Keys',
                           chord_retrigger='New notes', chord_release='Restore root',
                           chord_buttons='Plain keys', chord_repeat_stops=True,
                           chord_ext_retrigger='Type held', chord_ext_release='Remove',
                           chord_repeat_removes=True)
        self.legacy = {k:v for k,v in self.custom.items() if k not in chords.BUTTON_OPTIONS}

    def test_device_preferences_and_chord_presets_roundtrip_all_choices(self):
        original = preferences.read_all()
        preferences.save(original | self.custom, original)
        self.assertEqual(chord_presets.snapshot(preferences.read_all()), self.custom)
        chord_presets.save('Play', self.custom)
        path = chord_presets.FILES.path('Play')
        self.assertEqual(json.loads(path.read_text())['version'], 3)
        self.assertEqual(chord_presets.load('Play'), self.custom)

    def test_only_complete_legacy_files_upgrade_and_never_rewrite_the_source(self):
        path = chord_presets.FILES.path('Earlier')
        path.parent.mkdir()
        for version in (1, 2):
            old = json.dumps(dict(version=version, settings=self.legacy))
            path.write_text(old)
            self.assertEqual(chord_presets.load('Earlier'), self.legacy | chords.BUTTON_DEFAULTS)
            self.assertEqual(path.read_text(), old)
        for version, settings in ((3, self.legacy), (2, self.legacy | {'extra':True}),
                                  (2, self.legacy | {'chord_release':'Auto'}),
                                  (3, self.custom | {'chord_ext_retrigger':'Invalid'})):
            path.write_text(json.dumps(dict(version=version, settings=settings)))
            with self.assertRaises(ValueError):
                chord_presets.load('Earlier')

    def test_project_and_pad_recall_independent_behaviours_including_old_archives(self):
        b = player(rate=48000, **self.custom)
        project_settings.initialize(b)
        per_pad = dict(self.custom, chord_release='Stop chord', chord_ext_retrigger='Type up')
        b.pads[1] = replace(b.pads[1], chord_setup=chord_presets.freeze(per_pad))
        slot_presets.save(b, 0, 'Keys')
        _, pad, _ = slot_presets.read('Keys', 48000, 48000)
        self.assertEqual(dict(pad.chord_setup), self.custom)
        path = self.root/'Plucked.zip'
        storage.save(b, 48000, path)
        fresh = player(rate=48000)
        project_settings.initialize(fresh)
        storage.load(fresh, 48000, path)
        self.assertEqual(fresh.chords.project_settings, self.custom)
        self.assertEqual(dict(fresh.pads[1].chord_setup), per_pad)
        with zipfile.ZipFile(path, 'a') as archive:
            row = archive.getinfo(storage.name(0))
            prefix = b'Sampi-v2:'
            data = json.loads(storage.read_comment(row.comment, prefix)[len(prefix):])
            data['project']['chords'] = data['slot_chords'][1] = self.legacy
            row.comment = storage.json_comment(prefix, data)
            archive.comment = archive.comment  # persist the changed member comment
        storage.load(fresh, 48000, path)
        self.assertEqual(fresh.chords.project_settings, self.legacy | chords.BUTTON_DEFAULTS)
        self.assertEqual(dict(fresh.pads[1].chord_setup), self.legacy | chords.BUTTON_DEFAULTS)
