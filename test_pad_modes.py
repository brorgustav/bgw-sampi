"""Compatibility between two numbered Key Mode pads and opt-in per-pad A/B."""
import curses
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
import config_schema
import grid_keys
import hardware_setup
from input_router import Inputs
import input_view
import keypad_config
import live_menu
import midi_transport
import panel_tools
import panel_view
import physical_controls
import preferences
from preset_menu import SlotPresets
from runtime_config import Runtime
from sample_menu import LayerPicker
from samples import Pad, put
from sequence_notes import Note
from sequencer import Hit
import slot_presets
from sound_layers import B_OFFSET as B, PAD_ACTIONS
import storage
from terminal_ui import Controls
from test_sequence_notes import note, render
from test_standalone import fixture


class PadModes(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio_settings, 'ROOT', root))
        self.path = root / '002 Instrument.zip'
        self.pad = Pad(name='Left', mode='gate', pan=-100, attack=0, release=0)
        self.other = Pad(name='Right', mode='gate', pan=100, attack=0, release=0)

    def native(self):
        b = Bank(8000, 64, 8000, pad_ab=True)
        b.ensure_b()
        put(b, 0, np.full(2000, 700, 'i2'), self.pad, 100)
        put(b, B, np.full(1400, 1500, 'i2'), self.other, 80)
        put(b, 2, np.full(1600, 900, 'i2'), self.other, 100)
        b.pad_balances[0] = 100
        b.seq.bars[0][0][0] = Hit(115,100,3)
        b.seq.notes[0,0,0] = (Note(1,115,100,1.1,100,4,0.87),)
        b.set_key_layers(0)
        storage.save(b, 8000, self.path)
        return b

    def test_existing_pair_sounds_like_one_pad_then_two_numbered_pads(self):
        self.native()
        b = Bank(8000, 64, 8000)
        storage.load(b, 8000, self.path)
        self.assertFalse(b.has_b)
        self.assertEqual(len(b.lengths), b.slot_count)
        self.assertEqual(b.audio.shape[0], b.slot_count)
        self.assertIsNone(b.layer_slot)
        self.assertEqual(b.chromatic, 0)
        note(b, 60, 127)
        self.assertEqual(tuple(render(b, 64, 2)[-1]), (700, 0))
        note(b, 60, 0)
        b.key_mode_button('hold', True)
        b.trigger(2)
        b.key_mode_button('hold', False)
        self.assertEqual(b.key_pad_label(), '01+03')
        note(b, 60, 127)
        self.assertEqual(tuple(render(b, 64, 2)[-1]), (700, 900))
        note(b, 60, 0)
        self.assertFalse(render(b, 64, 2).any())
        self.assertTrue({'layer_balance','transpose_a','transpose_b','transpose_both'}
                        <= set(grid_keys.control_items(b)))
        b.layer_balance = 32.7
        storage.save(b, 8000, self.path)
        restored = Bank(8000, 64, 8000)
        storage.load(restored, 8000, self.path)
        self.assertEqual((restored.chromatic, restored.layer_slot, restored.layer_balance), (0, 2, 32.7))
        restored.key_mode(False)
        restored.trigger(0)
        self.assertEqual(tuple(render(restored, 64, 2)[-1]), (700, 0))
        # A future opt-in must not play three sounds on a Key Mode hit.
        pair = Bank(8000, 64, 8000, pad_ab=True)
        storage.load(pair, 8000, self.path)
        self.assertEqual((pair.chromatic, pair.layer_slot, pair.layer_balance), (0, B, 100))
        storage.save(pair, 8000, self.path)
        storage.load(restored, 8000, self.path)
        self.assertEqual((restored.chromatic, restored.layer_slot, restored.layer_balance), (0, 2, 32.7))
        pair.key_mode(False)
        storage.save(pair, 8000, self.path)
        storage.load(restored, 8000, self.path)
        self.assertIsNone(restored.chromatic)

    def test_autosave_retains_unedited_wav_metadata_and_recorded_pitch_across_rates(self):
        source = self.native()
        def parked():
            with ZipFile(self.path) as z:
                entry = z.getinfo(storage.b_name(0))
                return z.read(entry), entry.comment, entry.extra
        before = parked()
        self.assertTrue(all(before))
        b = Bank(16000, 64, 16000, trim_db=0, preroll_ms=0)
        storage.load(b, 16000, self.path)
        b.key_mode(False)
        b.record(0)
        self.assertEqual(b.target, 0)
        b.capture(np.full(1024, 600, 'i2'), 1)
        b.release('manual')
        storage.Autosave(b, 16000, self.path).flush(checkpoint=True)
        self.assertEqual(b.save_error, '')
        self.assertEqual(b.version, b.saved_version)
        self.assertEqual(parked(), before)
        b = Bank(8000, 64, 8000, pad_ab=True)
        storage.load(b, 8000, self.path)
        self.assertEqual((b.lengths[0], b.lengths[B]), (512, 1400))
        np.testing.assert_array_equal(b.audio[B, :1400], source.audio[B, :1400])
        self.assertEqual((b.levels[B], b.pads[B], b.pad_balances[0]), (80, self.other, 100))
        self.assertEqual(b.seq.notes, source.seq.notes)

    def test_b_only_pad_does_not_lock_keys_or_follow_a_project_switch(self):
        b = Bank(8000, 64, 8000, pad_ab=True)
        b.pad_layout = 'Piano'
        b.ensure_b()
        put(b, B+18, np.full(1000, 1100, 'i2'), self.other, 100)
        b.set_key_layers(18)
        storage.save(b, 8000, self.path)
        with self.assertRaisesRegex(ValueError, 'Empty project'):
            panel_tools.bank_preview(self.path, 8000)
        np.testing.assert_array_equal(panel_tools.bank_preview(self.path, 8000, pad_ab=True),
                                      b.audio[B+18, :1000])
        other = self.path.parent/'001 Empty.zip'
        plain = Bank(8000, 64, 8000)
        storage.save(plain, 8000, other)
        plain.project = other
        path, prepared = midi_transport.prepare((1, plain.version, other), 'Numbered', 8000,
                                                8000, 64, plain.pad_ab)
        storage.install_bank(plain, 8000, path, prepared, plain.version)
        self.assertIsNone(plain.chromatic)
        self.assertFalse(plain.pad_ready(18))
        self.assertEqual(plain.selected, 18)
        self.assertIn('B saved', live_menu.hint(plain, 'Pad'))
        storage.save(plain, 8000, path)
        storage.load(b, 8000, path)
        self.assertEqual((b.slot_count, b.lengths[B+18]), (19, 1000))
        self.assertEqual(b.chromatic, 18)
        storage.switch(plain, 8000, other)
        self.assertFalse(plain.parked_b)
        storage.save(plain, 8000, other)
        with ZipFile(other) as z:
            self.assertNotIn(storage.b_name(18), z.namelist())

    def test_pair_preset_loads_on_two_distinct_pads(self):
        original = self.native()
        slot_presets.save(original, 0, 'Duo', second=B)
        b = Bank(8000, 64, 8000)
        actions = tuple(item.label for item in SlotPresets(b, 0).actions('Duo'))
        self.assertNotIn('Load A+B here', actions)
        self.assertTrue(any(label.startswith('Load layers') for label in actions))
        with self.assertRaisesRegex(ValueError, 'different pads'):
            slot_presets.load(b, 0, 'Duo', second=B)
        self.assertFalse(any(b.lengths))
        slot_presets.load(b, 0, 'Duo', second=3)
        self.assertEqual((b.chromatic, b.layer_slot, b.layer_balance), (0, 3, 100))
        self.assertEqual((b.pads[0].name, b.pads[3].name), ('Left', 'Right'))
        self.assertTrue(any(item.label == 'Save both layers' for item in SlotPresets(b, 0).rows()))

    def test_inactive_controls_do_not_intercept_keys_or_change_recording_target(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        c = p.controls = Controls(b, p.gain, True)
        c.keymap = dict(c.keymap, **{'Key A':'Layer A', 'Key B':'Layer B', 'Key C':'Copy both'})
        for key in ('Key A','Key B','Key C'):
            c.physical_key = key
            c.pad(key)
        c.physical_key = None
        for action in ('layer_a','layer_b'):
            b.midi(SimpleNamespace(type='control_change', channel=0,
                                   control=b.mapping[action], value=127), 'USB')
        for action in ('Layer B', 'Edit A+B', 'Copy both'):
            p.action(action)
        self.assertFalse(b.has_b or b.layer_holds or b.layers_linked or b.clipboard_holds)
        self.assertIsNone(b.pair_clipboard)
        self.assertEqual(b.edit_slot, 0)
        with self.assertRaisesRegex(ValueError, 'off'):
            b.ensure_b()
        b.record_button.press(b, 'mic', False)
        b.trigger(3)
        self.assertEqual(b.target, 3)

    def test_main_menus_and_strip_offer_two_pad_workflow(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        c = p.controls = Controls(b, p.gain)
        p.enter()
        p.group = live_menu.ROOT.index('Pad')
        p.navigate('B')
        p.poll()
        self.assertEqual(p.detail[0], 'Pad 01')
        self.assertNotIn('Layers', p.groups['Pad'])
        self.assertFalse(PAD_ACTIONS.intersection(p.pad_items()))
        p.row = p.groups['Pad'].index('Pad tools')
        p.navigate('B')
        self.assertIn('edit_history', p.groups['Pad'])
        p.row = p.groups['Pad'].index('Copy / paste')
        p.navigate('B')
        self.assertEqual(p.groups['Pad'], ('copy', 'paste', 'paste_audio'))
        p.navigate('A')
        self.assertEqual(p.key, 'Copy / paste')
        p.navigate('A')
        p.row = p.groups['Pad'].index('Key Mode')
        p.navigate('B')
        p.row = p.groups['Pad'].index('pair_pads')
        self.assertEqual(p.title(p.key), 'Layer two pads')
        p.navigate('B')
        self.assertEqual(p.tool.screen()[0], 'Layer with 01')
        self.assertTrue(p.tool.screen()[1][0].startswith('02  '))
        p.navigate('A')
        self.assertIsNone(b.chromatic)
        self.assertEqual(p.key, 'pair_pads')
        p.navigate('B')
        p.navigate('Y')
        p.navigate('Y')
        p.navigate('B')
        self.assertFalse(p.open)
        self.assertEqual((b.chromatic, b.layer_slot), (0, 3))
        c.menu.choose(c, live_menu.ROOT.index('Pad'))
        self.assertNotIn(('Layers','Layers'), c.menu.entries())
        c.menu.row = c.menu.entries().index(('Key Mode', 'Key Mode'))
        c.press(curses.KEY_RIGHT)
        c.menu.row = c.menu.entries().index(('Layer two pads', chr(11)))
        self.assertEqual(c.press(chr(10)), 'layer')
        b.strip_index = grid_keys.control_items(b).index('layer_balance')
        rows = []
        self.assertTrue(input_view.layer_overview(c, lambda *row: rows.append(row), 0, 72, b.sample_rate))
        self.assertEqual([row[2] for row in rows if row[0] and not row[1]], ['01', '04'])
        p.show_strip()
        p.poll()
        view = panel_view.snapshot(p, time.monotonic())
        self.assertEqual(view.strip.target, 'Sample #1+#4')
        self.assertEqual(view.strip.value, '50:50')

    def test_inactive_gpio_controls_reserve_no_pins(self):
        values = dict(preferences.defaults(), layer_a_pin=17, layer_b_pin=27,
                      footswitch=4, foot_action='Layer A', led1=22, led1_role='Layer B')
        self.assertFalse(physical_controls.enabled(values))
        self.assertNotIn('gpio', hardware_setup.requested(values))
        physical_controls.validate(values, gpio=(17, 27, 4, 22))
        enabled = dict(values, pad_ab=True)
        self.assertTrue(physical_controls.enabled(enabled))
        self.assertIn('gpio', hardware_setup.requested(enabled, values))
        with self.assertRaisesRegex(ValueError, 'BCM 17'):
            physical_controls.validate(enabled, gpio=(17,))
        page = config_schema.path_for('layer_b_pin')[1]
        self.assertNotIn('layer_b_pin', page.visible(values))
        self.assertIn('layer_b_pin', page.visible(enabled))

    def test_picker_does_not_apply_to_a_different_project(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        picker = LayerPicker(b)
        storage.save(b, b.sample_rate, self.path)
        storage.switch(b, b.sample_rate, self.path)
        self.assertIn('Project changed', picker.apply(0))
        self.assertIsNone(b.chromatic)
        b.select_slot(9)
        with self.assertRaisesRegex(ValueError, 'two sounds'):
            LayerPicker(b)

    def test_capture_display_only_names_a_destination_after_a_pad_press(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        b.inputs = Inputs(b, 128, 'Mic', None, None)
        c = p.controls = Controls(b, p.gain)
        c.press('r')
        p.poll()
        armed = panel_view.snapshot(p, time.monotonic()).capture
        self.assertEqual((armed.target, armed.action), ('', 'Choose a pad'))
        c.press('7')
        p.poll()
        self.assertEqual(panel_view.snapshot(p, time.monotonic()).capture.target, 'Pad 07')
        c.press('r')

    def test_preference_and_inactive_assignments_survive_a_round_trip(self):
        values = preferences.defaults()
        field = calculator.field('Key A')
        self.assertFalse(values['pad_ab'])
        self.assertEqual(config_schema.scope('pad_ab', values, values, True), 'Restart')
        self.assertNotIn('Layer B', keypad_config.learn_actions(values))
        saved = dict(values, pad_ab=True, layer_a_pin=17, **{field:'Layer A'})
        preferences.save(saved, values)
        enabled = preferences.load()
        self.assertIn('Layer B', keypad_config.learn_actions(enabled))
        p = fixture()
        self.addCleanup(p.close)
        runtime = Runtime(Controls(p.b, p.gain), p.monitor)
        self.assertFalse(runtime.snapshot(enabled)['pad_ab'])
        self.assertEqual(runtime.restart_keys(['pad_ab'], enabled), {'pad_ab'})
        preferences.save(dict(enabled, pad_ab=False), enabled)
        disabled = preferences.load()
        self.assertFalse(disabled['pad_ab'])
        self.assertEqual((disabled[field], disabled['layer_a_pin']), ('Layer A', 17))
        self.assertIn('Layer A', config_schema.editor_field(field, disabled).choices)
        self.assertNotIn('Layer B', config_schema.editor_field(field, disabled).choices)
        self.assertFalse(config_schema.visible('midi_layer_b', disabled))
        self.assertEqual(len(keypad_config.learn_rows(disabled)), len(keypad_config.learn_actions(disabled)))
