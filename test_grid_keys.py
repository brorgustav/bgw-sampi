import curses
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock

from bank import Bank
import preferences
from terminal_ui import Controls, draw


class Shortcuts(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64, 16)
        self.c = Controls(self.b, SimpleNamespace(level=50))
        self.b.lengths[0] = self.b.positions[0] = 8
        self.b.audio[0, :8] = 123

    def keys(self, keys):
        for key in keys:
            self.c.press(key)

    def test_select_and_remap(self):
        for k in range(16):
            self.c.press(curses.KEY_F1+k)
            self.assertEqual(self.c.selected, k)
        self.c.press(curses.KEY_F1)  # Test the first page after visiting F16.
        for k in range(1, 10):
            self.b.lengths[k-1] = self.b.positions[k-1] = 8
            self.c.press(str(k))
            self.assertEqual(self.c.selected, k-1)
            self.assertEqual(self.b.positions[k-1], 0)
        values = preferences.defaults()
        values['grid_1'] = 'Mute'
        preferences.validate(values)
        self.c.shortcuts['1'] = values['grid_1']
        self.keys('1')
        self.assertEqual(self.b.mute, {8})
        self.keys('j1')
        self.assertEqual(self.c.selected, 0)
        self.assertEqual(self.b.mute, {8})

    def test_digit_pages(self):
        self.b.lengths[15] = self.b.positions[15] = 8
        self.keys('0789')
        self.assertEqual(self.c.selected, 15)
        self.assertEqual(self.b.positions[15], 0)
        self.keys('01')
        self.assertEqual(self.c.selected, 0)
        self.assertEqual(self.b.positions[0], 0)

    def test_four_by_three_remapped_digits_only_play_visible_positions(self):
        self.b.pad_layout = '4x3'
        self.b.lengths[:] = self.b.positions[:] = [8]*16
        values = preferences.defaults()
        for n, key in enumerate('123', 10):
            values['grid_'+key] = f'Page slot {n}'
            self.c.shortcuts[key] = values['grid_'+key]
            self.keys(key)
            self.assertEqual(self.c.selected, n-1)
        preferences.validate(values)
        self.keys('0123')
        self.assertEqual((self.c.selected, self.b.trigger_count), (15, 3))

    def test_strip_targets_highlighted_slot(self):
        import grid_keys
        self.keys('1')
        self.b.lengths[4] = 8
        self.b.trigger(4)
        self.keys([curses.KEY_UP, curses.KEY_RIGHT, curses.KEY_DOWN])
        self.assertEqual(self.b.levels[4], 105)
        self.assertEqual(self.b.pads[4].pitch, -1)
        self.assertEqual(self.b.pads[0].pitch, 0)
        self.assertIn('-1 st', grid_keys.strip_text(self.c))
        for _ in grid_keys.STRIP:
            self.c.press(curses.KEY_RIGHT)
            self.assertTrue(grid_keys.strip_text(self.c))

    def test_sample_and_menu_on_both_strips(self):
        import grid_keys
        self.b.strip = ('level', 'pan')
        self.b.select_slot(11)
        for recording in (False, True):
            self.b.record_button.strip = recording
            self.assertIn('Sample #12', grid_keys.strip_text(self.c, 32))
            self.c.press(curses.KEY_LEFT)
            self.assertEqual(grid_keys.strip_key(self.b), 'menu')
            grid_keys.set_strip_value(self.c, 127)
            self.assertFalse(self.c.menu.open)
            self.c.press(chr(10))
            self.assertTrue(self.c.menu.open)
            self.c.press(chr(27))

    def test_switches(self):
        self.c.shortcuts.update({'5':'Mute','6':'Solo','7':'Playback mode'})
        self.keys('567')
        self.assertEqual(self.b.mute, {0})
        self.assertEqual(self.b.solo, {0})
        self.assertEqual(self.b.pads[0].mode, 'gate')
        self.keys('5677')
        self.assertFalse(self.b.mute or self.b.solo)
        self.assertEqual(self.b.pads[0].mode, 'one-shot')

    def test_duplicate_and_undo(self):
        self.b.confirm_paste = True
        self.b.lengths[1] = self.b.positions[1] = 4
        self.c.shortcuts['8'] = 'Duplicate'
        self.keys('8\x1b')
        self.assertEqual(self.b.lengths[2], 0)
        self.keys('8\n')
        self.assertEqual(self.c.selected, 2)
        self.assertEqual(self.b.audio[2,0], 123)
        self.assertEqual(self.b.lengths[1], 4)
        self.keys('u')
        self.assertEqual(self.b.lengths[2], 0)
        self.keys('8')
        self.assertNotEqual(self.c.mode, 'duplicate')

    def test_duplicate_is_immediate_by_default(self):
        self.c.shortcuts['8'] = 'Duplicate'
        self.keys('8')
        self.assertEqual(self.c.mode, '')
        self.assertEqual(self.c.selected, 1)
        self.assertEqual(self.b.audio[1, 0], 123)
        self.keys('u')
        self.assertFalse(self.b.lengths[1])

    def test_bank_changed_during_confirmation(self):
        self.b.confirm_paste = True
        self.c.shortcuts['8'] = 'Duplicate'
        self.keys('8')
        self.b.change_level(0, -5)
        self.keys('\r')
        self.assertFalse(self.b.lengths[1])

    def test_session_and_settings_labels_keep_existing_shortcuts(self):
        import preferences
        import grid_keys
        self.c.query = 'session adjustments'
        self.assertEqual(grid_keys.matches(self.c), ['Quick recording'])
        self.c.query = 'live settings'
        self.assertIn('Live settings', grid_keys.matches(self.c))
        field = preferences.FIELDS['letter_v']
        self.assertEqual(field.label('Live settings'), 'Settings')
        self.assertEqual(field.label('Quick recording'), 'Session adjustments')
        for action in ('Live settings', 'Quick recording'):
            self.assertEqual(field.choices[field.labels.index(field.label(action))], action)

    def test_search_and_mixer_help(self):
        self.keys('?muTe\r')
        self.assertEqual(self.b.mute, {0})
        self.keys(':\th')
        self.assertTrue(self.c.context_help)
        self.keys('h')
        self.assertFalse(self.c.context_help)
        self.assertEqual(self.c.mode, 'live')
        self.keys('vw?')
        self.assertTrue(self.c.context_help)

    def help_text(self, size=(20, 60)):
        win = MagicMock()
        win.getmaxyx.return_value = size
        draw(win, self.c, 48000, (0,0), '', False)
        return ' '.join(call.args[2] for call in win.addnstr.call_args_list)

    def test_chord_help_uses_current_assignment(self):
        import grid_keys
        self.b.mapping = dict(self.b.mapping, key_mode=34)
        self.c.press('h')
        self.c.help_page = list(grid_keys.HELP).index('Play and record')
        text = self.help_text((40,80))
        self.assertIn('Hold Key Mode (CC34 or HID)', text)
        self.assertIn('Up/Down  1 octave', text)
        self.assertIn('Left/Right  1 semitone', text)
        self.assertNotIn('{key_mode}', text)

    def test_tempo_shortcut_help_shows_the_current_mode(self):
        import grid_keys
        self.keys('h')
        for page in ('Play and record', 'Sequencer (;)'):
            self.c.help_page = list(grid_keys.HELP).index(page)
            for mode in ('Cursor only', 'Preview hits', 'Jump playback'):
                self.c.bank.tempo_steps = mode
                self.assertIn('Up/Down   ' + mode, self.help_text((48,80)))

    def test_gamepad_help_shows_current_assignments(self):
        import grid_keys
        self.b.gamepad_settings = dict(gamepad_south='Play slot 16')
        self.keys('h')
        self.c.help_page = list(grid_keys.HELP).index('Gamepad')
        text = self.help_text((40,80))
        self.assertIn('SN30 Pro', text)
        self.assertIn('Play slot 16', text)

    def test_help_in_calculator_mode(self):
        self.keys('jh')
        self.assertIn('All settings', self.help_text())
        self.c.press(curses.KEY_BTAB)
        self.assertIn('Calculator (active)', self.help_text())
        self.keys('\th')
        self.assertEqual(self.c.mode, '')
        self.assertTrue(self.c.calculator)

    def test_help_small_screen(self):
        self.keys('h')
        self.assertIn('Settings', self.help_text((8, 32)))
        self.c.press(curses.KEY_DOWN)
        self.assertNotIn('All settings', self.help_text((8, 32)))
        self.c.press(curses.KEY_RIGHT)
        self.assertIn('Play and record', self.help_text((8, 32)))
        self.assertEqual(self.c.selected, 0)
        self.keys('\x1b')
        self.assertEqual(self.c.mode, '')

    def test_large_grid(self):
        self.b.pad_layout = "4x4"
        self.c.shortcuts['9'] = 'Performance view'
        self.keys('9')
        win = MagicMock()
        win.getmaxyx.return_value = (32, 100)
        draw(win, self.c, 48000, (0,0), '', False)
        lines = [call.args for call in win.addnstr.call_args_list]
        self.assertEqual(sum('EMPTY' in row[2] for row in lines), 15)
        self.assertTrue(any(row[0] == 22 and '[01]' in row[2] for row in lines))
        self.assertIn('Q quit', lines[-1][2])
        self.keys('9')
        self.assertEqual(self.c.view, 'auto')
