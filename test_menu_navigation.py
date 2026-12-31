import curses
from unittest import TestCase
from unittest.mock import MagicMock, patch

import preferences
import sampi_config as config
from sampler_menu import navigate, prompt, screen


class Navigation(TestCase):
    def setUp(self):
        self.win = MagicMock()
        self.win.getmaxyx.return_value = (12, 40)

    def test_find_edit_review_save_exit(self):
        saved = preferences.defaults()
        self.win.getch.side_effect = [
            ord('/'), *map(ord, 'trim dbfs'), 10, 10, curses.KEY_RIGHT, curses.KEY_UP, curses.KEY_RIGHT, 27,
            27, 27, 9, 27,
            27, 10, 27, curses.KEY_DOWN, 10]
        with patch('curses.curs_set'), patch.object(preferences, 'read_all', return_value=saved), \
                patch.object(preferences, 'save') as save:
            config.menu(self.win)
        self.assertEqual(save.call_args.args[0]['trim_db'], -41)
        self.assertEqual(saved['trim_db'], -42)
        self.assertTrue(any('-42 -> -41' in a.args[2] for a in self.win.addnstr.call_args_list))

    def test_choice_cancel_and_numeric_limits(self):
        values = preferences.defaults()
        self.win.getch.side_effect = [10, curses.KEY_DOWN, 27, 27]
        config.edit(self.win, 'Sound and devices', values)
        self.assertEqual(values['audio'], 'auto')
        self.win.getch.side_effect = [curses.KEY_RIGHT, curses.KEY_UP, curses.KEY_RIGHT, 27]
        config.edit(self.win, 'Sound and devices', values, 'volume')
        self.assertEqual(values['volume'], 100)

    def test_selectable_back(self):
        self.win.getch.side_effect = [curses.KEY_UP, 10]
        self.assertIsNone(config.choose(self.win, 'Pick', ['First','Second']))
        self.win.getch.side_effect = [curses.KEY_UP, curses.KEY_UP, 10]
        self.assertEqual(config.choose(self.win, 'Pick', ['First','Second']), 1)
        self.win.getch.reset_mock()
        with patch.object(preferences, 'read_all', return_value=preferences.defaults()):
            self.win.getch.side_effect = [10, 10] + [curses.KEY_UP, 10]*3
            config.menu(self.win)
            self.assertEqual(self.win.getch.call_count, 8)

    def test_text_cursor(self):
        self.win.getch.side_effect = [curses.KEY_HOME, curses.KEY_RIGHT, curses.KEY_DC,
                                      ord('b'), curses.KEY_END, ord('d'), 10]
        self.assertEqual(prompt(self.win, 'Name', 'axc'), 'abcd')

    def test_compact_layout(self):
        labels = [str(n) for n in range(50)]
        screen(self.win, 'Choose', labels, 32, 'A short hint')
        lines = [a.args[2] for a in self.win.addnstr.call_args_list]
        self.assertTrue(any('33/50' in line for line in lines))
        self.assertTrue(any(line.startswith('> 32') for line in lines))
        self.assertTrue(all(len(line) <= 39 for line in lines))
        self.assertEqual(navigate(self.win, curses.KEY_NPAGE, 48, 50), 49)
        self.assertEqual(navigate(self.win, curses.KEY_PPAGE, 1, 50), 0)
