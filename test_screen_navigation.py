"""One panel cursor, consistent actions and safe repeats across screen sizes."""
import curses
from importlib.util import find_spec
import os
import unittest
from unittest.mock import patch, MagicMock

import calculator
import grid_keys
from controllers import Hub, profile
from panel_controls import keyboard_menu
from pad_navigation import Router
from terminal_ui import Controls, draw
from test_standalone import fixture


class Screens(unittest.TestCase):
    def setUp(self):
        self.panel = fixture()
        self.addCleanup(self.panel.close)
        self.controls = Controls(self.panel.b, self.panel.gain, True)

    def test_terminal_opens_shared_sound_and_connections(self):
        import live_menu
        p, c = self.panel, self.controls
        for category in ('Effects', 'Connections'):
            c.menu.choose(c, live_menu.ROOT.index(category))
            self.assertTrue(p.open)
            self.assertEqual(p.category, category)
            if category == 'Effects':
                self.assertEqual(p.key, 'volume')
            else:
                self.assertEqual(p.tool.page.title, 'Connections')
            p.midi_menu(False)

    def test_ssh_signs_follow_play_and_record_strips(self):
        p, c = self.panel, self.controls
        c.ssh = True
        def ssh(key):
            c.press(key, physical=False, keyboard=True)

        level, volume = p.b.levels[0], p.gain.level
        ssh('+')
        self.assertGreater(p.b.levels[0], level)
        ssh('-')
        self.assertEqual(p.b.levels[0], level)
        ssh(curses.KEY_LEFT)
        self.assertEqual(grid_keys.strip_key(p.b), 'menu')
        ssh('+')
        self.assertTrue(p.at_root)
        ssh(curses.KEY_RIGHT)
        self.assertEqual(p.key, 'volume')
        ssh(curses.KEY_LEFT)
        ssh(curses.KEY_LEFT)
        self.assertTrue(c.on_grid)
        ssh('r')
        ssh(curses.KEY_RIGHT)
        self.assertEqual(grid_keys.strip_key(p.b), 'input_gain')
        gain = p.b.input_gain
        ssh('+')
        self.assertGreater(p.b.input_gain, gain)
        ssh('-')
        self.assertEqual(p.b.input_gain, gain)
        self.assertEqual(p.gain.level, volume)

    def test_right_uses_lcd_submenus_left_returns_one_level_enter_opens_editor(self):
        p, c = self.panel, self.controls
        c.calculator = False
        c.press('\t')
        c.press('-')
        c.press(curses.KEY_RIGHT)
        self.assertTrue(p.inside)
        self.assertEqual(p.category, 'Pad')
        self.assertFalse(c.menu.open)
        p.row = p.groups['Pad'].index('Envelope')
        p.navigate('B')
        p.row = p.groups['Pad'].index('attack')
        c.press(curses.KEY_RIGHT)
        self.assertTrue(p.edit)
        attack = p.b.pads[0].attack
        c.press('+')
        self.assertEqual(p.b.pads[0].attack, attack + 1)
        c.press('-')
        self.assertEqual(p.b.pads[0].attack, attack)
        c.press(curses.KEY_LEFT)
        self.assertFalse(p.edit)
        self.assertTrue(p.inside)
        self.assertEqual(p.key, 'attack')
        c.press(curses.KEY_LEFT)
        self.assertEqual(p.key, 'Envelope')
        c.press(curses.KEY_LEFT)
        self.assertTrue(p.at_root)
        self.assertEqual(p.category, 'Pad')
        c.press('\n')
        self.assertFalse(p.modal)
        self.assertEqual(c.menu.group, 'Pad')

    def test_mapped_directions_keep_shared_cursor_and_cannot_confirm(self):
        p, c = self.panel, self.controls
        c.keymap.update(dict(zip('/*+-', calculator.NAVIGATE)))
        c.press('\t')
        c.press('-')
        c.press('*')
        self.assertTrue(p.inside)
        self.assertEqual(p.category, 'Pad')
        c.press('/')
        self.assertTrue(p.at_root)
        c.press('+')
        self.assertEqual(p.category, 'Quick')
        p.confirm = ('paste', 0, p.b.version)
        c.press('*')
        self.assertTrue(p.confirm)
        c.press('/')
        self.assertFalse(p.confirm)

    def test_short_menu_hints_include_controller_keys_and_protect_confirmation(self):
        from test_ui_simplicity import Screen
        p, c = self.panel, self.controls
        def footer():
            win = Screen(25, 8)
            draw(win, c, 12000, p.monitor, 'USB', False)
            return win.rows[-1].strip()

        c.press('\t')
        self.assertEqual(footer(), '← back  → open  +/- move')
        c.press(curses.KEY_RIGHT)
        c.press(curses.KEY_RIGHT)
        self.assertEqual(footer(), '← back  → done  +/- edit')
        p.confirm = ('paste', 0, p.b.version)
        p.poll()
        self.assertIn('Enter confirm', footer())
        self.assertNotIn('→', footer())

    def test_take_options_use_enter_to_confirm_and_back_to_same_row(self):
        p,c = self.panel,self.controls
        p.enter()
        p.group = tuple(p.groups).index('Record')
        c.press(curses.KEY_RIGHT)
        p.row = p.groups['Record'].index('Take options')
        c.press(curses.KEY_RIGHT)
        p.row = p.groups['Record'].index('save_defaults')
        with patch.object(p,'save') as save:
            c.press(curses.KEY_RIGHT)
            self.assertTrue(p.edit)
            c.press(curses.KEY_RIGHT)
            save.assert_not_called()
            c.press(curses.KEY_ENTER)
            save.assert_called_once_with('save_defaults')
        c.press(curses.KEY_LEFT)
        self.assertEqual(p.key, 'Take options')

    def test_terminal_panel_and_hat_share_cursor(self):
        p, c = self.panel, self.controls
        c.press(chr(7))
        c.press(curses.KEY_DOWN)
        p.poll()
        self.assertEqual(p.category, 'Pad')
        self.assertIn('last pad', keyboard_menu(p.detail)[3])
        p.navigate('B')
        c.press(curses.KEY_UP)
        p.poll()
        self.assertEqual(p.detail[1][p.detail[2]], 'Back')
        c.press(curses.KEY_ENTER)
        self.assertFalse(p.inside)
        self.assertTrue(p.open)
        p.confirm = ('paste', 0, p.b.version)
        c.press(curses.KEY_RIGHT)
        self.assertTrue(p.confirm)
        c.press(chr(27))
        self.assertFalse(p.confirm)

    def test_confirm_load_releases_headless_keypad_before_next_hit(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import storage
        p = self.panel
        b = p.b
        with TemporaryDirectory() as folder:
            b.project = Path(folder)/'working.zip'
            other = Path(folder)/'other.zip'
            storage.save(b, b.sample_rate, other)
            b.select_slot(14)
            router = Router(Hub(self.controls,'',False,[]), {}, headless=True)
            pad = profile('test', True)
            pad['keys'] = {'2':'Navigate Down', '6':'Navigate Right', '1':'Page pad 1'}
            router.open('pad:a', 0)
            # Banks > other > Load bank > Confirm. No display tick before pad 1.
            for n, key in enumerate('2226' '226' '26' '26', 1):
                router.handle((key, pad, 'pad:a'), n)
            self.assertEqual(b.project, other)
            self.assertIsNone(router.owner)
            self.assertFalse(p.modal)
            router.handle(('1', pad, 'pad:a'), n+1)
            self.assertEqual(b.control_slot, 0)
            self.assertEqual(b.trigger_count, 1)

    def test_pad_repeat_only_moves(self):
        p = self.panel
        router = Router(Hub(self.controls,'',False,[]), {}, headless=True)
        router.owner = 'pad:a'
        pad = profile('test', True)
        pad['keys'] = {'2':'Navigate Down', '6':'Navigate Right'}
        p.enter()
        router.handle(('2',pad,'pad:a'),0)
        self.assertEqual(p.group, 1)
        router.tick(.5)
        self.assertEqual(p.group, 2)
        router.handle((calculator.KeyUp('2'),pad,'pad:a'),.6)
        router.handle(('6',pad,'pad:a'),.7)
        router.tick(2)
        self.assertTrue(p.inside)
        self.assertFalse(p.edit)
        self.assertEqual(p.row, 0)

    def test_browse_and_prompt_are_distinct(self):
        from sampler_menu import menu_key
        from sampi_config import choose
        w = MagicMock()
        w.getmaxyx.return_value = (8,25)
        w.getch.side_effect = [curses.KEY_RIGHT, curses.KEY_RIGHT, curses.KEY_LEFT]
        self.assertEqual(menu_key(w,'Settings',['Audio'],browse=True),10)
        self.assertIsNone(choose(w, 'Confirm?', ['Delete']))

    @unittest.skipUnless(find_spec('pygame'), 'optional desktop')
    def test_desktop_and_hat_share_menu_and_mouse_does_not_play_pads(self):
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy'):
            import desktop
            pg = desktop.pg
            p = self.panel
            frames = iter(range(4))
            def active():
                n = next(frames)
                if n == 0:
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_TAB))
                elif n == 1:
                    self.assertTrue(p.open)
                    p.navigate('Y')
                    for pos in [(60,250), desktop.MENU_BUTTONS['OK'].center]:
                        pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, button=1,pos=pos))
                elif n == 2:
                    self.assertTrue(p.inside)
                    self.assertEqual(p.category, 'Pad')
                    self.assertEqual(p.b.trigger_count, 0)
                    pg.event.post(pg.event.Event(pg.KEYDOWN,key=pg.K_LEFT))
                else:
                    self.assertTrue(p.open)
                    self.assertFalse(p.inside)
                    pg.event.post(pg.event.Event(pg.QUIT))
                return True
            desktop.run(p.b,12000,active,[0,0])
