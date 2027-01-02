"""Keyboard setup uses the same draft on the four-button panel and terminal."""
import curses
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock, patch

import audio_settings
import calculator
import config_schema
import controllers
import keypad_config
import keyboard_maps as maps
import keyboard_setup
import local_hid
import panel_forms
import preferences
import sampi_config
import sound_layers


def keyboard(uniq='SN-A', phys='usb-bus-1/input0', bus=3):
    return maps.identify(NS(info=NS(bustype=bus, vendor=1, product=2),
                            name='Player\n keyboard', uniq=uniq, phys=phys))


class KeyboardSetup(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio_settings, 'ROOT', root))
        self.values = preferences.defaults()
        self.board = keyboard()
        self.form = panel_forms.Form()
        self.save = MagicMock()
        self.wizard = keyboard_setup.Wizard(self.form, self.values, self.save)

    def select(self, *labels):
        for label in labels:
            page = self.form.page
            page.index = [row.label for row in page.items].index(label)
            self.form.key('B')

    def test_device_ids_follow_serial_or_bluetooth_and_split_ports_without_serial(self):
        self.assertEqual(self.board, keyboard(phys='usb-bus-9/input1'))
        self.assertNotEqual(self.board, keyboard(uniq='SN-B'))
        self.assertNotIn('SN-A', self.board.id)
        self.assertEqual(self.board.name, 'Player keyboard')
        self.assertEqual(keyboard(''), keyboard('000', 'usb-bus-1/input1'))
        self.assertNotEqual(keyboard(''), keyboard('', 'usb-bus-2/input0'))
        self.assertIsNone(keyboard('', ''))
        self.assertIsNone(keyboard('', 'bluetooth', 5))
        bt = keyboard('aa:bb:cc:dd:ee:ff', '', 5)
        self.assertEqual(bt, keyboard('AA:BB:CC:DD:EE:FF', 'another path', 5))
        self.assertNotEqual(bt, keyboard('aa:bb:cc:dd:ee:01', '', 5))

    def test_every_enabled_action_is_reachable_once(self):
        for enabled in (False, True):
            self.values['pad_ab'] = enabled
            actions = [a for _, options in keyboard_setup.groups(self.values) for a in options]
            self.assertCountEqual([*actions, 'Disabled'],
                                  sound_layers.available_actions(calculator.ACTIONS, self.values))

    def test_quick_setup_piano_then_custom_controls_with_one_apply(self):
        self.values.update(pad_layout='Piano', piano_start=57)
        self.form = panel_forms.Form()
        self.wizard = keyboard_setup.Wizard(self.form, self.values, self.save)
        self.select('Quick setup', '[ ] Four arrows', 'More actions', 'Play & record  0/9',
                    '[ ] Record / finish', '[ ] Key Mode', 'Back', 'Back', 'Start 25 keys')
        self.assertEqual(self.form.screen()[1][0], 'Play slot 1 A3')
        expected = [f'Play slot {n}' for n in range(1,20)]
        expected.extend([*calculator.NAVIGATE, 'Record / finish', 'Key Mode'])
        keys = [f'Key {ch}' for ch in 'ABCDEFGHIJKLMNOPQRSTUVWXY']
        for n, (key, action) in enumerate(zip(keys, expected), 1):
            self.assertEqual(self.form.kind, 'learn_key')
            self.assertEqual(self.form.page.title, f'Key {n}/25')
            self.assertTrue(self.form.screen()[1][0].startswith(action))
            self.wizard.press(key, self.board)
        self.assertEqual(self.form.kind, 'fields')
        self.assertEqual(self.form.page.items[self.form.page.index].label, 'Apply 25 changes')
        self.assertFalse(self.values['keyboard_maps'])
        self.save.assert_not_called()
        self.form.key('B')
        self.save.assert_called_once_with()
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys'], dict(zip(keys, expected)))

    def test_extended_piano_device_map_learns_and_plays_every_slot(self):
        from bank import Bank
        from terminal_ui import Controls
        from test_sequence_notes import render
        from samples import Pad
        self.values.update(pad_layout='Piano', pad_slots=37, piano_start=57)
        self.form = panel_forms.Form()
        self.wizard = keyboard_setup.Wizard(self.form, self.values, self.save)
        self.select('Quick setup', 'Start 37 keys')
        keys = [f'Key {ch}' for ch in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'] + [
            f'Row {n}' for n in range(10)] + ['Space']
        for i, key in enumerate(keys):
            self.assertEqual(self.form.page.title, f'Key {i+1}/37')
            if i == 36:
                self.assertEqual(self.form.screen()[1][0], 'Play slot 37 A6')
            self.wizard.press(key, self.board)
        self.select('Apply 37 changes')
        self.save.assert_called_once_with()
        preferences.save(self.values, preferences.defaults())
        values = preferences.load()
        device = controllers.profile('usb', True)
        device['keys'] = values['keyboard_maps'][self.board.id]['keys']
        b = Bank(128, 16)
        b.pad_slots, b.pad_layout, b.piano_start = (values[k] for k in ('pad_slots','pad_layout','piano_start'))
        hub = controllers.Hub(Controls(b, None), '', False, [])
        self.addCleanup(hub.close)
        for i, key in enumerate(keys):
            b.pads[i] = Pad(mode='gate')
            b.lengths[i] = b.positions[i] = 128
            b.audio[i, :] = 1000+i
            hub.dispatch((key, device, 'pad:usb'))
            self.assertEqual(b.control_slot, i)
            self.assertTrue(render(b, 8).any())
            hub.dispatch((calculator.KeyUp(key), device, 'pad:usb'))
            self.assertFalse(render(b, 8).any())
        b.select_slot(0)
        b.key_mode(True)
        hub.dispatch(('Space', device, 'pad:usb'))
        self.assertEqual(b.key_note, 'A6')
        self.assertTrue(render(b, 8).any())
        hub.dispatch((calculator.KeyUp('Space'), device, 'pad:usb'))
        self.assertFalse(render(b, 8).any())

    def test_smaller_keyboard_maps_its_own_range_in_a_large_project(self):
        bank = NS(slot_count=37)
        self.form = panel_forms.Form()
        self.wizard = keyboard_setup.Wizard(self.form, self.values, self.save, bank)
        self.select('Quick setup', 'Pad layout  3x3', 'Piano', 'More actions', 'Page pads  0/37',
                    '[ ] Page pad 37')
        self.select('Back', 'Back', 'Sample slots  Auto', '25', 'More actions')
        self.assertIn('Page pads  0/25', [r.label for r in self.form.page.items])
        self.select('Back', 'Start 25 keys')
        self.assertEqual(self.wizard.actions[-1], 'Play slot 25')
        self.assertEqual(bank.slot_count, 37)
        self.assertEqual(len(keypad_config.SlotLearner(self.values, bank).keys), 37)
        self.assertEqual(len(keypad_config.SlotLearner(self.values | {'pad_slots': 25}, bank).keys), 25)

    def test_device_action_moves_only_on_target_and_undo_restores_both_keys(self):
        primary = {'Key P':'Loop', 'Key Z':'Navigate Left', 'Row 1':'Play slot 1'}
        other = keyboard('other')
        for board in (self.board, other):
            self.values['keyboard_maps'][board.id] = dict(name=board.name, keys=primary.copy())
        before = deepcopy(self.values)
        self.select('Map by action', 'Navigation', 'Navigate Left')
        self.wizard.press('Key P', self.board)
        self.assertEqual(self.values, before)
        self.select('Review changes')
        self.assertEqual(self.form.screen()[1], ('Key P  Navigate Left','Key Z  Unassigned','Back'))
        self.assertEqual(self.form.screen()[3], 'Was Loop')
        self.select('Back', 'Undo last edit')
        self.assertEqual(self.wizard.draft.keys, primary)
        self.select('Map by action', 'Navigation', 'Navigate Left')
        self.wizard.press('Key Q', other)
        self.assertEqual(self.form.kind, 'learn_key')
        self.wizard.press('Key P', self.board)
        self.select('Apply 2 changes')
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys'],
                         {'Key P':'Navigate Left', 'Row 1':'Play slot 1'})
        self.assertEqual(self.values['keyboard_maps'][other.id]['keys'], primary)
        self.assertEqual(self.values[calculator.field('Left')], 'Navigate Left')
        self.save.assert_called_once_with()

    def test_quick_setup_moves_existing_device_actions_and_leaves_shared_map_alone(self):
        # Some of the old device keys happen to have shared actions too.
        original = {'Key L':'Navigate Left', 'Key R':'Navigate Right', 'Key P':'Open menu'}
        for board in (self.board, keyboard('other')):
            self.values['keyboard_maps'][board.id] = dict(name=board.name, keys=original.copy())
        self.values[calculator.field('Key L')] = 'Navigate Left'
        before = deepcopy(self.values)
        self.select('Quick setup', '[x] Slots 1-16', '[ ] Four arrows', 'Start 4 keys')
        for key in ('Key A', 'Key B', 'Key U', 'Key D'):
            self.wizard.press(key, self.board)
        self.assertEqual(self.values, before)
        self.assertEqual(self.wizard.assignment('Key L'), 'Unassigned')
        self.assertEqual(self.wizard.assignment('Key R'), 'Unassigned')
        self.select('Apply 6 changes')
        expected = {'Key P':'Open menu', 'Key A':'Navigate Left', 'Key B':'Navigate Right',
                    'Key U':'Navigate Up', 'Key D':'Navigate Down'}
        before['keyboard_maps'][self.board.id]['keys'] = expected
        self.assertEqual(self.values, before)
        self.assertEqual(maps.binding(self.values, self.board, 'Key L'), ('Device map','Unassigned'))
        self.assertEqual(maps.binding(self.values, keyboard('new'), 'Key L'), ('Shared keymap','Navigate Left'))

    def test_last_edit_removed_from_review_or_assignments_leaves_a_usable_menu(self):
        self.select('Map one key')
        self.wizard.press('Key X', self.board)
        self.select('Navigation', 'Navigate Up', 'Review changes', 'Key X  Navigate Up',
                    'Remove mapping')
        self.assertEqual(self.form.page.title, self.board.label)
        self.assertFalse(self.wizard.draft.changes)
        self.select('Undo last edit', 'Assigned keys  1', '* Key X  Navigate Up', 'Remove mapping')
        self.assertEqual(self.form.page.title, self.board.label)
        self.select('Back')
        self.assertFalse(self.values['keyboard_maps'])
        self.save.assert_not_called()

    def test_explicit_fixed_and_page_pair_in_one_pass_stays_on_the_device(self):
        self.values['pad_layout'] = 'Piano'
        self.values['keyboard_maps'][self.board.id] = dict(
            name='Custom', keys={'Key Q':'Page pad 1', 'Key R':'Record / finish'})
        self.form = panel_forms.Form()
        self.wizard = keyboard_setup.Wizard(self.form, self.values, self.save)
        self.select('Quick setup', 'Clear selection')
        self.wizard.toggle(('Play slot 1', 'Page pad 1'))
        self.select('Start 2 keys')
        self.wizard.press('Key S', self.board)
        self.wizard.press('Key D', self.board)
        self.select('Apply 3 changes')
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys'],
                         {'Key S':'Play slot 1', 'Key D':'Page pad 1', 'Key R':'Record / finish'})

    def test_move_respects_fixed_slots_and_page_pads_on_each_layout(self):
        for layout, old_survives in [('Piano',False), ('3x3',True)]:
            with self.subTest(layout=layout):
                self.values['pad_layout'] = layout
                self.values['keyboard_maps'][self.board.id] = dict(name='Keys', keys={'Key Q':'Page pad 1'})
                self.form = panel_forms.Form()
                wizard = keyboard_setup.Wizard(self.form, self.values, self.save)
                self.select('Map by action', 'Play slots')
                self.form.key('B')
                wizard.press('Key X', self.board)
                self.assertEqual('Key Q' in wizard.draft.keys, old_survives)
                self.assertEqual(wizard.draft.keys['Key X'], 'Play slot 1')
                self.select('Undo last edit')
                self.assertEqual(wizard.draft.keys, {'Key Q':'Page pad 1'})

    def test_shared_piano_keys_show_automatic_notes_and_device_keys_can_be_disabled(self):
        self.values['pad_layout'] = 'Piano'
        field = calculator.field('Key Z')
        self.assertEqual(config_schema.automatic_key_labels(self.values, [field])[field], 'Auto slot 1')
        self.assertIn('[Key Z auto]', keypad_config.learn_rows(self.values, ['Play slot 1'])[0])
        keyboard_setup.action_picker(self.form, self.values, 'Key Z', self.save)
        self.assertIn('Auto slot 1', self.form.screen()[3])
        self.select('Use Piano shortcut')
        self.save.assert_called_once_with('Disabled')
        self.select('Map one key')
        self.wizard.press('Key Z', self.board)
        self.assertNotIn('Use Piano shortcut', self.form.screen()[1])
        self.select('Disabled')
        self.assertEqual(self.wizard.assignment('Key Z'), 'Disabled')
        self.values[calculator.field('Key Q')] = 'Play slot 1'
        self.assertNotIn(field, config_schema.automatic_key_labels(self.values, [field]))

    def test_saved_device_sees_manual_assignments_and_blocks_reusing_them(self):
        identity = self.board.id
        self.values['keyboard_maps'][identity] = dict(name=self.board.name, keys={'Key Q':'Play slot 1'})
        board = self.board.with_keys({'Key X':'Navigate Right', 'Key A':'Loop'})
        hub = MagicMock()
        hub.connected_keyboard.return_value = board
        self.wizard = keyboard_setup.Wizard(self.form, self.values, self.save, NS(pad_hub=hub), saved=True)
        self.assertIn('Online', self.form.screen()[3])
        self.select(self.form.screen()[1][0], 'Assigned keys  3')
        self.assertIn('Key X  Navigate Right', self.form.screen()[1])
        self.assertEqual(self.form.screen()[3], 'Manual / Navigate Right')
        self.assertNotIn('Row 1  Page pad 1', self.form.screen()[1])
        self.select('Back', 'Menu keys  1/5', 'Start 4 keys')
        self.wizard.press('Key A', board)
        self.assertIn('in use', self.form.notice)
        self.assertEqual(self.wizard.sequence.index, 0)
        self.assertEqual(self.wizard.draft.keys, {'Key Q':'Play slot 1'})

    def test_move_over_manual_key_is_reversible_and_map_one_key_keeps_alias(self):
        manual = {'Left':'Navigate Left', 'Key L':'Loop'}
        board = self.board.with_keys(manual)
        self.select('Map by action', 'Navigation', 'Navigate Left')
        self.wizard.press('Key L', board)
        self.assertEqual(self.wizard.draft.keys, {'Left':'Disabled', 'Key L':'Navigate Left'})
        self.select('Map next key')
        self.wizard.press('Key A', board)
        self.select('Navigation', 'Navigate Left', 'Apply 3 changes')
        self.assertEqual(self.values['keyboard_maps'][board.id]['keys'],
                         {'Left':'Disabled', 'Key L':'Navigate Left', 'Key A':'Navigate Left'})
        self.assertEqual(dict(board.inherited), manual)

    def test_check_key_shows_actual_source_and_never_edits_until_apply(self):
        board = self.board.with_keys({'Row 1':'Open menu'})
        self.values['keyboard_maps'][self.board.id] = dict(name=self.board.name, keys={'1':'Loop'})
        self.values['pad_layout'] = 'Piano'
        before = deepcopy(self.values)
        checker = keyboard_setup.Wizard(self.form, self.values, self.save, check=True)
        cases = [(board,'1','Device map','KP 1  Loop'),
                 (board,'Row 1','Manual mapping','Row 1  Open menu'),
                 (board,'Key Z','Device map','Key Z  Unassigned'),
                 (keyboard('new'),'Key Z','Piano layout','Key Z  Play slot 1 C4'),
                 (keyboard('new'),'Escape','Shared keymap','Escape  Escape')]
        for i, (device, key, source, result) in enumerate(cases):
            if i:
                self.select('Check another key')
            checker.press(key, device)
            self.assertEqual(self.form.page.title, source)
            self.assertEqual(self.form.screen()[1][0], result)
            self.assertIsNone(checker.draft)
        self.assertEqual(self.values, before)
        self.select('Edit this key', 'Navigation', 'Open menu')
        self.assertEqual(self.values, before)
        self.select('Apply 1 change')
        self.assertEqual(self.values['keyboard_maps'][keyboard('new').id]['keys'], {'Escape':'Open menu'})
        self.save.assert_called_once_with()

    def test_check_and_map_action_from_terminal_then_cancel(self):
        options = iter(['Check another key', 'Edit this key', None, None])
        def choose(win, title, labels, index, hint, **kwargs):
            if title == 'Shared keymap':
                self.assertEqual(labels[0], 'KP Enter  Record / finish')
            choice = next(options)
            return labels.index(choice) if choice else None
        with patch.object(keypad_config, 'capture', return_value=('Enter', self.board)) as reader:
            keyboard_setup.terminal(MagicMock(), self.values, choose, self.save, check=True)
        self.assertEqual(reader.call_count, 2)
        self.save.assert_not_called()
        self.assertFalse(self.values['keyboard_maps'])

    def test_check_key_reports_no_reader_instead_of_silently_exiting(self):
        with patch.object(keypad_config, 'capture', side_effect=ValueError('No keyboard connected')):
            result = keyboard_setup.terminal(MagicMock(), self.values, MagicMock(), self.save, check=True)
        self.assertEqual(result, 'No keyboard connected')
        self.save.assert_not_called()

    def test_shared_layout_changes_are_distinct_from_device_changes(self):
        self.select('Quick setup', '[x] Slots 1-16', '[ ] Open menu',
                    'Pad layout  3x3', 'Piano', 'Starting note  Auto C4', 'A3', 'Start 1 key')
        self.wizard.press('Escape', self.board)
        self.select('Review changes')
        self.assertIn('All keyboards', self.form.screen()[3])
        self.assertIn('Pad layout  Piano', self.form.screen()[1])
        self.assertIn('Starting note  A3', self.form.screen()[1])
        self.assertIn('Escape  Open menu', self.form.screen()[1])
        self.select('Back','Back','Discard')
        self.assertEqual(self.values, preferences.defaults())

    def test_optional_menu_pass_only_fills_gaps_and_preserves_learned_pads(self):
        board = self.board.with_keys({'Left': 'Navigate Left'})
        self.select('Quick setup', 'Start 16 keys')
        self.wizard.press('Escape', board)
        self.form.back()
        self.select('Review now', 'Menu keys  1/5', 'Start 4 keys')
        self.assertEqual(self.wizard.actions, ['Navigate Right','Navigate Up','Navigate Down','Open menu'])
        for key in ('Escape', 'Left'):
            self.wizard.press(key, board)
            self.assertEqual(self.wizard.sequence.index, 0)
            self.assertIn('in use', self.form.notice)
        for key in ('Right','Up','Down','Return'):
            self.wizard.press(key, board)
        self.assertFalse(any(row.label.startswith('Menu keys') for row in self.form.page.items))
        self.assertFalse(self.values['keyboard_maps'])
        self.select('Apply 5 changes')
        keys = self.values['keyboard_maps'][board.id]['keys']
        self.assertEqual(keys['Escape'], 'Play slot 1')
        self.assertEqual(keys['Return'], 'Open menu')
        self.assertNotIn('Left', keys)
        self.save.assert_called_once_with()

    def test_start_picker_leaves_room_for_both_octaves_and_keeps_old_notes(self):
        for size in (19, 25, 32, 37):
            settings = self.values | {'pad_layout':'Piano', 'pad_slots':size}
            choices = config_schema.editor_field('piano_start', settings).choices
            self.assertEqual(max(choices) + size-1 + 12, 127)
            self.assertIn(-1, choices)
        self.select('Quick setup', 'Pad layout  3x3', 'Piano', 'Starting note  Auto C4',
                    'C#7', 'Sample slots  Auto', '37')
        row = next(r for r in self.form.page.items if r.label.startswith('Starting note'))
        self.assertEqual(row.label, 'Starting note  C#7')
        self.assertIn('G5', row.hint)
        self.select('Starting note  C#7')
        self.assertNotIn('C7', [r.label for r in self.form.page.items])
        self.select('G5', 'Start 37 keys')
        self.assertEqual(self.wizard.notes[-1], 'G8')

    def test_bad_key_does_not_consume_a_step_or_open_the_assignment_menu(self):
        self.select('Map one key')
        self.wizard.press('unknown', self.board)
        self.assertEqual(self.form.kind, 'learn_key')
        self.form.back()
        self.select('Quick setup', 'Start 16 keys')
        self.wizard.press('unknown', self.board)
        self.assertEqual(self.wizard.sequence.index, 0)
        self.wizard.press('Escape', self.board)
        self.assertEqual(self.wizard.sequence.keys[0], 'Escape')

    def test_choose_range_and_capture_escape_before_one_apply(self):
        before = deepcopy(self.values)
        self.select('Quick setup', 'Pad layout  3x3', 'Piano', 'Sample slots  Auto', '25',
                    'Starting note  Auto C4', 'A3', 'Start 25 keys')
        self.assertEqual(self.form.screen()[1][0], 'Play slot 1 A3')
        self.wizard.press('Escape', self.board)
        self.wizard.press('Escape', keyboard('other'))
        self.assertEqual(self.form.page.title, 'Key 2/25')
        self.wizard.press('Escape', self.board)
        self.assertEqual(self.form.page.title, 'Paused')
        self.select('Continue')
        self.assertEqual(self.form.screen()[1][0], 'Play slot 2 A#3')
        for ch in 'ABCDEFGHIJKLMNOPQRSTUVW':
            self.wizard.press('Key '+ch, self.board)
        self.assertEqual(self.form.screen()[1][0], 'Play slot 25 A5')
        self.wizard.press('Return', self.board)
        self.assertEqual(self.values, before)
        self.select('Apply 28 changes')
        self.save.assert_called_once_with()
        self.assertEqual((self.values['pad_layout'], self.values['pad_slots'], self.values['piano_start']),
                         ('Piano', 25, 57))
        profile = self.values['keyboard_maps'][self.board.id]['keys']
        self.assertEqual((profile['Escape'], profile['Return']), ('Play slot 1', 'Play slot 25'))
        self.assertEqual(self.values[calculator.field('Escape')], 'Escape')
        self.assertEqual(self.values['midi_root'], before['midi_root'])

    def test_note_and_size_are_staged_and_failing_to_save_keeps_the_draft(self):
        before = deepcopy(self.values)
        self.select('Quick setup', 'Pad layout  3x3', 'Piano', 'Sample slots  Auto', '32',
                    'Starting note  Auto C4', 'G3', 'Back', 'Quick setup')
        self.assertIn('[x] Slots 1-16', self.form.screen()[1])
        self.select('Pad layout  3x3', 'Piano', 'Starting note  Auto C4', 'G3', 'Start 19 keys')
        self.wizard.press('Escape', self.board)
        self.form.back()
        self.select('Review now')
        self.save.side_effect = OSError('Drive full')
        self.select('Apply 3 changes')
        self.assertEqual(self.form.page.title, 'Check settings')
        self.assertEqual(self.values, before)
        self.form.back()
        self.save.side_effect = None
        self.select('Apply 3 changes')
        self.assertEqual(self.values['piano_start'], 55)
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys'], {'Escape':'Play slot 1'})

    def test_terminal_escape_pauses_without_learning_while_hid_escape_maps(self):
        options = iter(['Quick setup', 'Start 16 keys', 'Review now', 'Apply 1 change'])
        def choose(win, title, labels, index, hint, **kwargs):
            return labels.index(next(options))
        with patch.object(keypad_config, 'key_reader') as reader:
            read = reader.return_value.__enter__.return_value
            read.side_effect = [('Escape', self.board), None]
            keyboard_setup.terminal(MagicMock(), self.values, choose, self.save)
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys'], {'Escape':'Play slot 1'})

    def test_quick_setup_only_selected_actions_pause_skip_undo_and_add_more(self):
        self.select('Quick setup', '[x] Slots 1-16', '[ ] Four arrows', 'Start 4 keys')
        self.wizard.press('Key L', self.board)
        self.wizard.press('Key L', self.board)
        self.assertIn('used on', self.form.screen()[3])
        self.wizard.press('Key R', keyboard('other'))
        self.assertEqual(self.form.page.title, 'Key 2/4')
        self.wizard.press(None, None)
        self.select('Undo last key')
        self.assertEqual(self.form.page.title, 'Key 1/4')
        self.wizard.press('Key A', self.board)
        self.form.back()
        self.select('Skip this action')
        self.assertEqual(self.form.page.title, 'Key 3/4')
        self.wizard.press('Key U', self.board)
        self.form.back()
        self.select('Review now', 'Map more keys', 'More actions', 'Sequencer  0/6', '[ ] Tap tempo',
                    'Back', 'Back', 'Start 1 key')
        self.wizard.press('Key T', keyboard('other'))
        self.assertEqual(self.form.kind, 'learn_key')
        self.wizard.press('Key T', self.board)
        self.select('Apply 3 changes')
        self.save.assert_called_once_with()
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys'],
                         {'Key A':'Navigate Left', 'Key U':'Navigate Up', 'Key T':'Tap tempo'})

    def test_quick_setup_cancel_pass_does_not_change_any_profiles(self):
        before = deepcopy(self.values)
        self.select('Quick setup', 'Start 16 keys')
        self.wizard.press('Key F', self.board)
        self.form.back()
        self.select('Cancel setup', 'Back', 'Map one key')
        self.wizard.press('Key A', keyboard('other'))
        self.assertIsNone(self.wizard.sequence)
        self.assertEqual(self.wizard.draft.keyboard, keyboard('other'))
        self.assertEqual(self.values, before)
        self.save.assert_not_called()

    def test_batch_prompt_identifies_the_keyboard_and_pause_back_resumes(self):
        self.select('Quick setup', 'Start 16 keys')
        first = self.wizard.prompt()
        self.assertEqual((first.progress, first.action), ('1/16', 'Play slot 1'))
        self.assertEqual(first.keyboard, 'USB or Bluetooth')
        self.wizard.press('Escape', self.board)
        prompt = self.wizard.prompt()
        self.assertEqual((prompt.progress, prompt.last_key, prompt.next_action),
                         ('2/16', 'Escape', 'Play slot 3'))
        self.assertIn(self.board.label, prompt.keyboard)
        self.assertIn('again', prompt.instruction)
        self.wizard.press('Key X', keyboard('unrelated'))
        self.assertIn('Wrong keyboard', self.wizard.prompt().warning)
        self.assertEqual(self.wizard.prompt().progress, '2/16')
        self.form.back()
        self.assertEqual(self.form.page.title, 'Paused')
        self.form.back()
        self.assertEqual(self.wizard.prompt(), prompt)
        self.wizard.press('Key Q', self.board)
        self.wizard.press('Key Q', self.board)
        self.assertEqual(self.wizard.prompt().step, 3)
        self.assertIn('used on', self.wizard.prompt().warning)
        self.form.back()
        self.select('Review now', 'Apply 2 changes')
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys'],
                         {'Escape':'Play slot 1', 'Key Q':'Play slot 2'})

    def test_key_capture_on_small_terminals_has_no_navigation_or_back_row(self):
        from test_ui_simplicity import Screen
        from sampler_menu import screen
        self.select('Quick setup', 'Start 16 keys')
        self.wizard.press('Key Q', self.board)
        for width, height in ((25, 8), (36, 10), (80, 24)):
            win = Screen(width, height)
            screen(win, *self.form.screen(), key_prompt=self.wizard.prompt())
            text = '\n'.join(win.rows)
            for label in ('Press a key', '2/16', 'Play slot 2', 'Last  Key Q', 'Next  Play slot 3',
                          self.board.label, 'SSH Esc to pause'):
                self.assertIn(label, text)
            for label in ('Back', 'move', '> Play', '1/5'):
                self.assertNotIn(label, text)

    def test_empty_checklist_cannot_start_and_one_key_mode_keeps_its_source_clear(self):
        self.select('Quick setup', 'Clear selection')
        self.form.key('B')
        self.assertEqual(self.form.kind, 'checklist')
        self.assertIn('Choose at least one', self.form.notice)
        self.select('Back', 'Map one key')
        self.assertEqual(self.wizard.prompt().action, 'Map one key')
        self.wizard.press('Row 1', self.board)
        self.assertEqual(self.form.screen()[3], 'Shared / Page pad 1')
        self.select('Disabled', 'Review changes')
        self.assertIn('Was Shared / Page pad 1', self.form.screen()[3])
        self.select('Back', 'Map next key')
        self.wizard.press('Row 2', self.board)
        self.assertEqual(self.form.screen()[3], 'Device / Unassigned')

    def test_terminal_batch_uses_one_reader_without_any_per_key_prompts(self):
        options = iter(['Quick setup', '[x] Slots 1-16', '[ ] Four arrows', 'Start 4 keys',
                        'Apply 4 changes'])
        def choose(win, title, labels, index, hint, **kwargs):
            return labels.index(next(options))
        with patch.object(keypad_config, 'key_reader') as reader:
            read = reader.return_value.__enter__.return_value
            read.side_effect = [(key, self.board) for key in ('Left Ctrl','Key X','Right','Up')]
            keyboard_setup.terminal(MagicMock(), self.values, choose, self.save)
        reader.assert_called_once()
        self.assertTrue(reader.call_args.kwargs['identify'])
        self.assertEqual(read.call_count, 4)
        self.assertTrue(all(call.kwargs['wizard'] for call in read.call_args_list))
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys']['Left Ctrl'],'Navigate Left')
        self.save.assert_called_once_with()

    def test_terminal_space_toggles_and_right_starts_the_selected_pass(self):
        win = MagicMock()
        win.getmaxyx.return_value = (10, 36)
        win.getch.side_effect = [10, curses.KEY_DOWN, 32, curses.KEY_DOWN, 32,
                                 curses.KEY_HOME, curses.KEY_RIGHT, 10]
        with patch.object(keypad_config, 'key_reader') as reader:
            read = reader.return_value.__enter__.return_value
            read.side_effect = [(key, self.board) for key in ('Left Ctrl','Key X','Right','Up')]
            keyboard_setup.terminal(win, self.values, sampi_config.choose)
        self.assertEqual(read.call_count, 4)
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys']['Left Ctrl'],'Navigate Left')

    def test_review_undo_lock_to_one_keyboard_and_cancel(self):
        before = deepcopy(self.values)
        self.select('Map one key')
        self.wizard.press('Key Q', self.board)
        self.assertEqual(self.form.screen()[3], 'Shared / Disabled')
        self.select('Navigation', 'Navigate Up', 'Map next key')
        self.wizard.press('Row 1', keyboard('SN-B'))
        self.assertEqual(self.form.kind, 'learn_key')
        self.assertIn(self.board.label, self.form.notice)
        self.wizard.press('Row 1', self.board)
        self.select('Play slots', 'Play slot 15', 'Undo last edit')
        self.assertEqual(self.wizard.draft.keys, {'Key Q': 'Navigate Up'})
        self.form.page.index = len(self.form.page.items)-1
        self.assertEqual(self.form.screen()[3], 'Return one level')
        self.form.back()
        self.select('Cancel')
        self.assertEqual(self.form.page.title, self.board.label)
        self.form.back()
        self.select('Discard')
        self.assertEqual(self.values, before)
        self.assertIsNone(self.wizard.draft)
        self.save.assert_not_called()

    def test_only_enabled_inputs_and_their_existing_assignments_are_offered(self):
        usb = '/dev/input/by-id/usb-Pad-event-kbd'
        bt = 'bt:AA:BB:CC:DD:EE:FF'
        devices = [local_hid.Endpoint('/dev/input/event'+str(i), (), False, i == 1, frozenset())
                   for i in range(3)]
        profile = dict(controllers.profile(bt), keys={'Row 1':'Open menu'})
        self.values.update(calculator=True, all_keyboards=False, extra_pads=[
            profile, dict(controllers.profile(usb), enabled=False)])
        with patch('calculator.bluetooth_nodes', return_value=[(bt,devices[1].path)]), \
                patch('controllers.os.path.realpath', return_value=devices[0].path):
            assigned = keypad_config.keyboard_inputs(self.values, devices)
            self.assertEqual(assigned, {devices[1]:profile['keys']})
            self.values['all_keyboards'] = True
            self.assertEqual(keypad_config.keyboard_inputs(self.values, devices),
                             {devices[1]:profile['keys'], devices[2]:{}})
        self.select('Map one key')
        self.wizard.press('Row 1', self.board.with_keys(assigned[devices[1]]))
        self.assertEqual(self.form.screen()[3], 'Manual / Open menu')
        self.select('Disabled', 'Apply 1 change')
        self.assertEqual(profile['keys'], {'Row 1':'Open menu'})

    def test_review_distinguishes_unassigned_and_restored_shared_bindings(self):
        self.select('Map one key')
        self.wizard.press('Row 1', self.board)
        self.assertEqual(self.form.screen()[3], 'Shared / Page pad 1')
        self.select('Play slots', 'Play slot 4', 'Map next key')
        self.wizard.press('Row 2', self.board)
        self.assertEqual(self.form.screen()[3], 'Device / Unassigned')
        self.select('Play slots', 'Play slot 6', 'Apply 2 changes')
        self.wizard = keyboard_setup.Wizard(self.form, self.values, self.save, saved=True)
        self.select(self.board.name + '  ' + self.board.label, 'Assigned keys  2', 'Row 1  Play slot 4',
                    'Remove mapping', 'Back', 'Review changes')
        self.assertIn('Row 1  Unassigned', self.form.screen()[1])
        self.select('Back', 'Clear mappings', 'Review changes')
        self.assertIn('Row 1  Page pad 1', self.form.screen()[1])
        self.select('Back', 'Apply 2 changes')
        self.assertFalse(self.values['keyboard_maps'])

    def test_save_reload_edit_offline_and_remove_without_touching_other_profiles(self):
        other = maps.Draft(self.values, keyboard('SN-B'))
        other.assign('Key Q', 'Loop')
        other.apply(self.values)
        before = deepcopy(self.values)
        self.select('Map one key')
        self.wizard.press('Key Q', self.board)
        self.select('Navigation', 'Open menu', 'Map next key')
        self.wizard.press('Return', self.board)
        self.select('Disabled', 'Apply 2 changes')
        self.save.assert_called_once_with()
        preferences.save(self.values, preferences.defaults())
        saved = preferences.load()
        preferences.validate(saved)
        self.assertEqual(saved, self.values)
        self.assertEqual(saved['keyboard_maps'][self.board.id]['keys'],
                         {'Key Q':'Open menu', 'Return':'Disabled'})
        self.wizard = keyboard_setup.Wizard(self.form, self.values, self.save, saved=True)
        self.select(self.board.name + '  ' + self.board.label, 'Assigned keys  2', 'Key Q  Open menu',
                    'Remove mapping', 'Back', 'Apply 1 change')
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys'], {'Return':'Disabled'})
        self.select(self.board.name + '  ' + self.board.label, 'Clear mappings', 'Apply 1 change')
        self.assertEqual(self.values, before)

    def test_missing_identity_and_timeout_never_edit_shared_keys(self):
        for key in ('Space', None):
            self.select('Map one key')
            self.wizard.press(key, None)
            self.assertIn(self.form.page.title, ('No stable ID', 'No key received'))
            self.form.back()
        self.assertEqual(self.values, preferences.defaults())

    def test_settings_validate_profiles_and_reject_event_numbers(self):
        ok = dict(name='ABC', keys={'Key Q':'Loop'})
        for identity, profile in (('/dev/input/event1',ok), (self.board.id,dict(ok, keys={'Key Q':'oops'})),
                                  (self.board.id,dict(ok, keys={'missing':'Loop'})), (self.board.id,{})):
            with self.assertRaisesRegex(ValueError, 'keyboard'):
                preferences.validate(dict(self.values, keyboard_maps={identity:profile}))

    def test_standalone_menu_stages_until_save_and_running_tui_commits_once(self):
        down = curses.KEY_DOWN
        position = [p.title for p in config_schema.CALCULATOR].index('Map keyboard')
        for running in (False, True):
            values = preferences.defaults()
            win = MagicMock()
            win.getmaxyx.return_value = (10, 36)
            win.getch.side_effect = [down]*position + [10, down, 10, 10, down, 10, down, 10, 27]
            save = MagicMock(return_value='Saved.')
            with patch('sampi_config.ensure_features', return_value=True), \
                    patch('keypad_config.capture', return_value=('Key A', self.board)) as capture:
                sampi_config.calculator_menu(win, values, self.values, running, None,
                                             save if running else None)
            self.assertTrue(capture.call_args.kwargs['identify'])
            self.assertEqual(values['keyboard_maps'][self.board.id]['keys'], {'Key A':'Navigate Right'})
            self.assertEqual(config_schema.pending(self.values, values), ['keyboard_maps'])
            self.assertEqual(save.call_count, int(running))
