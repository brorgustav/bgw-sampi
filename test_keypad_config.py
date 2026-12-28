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
            self.values[nav.field('7')] = 'Save'
            self.run_menu(*([down]*4), 10, ord('A'), 10, 27)
            self.assertEqual(numpad_maps.names(), ['A'])
            saved = self.values.copy()
            self.values = self.original.copy()
            self.run_menu(*([down]*5), 10, 10, 10, 27, 27, 27, 27)
            self.assertEqual(self.values, self.original)
            self.assertEqual(self.run_menu(*([down]*5), 10, 10, 10, down, 10, ord('s')), 'save')
            self.assertEqual(self.values, saved)

    def test_loading_in_running_tui_autosaves_both_layers_once(self):
        import audio_settings
        import numpad_maps
        with tempfile.TemporaryDirectory() as folder, patch.object(audio_settings,'ROOT',Path(folder)):
            draft = self.values.copy()
            draft[calculator.field('1')] = 'Loop'
            draft[nav.field('1')] = 'Save'
            numpad_maps.save('Kit', draft)
            self.win.getch.side_effect = [curses.KEY_DOWN]*5 + [10,10,10,curses.KEY_DOWN,10,27]
            save = MagicMock(return_value='Saved.')
            config.calculator_menu(self.win,self.values,self.original,True,None,save)
            self.assertEqual(self.values, draft)
            save.assert_called_once_with()

    def test_learn_back_swaps_and_keeps_aliases(self):
        down = curses.KEY_DOWN
        result = self.run_menu(down,down,down,10,ord('l'),ord('7'),ord('s'))
        self.assertEqual(result, 'save')
        self.assertEqual(keys.assigned(self.values, 'Back'), ['7','-','Escape','Backspace'])
        self.assertEqual(self.values[nav.field('0')], 'Home')
        self.assertEqual(self.values[calculator.field('7')], 'Page pad 7')
        preferences.validate(self.values)
        self.win.timeout.assert_called_with(-1)

    def test_guided_learn_stages_and_cancel_preserves(self):
        with patch.object(keys, 'capture', side_effect=['4', '6', '8', '2', '5', '0']):
            self.assertIn('Press S', keys.learn_navigation(self.win, self.values, lambda *a, **k: 0))
        self.assertEqual(self.values[nav.field('4')], 'Left')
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
        self.assertEqual(self.values[nav.field('+')], 'Fine')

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
                keys.learn_navigation(self.win, self.values, choose, strip=True)
            self.assertEqual(self.values, self.original)

    def test_cancel_back_one_level(self):
        self.assertEqual(self.run_menu(curses.KEY_DOWN,10,ord('l'),27,-1,27,ord('s')), 'save')
        self.assertEqual(self.values, self.original)

    def test_required_key_protected(self):
        with self.assertRaises(ValueError):
            keys.bind(self.values, 'Save', None, '8')
        self.assertEqual(self.values, self.original)

    def test_running_hub_raw_key(self):
        router = MagicMock(owner=None)
        router.hub.poll.return_value = ('5', {}, 'usb')
        win = nav.Window(self.win, router, lambda: True)
        self.assertEqual(keys.capture(win, self.values, 'Learn'), '5')
        router.handle.assert_not_called()
        self.win.timeout.assert_called_with(-1)

    def test_enter_learn_alias(self):
        down = curses.KEY_DOWN
        self.run_menu(down,down,down,10,10,down,10,10,ord('6'),ord('s'))
        self.assertCountEqual(keys.assigned(self.values, 'Back'), ['0','6','Escape','Backspace'])
        self.assertEqual(self.values[nav.field('-')], 'Right')

    def test_device_cleanup(self):
        self.values.update(keypad_device='/dev/input/by-id/usb-Pad-event-kbd', exclusive_numpad=True)
        with patch.object(calculator, 'LocalPad') as pad:
            pad.return_value.poll.return_value = 'Escape'
            self.assertEqual(keys.capture(self.win, self.values, 'Learn'), 'Escape')
            pad.return_value.close.assert_called_once()
