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
