"""A and B are sound addresses, never extra MIDI pads or step lanes."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np

import audio_settings
from bank import Bank
import calculator
import controllers
import grid_keys
import live_controls as live
import midi_settings
import pad_layout
from pad_navigation import Router
from preset_menu import SlotPresets
import sample_library
import samples
import slot_presets
from sound_layers import B_OFFSET as B
import storage
from terminal_ui import Controls
from test_sequence_notes import note, render


class PadLayers(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio_settings, 'ROOT', self.root))
        self.file = self.root/'Pair.zip'
        b = self.b = Bank(8000, 64, 8000, preroll_ms=0, trim_db=0, pad_ab=True)
        self.pad = samples.Pad(name='A', mode='gate', pan=-100)
        self.other = samples.Pad(name='B', mode='gate', pan=100)
        self.a = np.full(4000, 2000, 'i2')
        self.z = np.full(4000, 1000, 'i2')
        samples.put(b, 0, self.a, self.pad, 100)
        self.c = Controls(b, SimpleNamespace(level=90))

    def pair(self, slot=0):
        b = self.b
        b.select_layer('B')
        samples.put(b, slot+B, self.z, self.other, 100)
        b.select_slot(slot)
        return b

    def cc(self, key, value=127):
        self.b.midi(SimpleNamespace(type='control_change', channel=0,
                                    control=self.b.mapping[key], value=value), 'USB')

    def test_layer_chord_latches_in_either_order_until_a_single_side_is_pressed(self):
        b = self.pair()
        for first, second in (('layer_a', 'layer_b'), ('layer_b', 'layer_a')):
            with self.subTest(first=first):
                b.select_layer('B')
                original = b.version, b.previous
                self.cc(first)
                self.cc(second)
                self.assertEqual((b.layer_label, b.edit_slot), ('A+B', B))
                self.assertFalse(b.layer_holds or b.holding_b)
                self.cc(second, 0)
                note(b, 48, 127)
                np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 1000])
                note(b, 48, 0)
                self.cc(first, 0)
                self.assertTrue(b.layers_linked)
                self.assertEqual((b.version, b.previous), original)
                self.cc('layer_a')
                self.cc('layer_a', 0)
                self.assertEqual(b.layer_label, 'A')
                self.assertFalse(b.layers_linked or b.layer_holds)

    def test_independent_envelopes_render_and_remain_independent_after_save(self):
        b = self.pair()
        grid_keys.set_strip_value(self.c, 6, key='attack')
        grid_keys.set_strip_value(self.c, 10, key='release')
        b.select_layer('A')
        self.cc('attack', 0)
        self.cc('release', 2)
        b.select_layer('A+B')
        storage.save(b, 8000, self.file)
        storage.load(b, 8000, self.file)
        self.assertEqual(b.layer_label, 'A')
        self.assertEqual([(b.pads[i].attack,b.pads[i].release) for i in (0,B)], [(0,2),(6,10)])
        for keys in (False, True):
            with self.subTest(keys=keys):
                b.key_mode(keys)
                key = 60 if keys else 48
                note(b, key, 127)
                out = render(b, 64, 2)
                np.testing.assert_array_equal(out[:, 0], 2000)
                np.testing.assert_allclose(out[:, 1], 1000*np.minimum(1, np.arange(64)/48), atol=1)
                note(b, key, 0)
                out = render(b, 96, 2)
                np.testing.assert_allclose(out[:, 0], 2000*np.maximum(0, 1-np.arange(96)/16), atol=1)
                np.testing.assert_allclose(out[:, 1], 1000*np.maximum(0, 1-np.arange(96)/80), atol=1)
                self.assertFalse(b.voices or b.key_group.down)
                b.stop()

    def test_link_does_not_redirect_recording_or_paste_to_a_loaded_partner(self):
        b = self.b
        b.select_layer('B')
        self.cc('layer_a')
        self.cc('layer_b')
        self.cc('layer_a', 0)
        self.cc('layer_b', 0)
        self.assertEqual((b.setting_slot(), b.edit_slot), (0, B))
        grid_keys.adjust_strip(self.c, 1, key='attack')
        self.assertEqual(b.pads[0].attack, 1)
        samples.copy_slot(b, 0)
        b.record_button.press(b, 'mic', False)
        b.trigger(0)
        self.assertEqual(b.target, B)
        b.capture(np.full(512, 500, 'i2'), 1)
        b.release(b.owner)
        self.assertEqual((b.lengths[0], b.lengths[B]), (4000,512))
        samples.edit(b, b.edit_slot, 'paste', None)
        self.assertEqual((b.lengths[0], b.lengths[B]), (4000,4000))
        np.testing.assert_array_equal(b.audio[0,:4000], self.a)
        self.assertEqual(b.pads[0].attack, 1)

    def test_linked_arrows_preserve_envelope_offset_absolute_knobs_and_reset_set_both(self):
        b = self.pair()
        b.pads[0] = replace(b.pads[0], attack=5, release=55)
        b.pads[B] = replace(b.pads[B], attack=140, release=4997)
        old = b.version
        b.select_layer('A+B')
        b.strip_index = grid_keys.control_items(b).index('attack')
        self.assertEqual(grid_keys.strip_view(self.c).target, 'Sample #1 A+B')
        grid_keys.adjust_strip(self.c, 1)
        self.assertEqual(grid_keys.strip_view(self.c).value, '6/141 ms')
        self.assertEqual(b.version, old+1)
        self.assertTrue(b.restore())
        self.assertEqual(grid_keys.strip_view(self.c).value, '5/140 ms')
        self.assertTrue(b.redo())
        self.assertEqual(grid_keys.strip_view(self.c).value, '6/141 ms')
        grid_keys.adjust_strip(self.c, 1, key='release')
        self.assertEqual(b.layer_values('release', (0,B)), (58,5000))
        grid_keys.reset_strip(self.c)
        self.assertEqual(b.layer_values('attack', (0,B)), (5,5))
        self.cc('attack', 127)
        self.assertEqual(b.layer_values('attack', (0,B)), (5000,5000))
        grid_keys.set_strip_value(self.c, 0, key='release')
        self.assertEqual(b.layer_values('release', (0,B)), (0,0))
        self.c.press(')')
        self.cc('attack', 3)
        self.assertEqual(b.layer_values('attack', (0,B)), (5000,3))

    def test_linked_pad_settings_apply_once_and_do_not_copy_audio_or_other_fields(self):
        b = self.pair()
        b.select_layer('A+B')
        b.levels[0], b.levels[B] = 60, 90
        grid_keys.adjust_strip(self.c, 1, key='level')
        self.assertEqual((b.levels[0], b.levels[B]), (65,95))
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [1300,950])
        self.cc('pitch', 127)
        self.assertEqual(b.layer_values('pitch', (0,B)), (24,24))
        self.assertEqual(set(b.balance_preview), {0,B})
        self.assertIsNone(b.cut_preview)
        self.cc('mode', 0)
        self.assertEqual(b.layer_values('mode', (0,B)), ('one-shot','one-shot'))
        self.cc('pan', 127)  # B already matches. A must still change.
        self.assertEqual(b.layer_values('pan', (0,B)), (100,100))
        samples.edit(b, B, 'settings', {'name':'New B'})
        self.assertEqual(b.layer_values('name', (0,B)), ('A','New B'))
        for i, original in ((0,self.a),(B,self.z)):
            np.testing.assert_array_equal(b.audio[i,:b.lengths[i]], original)
        self.assertFalse(b.trigger_count or b.seq.notes)

    def test_linked_key_settings_retrigger_both_and_keep_real_note_releases(self):
        b = self.pair()
        b.pads[B] = replace(b.pads[B], transpose=7)
        b.key_mode(True)
        b.select_layer('A+B')
        keys = grid_keys.control_items(b)
        self.assertIn('transpose_both', keys)
        self.assertNotIn('transpose_a', keys)
        self.assertNotIn('transpose_b', keys)
        note(b, 60, 100)
        grid_keys.adjust_strip(self.c, 1, key='transpose_both')
        self.assertEqual(b.layer_values('transpose', (0,B)), (1,8))
        grid_keys.adjust_strip(self.c, 1, key='pitch')
        np.testing.assert_allclose([v[2] for v in b.voices.values()], [2**(2/12),2**(9/12)])
        self.assertFalse(b.cut_preview or b.balance_preview)
        grid_keys.adjust_strip(self.c, 1, key='key_loop')
        self.assertEqual(b.layer_values('key_loop', (0,B)), (True,True))
        note(b, 60, 0)
        self.assertFalse(render(b,64,2).any())
        self.assertFalse(b.voices or b.key_group.down)

    def test_linked_trim_scales_per_recording_and_keeps_precise_wave_edits_local(self):
        b = self.pair()
        samples.put(b, B, self.z[:3200], self.other, 100)
        b.select_layer('A+B')
        grid_keys.adjust_strip(self.c, 1, key='trim_start')
        self.assertEqual((b.bounds(0), b.bounds(B)), ((40,4000),(32,3200)))
        self.assertEqual(grid_keys.strip_parts(self.c, 'trim_start')[-1], '1/1%')
        grid_keys.adjust_strip(self.c, -1, key='trim_end')
        self.assertEqual((b.bounds(0), b.bounds(B)), ((40,3960),(32,3168)))
        self.assertEqual(set(b.balance_preview), {0,B})
        heard = render(b, 2016, 2)
        np.testing.assert_array_equal(heard[1000], [2000,1000])
        self.assertFalse(heard[2000:].any())
        self.assertTrue(b.restore())
        self.assertEqual((b.bounds(0), b.bounds(B)), ((40,4000),(32,3200)))
        self.cc('trim_start', 64)
        self.assertEqual(b.bounds(0)[0], round(64*3999/127))
        self.assertEqual(b.bounds(B)[0], round(64*3199/127))
        self.cc('fine_start', 1)
        self.assertEqual(b.bounds(0)[0], round(64*3999/127)+1)
        self.assertEqual(b.bounds(B)[0], round(64*3199/127)+1)
        b.trim_lock = B
        self.cc('trim_start', 0)
        self.assertEqual(b.bounds(0)[0], round(64*3999/127)+1)
        self.assertEqual(b.bounds(B)[0], 0)

    def test_linked_loop_controls_set_both_but_pad_hits_still_toggle_once(self):
        b = self.pair()
        b.select_layer('A+B')
        b.toggle_loop(0)
        grid_keys.adjust_strip(self.c, 1, key='loop')
        self.assertTrue(b.looping[0] and b.looping[B])
        grid_keys.adjust_strip(self.c, 1, key='level')
        self.assertFalse(b.balance_preview or b.cut_preview)
        self.cc('loop_latch')
        self.assertFalse(b.looping[0] or b.looping[B])
        self.cc('loop_latch', 0)
        self.c.command('l')
        self.assertTrue(b.looping[0] and b.looping[B])
        b.trigger(0)
        self.assertFalse(b.looping[0] or b.looping[B])
        b.trigger(0)
        self.assertTrue(b.looping[0] and b.looping[B])

    def test_linked_edit_rejects_protected_pair_and_handles_pads_with_only_one_sound(self):
        b = self.pair()
        b.select_layer('A+B')
        b.pads[B] = replace(b.pads[B], locked=True)
        version = b.version
        self.cc('attack', 64)
        self.assertIn('Unlock', b.live_notice)
        grid_keys.adjust_strip(self.c, -1, key='level')
        self.assertEqual((b.levels[0], b.levels[B]), (100,100))
        self.assertEqual(b.layer_values('attack', (0,B)), (0,0))
        self.assertEqual(b.version, version)
        samples.put(b, 1, self.a, self.pad, 100)
        samples.put(b, B+2, self.z, self.other, 100)
        for slot, i, empty in ((1,1,B+1), (2,B+2,2)):
            b.select_slot(slot)
            self.assertEqual(b.setting_slot(), i)
            untouched = b.pads[empty]
            grid_keys.adjust_strip(self.c, 1, key='attack')
            self.assertEqual(b.pads[i].attack, 1)
            self.assertEqual(b.pads[empty], untouched)
            self.assertTrue(b.layers_linked)
        b.select_slot(0)
        self.assertEqual(b.linked_pair(b.edit_slot), (0,B))

    def test_one_pad_hit_fires_and_releases_both_even_after_switching(self):
        b = self.pair()
        note(b, 48, 100)
        np.testing.assert_array_equal(render(b, 20, 2)[-1], [2000, 1000])
        self.assertEqual((b.trigger_count, b.rendered_pads, b.selected), (1, 1, 0))
        b.select_layer('A')
        self.assertEqual(b.positions[B], 20)
        note(b, 48, 0)
        self.assertFalse(render(b, 12, 2).any())
        self.assertFalse(any(b.gates))
        b.select_layer('B')
        b.mute.add(0)
        b.trigger(0)
        self.assertFalse(render(b, 12, 2).any())
        b.mute.clear()
        b.solo.add(0)
        self.assertTrue(render(b, 12, 2).all())

    def test_key_mode_mixes_both_and_follows_release_of_chords(self):
        b = self.pair()
        b.key_mode(True)
        self.assertEqual((b.chromatic, b.layer_slot), (0, B))
        for n in (60, 64, 67):
            note(b, n, 127)
        self.assertEqual(len(b.voices), 6)
        self.assertTrue(render(b, 32, 2).all())
        self.cc('layer_a')
        self.assertEqual((b.edit_slot, len(b.voices)), (0, 6))
        for n in (67, 60, 64):
            note(b, n, 0)
        self.assertFalse(render(b, 64, 2).any())
        self.assertFalse(b.voices)

    def test_paired_note_survives_small_or_odd_voice_limits_and_chords(self):
        b = self.pair()
        b.key_mode(True)
        for limit in (1, 2, 3, 5):
            for enabled in (False, True):
                with self.subTest(limit=limit, chords=enabled):
                    b.max_voices = limit
                    b.chords.configure(b, {'chord_enabled': enabled})
                    for n in (61, 63, 66):
                        note(b, n, 127)
                        self.assertTrue(render(b, 18, 2)[-1].all())
                        self.assertLessEqual(b.key_group.count, max(2, limit))
                        self.assertEqual(len(b.key_group.groups[0].voices), len(b.key_group.groups[B].voices))
                    for n in (63, 66, 61):
                        note(b, n, 0)
                    self.assertFalse(render(b, 64, 2).any())
                    self.assertFalse(b.voices or b.chords.held)

    def test_split_midi_releases_both_even_after_switching_pads(self):
        b = self.pair()
        b.configure_split(True)
        note(b, 61, 127)
        self.assertTrue(render(b, 32, 2).all())
        b.select_layer('A')
        samples.put(b, 1, self.z, self.other, 100)
        b.trigger(1, key=('HID', 1))
        b.release_gate(('HID', 1))
        note(b, 61, 0)
        self.assertFalse(render(b, 32, 2).any())
        self.assertFalse(b.voices or b.key_group.down)

    def test_mixed_one_shot_gate_and_loop_keep_independent_playback(self):
        b = self.pair()
        b.pads[0] = replace(self.pad, mode='one-shot')
        note(b, 48, 127)
        self.assertTrue(render(b, 32, 2).all())
        note(b, 48, 0)
        np.testing.assert_array_equal(render(b, 10, 2)[-1], [2000, 0])
        b.stop()
        b.pads[B] = replace(self.other, mode='loop')
        b.trigger(0)
        self.assertTrue(render(b, 32, 2).all())
        self.assertTrue(b.looping[B])
        b.select_layer('A')
        b.trigger(0)
        self.assertFalse(b.looping[B])
        self.assertEqual(b.positions[0], 32)
        b.trigger(0)
        self.assertTrue(b.looping[B])
        self.assertEqual(b.positions[0], 0)

    def test_temporary_pair_cannot_hide_a_loaded_b(self):
        b = self.b
        samples.put(b, 1, self.z, self.other, 100)
        b.set_key_layers(0, 1)
        self.assertEqual(b.layer_slot, 1)
        self.pair()
        self.assertEqual(b.layer_slot, B)
        self.assertIn('without B', b.set_key_layers(0, 1))
        self.assertEqual(b.layer_slot, B)
        b.key_mode(False)
        b.select_slot(1)
        b.key_mode(True)
        b.key_mode_button('K', True)
        b.trigger(0)
        b.key_mode_button('K', False)
        self.assertEqual((b.chromatic, b.layer_slot), (0, B))

    def test_slices_and_trim_lock_follow_the_selected_side(self):
        b = self.pair()
        b.key_mode(True)
        b.slice_count = 4
        b.trigger(1)
        np.testing.assert_array_equal(render(b, 24, 2)[-1], [0, 1000])
        b.key_mode(False)
        b.trim_lock = B
        b.select_layer('A')
        self.assertEqual(b.trim_slot, 0)
        b.select_layer('B')
        self.assertEqual(b.trim_slot, B)

    def test_delete_armed_on_a_cannot_remove_b_after_midi_changes_side(self):
        b = self.pair()
        self.cc('layer_a')
        self.c.command('d')
        self.cc('layer_b')
        self.c.command('d')
        self.assertTrue(b.paired(0))
        self.c.command('d')
        self.assertEqual((b.lengths[0], b.lengths[B]), (4000, 0))
        self.assertTrue(b.restore())
        self.assertTrue(b.paired(0))

    def test_custom_cc_assignments_survive_the_upgrade(self):
        old = {k:v for k,v in midi_settings.DEFAULTS.items() if k not in ('layer_a','layer_b')}
        old.update(pedal=50, sync=51)
        new = midi_settings.upgrade(old.copy())
        self.assertTrue(old.items() <= new.items())
        self.assertNotEqual(new['layer_a'], new['layer_b'])
        self.assertFalse({50, 51} & {new['layer_a'], new['layer_b']})

    def test_mapped_buttons_and_tui_keep_the_side_when_changing_pads(self):
        b = self.pair()
        c = Controls(b, SimpleNamespace(level=100), True)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled':True}, headless=True)
        profile = controllers.profile('local', True)
        profile['keys'].update({'Key A':'Layer A', 'Key B':'Layer B', '2':'Page pad 2'})
        def tap(key):
            for event in (key, calculator.KeyUp(key)):
                router.handle((event, profile, 'hid'), time.monotonic())
        tap('Key A')
        self.assertEqual(b.edit_slot, 0)
        tap('Key B')
        tap('2')
        self.assertEqual((b.edit_layer, b.control_slot, b.edit_slot), ('B', 1, B+1))
        self.c.press('(')
        self.assertEqual(b.edit_slot, 1)
        self.c.press(')')
        self.assertEqual(b.edit_slot, B+1)

    def test_held_hid_b_auditions_one_hit_and_leaves_the_edit_side_on_b(self):
        b = self.pair()
        b.select_layer('A')
        b.pad_balances[0], b.levels[B] = 0, 75
        before = b.version, b.previous
        c = Controls(b, SimpleNamespace(level=100), True)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled':True}, headless=True)
        profile = controllers.profile('local', True)
        profile['keys'].update({'Key B':'Layer B', '1':'Page pad 1', '2':'Play slot 2'})
        def send(key):
            router.handle((key, profile, 'hid'), time.monotonic())
        send('Key B')
        send('1')
        self.assertIn('B solo', b.live_notice)
        send(calculator.KeyUp('Key B'))
        # A down/down/up packet can reach the engine before the first block.
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [0, 750])
        self.assertEqual(b.gates[B], ('hid', '1'))
        send(calculator.KeyUp('1'))
        self.assertFalse(render(b, 32, 2).any())
        send('1')
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 0])
        send(calculator.KeyUp('1'))
        self.assertEqual((b.edit_layer, b.layer_balance), ('B', 0))
        self.assertEqual((b.version, b.previous), before)
        self.assertFalse(b.solo or b.mute)
        send('Key B')
        send('2')
        self.assertIn('B empty', b.live_notice)
        self.assertFalse(render(b, 32, 2).any())
        hub.disconnect('hid')
        self.assertFalse(b.layer_holds)
        self.c.press(')')
        b.trigger(0)
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 0])

    def test_solo_replaces_a_tail_but_keeps_other_pads_and_mutes(self):
        b = self.pair()
        b.pads[0] = replace(self.pad, mode='one-shot')
        samples.put(b, 1, self.z, self.pad, 40)
        b.trigger(0)
        b.trigger(1)
        np.testing.assert_array_equal(render(b, 30, 2)[-1], [2400, 1000])
        self.cc('layer_b')
        b.trigger(0)
        np.testing.assert_array_equal(render(b, 30, 2)[-1], [400, 1000])
        b.mute.add(0)
        np.testing.assert_array_equal(render(b, 30, 2)[-1], [400, 0])
        b.stop()
        self.cc('layer_b')
        b.trigger(1)
        self.assertIn('B empty', b.live_notice)
        self.assertFalse(render(b, 30, 2).any())
        b.stop()
        self.assertFalse(b.layer_holds)

    def test_b_solo_keeps_running_loops_in_phase_and_releases_a_temporary_loop(self):
        b = self.pair()
        b.pads[0] = replace(self.pad, mode='loop')
        b.pads[B] = replace(self.other, mode='loop')
        b.pad_balances[0] = 25
        b.trigger(0)
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 500])
        self.cc('layer_b', 2)
        b.trigger(0)
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [0, 1000])
        self.assertEqual((b.positions[0], b.positions[B]), (64, 64))
        self.cc('layer_b', 1)
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 500])
        self.assertEqual((b.positions[0], b.positions[B]), (96, 96))
        b.trigger(0)
        self.assertFalse(any(b.looping))
        self.cc('layer_b')
        b.trigger(0)
        self.assertTrue(b.looping[B])
        self.assertFalse(b.looping[0])
        b.disconnect('USB')
        self.assertFalse(any(b.looping) or b.solo_loop_pads)
        self.assertFalse(render(b, 32, 2).any())

    def test_layer_note_sets_an_absolute_interval_and_auditions_both_without_recording(self):
        b = self.pair()
        b.key_mode(True)
        b.seq.record(True)
        self.cc('layer_b', 2)
        note(b, 67, 127)
        note(b, 67, 0)
        self.assertEqual((b.pads[0].transpose, b.pads[B].transpose), (0, 7))
        self.assertEqual(b.transpose_notice[1:], ('Pad 01 B +7 st', 'A C4  >B G4'))
        version = b.version
        note(b, 67, 127)
        note(b, 67, 0)
        self.assertEqual(b.version, version)
        self.assertEqual(b.trigger_count, 0)
        self.assertFalse(b.seq.notes or b.seq.pending or b.key_group.down or b.voices)
        for i, speed in ((0, 1.), (B, 2**(7/12))):
            voices = b.balance_preview[i][0].voices
            self.assertEqual(len(voices), 1)
            self.assertAlmostEqual(next(iter(voices.values()))[2], speed)
        self.assertTrue(render(b, 32, 2)[-1].all())
        self.cc('layer_b', 1)
        b.seq.record(False)
        note(b, 60, 127)
        self.assertFalse(b.balance_preview)
        self.cc('layer_a')
        note(b, 57, 127)
        note(b, 57, 0)
        self.assertEqual(b.transpose_notice[2], '>A A3  B G4')
        self.assertEqual(len(b.key_group.down), 2)
        np.testing.assert_allclose([v[2] for v in b.voices.values()], [2**(-3/12), 2**(7/12)])
        self.assertTrue(b.restore())
        np.testing.assert_allclose([v[2] for v in b.voices.values()], [1., 2**(7/12)])
        self.assertTrue(b.redo())
        self.cc('layer_a', 0)
        note(b, 60, 0)
        self.assertFalse(render(b, 64, 2).any())
        self.assertFalse(b.voices or b.key_group.down)
        storage.save(b, 8000, self.file)
        storage.load(b, 8000, self.file)
        self.assertEqual((b.pads[0].transpose, b.pads[B].transpose), (-3, 7))

    def test_hid_layer_notes_follow_piano_start_and_octave_and_release_cleanly(self):
        b = self.pair()
        b.pad_layout = pad_layout.PIANO
        b.piano_start = 57
        b.key_mode(True)
        hub = controllers.Hub(Controls(b, SimpleNamespace(level=100), True), '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled':True}, headless=True)
        profile = controllers.profile('local', True)
        profile['keys'].update({'Key A':'Layer A', 'Key B':'Layer B',
                                '1':'Page pad 1', '4':'Page pad 4', '8':'Page pad 8'})

        def send(key):
            router.handle((key, profile, 'hid'), time.monotonic())

        def hit(key):
            send(key)
            send(calculator.KeyUp(key))

        send('Key A')
        hit('1')
        self.assertEqual(b.pads[0].transpose, -3)
        hit('4')
        self.assertEqual(b.pads[0].transpose, 0)
        send('Key B')
        send(calculator.KeyUp('Key A'))
        hit('8')
        self.assertEqual(b.pads[B].transpose, 4)
        b.key_octave = 1
        hit('8')
        self.assertEqual(b.pads[B].transpose, 16)
        self.assertEqual(b.trigger_count, 0)
        hub.disconnect('hid')
        self.assertFalse(b.layer_holds)
        b.key_octave = 0
        send('4')
        self.assertEqual(pad_layout.grid(b).sounding(b), (3, {3}))
        self.assertEqual((b.trigger_count, len(b.voices)), (1, 2))
        send(calculator.KeyUp('4'))
        self.assertFalse(render(b, 64, 2).any())

    def test_layer_tuning_uses_the_midi_source_root_before_korg_harmonization(self):
        b = self.pair()
        b.key_mode(True)
        b.chords.configure(b, {'chord_enabled':True, 'chord_preset':'Korg'})
        self.cc('layer_b')
        note(b, 61, 100)
        note(b, 61, 0)
        self.assertEqual(b.pads[B].transpose, 1)
        b.device_maps = True
        profile = dict(mapping=dict(b.mapping, root=72), role='Notes only', channel=0)
        for v in (90, 0):
            b.midi(SimpleNamespace(type='note_on', channel=0, note=67, velocity=v), 'BLE', profile)
        self.assertEqual(b.pads[B].transpose, -5)
        self.assertEqual(b.transpose_notice[2], 'A C5  >B G4')
        self.assertFalse(b.voices or b.chords.held or b.key_group.down or b.trigger_count)
        self.assertTrue(all(len(group.voices) == 1 for group, _ in b.balance_preview.values()))

    def test_layer_note_retunes_only_the_b_voices_of_a_held_chord(self):
        b = self.pair()
        b.key_mode(True)
        b.chords.configure(b, {'chord_enabled':True, 'chord_preset':'Korg'})
        note(b, 61, 92)
        render(b, 32, 2)
        before = {key: v[2] for key, v in b.voices.items()}
        self.assertGreater(len(before), 2)
        self.cc('layer_b')
        note(b, 67, 120)
        note(b, 67, 0)
        self.cc('layer_b', 0)
        self.assertEqual(set(b.voices), set(before))
        for key, (slot, _, speed, _) in b.voices.items():
            self.assertAlmostEqual(speed, before[key] * (2**(7/12) if slot == B else 1))
        self.assertFalse(b.balance_preview)
        note(b, 61, 0)
        self.assertFalse(render(b, 64, 2).any())
        self.assertFalse(b.key_group.down or b.chords.held or b.voices)

    def test_undo_and_blend_previews_replace_the_tuning_note_instead_of_stacking(self):
        b = self.pair()
        b.key_mode(True)
        note(b, 65, 112)
        note(b, 65, 0)
        self.cc('layer_b')
        note(b, 67, 120)
        note(b, 67, 0)
        self.assertTrue(b.restore())
        self.assertTrue(b.redo())
        for i, (group, _) in b.balance_preview.items():
            self.assertEqual(list(group.voices), [('internal', i, 65)])
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 1000])
        note(b, 60, 127)
        for i, (group, _) in b.balance_preview.items():
            self.assertEqual(list(group.voices), [('internal', i, 60)])
        b.preview_layers()
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 1000])

    def test_single_layers_limits_and_protected_sounds(self):
        b = self.b
        b.key_mode(True)
        self.cc('layer_a')
        note(b, 36, 90)
        note(b, 36, 0)
        self.assertEqual((b.pads[0].transpose, set(b.balance_preview)), (-24, {0}))
        self.assertFalse(b.has_b)
        self.assertEqual(b.transpose_notice[2], 'C4 -> C2')
        version = b.version
        note(b, 35, 90)
        self.assertIn('Range', b.live_notice)
        b.readonly = True
        note(b, 67, 90)
        self.assertIn('Read-only', b.live_notice)
        b.readonly = False
        b.pads[0] = replace(b.pads[0], locked=True)
        note(b, 60, 90)
        self.assertIn('locked', b.live_notice)
        self.cc('layer_b')
        note(b, 84, 90)
        self.assertIn('Layer B empty', b.live_notice)
        self.assertEqual((b.version, b.pads[0].transpose), (version, -24))
        self.assertFalse(b.trigger_count or b.voices)
        b.key_mode(False)
        self.pair(1)
        b.key_mode(True)
        note(b, 84, 90)
        self.assertEqual((b.pads[1].transpose, b.pads[B+1].transpose), (0, 24))
        self.assertEqual(set(b.balance_preview), {B+1})
        self.assertTrue(render(b, 32, 2)[-1, 1])

    def test_tuning_b_targets_a_legacy_pair_and_armed_recording_still_chooses_a_pad(self):
        b = self.b
        samples.put(b, 1, self.z, self.other, 100)
        b.set_key_layers(0, 1)
        self.cc('layer_b')
        note(b, 65, 127)
        self.assertEqual((b.pads[0].transpose, b.pads[1].transpose, b.pads[B].transpose),
                         (0, 5, 0))
        self.assertEqual(set(b.balance_preview), {0, 1})
        b.record_button.press(b, 'mic', False)
        b.trigger(2)
        self.assertEqual(b.target, B+2)
        self.assertEqual(b.pads[1].transpose, 5)

    def test_split_solo_key_and_normal_pair_overlap_and_release_independently(self):
        b = self.pair()
        b.pad_layout = pad_layout.PIANO
        b.pad_balances[0] = 10
        b.configure_split(True)
        note(b, 60, 127)
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 200])
        self.cc('layer_b')
        note(b, 64, 127)
        self.cc('layer_b', 0)
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 1200])
        self.assertEqual(b.key_note, 'E4')
        self.assertEqual(len(b.display_keys(0)), 2)
        note(b, 64, 0)
        self.assertEqual(b.key_note, 'C4')
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [2000, 200])
        note(b, 60, 0)
        self.assertFalse(render(b, 32, 2).any())
        self.assertFalse(b.voices or b.key_group.down)

    def test_solo_chord_and_split_keyboard_bypass_blend_without_paired_overdub(self):
        b = self.pair()
        b.pad_balances[0] = 0
        b.configure_split(True)
        b.chords.configure(b, {'chord_enabled':True})
        b.seq.record(True)
        self.cc('layer_b')
        note(b, 61, 127)
        self.assertGreater(len(b.voices), 1)
        self.assertEqual({row[0] for row in b.voices.values()}, {B})
        self.assertTrue(b.key_note)
        self.cc('layer_b', 0)
        out = render(b, 64, 2)
        self.assertFalse(out[:, 0].any())
        self.assertTrue(out[:, 1].any())
        note(b, 61, 0)
        b.chords.configure(b, {'chord_enabled':False})
        self.cc('layer_b')
        b.trigger(0, key=('pad', 1))
        b.release_gate(('pad', 1))
        note(b, 62, 127)
        np.testing.assert_array_equal(render(b, 32, 2)[-1], [0, 1000])
        note(b, 62, 0)
        self.assertFalse(b.seq.notes or b.seq.pending or b.voices or b.chords.held)

    def test_ccs_trim_volume_lock_copy_and_undo_target_only_the_edit_side(self):
        b = self.pair()
        for key in ('layer_a','layer_b'):
            self.cc(key, 2)
            self.cc(key, 0)
        self.assertEqual(b.edit_slot, B)
        self.cc('pan', 0)
        self.assertEqual(b.pads[B].pan, -100)
        grid_keys.adjust_strip(self.c, 1, key='attack')
        grid_keys.adjust_strip(self.c, -1, key='level')
        grid_keys.adjust_strip(self.c, 1, key='trim_start')
        self.assertGreater(b.pads[B].attack, 0)
        self.assertGreater(b.bounds(B)[0], 0)
        self.assertEqual((b.levels[0], b.levels[B]), (100, 95))
        self.assertEqual(b.pads[0], self.pad)
        self.assertEqual(live.read(b, 'level'), 95)
        self.c.shortcut(chr(25), slot=0)
        b.select_layer('A')
        self.c.shortcut(chr(16), slot=1)
        self.assertEqual((b.pads[1], b.levels[1]), (b.pads[B], 95))
        self.assertTrue(b.restore())
        self.assertFalse(b.lengths[1])
        self.assertEqual(b.lengths[B], len(self.z))

    def test_record_to_b_lock_armed_side_and_restore(self):
        b = self.pair()
        b.toggle_sample_lock(B)
        b.record(0)
        self.assertFalse(b.recording)
        self.assertIn('1B', b.live_notice)
        b.toggle_sample_lock(B)
        b.record_button.press(b, 'mic', False)
        self.assertIn('Finish', b.select_layer('A'))
        b.trigger(0)
        self.assertEqual(b.target, B)
        b.capture(np.full(180, 400, dtype='i2'), 1)
        b.release(b.owner)
        self.assertEqual((b.lengths[B], b.lengths[0]), (180, len(self.a)))
        self.assertTrue(b.restore())
        np.testing.assert_array_equal(b.audio[B,:4000], self.z)
        np.testing.assert_array_equal(b.audio[0,:4000], self.a)

    def test_library_on_b_delayed_action_cannot_edit_the_new_target(self):
        b = self.b
        b.sample_dir = str(self.root/'WAVs')
        path = samples.save_sample(b, 0, 'Reed')
        a = b.pads[0]
        b.select_layer('B')
        library = sample_library.Library(b)
        clip = samples.WavPreview.read(b, path)
        token = b.preview_token()
        b.select_layer('A')
        self.assertFalse(b.audition_library(clip.audio, token))
        with self.assertRaisesRegex(ValueError, 'changed'):
            library.load(B, clip)
        b.select_layer('B')
        self.assertEqual(library.load(B, clip), 'Loaded pad 01B')
        self.assertEqual((b.pads[0], b.pads[B].name), (a, 'Reed'))
        self.assertEqual(sample_library.Library(b).slot, B)

    def test_b_only_pad_stays_numbered_and_midi_gated(self):
        b = self.pair(2)
        b.select_layer('A')
        self.c.hit_slot(2, terminal_digit=True)
        self.assertTrue(render(b, 21, 2)[:,1].all())
        self.assertEqual((b.rendered_pads, b.selected, b.last_played_slot), (4, 2, 2))
        self.assertEqual(len(self.c.snapshot()[0]), 16)
        self.c.hit_slot(2, terminal_digit=True)
        self.assertFalse(render(b, 8).any())
        b.key_mode(True)
        note(b, 60, 127)
        self.assertTrue(render(b, 33, 2)[:,1].all())
        note(b, 60, 0)
        self.assertFalse(render(b, 12).any())
        storage.save(b, 8000, self.file)
        storage.load(b, 8000, self.file)
        self.assertEqual((b.chromatic, b.layer_slot, b.primary_sound(2)), (2, None, B+2))

    def test_layer_balance_is_per_pad_and_persists_after_leaving_key_mode(self):
        b = self.pair()
        self.assertIn('layer_balance', grid_keys.control_items(b))
        grid_keys.set_strip_value(self.c, 127, key='layer_balance')
        self.assertEqual(b.layer_balance, 100)
        b.stop()
        b.trigger(0)
        np.testing.assert_array_equal(render(b, 20, 2)[-1], [0, 1000])
        b.key_mode(True)
        b.key_mode(False)
        self.assertEqual(b.layer_balance, 100)
        samples.put(b, 1, self.a, self.pad, 100)
        self.pair(1)
        self.assertEqual(b.layer_balance, 50)
        b.select_slot(0)
        self.assertEqual(b.layer_balance, 100)
        self.assertTrue(b.restore())
        self.assertEqual(b.layer_balance, 50)

    def test_blend_tenths_reach_audio_display_undo_and_reset(self):
        import lcd_menu
        b, c = self.pair(), self.c
        b.strip_index = grid_keys.control_items(b).index('layer_balance')
        c.press('>')
        self.assertEqual(b.layer_balance, 50.1)
        self.assertEqual(grid_keys.strip_view(c).value, '49.9:50.1')
        self.assertEqual(lcd_menu.Menu(b, c.gain, None).display[1], 'Blend 49.9:50.1')
        # A is 49.9 / 50 times its original level. B stays at unity.
        np.testing.assert_array_equal(render(b, 128, 2)[-1], [1996, 1000])
        self.assertTrue(b.restore())
        self.assertEqual(b.layer_balance, 50)
        self.assertTrue(b.redo())
        self.assertEqual(b.layer_balance, 50.1)
        c.press('<')
        self.assertEqual(grid_keys.strip_view(c).value, '50:50')
        c.press('<')
        self.assertEqual(grid_keys.strip_view(c).value, '50.1:49.9')
        np.testing.assert_array_equal(render(b, 128, 2)[-1], [2000, 998])
        grid_keys.reset_strip(c)
        self.assertEqual(b.layer_balance, 50)
        grid_keys.adjust_strip(c, -1)
        self.assertEqual(b.layer_balance, 49)
        for _ in range(10):
            c.press('>')
        self.assertEqual(grid_keys.strip_view(c).value, '50:50')

    def test_blend_knob_uses_all_positions_and_matches_soft_pickup(self):
        import midi_pickup
        b = self.pair()
        positions = []
        b.knob_pickup = True
        button = ('USB', 0, b.mapping['strip_knob'])
        self.assertFalse(midi_pickup.allow(b, button, 'layer_balance', 0, strip=True))
        self.assertTrue(midi_pickup.allow(b, button, 'layer_balance', 64, strip=True))
        for raw in range(128):
            self.assertTrue(midi_pickup.allow(b, button, 'layer_balance', raw, strip=True))
            grid_keys.set_strip_value(self.c, raw, key='layer_balance')
            identity, target, value = midi_pickup.target(b, 'layer_balance', strip=True)
            self.assertEqual((target, midi_pickup.mapped_value(b, identity, raw)), (raw, value))
            positions.append(value)
        self.assertEqual((positions[0], positions[64], positions[-1]), (0, 50, 100))
        self.assertEqual(positions, sorted(set(positions)))
        self.assertEqual(positions[63:66], [49.2, 50, 50.8])

    def test_precise_balance_in_projects_presets_and_numbered_pairs(self):
        import json
        b = self.pair()
        grid_keys.adjust_strip(self.c, -1, fine=True, key='layer_balance')
        slot_presets.save(b, 0, 'Blend', second=B)
        storage.save(b, 8000, self.file)
        with ZipFile(self.file) as z:
            data = json.loads(z.getinfo('pad-01-b.wav').comment.split(b':',1)[1])
        self.assertEqual((data['balance'], data['balance_tenths']), (50, 499))
        storage.load(b, 8000, self.file)
        self.assertEqual(b.layer_balance, 49.9)
        slot_presets.load(b, 1, 'Blend', second=1+B)
        self.assertEqual(b.layer_balance, 49.9)
        slot_presets.load(b, 2, 'Blend', second=3)
        self.assertEqual(b.layer_balance, 49.9)
        grid_keys.adjust_strip(self.c, 2, fine=True, key='layer_balance')
        storage.save(b, 8000, self.file)
        storage.load(b, 8000, self.file)
        self.assertEqual((b.chromatic, b.layer_slot, b.layer_balance), (2, 3, 50.1))
        self.assertEqual(b.pad_balances[:2], [49.9, 49.9])

    def test_sequence_roundtrip_one_lane_keeps_independent_tuning_and_gates(self):
        b = self.pair()
        pcm = np.arange(4000, dtype='i2')
        samples.put(b, 0, pcm, replace(self.pad, pitch=4, transpose=-2), 100)
        samples.put(b, B, pcm, replace(self.other, pitch=-7, transpose=4), 100)
        b.key_mode(True)
        b.seq.record(True)
        note(b, 63, 96)
        held = render(b, 350, 2)
        note(b, 63, 0)
        b.stop()
        b.key_mode(False)
        self.assertEqual(list(b.seq.notes), [(0, 0, 0)])
        self.assertEqual(len(b.seq.notes[0,0,0]), 1)
        storage.save(b, 8000, self.file)
        storage.load(b, 8000, self.file)
        b.seq.start()
        replay = render(b, 380, 2)
        np.testing.assert_allclose(held[:-1], replay[:349], atol=1)
        self.assertFalse(replay[-20:].any())

    def test_legacy_inventory_stable_and_19th_pad_cannot_collide_with_b(self):
        b = self.b
        b.select_layer('B')
        storage.save(b, 8000, self.file)
        with ZipFile(self.file) as z:
            self.assertEqual(len(z.namelist()), 16)
        self.pair()
        b.pad_layout = pad_layout.PIANO
        self.assertEqual(b.slot_count, 19)
        self.assertEqual(b.edit_slot, B)
        storage.save(b, 8000, self.file)
        with ZipFile(self.file) as z:
            self.assertEqual(storage.archive_slots(z), 16)
        samples.put(b, 18, self.a, self.pad, 100)
        samples.put(b, 18+B, self.z, replace(self.other, trim_start=12, pitch=7), 65)
        b.pad_balances[18] = 37
        b.select_slot(18)
        b.key_mode(True)
        storage.save(b, 8000, self.file)
        fresh = Bank(10000, 64, 16000, pad_ab=True)
        storage.load(fresh, 16000, self.file)
        self.assertEqual((fresh.slot_count, fresh.chromatic, fresh.layer_slot), (19, 18, 18+B))
        self.assertEqual((fresh.levels[18+B], fresh.pads[18+B].trim_start, fresh.layer_balance), (65, 24, 37))
        self.assertEqual(fresh.pads[B].name, 'B')

    def test_missing_b_file_refuses_switch_without_publishing_half_a_project(self):
        b = self.pair()
        storage.save(b, 8000, self.file)
        bad = self.root/'Broken.zip'
        with ZipFile(self.file) as original, ZipFile(bad, 'w') as archive:
            for entry in original.infolist():
                if not entry.filename.endswith('-b.wav'):
                    archive.writestr(entry, original.read(entry))
        with self.assertRaises(ValueError):
            storage.load(b, 8000, bad)
        self.assertEqual(b.edit_slot, B)
        self.assertEqual(b.lengths[B], 4000)

    def test_full_piano_project_preserves_all_38_sounds_and_is_backed_up(self):
        import sampi_backup
        b = self.b
        b.pad_layout = pad_layout.PIANO
        b.select_layer('B')
        for i in range(19):
            for j in b.sounds(i):
                samples.put(b, j, np.full(31+j, j+1, 'i2'),
                            replace(self.pad, name=f'Voice {j}', pan=j-19, locked=bool(j%2)),
                            100+i)
            b.pad_balances[i] = i*5
        storage.save(b, 8000, self.file)
        self.assertTrue(sampi_backup.bank_file(self.file))
        with ZipFile(self.file) as z:
            self.assertEqual(len(set(storage.archive_sounds(z))), 38)
        fresh = Bank(8000, 64, 8000, pad_ab=True)
        storage.load(fresh, 8000, self.file)
        self.assertEqual(fresh.slot_count, 19)
        self.assertEqual((fresh.pads, fresh.levels, fresh.pad_balances),
                         (b.pads, b.levels, b.pad_balances))
        for pad in range(19):
            for i in fresh.sounds(pad):
                size = fresh.lengths[i]
                self.assertEqual(size, 31+i)
                np.testing.assert_array_equal(fresh.audio[i, :size], b.audio[i, :size])

    def test_project_switch_drops_previous_rows_and_failed_load_does_not_allocate_b(self):
        b = self.b
        storage.save(b, 8000, self.file)
        self.pair()
        slot_presets.save(b, 0, 'Single')
        b.trigger(0)
        b.trim_lock = B
        b.pad_balances[0] = 100
        storage.load(b, 8000, self.file)
        self.assertFalse(b.has_b)
        self.assertEqual((b.edit_layer, b.edit_slot, b.trim_slot), ('A', 0, 0))
        self.assertEqual((len(b.pads), b.pad_balances[0]), (16, 50))
        with self.assertRaises(ValueError):
            slot_presets.load(b, 0, 'Single', second=B)
        self.assertFalse(b.has_b)
        b.select_layer('B')
        self.assertFalse(b.lengths[B] or b.pads[B].name)

    def test_preset_saved_from_b_loads_both_here_and_undo_restores_both(self):
        b = self.pair()
        b.pad_balances[0] = 75
        form = SlotPresets(b, B)
        self.assertIn('Save both layers', form.screen()[1])
        form.save('Instrument', second=B)
        b.select_slot(3)
        form = SlotPresets(b, B+3)
        self.assertEqual(form.load_pair('Instrument', B+3, b.version), 'Loaded layers 04 A+B')
        self.assertIsNone(b.chromatic)
        self.assertEqual((b.pads[3].name, b.pads[B+3].name, b.layer_balance), ('A', 'B', 75))
        self.assertTrue(b.restore())
        self.assertFalse(b.pad_ready(3))
        self.assertEqual((b.pad_balances[0], b.pad_balances[3]), (75, 50))
        self.assertTrue(b.redo())
        self.assertEqual((b.pads[B+3].name, b.layer_balance), ('B', 75))
        b.toggle_sample_lock(B+3)
        with self.assertRaisesRegex(ValueError, 'Unlock'):
            slot_presets.load(b, 3, 'Instrument', second=B+3)
