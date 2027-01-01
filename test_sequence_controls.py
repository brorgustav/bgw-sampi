"""The same transport and edit history should work from every controller."""
import curses
from dataclasses import replace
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
from sequence_notes import Note, UNITS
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

    def test_clear_selected_pattern_is_one_undoable_change_across_all_pages(self):
        b, q = self.b, self.q
        q.edit = 2
        q.set_length(b, 64)
        notes = (Note(0, 98, 98, 1., UNITS), Note(12, 88, 88, 2., 2*UNITS, 14))
        q.set_hit(b, 2, 0, 0, Hit(88, 75, 12, -30, 3), notes=notes)
        q.set_hit(b, 2, 63, 1, Hit(), notes=notes)
        q.set_hit(b, 0, 2, 0, Hit(76), notes=notes)
        q.set_length(b, 16)  # There is still a hit on the hidden fourth page.
        q.chain = (0, 2)
        q.start()
        q.advance(b)
        def snapshot():
            saved = q.snapshot(b.tempo)
            saved['notes'].sort()  # Chords are addressed by pattern, step and pad.
            return saved
        prior = snapshot()
        version = b.version
        self.assertIn('P3 cleared', sq.perform(b, sq.CLEAR))
        self.assertEqual(b.version, version + 1)
        self.assertFalse(any(q.bars[2]))
        self.assertEqual(q.notes, {(0, 2, 0): notes})
        self.assertEqual((q.chain, q.edit, q.pattern, q.running), ((0, 2), 2, 0, True))
        self.assertEqual(b.lengths[:2], [8, 8])
        self.assertIn('empty', sq.perform(b, sq.CLEAR))
        self.assertEqual(b.version, version + 1)
        self.assertIn('undid clear', sq.perform(b, sq.UNDO))
        self.assertEqual(snapshot(), prior)
        self.assertIn('redid clear', q.redo(b))
        self.assertFalse(any(q.bars[2]))
        self.assertTrue(q.bars[0][2])
        self.assertIn('SQ undid clear', b.latest_edit())
        self.assertEqual(snapshot(), prior)
        b.readonly = True
        self.assertIn('Read-only', sq.perform(b, sq.CLEAR))
        self.assertEqual(snapshot(), prior)

    def test_clear_during_overdub_cancels_rolls_and_pending_notes_but_keeps_clock(self):
        b, q = self.b, self.q
        q.set_hit(b, 0, 0, 0, Hit(ratchets=4))
        q.record(True)
        q.advance(b)
        self.assertTrue(q.rolls and q.voices)
        key = ('pad:a', '1')
        b.pads[1] = replace(b.pads[1], mode='gate')
        q.capture(b, 1, 84, pitch=4, key=key)
        self.assertIn(key, q.pending)
        prior = q.snapshot(b.tempo)
        clock = (q.step, q.left, q.generation, q.elapsed)
        sq.perform(b, sq.CLEAR)
        self.assertFalse(q.notes or q.pending or q.rolls or q.voices or q.monitored)
        self.assertTrue(q.running and q.overdub)
        self.assertEqual((q.step, q.left, q.generation, q.elapsed), clock)
        q.capture(b, 1, 56)
        self.assertIn('undid overdub', sq.perform(b, sq.UNDO))
        self.assertFalse(any(q.bars[0]))
        self.assertIn('undid clear', sq.perform(b, sq.UNDO))
        q.elapsed += 4
        q.release(key)
        self.assertEqual(q.snapshot(b.tempo), prior)

    def test_tempo_chords_distinguish_ordinary_and_sequencer_undo(self):
        b, q, c = self.b, self.q, self.c
        hub = controllers.Hub(c, '', False, [])
        router = Router(hub, {'nav_enabled': True})
        config = controllers.profile('custom', True)
        config['keys'] = {'F1':'Tap tempo', '0':sq.UNDO, '7':'Undo', '8':'Undo latest', '9':sq.CLEAR}
        def send(key, src='pad:a'):
            router.handle((key, config, src), 1)
        def tap(key, src='pad:a'):
            send(key, src)
            send(calculator.KeyUp(key), src)
        q.toggle_hit(b, 2, 0)
        q.toggle_hit(b, 3, 1)
        b.change_level(0, -25)
        send('F1')
        tap('0')  # The old sequencer Undo mapping, even on a menu hold key.
        self.assertFalse(any(q.bars[0]))
        self.assertIn('cleared', c.notice)
        tap('7')
        self.assertTrue(q.bars[0][2] and q.bars[0][3])
        tap('8')
        self.assertTrue(q.bars[0][2])
        self.assertFalse(q.bars[0][3])
        tap('7')
        tap('8')
        self.assertIn('nothing to undo', c.notice)
        self.assertEqual(b.levels[0], 75)
        send(calculator.KeyUp('F1'))
        self.assertFalse(b.tempo_holds or b.taps)
        tap('7')
        self.assertEqual(b.levels[0], 100)
        for i in range(3):
            q.toggle_hit(b, i, 0)
        send('F1')
        tap('0', 'pad:b')  # A second device still performs its ordinary SQ undo.
        self.assertEqual(sum(map(bool, q.bars[0])), 2)
        hub.disconnect('pad:a')
        tap('0')
        self.assertEqual(sum(map(bool, q.bars[0])), 1)
        tap('9')
        self.assertFalse(any(q.bars[0]))
        self.assertEqual(config['keys']['0'], sq.UNDO)

    def test_sequencer_editor_keeps_navigation_when_using_tempo_shortcuts(self):
        b, q, c = self.b, self.q, self.c
        c.press(';')
        q.toggle_hit(b, 1, 0)
        hub = controllers.Hub(c, '', False, [])
        router = Router(hub, {'nav_enabled':True})
        config = controllers.profile('test', True)
        config['keys'] = {'F2':sq.UNDO, 'F3':'Undo', 'F4':'Navigate Down', '+':'Tap tempo'}
        for key in ('F4', calculator.KeyUp('F4'), '+', 'F2', calculator.KeyUp('F2')):
            router.handle((key, config, 'pad:test'), 1)
        self.assertFalse(any(q.bars[0]))
        for key in ('F3', calculator.KeyUp('+'), calculator.KeyUp('F3')):
            router.handle((key, config, 'pad:test'), 2)
        self.assertTrue(q.bars[0][1])
        self.assertFalse(b.taps or b.tempo_holds)
        self.assertEqual((router.owner, c.mode), ('pad:test', 'seq'))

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
        q.step, q.left, q.period = q.lengths[0]-1, 1, 100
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

    def test_clear_key_is_opt_in_learnable_and_never_takes_an_existing_editor_key(self):
        import keypad_config
        initial = preferences.defaults()
        values = initial.copy()
        self.assertEqual(values['seq_key_clear'], 'Off')
        self.assertNotIn('U', schema.editor_field('seq_key_clear', values).choices)
        with self.assertRaises(ValueError):
            schema.set_value(values, 'seq_key_clear', 'U')
        schema.set_value(values, 'seq_key_clear', 'Z')
        self.assertNotIn('Z', schema.editor_field('seq_key_undo', values).choices)
        self.assertEqual(values['seq_key_undo'], 'U')
        changes = schema.pending(initial, values)
        Runtime(self.c, None).apply(changes, values)
        values.update(keypad_config.learned_bindings(values, 'F6', sq.CLEAR))
        preferences.validate(values)
        self.assertEqual(values[calculator.field('F6')], sq.CLEAR)
        self.c.press(';')
        self.q.toggle_hit(self.b, 0, 0)
        self.c.press('z')
        self.assertFalse(any(self.q.bars[0]))
        self.c.press('u')
        self.assertTrue(self.q.bars[0][0])

    def test_headless_steps_accept_tempo_chords_from_menu_owner(self):
        from panel_tools import Tools
        panel = fixture()
        self.addCleanup(panel.close)
        b = panel.b
        c = panel.controls = Controls(b, panel.gain, True)
        hub = controllers.Hub(c, '', False, [])
        router = Router(hub, {'nav_enabled':True}, headless=True)
        config = controllers.profile('test', True)
        config['keys'] = {'F2':sq.UNDO, 'F3':'Undo', 'F4':'Navigate Down', '+':'Tap tempo'}
        panel.enter()
        panel.open_tool(Tools(b, 'steps'))
        b.seq.toggle_hit(b, 3, 0)
        for key in ('F4', calculator.KeyUp('F4'), '+', 'F2', calculator.KeyUp('F2')):
            router.handle((key, config, 'pad:test'), 1)
        self.assertFalse(any(b.seq.bars[0]))
        self.assertIn('cleared', panel.display[0])
        for key in ('F3', calculator.KeyUp('+'), calculator.KeyUp('F3')):
            router.handle((key, config, 'pad:test'), 2)
        self.assertTrue(b.seq.bars[0][3])
        self.assertIn('undid clear', panel.display[0])
        self.assertEqual((router.owner, panel.tool.kind), ('pad:test', 'steps'))
        self.assertFalse(b.taps or b.tempo_holds)

    def test_hardware_keypad_mapping_works_in_editor_and_grid(self):
        c = self.c
        c.calculator = True
        hub = controllers.Hub(c, '', False, [])
        router = Router(hub, {'nav_enabled': True})
        config = controllers.profile('/dev/input/by-id/usb-Pad-event-kbd', True)
        config['keys'] = {'1':'Page pad 1', **dict(zip('4567', sq.ACTIONS))}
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
