import curses
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import MagicMock, patch

import calculator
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
            self.run_menu(*([down]*3), 10, ord('A'), 10, 27)
            self.assertEqual(numpad_maps.names(), ['A'])
            saved = self.values.copy()
            self.values = self.original.copy()
            self.run_menu(*([down]*4), 10, 10, 10, 27, 27, 27, 27)
            self.assertEqual(self.values, self.original)
            self.assertEqual(self.run_menu(*([down]*4), 10, 10, 10, down, 10, ord('s')), 'save')
            self.assertEqual(self.values, saved)

    def test_loading_in_running_tui_autosaves_shared_keys_once(self):
        import audio_settings
        import numpad_maps
        with tempfile.TemporaryDirectory() as folder, patch.object(audio_settings,'ROOT',Path(folder)):
            draft = self.values.copy()
            draft[calculator.field('1')] = 'Loop'
            draft[calculator.field('2')] = 'Navigate Right'
            numpad_maps.save('Kit', draft)
            self.win.getch.side_effect = [curses.KEY_DOWN]*4 + [10,10,10,curses.KEY_DOWN,10,27]
            save = MagicMock(return_value='Saved.')
            config.calculator_menu(self.win,self.values,self.original,True,None,save)
            self.assertEqual(self.values, draft)
            save.assert_called_once_with()

    def test_single_keymap_in_both_editors(self):
        import config_schema
        self.assertEqual([page.title for page in config_schema.CALCULATOR],
                         ['Setup', 'Performance keys', 'Menu access', 'Save keymap',
                          'Saved keymaps', 'Devices and pairing'])
        self.assertFalse(any(key.startswith('nav_keypad_') for key in config_schema.FIELDS))
        self.run_menu(27)
        text = ' '.join(call.args[2] for call in self.win.addnstr.call_args_list)
        self.assertIn('Performance keys', text)
        self.assertNotIn('Menu keys', text)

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
        with patch.object(config, 'choose', return_value=calculator.ACTIONS.index('Navigate Left')):
            self.assertEqual(self.run_menu(curses.KEY_DOWN,10,ord('l'),ord('+'),ord('s')), 'save')
        self.assertEqual(self.values[calculator.field('+')], 'Navigate Left')

    def test_learn_strip_stages_only_four_performance_keys(self):
        with patch.object(config, 'choose', return_value=0), patch.object(keys, 'capture', side_effect='/*+-'):
            self.assertEqual(self.run_menu(curses.KEY_DOWN,10,ord('g'),ord('s')), 'save')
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
        self.assertEqual(self.run_menu(curses.KEY_DOWN,10,ord('l'),27,-1,27,ord('s')), 'save')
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
