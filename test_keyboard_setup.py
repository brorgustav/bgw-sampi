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
import keyboard_maps as maps
import keyboard_setup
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

    def test_review_undo_lock_to_one_keyboard_and_cancel(self):
        before = deepcopy(self.values)
        self.select('Map a key')
        self.wizard.press('Key Q', self.board)
        self.select('Navigation >', 'Navigate Up', 'Map next key')
        self.wizard.press('Row 1', keyboard('SN-B'))
        self.assertEqual(self.form.kind, 'learn_key')
        self.assertIn(self.board.label, self.form.notice)
        self.wizard.press('Row 1', self.board)
        self.select('Play slots >', 'Play slot 15', 'Undo last edit')
        self.assertEqual(self.wizard.draft.keys, {'Key Q': 'Navigate Up'})
        self.form.back()
        self.select('Cancel')
        self.assertEqual(self.form.page.title, self.board.label)
        self.form.back()
        self.select('Discard')
        self.assertEqual(self.values, before)
        self.assertIsNone(self.wizard.draft)
        self.save.assert_not_called()

    def test_save_reload_edit_offline_and_inherit_without_touching_other_profiles(self):
        other = maps.Draft(self.values, keyboard('SN-B'))
        other.assign('Key Q', 'Loop')
        other.apply(self.values)
        before = deepcopy(self.values)
        self.select('Map a key')
        self.wizard.press('Key Q', self.board)
        self.select('Navigation >', 'Open menu', 'Map next key')
        self.wizard.press('Return', self.board)
        self.select('Disabled', 'Apply 2 changes')
        self.save.assert_called_once_with()
        preferences.save(self.values, preferences.defaults())
        saved = preferences.load()
        preferences.validate(saved)
        self.assertEqual(saved, self.values)
        self.assertEqual(saved['keyboard_maps'][self.board.id]['keys'],
                         {'Key Q':'Open menu', 'Return':'Disabled'})
        self.select(self.board.label + '  ' + self.board.name, 'Key Q  Open menu',
                    'Inherit', 'Apply 1 change')
        self.assertEqual(self.values['keyboard_maps'][self.board.id]['keys'], {'Return':'Disabled'})
        self.select(self.board.label + '  ' + self.board.name, 'Clear mappings', 'Apply 1 change')
        self.assertEqual(self.values, before)

    def test_missing_identity_and_timeout_never_edit_shared_keys(self):
        for key in ('Space', None):
            self.select('Map a key')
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
        position = [p.title for p in config_schema.CALCULATOR].index('Keyboard setup')
        for running in (False, True):
            values = preferences.defaults()
            win = MagicMock()
            win.getmaxyx.return_value = (10, 36)
            win.getch.side_effect = [down]*position + [10, 10, 10, down, 10, down, 10, 27]
            save = MagicMock(return_value='Saved.')
            with patch('sampi_config.ensure_features', return_value=True), \
                    patch('keypad_config.capture', return_value=('Key A', self.board)) as capture:
                sampi_config.calculator_menu(win, values, self.values, running, None,
                                             save if running else None)
            self.assertTrue(capture.call_args.kwargs['identify'])
            self.assertEqual(values['keyboard_maps'][self.board.id]['keys'], {'Key A':'Navigate Right'})
            self.assertEqual(config_schema.pending(self.values, values), ['keyboard_maps'])
            self.assertEqual(save.call_count, int(running))
