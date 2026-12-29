"""The same transport and edit history should work from every controller."""
import curses
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import audio_settings
from bank import Bank
import calculator
import config_schema as schema
import controllers
import grid_keys
import midi_settings
from pad_navigation import Router
import preferences
from runtime_config import Runtime
import sequence_controls as sq
from sequencer import Hit
import storage
from terminal_ui import Controls
from test_standalone import fixture


class SequencerControls(unittest.TestCase):
    def setUp(self):
        self.b = b = Bank(1024, 64, 800)
        for i in range(2):
            b.audio[i, :8] = 100
            b.lengths[i] = b.positions[i] = 8
        self.q = b.seq
        self.c = Controls(b, SimpleNamespace(level=60))

    def cc(self, key, value=127, source='USB', ch=0, profile=None):
        mapping = (profile or {}).get('mapping') or self.b.mapping
        self.b.midi(SimpleNamespace(type='control_change', channel=ch, control=mapping[key],
                                    value=value), source, profile)

    def test_transport_edges_and_value_mode(self):
        b, q = self.b, self.q
        self.assertEqual([b.mapping[k] for k in ('seq_play', 'seq_record', 'seq_undo')], [96, 97, 24])
        self.cc('seq_record', 2)
        self.cc('seq_record', 125)
        self.cc('seq_record', 1)
        self.assertTrue(q.running and q.overdub)
        self.assertFalse(b.recording or b.record_button.source or b.pedal)
        self.cc('seq_record', 2)
        self.assertTrue(q.running and not q.overdub)
        self.cc('seq_play')
        self.assertFalse(q.running or q.overdub)
        b.cc_mode = 'value'
        self.cc('seq_play')
        generation = q.generation
        self.cc('seq_play', 2)
        self.cc('seq_record')
        self.assertEqual(q.generation, generation)
        self.assertTrue(q.overdub)
        self.cc('seq_record', 0)
        self.assertFalse(q.overdub)
        self.assertTrue(q.running)
        self.cc('seq_play', 1)
        self.assertFalse(q.running)

    def test_pass_restores_hits_across_patterns_without_stopping_or_rewinding(self):
        b, q = self.b, self.q
        old = q.bars[0][0][0] = Hit(15, 44, -7, 42)
        q.chain = (0, 1)
        self.cc('seq_record')
        b.trigger(0, 32)
        b.trigger(0, 67)
        q.step, q.left, q.period = 15, 1, 100
        b.trigger(1, 55)
        self.assertEqual(q.bars[1][0][1].velocity, 55)
        before = (q.generation, q.step, q.left, q.link)
        self.cc('seq_undo')
        self.assertEqual(q.bars[0][0], {0: old})
        self.assertEqual(q.bars[1][0], {})
        self.assertEqual((q.generation, q.step, q.left, q.link), before)
        self.assertTrue(q.running and q.overdub)
        b.trigger(1, 35)
        self.cc('seq_undo', 88)
        self.assertIn(1, q.bars[1][0])
        self.cc('seq_undo', 0)
        self.cc('seq_undo', 2)
        self.assertFalse(q.bars[1][0])
        self.assertIsNone(b.previous)

    def test_end_record_and_transport_split_takes(self):
        b, q = self.b, self.q
        for velocity in (35, 91):
            sq.perform(b, sq.RECORD)
            b.trigger(0, velocity)
            sq.perform(b, sq.RECORD if velocity == 35 else sq.PLAY)
        self.assertFalse(q.running or q.overdub)
        self.assertEqual(q.bars[0][0][0], Hit(91))
        sq.perform(b, sq.UNDO)
        self.assertEqual(q.bars[0][0][0], Hit(35))
        sq.perform(b, sq.UNDO)
        self.assertFalse(q.bars[0][0])
        before = b.version
        self.assertIn('nothing', sq.perform(b, sq.UNDO))
        self.assertEqual(b.version, before)

    def test_manual_edit_undo_and_independent_sample_undo(self):
        b, q, c = self.b, self.q, self.c
        self.assertTrue(b.edit(0, 'reverse'))
        previous = b.previous
        for key in ';\nPvBAS':
            c.press(key)
        self.assertEqual((q.chain, q.swing), ((0,), 5))
        self.assertEqual(q.bars[0][0][0], Hit(122, 100, 1, 10))
        for key in 'uUu':
            c.press(key)
        self.assertEqual((q.chain, q.swing), ((), 0))
        self.assertEqual(q.bars[0][0][0], Hit(122, 100, 1))
        self.assertIs(b.previous, previous)
        c.press('\n')
        self.assertFalse(q.bars[0][0])
        c.press('U')
        self.assertEqual(q.bars[0][0][0], Hit(122, 100, 1))
        c.press(';')
        c.press('u')
        self.assertIsNone(b.previous)
        self.assertEqual(q.bars[0][0][0], Hit(122, 100, 1))

    def test_undo_is_one_action_per_press_in_both_modes(self):
        b, q = self.b, self.q
        for mode in ('toggle', 'value'):
            b.cc_mode = mode
            for i in range(3):
                q.toggle_hit(b, i, 0)
            for value in (0, 1, 2, 127, 2):
                self.cc('seq_undo', value)
            self.assertEqual(sum(map(bool, q.bars[0])), 2)
            self.cc('seq_undo', source='BLE')
            self.assertEqual(sum(map(bool, q.bars[0])), 1)
            b.disconnect('USB')
            self.cc('seq_undo')
            self.assertFalse(any(q.bars[0]))
            b.disconnect('BLE')

    def test_editor_function_keys_and_read_only(self):
        b, q, c = self.b, self.q, self.c
        for key in (';', 'r', curses.KEY_F1, curses.KEY_F2, 'R'):
            c.press(key)
        self.assertEqual(c.mode, 'seq')
        self.assertEqual(set(q.bars[0][0]), {0, 1})
        self.assertTrue(q.running and not q.overdub)
        b.readonly = True
        before = b.version
        for key in ('u', 'r', '\n'):
            c.press(key)
        self.cc('seq_undo')
        self.cc('seq_record')
        self.cc('swing')
        self.assertFalse(q.overdub)
        self.assertEqual(b.version, before)
        c.press(' ')
        self.assertFalse(q.running)
        b.readonly = False
        c.press('U')
        self.assertEqual(q.bars[0][0], {})

    def test_learning_and_device_profiles_use_free_cc_on_upgrade(self):
        mapping = dict(self.b.mapping, sync=24)
        del mapping['seq_undo']
        upgraded = midi_settings.upgrade(mapping)
        self.assertEqual(upgraded['sync'], 24)
        self.assertNotEqual(upgraded['seq_undo'], 24)
        self.assertEqual(len(set(upgraded[k] for k in midi_settings.CC_KEYS)), len(midi_settings.CC_KEYS))
        profile = dict(alias='Kit', channel=2, role='Controls only', mapping=upgraded)
        self.b.device_maps = True
        self.q.toggle_hit(self.b, 0, 0)
        with midi_settings.Editor(self.b) as editor:
            editor.arm('seq_undo')
            self.cc('seq_undo', ch=1, profile=profile)
            self.assertEqual(editor.take(), ('seq_undo', upgraded['seq_undo']))
            self.assertEqual(editor.activity(self.b.mapping)[0], 'seq_undo')
        self.cc('seq_undo', profile=profile)
        self.assertTrue(self.q.bars[0][0])
        self.cc('seq_undo', ch=1, profile=profile)
        self.assertFalse(self.q.bars[0][0])

    def test_editor_remap_live_help_and_grid_are_independent(self):
        c, b = self.c, self.b
        initial = preferences.defaults()
        values = initial.copy()
        schema.set_value(values, 'seq_key_record', 'U')
        self.assertEqual(values['seq_key_undo'], 'R')
        schema.set_value(values, 'seq_key_play', '1')
        schema.set_value(values, 'letter_f', sq.RECORD)
        schema.set_value(values, 'grid_4', sq.UNDO)
        # Model accepting the MIDI Learn swap with BGW's mono button.
        schema.set_value(values, 'midi_chord_mono', values['midi_seq_undo'])
        schema.set_value(values, 'midi_seq_undo', 47)
        changes = schema.pending(initial, values)
        self.assertLessEqual(set(changes), schema.LIVE)
        with TemporaryDirectory() as root, patch.object(audio_settings, 'ROOT', Path(root)):
            preferences.save(values, initial)
            self.assertEqual(preferences.read_all(), values)
        with self.assertRaises(ValueError):
            preferences.validate(dict(values, seq_key_click='U'))
        Runtime(c, None).apply(changes, values)
        c.press('F')
        c.press('1')
        self.assertTrue(self.q.overdub)
        c.press('4')
        self.assertFalse(self.q.bars[0][0])
        c.press(';')
        c.press('u')
        self.assertFalse(self.q.overdub)
        c.press('1')
        self.assertFalse(self.q.running)
        c.press('h')
        rows = []
        grid_keys.draw_help(c, lambda y,x,s,*a: rows.append(s), 32, 90)
        self.assertTrue(any(line.startswith('R ') and 'CC47' in line for line in rows))
        self.assertTrue(any(line.startswith('U ') and 'CC97' in line for line in rows))

    def test_hardware_keypad_mapping_works_in_editor_and_grid(self):
        c = self.c
        c.calculator = True
        hub = controllers.Hub(c, '', False, [])
        router = Router(hub, {'nav_enabled': True})
        config = controllers.profile('/dev/input/by-id/usb-Pad-event-kbd', True)
        config['keys'] = dict(zip('4567', sq.ACTIONS))
        for key in ('5', '1', '5', '7'):
            router.handle((key, config, 'pad:test'), 1)
            router.handle((calculator.KeyUp(key), config, 'pad:test'), 1.1)
        self.assertTrue(self.q.running and self.q.metronome and not self.q.overdub)
        self.assertTrue(self.q.bars[0][0])
        c.press(';')
        for key in ('6','4'):
            router.handle((key, config, 'pad:test'), 2)
        self.assertEqual(c.mode, 'seq')
        self.assertFalse(self.q.running or self.q.bars[0][0] or self.b.record_button.source)

    def test_panel_actions_and_saved_legacy_transport(self):
        p = fixture()
        self.addCleanup(p.close)
        old = {'foot_action':'Sequencer', 'hat_AX':'Sequencer'}
        preferences.upgrade_pad_actions(old)
        self.assertEqual(old, {'foot_action':sq.PLAY, 'hat_AX':sq.PLAY})
        for action in sq.ACTIONS:
            preferences.validate(dict(preferences.defaults(), hat_AX=action, foot_action=action))
        p.action(sq.RECORD)
        p.b.trigger(0)
        self.assertTrue(p.b.seq.overdub and p.b.seq.bars[0][0])
        p.action(sq.UNDO)
        self.assertFalse(p.b.seq.bars[0][0])
        p.action(sq.PLAY)
        self.assertFalse(p.b.seq.running)

    def test_swing_sweep_and_history_are_bounded_and_session_only(self):
        q, b = self.q, self.b
        for _ in range(35):
            q.toggle_hit(b, 0, 0)
        self.assertEqual(len(q._undo), 32)
        self.cc('swing', 24)
        self.cc('swing', 75)
        self.cc('swing', 127)
        sq.perform(b, sq.UNDO)
        self.assertEqual(q.swing, 0)
        with TemporaryDirectory() as root:
            path = Path(root) / 'bank.zip'
            storage.save(b, 800, path)
            storage.load(b, 800, path)
        self.assertTrue(b.seq.bars[0][0])
        self.assertIn('nothing', sq.perform(b, sq.UNDO))
