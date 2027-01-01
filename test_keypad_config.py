import curses
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import MagicMock, patch

import calculator
import config_schema
import keypad_config as keys
import pad_navigation as nav
import preferences
import sampi_config as config


class CalculatorMenu(TestCase):
    def setUp(self):
        self.win = MagicMock()
        self.win.getmaxyx.return_value = (14, 50)
        self.win.getdelay.return_value = -1
        self.original = preferences.defaults()
        self.values = self.original.copy()

    def open_page(self, name):
        for row, page in enumerate(config_schema.CALCULATOR):
            path = [curses.KEY_DOWN] * row + [10]
            if page.title == name:
                return path
            for index, child in enumerate(page.children):
                if child.title == name:
                    return path + [curses.KEY_DOWN] * index + [10]
        self.fail(name)

    def browse_action(self, title, action):
        home = list(keys.learn_menu(self.values))
        group = list(keys.learn_menu(self.values, title))
        return ([curses.KEY_DOWN]*[row[3] for row in home].index(title) + [10]
                + [curses.KEY_DOWN]*[row[2] for row in group].index(action))

    def run_menu(self, *codes):
        self.win.getch.side_effect = codes
        return config.calculator_menu(self.win, self.values, self.original, False, None)

    def test_save_and_recall_through_numpad_menu(self):
        import audio_settings
        import numpad_maps
        down = curses.KEY_DOWN
        with tempfile.TemporaryDirectory() as folder, patch.object(audio_settings,'ROOT',Path(folder)):
            self.values[calculator.field('+')] = 'Navigate Up'
            self.values[calculator.field('7')] = 'Navigate Down'
            self.run_menu(*self.open_page('Save keymap'), ord('A'), 10, 27, 27)
            self.assertEqual(numpad_maps.names(), ['A'])
            saved = self.values.copy()
            self.values = self.original.copy()
            self.run_menu(*self.open_page('Saved keymaps'), 10, 10, 27, 27, 27, 27, 27)
            self.assertEqual(self.values, self.original)
            self.assertEqual(self.run_menu(*self.open_page('Saved keymaps'), 10, 10, down, 10, ord('s')), 'save')
            self.assertEqual(self.values, saved)

    def test_loading_in_running_tui_autosaves_shared_keys_once(self):
        import audio_settings
        import numpad_maps
        with tempfile.TemporaryDirectory() as folder, patch.object(audio_settings,'ROOT',Path(folder)):
            draft = self.values.copy()
            draft[calculator.field('1')] = 'Loop'
            draft[calculator.field('2')] = 'Navigate Right'
            numpad_maps.save('Kit', draft)
            self.win.getch.side_effect = self.open_page('Saved keymaps') + [10,10,curses.KEY_DOWN,10,27,27]
            save = MagicMock(return_value='Saved.')
            config.calculator_menu(self.win,self.values,self.original,True,None,save)
            self.assertEqual(self.values, draft)
            save.assert_called_once_with()

    def test_single_keymap_in_both_editors(self):
        self.assertEqual([page.title for page in config_schema.CALCULATOR],
                         ['Map keyboard', 'Saved keyboards', 'Shared keymap', 'Input options', 'Check a key'])
        self.assertFalse(any(key.startswith('nav_keypad_') for key in config_schema.FIELDS))
        self.run_menu(*self.open_page('Shared keymap'), 27, 27)
        text = ' '.join(call.args[2] for call in self.win.addnstr.call_args_list)
        self.assertIn('Performance keys', text)
        self.assertNotIn('Menu keys', text)

    def test_cleanup_defaults_keep_custom_keys_and_preserve_distinct_pages(self):
        v = self.values
        v[calculator.field('Key A')] = 'Play slot 1'
        v[calculator.field('Key X')] = 'Navigate Left'
        draft = keys.DuplicateKeys(v)
        self.assertEqual(draft.keep['Play slot 1'], 'Key A')
        self.assertEqual(set(draft.edits()), {calculator.field('F1'),calculator.field('Left')})
        self.assertNotIn('1', draft.groups['Play slot 1'])
        self.assertIsNone(draft.keep['Escape'])
        v['pad_layout'] = 'Piano'
        piano = keys.DuplicateKeys(v)
        self.assertEqual(set(piano.groups['Play slot 1']), {'1','Row 1','F1','Key A'})
        v[calculator.field('Key B')] = 'Play slot 1'
        draft = keys.DuplicateKeys(v)
        self.assertIsNone(draft.keep['Play slot 1'])
        draft.keep.update(draft.first)
        v.update(draft.edits())
        self.assertFalse(keys.DuplicateKeys(v).groups)
        self.assertEqual(v[calculator.field('Key A')], 'Play slot 1')
        preferences.validate(v)

    def test_remove_duplicates_preview_cancel_and_confirm(self):
        v = self.values
        v[calculator.field('Key A')] = 'Play slot 1'
        before = v.copy()
        down = curses.KEY_DOWN
        self.run_menu(*self.open_page('Remove duplicates'), 10, 27, 27, 27)
        self.assertEqual(v,before)
        last = len(keys.DuplicateKeys(v).groups)+2
        result = self.run_menu(*self.open_page('Remove duplicates'), *([down]*last), 10,
                               10, 10, down, 10, ord('s'))
        self.assertEqual(result,'save')
        self.assertEqual(v, before | {calculator.field('F1'): 'Disabled'})
        self.assertEqual(keys.remove_duplicates(None,dict(v, **keys.DuplicateKeys(v).edits()),
                         lambda *args,**kwargs: None), 'Cancelled. Keys unchanged.')

    def test_guided_slot_mapping_works_with_terminal_input(self):
        self.values['all_keyboards'] = False
        sequence = '1234567890/*-+.a'
        result = self.run_menu(*self.open_page('Learn all sample slots'), *map(ord, sequence),
                               10, ord('s'))
        self.assertEqual(result, 'save')
        for slot, key in enumerate([*sequence[:-1], 'Key A'], 1):
            self.assertEqual(self.values[calculator.field(key)], f'Play slot {slot}')
        self.assertEqual(self.values[calculator.field('Enter')], 'Record / finish')
        text = ' '.join(call.args[2] for call in self.win.addnstr.call_args_list)
        self.assertIn('Slot 16/16', text)
        self.assertIn('01  KP 1 / was Page pad 1', text)
        preferences.validate(self.values)

    def test_typed_piano_wizard_distinguishes_all_punctuation(self):
        import pad_layout
        self.values.update(pad_layout='Piano', all_keyboards=False)
        self.run_menu(*self.open_page('Learn all sample slots'),
                      *map(ord, pad_layout.PIANO_KEYS), 10, 27, 27)
        for key, offset in calculator.PIANO_HID.items():
            self.assertEqual(self.values[calculator.field(key)], f'Play slot {offset+1}')
        self.assertEqual(self.values[calculator.field('.')], 'Loop')
        self.assertEqual(self.values[calculator.field('/')], 'Key Mode')

    def test_piano_slot_wizard_uses_one_reader_and_rejects_duplicate_keys(self):
        self.values.update(pad_layout='Piano', all_keyboards=False,
                           keypad_device='/dev/input/by-id/usb-Pad-event-kbd')
        keys_in = list(calculator.PIANO_HID)
        with patch.object(calculator, 'LocalPad') as pad:
            pad.return_value.poll.side_effect = [keys_in[0], *keys_in]
            self.run_menu(*self.open_page('Learn all sample slots'), 10, 27, 27)
            pad.assert_called_once()
            pad.return_value.close.assert_called_once()
        for i, key in enumerate(keys_in, 1):
            self.assertEqual(self.values[calculator.field(key)], f'Play slot {i}')
        text = ' '.join(call.args[2] for call in self.win.addnstr.call_args_list)
        self.assertIn('Key Z used on 01', text)
        self.assertIn('Slot 19/19 F#', text)
        preferences.validate(self.values)

    def test_wizard_cancel_at_options_or_review_keeps_every_key(self):
        for inputs in (['1', keys.PAUSE], [f'Key {ch}' for ch in 'ABCDEFGHIJKLMNOP']):
            with self.subTest(count=len(inputs)), patch.object(keys, 'key_reader') as reader:
                reader.return_value.__enter__.return_value.side_effect = inputs
                save = MagicMock()
                status = keys.learn_slots(self.win, self.values, lambda *a, **k: None, save)
                self.assertIn('cancelled', status)
                self.assertEqual(self.values, self.original)
                save.assert_not_called()

    def test_wizard_skip_undo_redo_and_review_early_before_one_save(self):
        sequence = iter(['4', keys.PAUSE, keys.PAUSE, 'Left Ctrl', keys.PAUSE, 'Left shift'])
        choices = iter(['Skip', 'Undo', 'Review now', '01  ', 'Apply'])
        save = MagicMock(return_value='Saved.')
        def choose(win, title, labels, **kw):
            self.assertEqual(self.values, self.original)
            save.assert_not_called()
            wanted = next(choices)
            return next(i for i, row in enumerate(labels) if row.startswith(wanted))
        with patch.object(keys, 'key_reader') as reader:
            reader.return_value.__enter__.return_value.side_effect = sequence
            status = keys.learn_slots(self.win, self.values, choose, save)
        self.assertEqual(status, 'Saved.')
        save.assert_called_once_with()
        self.assertEqual(self.values, self.original | {calculator.field('Left shift'): 'Play slot 1',
                                                     calculator.field('Left Ctrl'): 'Play slot 2'})

    def test_physical_escape_wins_over_local_echo_and_ssh_can_still_pause(self):
        router = MagicMock(owner=None)
        win = nav.Window(self.win, router, lambda: True)
        board = router.hub.keyboard_for.return_value
        router.hub.poll.side_effect = [None, ('Escape', {}, 'usb'), None, None,
                                       ('Key A', {}, 'usb'), None, None]
        router.hub.terminal_echo.side_effect = [True, True, False]
        with patch('terminal_ui.terminal_key', return_value=chr(27)), \
                keys.key_reader(win, self.values, identify=True) as read:
            self.assertEqual(read('First', wizard=True), ('Escape', board))
            self.assertEqual(read('Next', wizard=True), ('Key A', board))
            self.assertIsNone(read('Pause', wizard=True))

    def test_running_slot_wizard_drains_releases_and_discards_terminal_echo(self):
        router = MagicMock(owner=None)
        router.hub.controls.bank.slot_count = 19
        router.hub.poll.side_effect = [
            ('Row 1', {}, 'usb'), (calculator.KeyUp('Row 1'), {}, 'usb'), None, None,
            ('Key A', {}, 'usb'), ('Escape', {}, 'usb'), ('Escape', {}, 'usb')]
        self.win.getch.side_effect = [ord('1')]
        save = MagicMock(return_value='Saved.')
        win = nav.Window(self.win, router, lambda: True)
        def choose(win, title, labels, **kw):
            if title != 'Review keys':
                self.assertEqual(title, 'Slot 04/19')
                return labels.index('Review now')
            return 0
        self.assertEqual(keys.learn_slots(win, self.values, choose, save), 'Saved.')
        router.handle.assert_called_once()
        save.assert_called_once()
        self.assertEqual(self.values, self.original | {calculator.field('Row 1'): 'Play slot 1',
                                                      calculator.field('Key A'): 'Play slot 2',
                                                      calculator.field('Escape'): 'Play slot 3'})

    def test_learn_by_action_shows_keys_and_confirms_replacement(self):
        self.values['all_keyboards'] = False
        down = curses.KEY_DOWN
        result = self.run_menu(*self.open_page('Learn by action'), 10, ord('4'),
                               down, 10, down, 10, ord('6'), down, 10, ord('s'))
        self.assertEqual(result, 'save')
        self.assertEqual(self.values, self.original | {'all_keyboards': False,
                         'keypad_4': 'Navigate Left', 'keypad_6': 'Navigate Right',
                         calculator.field('Left'): 'Disabled', calculator.field('Right'): 'Disabled'})
        text = ' '.join(call.args[2] for call in self.win.addnstr.call_args_list)
        self.assertIn('Page pad 4 -> Navigate Left', text)
        self.assertIn('Navigate Left  [KP 4]', text)
        self.assertNotIn('Navigate Left  [KP 4] [Left]', text)
        self.assertEqual(set(keys.LEARN_ACTIONS), set(calculator.ACTIONS))
        self.assertEqual(len(keys.LEARN_ACTIONS), len(calculator.ACTIONS))
        preferences.validate(self.values)

    def test_relearn_clears_all_previous_keys_in_one_save_including_same_key(self):
        v = self.values
        v[calculator.field('Key A')] = 'Navigate Left'
        v[calculator.field('Key B')] = 'Navigate Left'
        saved = []
        def save():
            saved.append([k for k in calculator.DEFAULTS if v[calculator.field(k)] == 'Navigate Left'])
            return 'Saved.'
        with patch.object(keys, 'capture', side_effect=['Key B', 'Key C', 'Key C']):
            self.win.getch.side_effect = [10,10,10,27]
            keys.learn_by_action(self.win, v, MagicMock(side_effect=AssertionError), save)
        self.assertEqual(saved, [['Key B'], ['Key C']])
        self.assertEqual(v[calculator.field('Right')], 'Navigate Right')
        self.assertEqual(keys.learned_bindings(v, 'Key C', 'Disabled'),
                         {calculator.field('Key C'): 'Disabled'})
        preferences.validate(v)

    def test_relearning_a_slot_only_removes_equivalent_page_pads(self):
        v = self.values
        v['pad_layout'] = 'Piano'
        v[calculator.field('Key Q')] = 'Play slot 1'
        edits = keys.learned_bindings(v, 'Key A', 'Play slot 1')
        self.assertEqual(edits, {calculator.field(k):'Disabled' for k in ('1','Row 1','F1','Key Q')}
                         | {calculator.field('Key A'):'Play slot 1'})
        v['pad_layout'] = '3x3'
        edits = keys.learned_bindings(v, 'Key A', 'Play slot 1')
        self.assertNotIn('keypad_1', edits)
        self.assertNotIn(calculator.field('Row 1'), edits)
        self.assertEqual(edits[calculator.field('F1')], 'Disabled')
        self.assertEqual(edits[calculator.field('Key Q')], 'Disabled')

    def test_learn_copy_and_paste_are_unassigned_and_save_as_pad_actions(self):
        down = curses.KEY_DOWN
        for action in ('Copy pad', 'Paste pad', 'Sample library'):
            self.assertNotIn(action, calculator.DEFAULTS.values())
        with patch.object(keys, 'capture', side_effect=['Copy', 'Paste']):
            result = self.run_menu(*self.open_page('Learn by action'),
                                   *self.browse_action('Edit & files', 'Copy pad'),
                                   10, down, 10, ord('s'))
        self.assertEqual(result, 'save')
        self.assertEqual(self.values, self.original | {calculator.field('Copy'): 'Copy pad',
                                                      calculator.field('Paste'): 'Paste pad'})
        preferences.validate(self.values)

    def test_learn_by_action_skips_unchanged_cancelled_and_expired_presses(self):
        actions = self.open_page('Learn by action')
        # Back out of capture, learn the already bound arrow, time out, then
        # leave Cancel selected for a key with a different assignment.
        with patch.object(keys, 'capture', side_effect=[None, 'Left', ValueError('No key received.'), 'Enter']):
            self.run_menu(*actions, 10, 10, 10, 10, 10, 27, 27, 27)
        self.assertEqual(self.values, self.original)
        text = ' '.join(call.args[2] for call in self.win.addnstr.call_args_list)
        self.assertIn('No key received.', text)
        self.assertIn('Kept KP Enter on Record / finish', text)

    def test_action_first_running_hub_takes_one_raw_key_and_autosaves(self):
        action = 'Sequencer undo'
        router = MagicMock(owner=None)
        router.hub.controls.bank.slot_count = 16
        router.hub.poll.return_value = None
        def poll(**kwargs):
            if kwargs.get('learn'):
                return 'Key J', {}, 'usb'
        router.hub.poll.side_effect = poll
        router.handle.return_value = None
        router.hub.discovery = None
        router.hub.terminal_echo.return_value = False
        self.win.getch.side_effect = (self.open_page('Learn by action') +
            self.browse_action('Sequencer', action) + [10, 27, 27, 27, 27])
        win = nav.Window(self.win, router, lambda: True)
        save = MagicMock(return_value='Saved. Restart needed.')
        config.calculator_menu(win, self.values, self.original, True, None, save)
        save.assert_called_once_with()
        self.assertEqual(self.values, self.original | {calculator.field('Key J'): action})
        self.assertTrue(all(call.args[0] is None for call in router.handle.call_args_list))

    def test_guided_learn_stages_and_cancel_preserves(self):
        with patch.object(keys, 'capture', side_effect=['4', '6', '8', '2']):
            self.assertIn('Press S', keys.learn_navigation(self.win, self.values, lambda *a, **k: 0))
        self.assertEqual(self.values[calculator.field('4')], 'Navigate Left')
        self.assertEqual(self.values[calculator.field('5')], 'Page pad 5')
        self.assertEqual(self.values[calculator.field('0')], 'Switch page')
        before = self.values.copy()
        with patch.object(keys, 'capture', side_effect=['4', None]):
            self.assertIn('cancelled', keys.learn_navigation(self.win, self.values, lambda *a, **k: 0))
        self.assertEqual(self.values, before)

    def test_backspace_learn(self):
        for code in (8,127,curses.KEY_BACKSPACE):
            self.win.getch.return_value = code
            self.assertEqual(keys.capture(self.win,self.values,'Learn'), 'Backspace')

    def test_performance_learn(self):
        # Capture keypad Plus, then choose Navigation > Navigate Left.
        self.assertEqual(self.run_menu(*self.open_page('Performance keys'),ord('l'),ord('+'),10,10,ord('s')), 'save')
        self.assertEqual(self.values[calculator.field('+')], 'Navigate Left')

    def test_manual_key_groups_cover_every_field_once_and_keep_search_working(self):
        pages = config_schema.keyboard_pages()
        fields = [k for page in pages for k in page.keys]
        self.assertCountEqual(fields, list(config_schema.KEYPAD_BINDINGS))
        groups = {config_schema.KEYPAD_BINDINGS[k]: p.title for p in pages for k in p.keys}
        self.assertEqual([groups[k] for k in ('1','Row 1','Key A','Escape','Left Ctrl')],
                         ['Number pad','Number row','Letters','Arrows & editing','Modifiers & locks'])
        self.win.getch.side_effect = [10,10,10,ord('s')]
        result = config.calculator_menu(self.win, self.values, self.original, False, calculator.field('Left Ctrl'))
        self.assertEqual(result, 'save')
        self.assertEqual(self.values, self.original | {calculator.field('Left Ctrl'): 'Navigate Left'})

    def test_browsing_shared_actions_and_back_does_not_assign(self):
        path = self.open_page('Performance keys')
        # Number pad > KP 1 > Navigation > highlight another action, then back out.
        self.assertEqual(self.run_menu(*path, 10,10,10,curses.KEY_DOWN,27,27,ord('s')), 'save')
        self.assertEqual(self.values, self.original)

    def test_physical_learn_from_another_group_changes_only_that_key(self):
        with patch.object(keys, 'capture', return_value='Key P'):
            path = self.open_page('Performance keys')
            self.assertEqual(self.run_menu(*path, 10,ord('l'),10,10,ord('s')), 'save')
        self.assertEqual(self.values, self.original | {calculator.field('Key P'): 'Navigate Left'})

    def test_narrow_terminal_uses_signs_and_arrows_through_manual_key_groups(self):
        self.win.getmaxyx.return_value = (8, 32)
        right, left, down = curses.KEY_RIGHT, curses.KEY_LEFT, ord('-')
        # Shared keymap > Performance keys > Number pad > KP 1.
        path = [down, down, right, down, down, right, right, right]
        result = self.run_menu(*path, right, down, left, right, down, right, ord('s'))
        self.assertEqual(result, 'save')
        self.assertEqual(self.values, self.original | {calculator.field('1'): 'Navigate Right'})
        text = ' '.join(call.args[2] for call in self.win.addnstr.call_args_list)
        self.assertIn('Shared > Number pad', text)
        self.assertIn('KP 1 / Navigation', text)

    def test_learn_strip_stages_only_four_performance_keys(self):
        with patch.object(config, 'choose', return_value=0), patch.object(keys, 'capture', side_effect='/*+-'):
            self.assertEqual(self.run_menu(*self.open_page('Performance keys'),ord('g'),ord('s')), 'save')
        expected = {calculator.field(k): a for k, a in zip('/*+-', calculator.NAVIGATE)}
        self.assertEqual(self.values, self.original | expected)
        preferences.validate(self.values)

    def test_learn_strip_cancel_duplicate_and_decline_leave_keys_alone(self):
        for sequence in (['/', None], ['/', '/'], list('/*+-')):
            with patch.object(keys, 'capture', side_effect=sequence):
                choose = MagicMock(side_effect=[0, 1])
                keys.learn_navigation(self.win, self.values, choose)
            self.assertEqual(self.values, self.original)

    def test_cancel_back_one_level(self):
        self.assertEqual(self.run_menu(*self.open_page('Performance keys'),ord('l'),27,-1,27,ord('s')), 'save')
        self.assertEqual(self.values, self.original)

    def test_typed_navigation_in_settings_does_not_replace_text_or_learn_input(self):
        from sampler_menu import prompt
        mapping = dict(zip('1234', calculator.NAVIGATE))
        win = nav.PollingWindow(self.win, lambda: True, mapping)
        self.win.getch.side_effect = map(ord, '42321')
        self.assertEqual(config.choose(win, 'Pick', ['a','b']), 1)
        self.assertEqual(config.choose(win, 'Pick', ['a','b'], 1), 0)
        self.assertIsNone(config.choose(win, 'Pick', ['a','b']))
        self.win.getch.side_effect = [ord('2'), ord('4'), 10, ord('1')]
        self.assertEqual(prompt(win, 'Name'), '24')
        self.values['all_keyboards'] = False
        self.assertEqual(keys.capture(win, self.values, 'Learn'), '1')

    def test_signs_browse_settings_but_stay_literal_in_names_learn_and_envelopes(self):
        from sampler_menu import prompt
        win = nav.PollingWindow(self.win, lambda: True)
        self.win.getch.side_effect = map(ord, '-\n+\n+-\n-+')
        self.assertEqual(config.choose(win, 'Pick', ['a','b']), 1)
        self.assertEqual(config.choose(win, 'Pick', ['a','b'], 1), 0)
        self.assertEqual(prompt(win, 'Name'), '+-')
        self.values['all_keyboards'] = False
        self.assertEqual(keys.capture(win, self.values, 'Learn'), '-')
        win.performance = MagicMock(envelope_preview=True)
        self.assertEqual(win.getch(), ord('+'))

    def test_mapped_navigate_right_opens_numeric_picker_without_typing(self):
        win = nav.PollingWindow(self.win, lambda: True, dict(zip('1234', calculator.NAVIGATE)))
        self.win.getch.side_effect = map(ord, '2311')
        config.edit(win, 'Audio', self.values, 'gain', page=config_schema.MENU['Audio'][0])
        self.assertEqual(self.values['gain'], self.original['gain']+1)

    def test_application_keypad_browses_and_learn_returns_to_timed_reads(self):
        raw = MagicMock(spec=curses.window)
        raw.getch.side_effect = map(ord, '\x1bOk\x1bOm\x1bOk')
        win = nav.PollingWindow(raw, lambda: True)
        self.assertEqual(win.getch(), curses.KEY_UP)
        self.assertEqual(win.getch(), curses.KEY_DOWN)
        self.values['all_keyboards'] = False
        if hasattr(raw, 'getdelay'):
            raw.getdelay.return_value = 10
        raw.getmaxyx.return_value = (14, 50)
        self.assertEqual(keys.capture(win, self.values, 'Learn'), '+')
        raw.timeout.assert_called_with(10)

    def test_running_hub_raw_key(self):
        router = MagicMock(owner=None)
        router.hub.poll.return_value = ('5', {}, 'usb')
        win = nav.Window(self.win, router, lambda: True)
        self.assertEqual(keys.capture(win, self.values, 'Learn'), '5')
        router.handle.assert_not_called()
        self.win.timeout.assert_called_with(-1)

    def test_device_cleanup(self):
        self.values.update(keypad_device='/dev/input/by-id/usb-Pad-event-kbd', exclusive_numpad=True)
        with patch.object(calculator, 'LocalPad') as pad:
            pad.return_value.poll.return_value = 'Escape'
            self.assertEqual(keys.capture(self.win, self.values, 'Learn'), 'Escape')
            pad.return_value.close.assert_called_once()
