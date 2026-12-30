"""End-to-end gate ownership, live mixing and step capture for layered keys."""
from dataclasses import replace
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

import numpy as np
import calculator
import controllers
import grid_keys
import hardware
import pad_layout
import rgb_matrix
import sampler_menu
import samples
from bank import Bank
from pad_navigation import Router
from terminal_ui import Controls
from test_sequence_notes import note, render


class Layers(unittest.TestCase):
    def setUp(self):
        b = self.b = Bank(12000, 127, 48000)
        pad = samples.Pad(mode='gate', key_loop=True, attack=0, release=0)
        for i in (0, 1, 2, 9):
            samples.put(b, i, np.full(12000, 300*(i+1), 'i2'), pad, 100)
        self.c = Controls(b, SimpleNamespace(level=100), True)
        self.hub = controllers.Hub(self.c, '', False, [])
        self.addCleanup(self.hub.close)
        self.router = Router(self.hub, {'nav_enabled':True}, headless=True)
        self.pad = controllers.profile('test', True)
        self.pad['keys'].update({'Key K':'Key Mode', '1':'Page pad 1', '2':'Page pad 2',
                                 '3':'Page pad 3', '4':'Page pad 4', '0':'Switch page'})

    def key(self, key, down=True):
        self.router.handle((key if down else calculator.KeyUp(key), self.pad, 'hid'), time.monotonic())

    def tap(self, key):
        self.key(key)
        self.key(key, False)

    def choose(self):
        self.key('Key K')
        self.tap('1')
        self.tap('2')
        self.key('Key K', False)
        self.assertEqual((self.b.key_slot, self.b.layer_slot), (0,1))

    def cc(self, key, value):
        self.b.midi(SimpleNamespace(type='control_change', channel=0,
                                    control=self.b.mapping[key], value=value), 'USB')

    def test_balance_restarts_held_keys_and_blends_without_changing_pad_levels(self):
        import midi_pickup
        self.choose()
        b,c = self.b,self.c
        b.strip_index = grid_keys.control_items(b).index('layer_balance')
        self.assertIn('50:50',grid_keys.strip_text(c))
        self.key('1')
        self.assertEqual(render(b,140)[-1,0],900)
        grid_keys.set_strip_value(c, 127)
        self.assertEqual([v[1] for v in b.voices.values()], [0., 0.])
        self.assertFalse(b.balance_preview)
        fade = render(b,210)[:,0]
        self.assertTrue(np.all(np.diff(fade)<=0))
        self.assertGreater(fade[0],850)
        self.assertEqual(fade[-1],600)
        self.assertEqual(midi_pickup.target(b,'layer_balance')[1],127)
        grid_keys.set_strip_value(c, 0)
        self.assertEqual(render(b,210)[-1,0],300)
        grid_keys.adjust_strip(c,1,fine=True)
        self.assertEqual(b.layer_balance, .1)
        grid_keys.reset_strip(c)
        self.assertEqual(render(b,210)[-1,0],900)
        self.assertEqual(b.levels[:2],[100,100])
        self.assertEqual(b.trigger_count,1)
        self.key('1',False)
        grid_keys.set_strip_value(c,127)
        self.assertTrue(b.balance_preview)
        self.key('2')
        self.assertFalse(b.balance_preview)
        self.assertEqual(render(b,32)[0,0],600)
        self.tap('Key K')
        self.assertNotIn('layer_balance',grid_keys.control_items(b))
        self.assertEqual(b.layer_balance,50)

    def test_browsing_balance_is_silent_and_adjusting_auditions_without_notes_or_steps(self):
        b, c = self.b, self.c
        b.pads[0] = replace(b.pads[0], pan=-100)
        b.pads[1] = replace(b.pads[1], pan=100)
        self.choose()
        b.seq.record(True)
        before = b.version
        self.assertFalse(render(b, 127).any())  # Picking two layers stays silent.
        self.tap('Right')
        self.assertEqual(grid_keys.strip_key(b), 'layer_balance')
        self.tap('Right')
        self.tap('Left')
        self.assertFalse(render(b, 256, 2).any())
        self.assertFalse(b.balance_preview)
        self.tap('Up')
        self.assertEqual(b.layer_balance, 51)
        self.assertEqual(render(b, 256, 2)[-1].tolist(), [294, 600])
        grid_keys.set_strip_value(c, 0)
        self.assertEqual(render(b, 256, 2)[-1].tolist(), [300, 0])
        grid_keys.set_strip_value(c, 127)
        self.assertEqual(render(b, 256, 2)[-1].tolist(), [0, 600])
        grid_keys.reset_strip(c)
        self.assertEqual(render(b, 256, 2)[-1].tolist(), [300, 600])
        self.assertFalse(b.voices or b.key_group.down or b.chords.held or b.seq.notes or b.seq.pending)
        self.assertEqual((b.trigger_count, b.version), (0, before))
        # Both samples loop in Key Mode, but the cue has its own short gate.
        self.assertFalse(render(b, b.sample_rate)[-1024:].any())
        self.assertFalse(b.balance_preview or b.active_voices)

    def test_balance_replays_held_korg_chord_with_identical_ownership(self):
        b = self.b
        self.choose()
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Korg'))
        self.key('2')
        held = b.key_group.down.copy()
        owners = b.chords.owners.copy()
        self.assertEqual(len(held), 8)
        for key in ('Right', 'Down'):
            self.assertTrue(render(b, 400).any())
            positions = {name: v[1] for name, v in b.voices.items()}
            self.tap(key)
            self.assertEqual(b.key_group.down, held)
            self.assertEqual(b.chords.owners, owners)
            self.assertEqual(set(b.voices), set(held))
            for name, (slot, pos, speed, env) in b.voices.items():
                self.assertEqual(pos, positions[name] if key == 'Right' else 0.)
                self.assertEqual((slot, speed, env.velocity, env.key_name), held[name])
            self.assertFalse(b.balance_preview)
        self.assertEqual(b.trigger_count, 1)
        render(b, 400)
        self.key('2', False)
        self.assertFalse(b.chords.held or b.chords.owners or b.key_group.down or b.voices)
        self.assertFalse(render(b, 400).any())

    def test_idle_tuning_auditions_both_sides_once_at_their_new_pitches(self):
        b, c = self.b, self.c
        for i, pan in enumerate((-100, 100)):
            samples.put(b, i, np.arange(12000, dtype='i2'),
                        replace(b.pads[i], pan=pan, trim_start=200), 100)
        self.choose()
        b.seq.record(True)
        grid_keys.set_strip_value(c, 32, key='transpose_a')
        self.assertEqual(render(b, 101, 2)[-1].tolist(), [250, 300])
        grid_keys.set_strip_value(c, 96, key='transpose_b')
        self.assertEqual(render(b, 101, 2)[-1].tolist(), [250, 400])
        grid_keys.set_strip_value(c, 96, key='transpose_b')  # duplicate CC
        self.assertEqual(render(b, 50, 2)[-1].tolist(), [275, 500])
        b.strip_index = grid_keys.control_items(b).index('transpose_b')
        grid_keys.reset_strip(c)
        self.assertEqual(render(b, 101, 2)[-1].tolist(), [250, 300])
        b.transpose_pair(12)
        self.assertEqual(render(b, 101, 2)[-1].tolist(), [300, 400])
        self.assertFalse(b.trigger_count or b.seq.notes or b.seq.pending or b.key_group.down)
        self.assertFalse(render(b, 48000, 2)[-1024:].any())
        self.assertFalse(b.balance_preview)

    def test_tuning_replays_held_chord_and_balance_recalls_it_after_release(self):
        b, c = self.b, self.c
        self.choose()
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Korg'))
        self.key('2')
        owners = b.chords.owners.copy()
        original = b.key_group.down.copy()
        self.assertEqual(len(original), 8)
        render(b, 400)
        b.strip_index = grid_keys.control_items(b).index('transpose_b')
        self.tap('Up')
        self.assertEqual(b.chords.owners, owners)
        self.assertEqual(set(b.voices), set(original))
        tuned = {0: [], 1: []}
        for key, (i, pos, speed, env) in b.voices.items():
            self.assertEqual(pos, 0)
            self.assertAlmostEqual(speed, original[key][1]*2**(i/12))
            self.assertEqual(b.key_group.down[key], (i, speed, env.velocity, env.key_name))
            tuned[i].append(speed)
        self.assertFalse(b.balance_preview)
        self.key('2', False)
        self.assertFalse(b.chords.held or b.chords.owners or b.key_group.down or b.voices)
        b.seq.record(True)
        grid_keys.set_strip_value(c, 85, key='layer_balance')
        for i, (group, _) in b.balance_preview.items():
            np.testing.assert_allclose(sorted(v[2] for v in group.voices.values()), sorted(tuned[i]))
        self.assertTrue(render(b, 300).any())
        self.assertFalse(b.chords.held or b.key_group.down or b.seq.notes or b.seq.pending)
        self.assertEqual(b.trigger_count, 1)
        self.assertFalse(render(b, 48000)[-1024:].any())

    def test_released_midi_pitch_and_velocity_follow_adjustments_until_switching_pair(self):
        b, c = self.b, self.c
        self.choose()
        note(b, 65, 103)
        note(b, 65, 0)
        note(b, 73, 76)
        note(b, 73, 0)
        grid_keys.set_strip_value(c, 24, key='layer_balance')
        for group, _ in b.balance_preview.values():
            (_, pos, speed, env), = group.voices.values()
            self.assertEqual((pos, env.velocity), (0., 76))
            self.assertAlmostEqual(speed, 2**(13/12))
        render(b, 1400)
        grid_keys.set_strip_value(c, 32, key='transpose_a')
        for i, (group, _) in b.balance_preview.items():
            (_, pos, speed, _), = group.voices.values()
            self.assertEqual(pos, 0.)
            self.assertAlmostEqual(speed, 2**((1+12*i)/12))
        b.set_key_layers(0, 2)
        self.assertFalse(b.balance_preview)
        grid_keys.set_strip_value(c, 70, key='layer_balance')
        for group, _ in b.balance_preview.values():
            (i, _, speed, env), = group.voices.values()
            self.assertEqual((speed, env.velocity), (.5 if i == 0 else 1., 127))

    def test_tuning_short_held_notes_restarts_both_and_undo_preserves_release(self):
        b, c = self.b, self.c
        for i in (0, 1):
            samples.put(b, i, np.full(120, 450, 'i2'), samples.Pad(mode='gate', release=0), 100)
        self.choose()
        note(b, 61, 93)
        self.assertFalse(render(b, 600)[-100:].any())
        grid_keys.set_strip_value(c, 32, key='transpose_a')
        self.assertEqual(sorted(v[3].key_name for v in b.voices.values()), ['C#3', 'C#4'])
        self.assertTrue(render(b, 90).any())
        self.assertTrue(b.restore())
        self.assertEqual([v[3].key_name for v in b.voices.values()], ['C#4', 'C#4'])
        self.assertTrue(b.redo())
        b.transpose_pair(1)
        self.assertEqual(sorted(v[3].key_name for v in b.voices.values()), ['D3', 'D4'])
        self.assertFalse(b.balance_preview)
        note(b, 61, 0)
        self.assertFalse(b.key_group.down or b.voices)

    def test_balance_replays_a_latched_terminal_gate_then_allows_tap_to_stop(self):
        b, c = self.b, self.c
        self.choose()
        c.press('1')
        self.assertTrue(render(b, 500).any())
        positions = [v[1] for v in b.voices.values()]
        grid_keys.move_strip(c, 1, 0)
        self.assertEqual([v[1] for v in b.voices.values()], positions)
        grid_keys.adjust_strip(c, 1)
        self.assertEqual([v[1] for v in b.voices.values()], [0., 0.])
        self.assertFalse(b.balance_preview or b.key_group.down)
        c.press('1')
        self.assertFalse(render(b, 500).any())

    def test_idle_balance_uses_each_layer_tuning_trim_mute_and_solo(self):
        b, c = self.b, self.c
        for i in (0, 1):
            pad = samples.Pad(trim_start=100, root_note=48, transpose=-12 if not i else 0,
                              pan=100 if i else -100)
            samples.put(b, i, np.arange(6000, dtype='i2'), pad, 100)
        self.choose()
        b.layer_balance = 49
        grid_keys.move_strip(c, 1, 0)
        grid_keys.adjust_strip(c, 1)
        self.assertEqual(render(b, 51, 2)[-1].tolist(), [150, 200])
        b.mute.add(0)
        self.assertEqual(render(b, 50, 2)[-1].tolist(), [0, 300])
        b.mute.clear()
        b.solo.add(0)
        self.assertEqual(render(b, 50, 2)[-1].tolist(), [250, 0])
        self.assertFalse(render(b, 6200, 2)[-64:].any())
        self.assertFalse(b.balance_preview)

    def test_balance_recalls_ended_midi_notes_without_replaying_released_keys(self):
        b = self.b
        for i in (0, 1):
            samples.put(b, i, np.full(120, 500, 'i2'),
                        samples.Pad(mode='gate', velocity=True, transpose=i*12), 100)
        self.choose()
        for key in (60, 64, 67):
            note(b, key, key+15)
        self.assertFalse(render(b, 500)[-100:].any())
        self.assertFalse(b.voices)
        note(b, 60, 0)
        held = b.key_group.down.copy()
        self.assertEqual(len(held), 4)
        self.tap('Right')
        self.assertFalse(b.voices)
        self.tap('Down')
        self.assertEqual(set(b.voices), set(held))
        self.assertFalse(b.balance_preview)
        self.assertTrue(render(b, 16).any())
        for key in (64, 67):
            note(b, key, 0)
        self.assertFalse(b.voices or b.key_group.down)
        self.assertFalse(render(b, 220).any())

    def test_balance_ignores_duplicate_knob_values_and_redraws_and_stops_cleanly(self):
        b, c = self.b, self.c
        self.choose()
        self.tap('Right')
        grid_keys.set_strip_value(c, 127)
        for _ in range(10):
            grid_keys.set_strip_value(c, 127)
            grid_keys.adjust_strip(c, 1)
            grid_keys.strip_view(c)
            render(b, 4800)
        self.assertFalse(b.balance_preview)
        for finish in (b.stop, lambda: b.key_mode(False)):
            self.tap('Left')
            self.tap('Right')
            self.assertFalse(render(b, 128).any())
            self.tap('Down')
            self.assertTrue(render(b, 512).any())
            finish()
            self.assertFalse(render(b, 512).any())

    def test_held_short_notes_keep_pairs_at_low_polyphony_from_keypad(self):
        b = self.b
        for limit in (2, 3, 4):
            with self.subTest(limit=limit):
                b.stop()
                b.key_mode(False)
                b.max_voices = limit
                for slot in (0,1):
                    pad = samples.Pad(mode='one-shot', transpose=slot*12, release=0, attack=0)
                    samples.put(b, slot, np.full(41+30*slot, 1200*(slot+1), 'i2'), pad, 100)
                self.choose()
                b.layer_balance = 100  # B alone must still be audible.
                for k in '123':
                    self.key(k)
                    render(b, 600)
                self.assertEqual(len(b.key_group.down), 6)
                self.assertFalse(b.voices)
                b.strip_index = grid_keys.control_items(b).index('key_loop')
                self.tap('Up')
                def check():
                    self.assertEqual(b.key_group.count, 2*(limit//2))
                    for layer in (0,1):
                        self.assertEqual({key[1] for key in b.key_group.groups[layer].voices},
                                         set('123'[-(limit//2):]))
                    self.assertTrue(np.all(render(b, 2048)[-300:,0] > 0))
                check()
                self.assertTrue(b.restore())
                self.assertFalse(b.voices)
                self.assertTrue(b.redo())
                check()
                self.tap('Down')
                self.assertFalse(b.voices)
                self.assertEqual(b.trim(0,'trim_start',5,preview=True),'')
                self.assertEqual(b.key_group.count,2*(limit//2))
                self.assertTrue(render(b,500)[:10,0].any())
                for k in '321':
                    self.key(k,False)
                self.assertFalse(b.voices or b.key_group.down)

    def test_held_mono_layer_recalls_older_keys_when_all_poly_voices_taken(self):
        for style in ('mono','legato'):
            with self.subTest(style=style):
                b = self.b
                b.stop()
                b.key_mode(False)
                b.max_voices = 2
                for i, voice in enumerate(('poly',style)):
                    samples.put(b, i, np.full(37, 1000, 'i2'),
                                samples.Pad(mode='one-shot', key_voice=voice, release=0), 100)
                self.choose()
                b.layer_balance = 100
                for k in '123':
                    self.key(k)
                    render(b, 600)
                b.strip_index = grid_keys.control_items(b).index('key_loop')
                self.tap('Up')
                for k in '321':
                    self.assertLessEqual(b.key_group.count, 2)
                    self.assertEqual(next(iter(b.key_group.groups[1].voices))[1], k)
                    self.assertTrue(render(b, 1000)[-100:,0].all())
                    self.key(k, False)
                self.assertFalse(b.voices or b.key_group.down)

    def test_pair_transpose_preserves_the_interval_at_limits_and_undo(self):
        b,c = self.b,self.c
        self.choose()
        for key in ('transpose_a','transpose_b','transpose_both'):
            self.assertIn(key,grid_keys.control_items(b))
        grid_keys.set_strip_value(c,32,key='transpose_a')
        grid_keys.set_strip_value(c,96,key='transpose_b')
        self.assertEqual([p.transpose for p in b.pads[:2]],[-12,12])
        self.key('1')
        self.assertEqual(sorted(v[2] for v in b.voices.values()),[.5,2])
        self.key('1',False)
        b.strip_index = grid_keys.control_items(b).index('transpose_both')
        grid_keys.set_strip_value(c,127)
        self.assertEqual([p.transpose for p in b.pads[:2]],[0,24])
        self.assertIn('+0 / +24',grid_keys.strip_text(c))
        grid_keys.adjust_strip(c,1)
        self.assertEqual([p.transpose for p in b.pads[:2]],[0,24])
        self.assertTrue(b.restore())
        self.assertEqual([p.transpose for p in b.pads[:2]],[-12,12])
        self.key('Key K')
        self.tap('Down')
        self.key('Key K',False)
        self.assertEqual([p.transpose for p in b.pads[:2]],[-24,0])
        b.key_mode(False)
        self.assertFalse('transpose_both' in grid_keys.control_items(b))

    def test_chord_voices_use_the_same_two_names_on_strip_settings_display_and_cc(self):
        import config_schema
        import key_strip
        import panel_strip
        b = self.b
        self.choose()
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Korg'))
        b.chord_strip = True
        b.strip_index = grid_keys.control_items(b).index('chord_mono')
        field = config_schema.FIELDS['chord_mono']
        self.assertEqual(field.choices, (False, True))
        for value, label in ((False,'Poly-chords'), (True,'Mono-chords')):
            self.tap('Up' if value else 'Down')
            self.assertIs(b.chords.settings['chord_mono'], value)
            self.assertEqual(field.label(value), label)
            self.assertEqual(key_strip.display(b, 'chord_mono'), label)
            guide = panel_strip.guide(b, 0, 'chord_mono', 12000)
            self.assertEqual(guide.labels[guide.selected], label)
            self.assertEqual(panel_strip.character_guide(guide, 16).strip(), label)
        self.cc('chord_mono', 127)
        self.assertEqual(b.live_notice, 'Poly-chords')

    def test_chord_controls_follow_preset_and_four_way_navigation(self):
        b,c = self.b,self.c
        self.choose()
        b.strip = ('pan','menu')
        b.strip_index = grid_keys.control_items(b).index('chord_settings')
        self.assertNotIn('chord_enabled', grid_keys.control_items(b))
        grid_keys.set_strip_value(c, 127)
        grid_keys.reset_strip(c)
        self.assertFalse(b.chord_strip)
        self.tap('Up')
        self.assertEqual(grid_keys.control_items(b), ('chord_enabled', 'chord_presets', 'chord_back'))
        self.assertNotIn('chord_preset',grid_keys.control_items(b))
        self.tap('Up')
        self.assertTrue(b.chords.enabled)
        self.assertEqual(grid_keys.strip_key(b),'chord_enabled')
        self.tap('Right')
        self.assertEqual(grid_keys.strip_key(b),'chord_preset')
        self.assertIn('chord_scale',grid_keys.control_items(b))
        self.assertNotIn('chord_shape',grid_keys.control_items(b))
        grid_keys.set_strip_value(c,0)
        self.assertEqual(b.chords.preset,'Keys')
        self.assertNotIn('chord_scale',grid_keys.control_items(b))
        self.assertIn('chord_shape',grid_keys.control_items(b))
        self.key('1')
        self.assertGreater(b.key_group.count,2)
        self.key('1',False)
        self.assertFalse(b.voices)
        for key in grid_keys.control_items(b):
            self.assertTrue(grid_keys.strip_label(key))
            self.assertTrue(grid_keys.strip_group(key))
            if key in b.chords.settings:
                b.strip_index = grid_keys.control_items(b).index(key)
                if key != 'chord_preset':
                    grid_keys.set_strip_value(c,127)
                self.assertTrue(grid_keys.strip_view(c).value)
                if key not in ('chord_enabled','chord_preset'):
                    grid_keys.reset_strip(c)
        b.strip_index = grid_keys.control_items(b).index('chord_enabled')
        grid_keys.reset_strip(c)
        self.assertFalse(b.chords.enabled)
        self.tap('Left')
        self.assertEqual(grid_keys.strip_key(b), 'chord_back')
        self.tap('Up')
        self.assertEqual(grid_keys.strip_key(b), 'chord_settings')
        self.tap('Up')
        self.assertTrue(b.chord_strip)
        b.key_mode(False)
        self.assertFalse(b.chord_strip)
        self.assertEqual(grid_keys.control_items(b),('pan','menu'))

    def test_both_loop_switches_share_one_undo_and_keep_mixed_setting_visible(self):
        b,c = self.b,self.c
        b.pads[1] = replace(b.pads[1], key_loop=False)
        self.choose()
        b.strip_index = grid_keys.control_items(b).index('key_loop')
        self.assertEqual(grid_keys.strip_view(c).value,'A only')
        self.tap('Up')
        self.assertEqual(grid_keys.strip_view(c).value,'On')
        self.assertTrue(b.restore())
        self.assertEqual(grid_keys.strip_view(c).value,'A only')
        self.assertTrue(b.redo())
        self.tap('Down')
        self.assertTrue(all(not p.key_loop for p in b.pads[:2]))
        b.restore()
        self.assertTrue(all(p.key_loop for p in b.pads[:2]))

    def test_select_silently_then_mix_mute_retrigger_and_release(self):
        b = self.b
        self.choose()
        self.assertIn('01+02', b.key_status())
        self.assertEqual(b.trigger_count, 0)
        self.assertFalse(render(b, 127).any())
        self.key('1')
        self.assertEqual(b.trigger_count, 1)
        self.assertEqual(b.key_group.count, 2)
        mixed = render(b, 127)
        self.assertEqual(mixed[-1,0], 900)
        grid_keys.adjust_strip(self.c, 1, key='mute')
        self.assertEqual(render(b, 127)[-1,0], 600)
        self.assertEqual(b.mute, {0})
        grid_keys.adjust_strip(self.c, -1, key='mute')
        self.assertEqual(render(b, 127)[-1,0], 900)
        self.key('1', False)
        self.assertFalse(b.voices or b.key_group.down)
        self.tap('Key K')
        self.assertIsNone(b.chromatic)
        self.assertIsNone(b.layer_slot)

    def test_trim_retriggers_both_held_voices_without_extra_events(self):
        b = self.b
        self.choose()
        self.key('1')
        render(b, 600)
        self.assertTrue(all(v[1] > 0 for v in b.voices.values()))
        self.assertEqual(b.trim(0, 'trim_start', 30, preview=True), '')
        self.assertEqual([v[1] for v in b.voices.values()], [0., 0.])
        self.assertEqual(b.trigger_count, 1)
        self.key('1', False)
        self.assertFalse(b.voices)

    def test_select_empty_repeat_third_and_cross_page(self):
        b = self.b
        b.pad_layout = '3x3'
        self.key('Key K')
        self.tap('4')
        self.key('Key K', False)
        self.assertIsNone(b.chromatic)
        self.key('Key K')
        for k in ('1','1','2','3'):
            self.tap(k)
        self.assertEqual(b.layer_selection, [0,1])
        self.key('Key K', False)
        b.key_octave = 1
        self.key('Key K')
        self.tap('2')
        self.tap('0')
        self.tap('1')
        self.key('Key K', False)
        self.assertEqual((b.key_slot,b.layer_slot), (1,9))
        self.assertFalse(b.voices)
        self.key('Key K')
        self.tap('3')
        self.key('Key K', False)
        self.assertEqual((b.key_slot,b.layer_slot), (2,None))

    def test_one_new_pad_layers_the_current_sound_on_release_and_keeps_octave(self):
        b = self.b
        b.pad_layout = pad_layout.PIANO
        b.select_slot(1)
        self.tap('Key K')
        b.key_octave = 1
        self.key('Key K')
        self.tap('3')
        self.assertIn('02+03', b.layer_notice[1])
        self.assertEqual((b.chromatic, b.layer_slot), (1, None))
        self.key('Key K', False)
        self.assertEqual((b.chromatic, b.layer_slot, b.key_octave), (1, 2, 1))
        self.assertEqual(b.trigger_count, 0)
        self.key('1')
        self.assertEqual({v[0] for v in b.voices.values()}, {1, 2})
        self.assertTrue(render(b, 127).any())
        self.key('1', False)
        self.assertFalse(b.voices or b.key_group.down)

    def test_two_picks_replace_a_single_instrument_and_cancellation_keeps_it(self):
        b = self.b
        b.key_mode(True)
        self.key('Key K')
        self.tap('2')
        b.disconnect('hid')
        self.key('Key K', False)
        self.assertEqual((b.chromatic,b.layer_slot), (0,None))
        for pad in ('4', '1'):
            self.key('Key K')
            self.tap(pad)
            self.key('Key K', False)
            self.assertEqual((b.chromatic,b.layer_slot), (0,None))
        self.key('Key K')
        self.tap('2')
        self.tap('3')
        self.key('Key K', False)
        self.assertEqual((b.chromatic,b.layer_slot), (1,2))

    def test_midi_single_pick_requires_two_voices_and_never_plays_a_pick(self):
        b = self.b
        b.key_mode(True)
        for capacity, expected in ((1,None), (2,1)):
            b.max_voices = capacity
            self.cc('key_mode', 127)
            note(b,b.mapping['play']+1,100)
            note(b,b.mapping['play']+1,0)
            self.cc('key_mode', 0)
            self.assertEqual((b.chromatic,b.layer_slot), (0,expected))
            self.assertEqual(b.trigger_count, 0)

    def test_keyboard_releases_after_disconnection_or_cancelled_selection(self):
        b = self.b
        self.choose()
        self.key('1')
        self.key('2')
        self.assertEqual(len(b.voices), 4)
        self.key('Key K')
        self.tap('3')
        b.disconnect('hid')
        self.assertFalse(b.voices or b.key_group.down or b.layer_selection)
        self.assertEqual((b.key_slot, b.layer_slot), (0,1))
        self.key('Key K', False)
        self.assertEqual((b.key_slot, b.layer_slot), (0,1))

    def test_piano_uses_sample_indices_and_terminal_gate_tap(self):
        b = self.b
        b.pad_layout = pad_layout.PIANO
        b.key_mode(True)
        b.key_octave = 1
        self.choose()
        self.assertTrue(pad_layout.grid(b).pitched)
        self.c.press('1')
        self.assertEqual(len(b.voices), 2)
        self.c.press('1')
        self.assertFalse(b.voices)
        self.assertFalse(b.key_group.down)

    def test_midi_selection_per_pad_pitch_and_source_owned_sustain(self):
        b = self.b
        b.pads[1] = replace(b.pads[1], transpose=12)
        b.pedal_action = 'Sustain'
        self.cc('key_mode', 127)
        for offset in (0,1):
            note(b,b.mapping['play']+offset,100)
            note(b,b.mapping['play']+offset,0)
        self.cc('key_mode',0)
        self.assertEqual(b.trigger_count,0)
        note(b,60,120)
        self.assertEqual([v[2] for v in b.voices.values()], [1.,2.])
        self.cc('pedal',127)
        note(b,60,0)
        self.assertEqual(len(b.voices), 2)
        self.assertFalse(b.key_group.down)
        note(b,60,120,'BLE')
        self.cc('pedal',0)
        self.assertEqual([k[0] for k in b.voices], ['BLE','BLE'])
        b.disconnect('BLE')
        self.assertFalse(b.voices or b.key_group.down or b.deferred_off)

    def test_split_releases_both_voices_after_pad_channel_unlocks(self):
        b = self.b
        b.configure_split(True)
        self.choose()
        note(b,60,110)
        self.key('2')
        self.assertEqual(len(b.voices),4)
        b.midi(SimpleNamespace(type='note_on',channel=9,note=b.mapping['play']+2,velocity=90),'USB')
        self.assertIsNone(b.layer_slot)
        self.assertEqual(len(b.voices),2)
        note(b,60,0)
        self.assertFalse(b.voices or b.key_group.down)

    def test_chord_steals_pairs_and_same_key_retrigger_never_leaves_a_voice(self):
        b = self.b
        for limit in (2,3,4,5,16):
            b.max_voices = limit
            b.set_key_layers(0,1)
            for n in (60,64,67,60,64,68,72,76):
                note(b,n,90)
                self.assertLessEqual(b.key_group.count, limit)
                self.assertEqual({key[2] for key in b.key_group.groups[0].voices},
                                 {key[2] for key in b.key_group.groups[1].voices})
            for n in range(60,77):
                note(b,n,0)
            self.assertFalse(b.voices or b.key_group.down)

    def test_mono_legato_and_poly_have_independent_fallbacks(self):
        b = self.b
        b.pads[1] = replace(b.pads[1], key_voice='legato')
        self.choose()
        note(b,60,90)
        render(b,90)
        note(b,67,90)
        self.assertEqual(len(b.voices),3)
        note(b,67,0)
        self.assertEqual(len(b.voices),2)
        self.assertTrue(all(k[2] == 60 for k in b.voices))
        note(b,60,0)
        self.assertFalse(b.voices or b.key_group.held or b.key_group.down)

    def test_layer_sequencer_overdub_and_undo_both_lanes(self):
        b = self.b
        b.seq.record(True)
        self.choose()
        self.assertFalse(b.seq.notes)
        for n in (60,64):
            note(b,n,100)
        live = render(b,3000)
        for n in (60,64):
            note(b,n,0)
        self.assertFalse(b.seq.pending)
        b.stop()
        b.key_mode(False)
        for i in (0,1):
            notes = b.seq.notes[0,0,i]
            self.assertEqual([n.pitch for n in notes], [0,4])
            self.assertEqual(notes[0].length,notes[1].length)
        b.seq.start()
        np.testing.assert_array_equal(render(b,3000),live)
        b.seq.stop()
        b.seq.undo(b)
        self.assertFalse(b.seq.notes or b.seq.bars[0][0])

    def test_terminal_layer_picker_and_displays(self):
        b = self.b
        self.assertEqual(self.c.press(chr(11)), 'layer')
        with patch('sampi_config.choose',return_value=None):
            self.assertIn('cancelled', sampler_menu.pick_layer(None,b))
        self.assertIsNone(b.key_slot)
        with patch('sampi_config.choose',return_value=0):
            self.assertEqual(sampler_menu.pick_layer(None,b), 'Key Mode 01+02')
        frame = rgb_matrix.snapshot(b,time.monotonic())
        self.assertTrue(frame.is_key_pad(0) and frame.is_key_pad(1))
        self.assertEqual(hardware.character_lines(('',''),frame)[0].count('K'),2)
        self.assertFalse(b.voices)
