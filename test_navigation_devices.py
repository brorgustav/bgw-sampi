import unittest
from unittest.mock import MagicMock
from types import SimpleNamespace
import calculator
from bank import Bank
import controllers
from controller_setup import port_id, validate
from pad_navigation import Router
from terminal_ui import Controls
import preferences


class Devices(unittest.TestCase):
    def setUp(self):
        self.b = Bank(64,8)
        self.c = Controls(self.b, None, True)
        self.c.win = MagicMock()
        self.c.win.getmaxyx.return_value = (24,80)
        self.hub = controllers.Hub(self.c, '', False, [])
        self.router = Router(self.hub, {'nav_enabled':True})
        self.pad = controllers.profile('test', True)

    def send(self, key, now, source='pad:a'):
        return self.router.handle((key, self.pad, source), now)

    def test_key_mode_and_navigate_chord_is_one_step_per_press(self):
        b = self.b
        b.positions[0] = b.lengths[0] = 8
        self.pad['keys'].update({'*':'Key Mode', '+':'Navigate Up', '-':'Navigate Down'})
        self.send('*', 0)
        self.send('+', .01)
        self.router.tick(2)
        self.assertEqual(b.pads[0].transpose, 12)
        self.send(calculator.KeyUp('*'), 2.1)
        self.router.tick(3)
        self.send(calculator.KeyUp('+'), 3.1)
        self.assertEqual((b.chromatic, b.levels[0]), (None, 100))
        self.send('*', 4)
        self.send(calculator.KeyUp('*'), 4.1)
        self.assertEqual(b.chromatic, 0)
        self.send('*', 5)
        for n in range(2):
            self.send('-', 6+n)
            self.send(calculator.KeyUp('-'), 6.1+n)
        self.send(calculator.KeyUp('*'), 8)
        self.assertEqual((b.chromatic, b.pads[0].transpose, b.levels[0]), (0, -12, 100))
        self.assertFalse(self.router.strip_repeat)

    def test_horizontal_chord_cannot_scroll_after_key_mode_release(self):
        b = self.b
        b.positions[0] = b.lengths[0] = 8
        self.pad['keys'].update({'*':'Key Mode', '+':'Navigate Right', '-':'Navigate Left'})
        for n, (arrow, expected) in enumerate((('+', 1), ('-', 0))):
            start = n * 4
            self.send('*', start)
            self.send(arrow, start + .05)
            self.send(calculator.KeyUp('*'), start + .1)
            self.router.tick(start + 2)
            self.assertIsNone(self.router.strip_repeat)
            self.assertEqual((b.pads[0].transpose, b.strip_index), (expected, 0))
            self.assertIsNone(b.chromatic)
            self.send(calculator.KeyUp(arrow), start + 3)
        self.send('+', 9)
        self.assertEqual(b.strip_index, 1)

    def test_tap_tempo_modifier_fine_steps_preserve_strip_and_do_not_create_taps(self):
        b = self.b
        self.pad['keys'].update({'*':'Tap tempo','+':'Navigate Right','-':'Navigate Left'})
        before = b.version
        self.send('*', 0)
        self.send('+', .01)
        self.assertEqual((b.tempo, b.version), (120.1, before+1))
        self.assertTrue(b.sync)
        self.send(calculator.KeyUp('+'), .02)
        self.send('-', .03)
        self.send(calculator.KeyUp('*'), .04)
        self.router.tick(5)
        self.send(calculator.KeyUp('-'), 5.1)
        self.assertEqual((b.tempo, b.levels[0], b.strip_index), (120, 100, 0))
        self.assertFalse(b.tempo_holds or b.taps or self.router.strip_repeat)
        for tempo, arrow in ((300, '+'), (30, '-')):
            b.tempo = tempo
            self.send('*', 6)
            self.send(arrow, 6.1)
            self.send(calculator.KeyUp(arrow), 6.2)
            self.send(calculator.KeyUp('*'), 6.3)
            self.assertEqual(b.tempo, tempo)
        b.looping[0] = True
        self.send('*', 7)
        self.send('+', 7.1)
        self.assertIn('loops', self.c.notice)
        self.send(calculator.KeyUp('+'), 7.2)
        self.send(calculator.KeyUp('*'), 7.3)
        self.assertEqual(b.tempo, 30)
        self.assertFalse(b.taps)

    def test_tap_tempo_uses_down_times_and_cancels_on_disconnect(self):
        from unittest.mock import patch
        b = self.b
        with patch('bank.time.monotonic') as clock:
            for start, duration in ((1, .04), (1.5, .28)):
                clock.return_value = start
                self.send('+', start)
                clock.return_value = start + duration
                self.send(calculator.KeyUp('+'), start + duration)
        self.assertEqual(b.tempo, 120)
        self.assertEqual(b.taps, [1, 1.5])
        self.send('+', 2)
        self.hub.disconnect('pad:a')
        self.assertFalse(b.tempo_holds)
        self.send(calculator.KeyUp('+'), 2.2)
        self.assertEqual(b.taps, [1, 1.5])

    def test_held_tap_tempo_with_midi_arrows_is_one_step_without_repeat(self):
        b = self.b
        b.tempo = 90
        self.send('+', 0)
        for value in (127, 125, 0):
            b.midi(SimpleNamespace(type='control_change', channel=0,
                                   control=b.mapping['strip_right'], value=value))
        self.send(calculator.KeyUp('+'), .2)
        self.assertEqual(b.tempo, 90.1)
        self.assertFalse(b.arrow_holds or b.strip_moves or b.taps)

    def test_mixed_controllers_and_disconnect(self):
        b = self.b
        b.positions[0] = b.lengths[0] = 8
        self.send('/', 0)
        for value in (127, 0):
            b.midi(SimpleNamespace(type='control_change', channel=0, control=93, value=value))
        self.send(calculator.KeyUp('/'), .3)
        self.assertEqual(b.pads[0].transpose, 12)
        self.send('/', .4)
        self.hub.disconnect('pad:a')
        self.assertFalse(b.key_mode_holds)
        self.send('Down', .6)
        self.assertEqual(b.levels[0], 95)
        self.assertIsNone(b.chromatic)

    def test_direct_strip_leaves_pads_playable(self):
        import grid_keys
        self.pad['keys'].update({'0':'Navigate Left','*':'Navigate Right',
                                 '+':'Navigate Up','-':'Navigate Down','2':'Page pad 2'})
        self.send('-',0)
        self.send(calculator.KeyUp('-'),0.05)
        self.assertEqual(self.b.levels[0],95)
        self.send('+',.1)
        self.send(calculator.KeyUp('+'),.15)
        self.assertEqual(self.b.levels[0],100)
        self.send('0',.2)
        self.send(calculator.KeyUp('0'),.3)
        self.assertEqual(grid_keys.strip_key(self.b),'menu')
        self.router.tick(1)
        self.send('*',1.1)
        self.send(calculator.KeyUp('*'),1.15)
        self.assertEqual(grid_keys.strip_key(self.b),'level')
        self.assertIsNone(self.router.owner)
        self.assertFalse(self.c.menu.open)
        self.b.positions[1] = self.b.lengths[1] = 8
        self.send('2',1.2)
        self.assertEqual(self.b.trigger_count,1)
        self.b.record_button.strip = True
        self.b.record_button.index = 0
        self.send('*',1.3)
        self.send(calculator.KeyUp('*'),1.35)
        self.assertEqual(grid_keys.strip_key(self.b),'input_gain')
        self.assertEqual(self.b.strip_index,0)

    def test_strip_old_names(self):
        saved = {'keypad_1': 'Strip previous', 'keypad_2': 'Quick Control Strip Next', 'extra_pads': [{'keys': {'+': 'Strip increase'}}]}
        preferences.upgrade_pad_actions(saved)
        self.assertEqual(saved['keypad_1'], 'Navigate Left')
        self.assertEqual(saved['keypad_2'], 'Navigate Right')
        self.assertEqual(saved['extra_pads'][0]['keys']['+'], 'Navigate Up')

    def test_page_hold_without_isolation(self):
        self.pad['keys']['-'] = 'Switch page'
        self.pad['isolated'] = False
        self.send('-', 0)
        self.router.tick(.55)
        self.send(calculator.KeyUp('-'), .7)
        self.assertTrue(self.c.menu.open)
        self.assertEqual(self.c.selected, 0)

    def test_press_both_navigate_keys_resets_once_and_stops_repeating(self):
        self.pad['keys'].update({'+':'Navigate Up', '-':'Navigate Down'})
        for first, second in ('+-', '-+'):
            self.b.levels[0] = 45
            self.send(first, 0)
            self.router.tick(.55)
            self.assertEqual(self.b.levels[0], 51 if first == '+' else 39)
            self.send(second, .6)
            self.assertEqual(self.b.levels[0], 100)
            self.assertIsNone(self.router.strip_repeat)
            self.send(calculator.KeyUp(second), .7)
            self.router.tick(3)
            self.send(calculator.KeyUp(first), 3.1)
            self.assertEqual(self.b.levels[0], 100)

    def test_reset_requires_overlapping_keys_on_same_device_and_target(self):
        self.b.levels[:2] = [40, 60]
        self.send('Up', 0)
        self.send(calculator.KeyUp('Up'), .01)
        self.send('Down', .02)
        self.assertEqual(self.b.levels[0], 40)
        self.send('Up', .03, 'pad:b')
        self.assertEqual(self.b.levels[0], 45)
        self.router.disconnect('pad:b')
        self.send('Down', .04, 'pad:b')
        self.assertEqual(self.b.levels[0], 40)
        self.b.select_slot(1)
        self.send('Up', .05, 'pad:b')
        self.assertEqual(self.b.levels[:2], [40, 65])

    def test_independent_keypad_resets_its_own_pad(self):
        self.pad['independent'] = True
        self.hub.slots['pad:a'] = 3
        self.b.levels[0] = self.b.levels[3] = 40
        self.send('Down', 0)
        self.send('Up', .01)
        self.assertEqual((self.b.levels[0], self.b.levels[3]), (40, 100))

    def test_hold_fine_repeat_and_release(self):
        self.pad['keys']['-'] = 'Navigate Down'
        self.pad['isolated'] = False
        self.send('-', 0)
        self.assertEqual(self.b.levels[0], 95)
        self.send(calculator.KeyUp('-'), .2, 'pad:b')
        self.router.tick(.35)
        self.assertEqual(self.b.levels[0], 95)
        self.router.tick(.36)
        self.router.tick(.44)
        self.assertEqual(self.b.levels[0], 94)
        self.router.tick(1.3)
        self.router.tick(1.38)
        self.assertEqual(self.b.levels[0], 92)
        self.send(calculator.KeyUp('-'), 1.4)
        self.router.tick(2)
        self.assertEqual(self.b.levels[0], 92)
        self.assertFalse(self.c.menu.open)

    def test_disconnect_and_delayed_release(self):
        self.pad['keys']['*'] = 'Navigate Right'
        self.send('*', 0)
        self.hub.on_disconnect('pad:a')
        self.router.tick(.6)
        self.assertEqual(self.b.strip_index, 1)
        self.send('*', 1)
        self.router.tick(1.4)
        self.send(calculator.KeyUp('*'),1.6)
        self.router.tick(2)
        self.assertFalse(self.c.menu.open)
        self.assertEqual(self.b.strip_index, 3)

    def test_hold_browses_past_menu_and_toggles_only_once(self):
        import grid_keys
        self.pad['keys'].update({'0':'Navigate Left', '+':'Navigate Up'})
        self.send('0', 0)
        self.assertEqual(grid_keys.strip_key(self.b), 'menu')
        self.router.tick(.6)
        self.assertEqual(grid_keys.strip_key(self.b), grid_keys.control_items(self.b)[-2])
        self.send(calculator.KeyUp('0'), .7)
        self.b.strip_index = grid_keys.control_items(self.b).index('mode')
        self.send('+', 1)
        self.router.tick(2)
        self.assertIsNone(self.router.strip_repeat)
        self.assertFalse(self.c.menu.open)

    def test_default_page_hold_headless(self):
        from test_standalone import fixture
        panel = fixture()
        self.addCleanup(panel.close)
        c = Controls(panel.b, panel.gain, True)
        router = Router(controllers.Hub(c, '', False, []), {}, headless=True)
        router.handle(('0', self.pad, 'pad:a'), 0)
        router.tick(.6)
        router.handle((calculator.KeyUp('0'), self.pad, 'pad:a'), .7)
        self.assertTrue(panel.open)
        self.assertEqual(c.selected, 0)

    def test_arrows_in_nested_menu(self):
        import curses
        self.pad['keys'].update(dict(zip('/*+-', calculator.NAVIGATE)))
        self.send('0',0)
        self.router.tick(.6)
        for key,code in zip('/*+-',(27,10,curses.KEY_UP,curses.KEY_DOWN)):
            self.assertEqual(self.router.handle((key,self.pad,'pad:a'),1,nested=True),code)
        self.assertEqual(self.b.strip_index,0)
        self.assertEqual(self.b.levels[0],100)
        self.router.options['nav_keypad_plus'] = 'Back'
        self.assertEqual(self.router.handle(('+', self.pad, 'pad:a'), 2, nested=True), curses.KEY_UP)

    def test_terminal_menu_uses_navigate_keys(self):
        self.b.lengths[0] = self.b.positions[0] = 16
        self.c.keymap.update(dict(zip('/*+-', calculator.NAVIGATE)))
        self.c.open_strip_menu()
        self.c.press('-')
        self.assertEqual(self.c.menu.group_row,1)
        self.c.press('+')
        self.c.press('*')
        self.assertEqual(self.c.menu.group, 'Pad')
        self.c.press('/')
        self.assertIsNone(self.c.menu.group)
        for key in '----*----':
            self.c.press(key)
        self.assertEqual(self.c.press('*'), 'settings')
        self.assertEqual(self.b.levels[0],100)

    def test_terminal_keys(self):
        self.c.keymap = dict(self.c.keymap, **{'/':'Navigate Right','*':'Navigate Left'})
        self.c.press('/')
        self.assertEqual(self.b.strip_index,1)
        self.c.press('*')
        self.assertEqual(self.b.strip_index,0)
        self.assertFalse(self.c.menu.open)

    def test_remapped_hold_key_sustains_key_loop_instead_of_opening_menu(self):
        import numpy as np
        import samples
        samples.put(self.b,0,np.full(31,950,'i2'),samples.Pad(key_loop=True),100)
        self.b.key_mode(True)
        self.pad['keys']['0'] = 'Play slot 1'
        self.send('0',0)
        data = np.empty(140,'i2')
        for t in (0.25, 1, 8, 24):
            self.router.tick(t)
            self.b.render(data,1)
            self.assertTrue(np.all(data == 950))
            self.assertFalse(self.c.menu.open)
        self.send(calculator.KeyUp('0'),24.1)
        self.assertFalse(self.b.voices)

    def test_tap_hold_and_other_pad(self):
        self.send('0', 0)
        self.send(calculator.KeyUp('0'), .1)
        self.assertEqual(self.c.selected, 9)
        self.send('0', 1)
        self.router.tick(1.6)
        self.assertTrue(self.c.menu.open)
        self.assertEqual(self.c.selected, 9)
        self.send('Left', 1.65)
        self.router.options['nav_hold'] = '.'
        self.send('.', 1.7)
        self.router.tick(2.3)
        self.assertEqual(self.router.owner, 'pad:a')
        self.assertTrue(self.c.menu.open)
        self.send('Down', 2.4)
        self.assertEqual(self.c.menu.group_row, 1)
        self.b.positions[9] = self.b.lengths[9] = 8
        self.send('1', 2.5, 'pad:b')
        self.assertEqual(self.b.trigger_count, 1)
        self.assertEqual(self.b.positions[9], 0)
        self.assertEqual(self.router.owner, 'pad:a')
        self.router.tick(2.9)
        self.assertEqual(self.c.menu.group_row, 2)
        self.assertEqual(self.b.levels[9], 100)
        self.hub.on_disconnect('pad:a')
        self.assertIsNone(self.router.owner)
        self.assertIsNone(self.router.repeat)

    def test_key_guide_follows_remap_and_clears(self):
        from pad_navigation import Window
        from panel_view import snapshot, compact
        from sampler_menu import screen
        self.pad['keys'].update(dict(zip('4687', calculator.NAVIGATE)))
        self.router.open('pad:a', 0)
        self.send('7', .1)
        self.assertEqual(self.c.menu.group_row, 1)
        self.assertEqual(self.b.levels[0], 100)
        win = Window(self.c.win, self.router, lambda: True)
        self.c.menu.draw(win, self.c, None)
        drawn = ' '.join(call.args[2] for call in self.c.win.addnstr.call_args_list)
        self.assertIn('7  Down', drawn)
        self.assertIn('8 Up  7 Down  6 OK  4 Back', drawn)
        panel = SimpleNamespace(b=self.b, page='Pads', light=100, detail=(),
                                modal=False, monitor=SimpleNamespace(reconnecting=False))
        view = snapshot(panel, .1)
        self.assertEqual(view.menu[2], 1)
        self.assertEqual(compact(view, ()), (view.menu[1][1][:16], '8^ 7v 6OK 4Back'))
        screen(win, 'Name', ['private input'], text_entry=True)
        self.assertNotIn('private input', str(self.b.keypad_menu))
        self.router.reset()
        self.assertIsNone(self.b.keypad_menu)

    def test_press_menu_independent_of_hold(self):
        self.router.options['nav_enabled'] = False
        self.pad['keys'].update({'+':'Open menu', 'Down':'Navigate Down', 'Left':'Navigate Left'})
        self.send('+', 1)
        self.assertEqual(self.router.owner, 'pad:a')
        self.assertTrue(self.c.menu.open)
        for key in '8250':
            self.send(key, 1.05)
            self.assertTrue(self.c.menu.open)
            self.assertIsNone(self.c.menu.group)
            self.assertEqual(self.c.menu.group_row, 0)
        self.send('Down', 1.1)
        self.assertEqual(self.c.menu.group_row, 1)
        self.send('Left', 1.2)
        self.assertIsNone(self.router.owner)
        self.assertFalse(self.c.menu.open)
        self.pad['keys']['+'] = 'Disabled'
        self.send('+', 2)
        self.assertFalse(self.c.menu.open)

    def test_tui_and_keypad_browse_the_same_items(self):
        import curses
        import grid_keys
        self.pad['keys'].update(dict(zip('/*+-', calculator.NAVIGATE)))
        for strip in (False, True):
            self.b.record_button.strip = strip
            for item in grid_keys.strip_items(self.b):
                self.assertEqual(grid_keys.strip_key(self.b), item)
                self.send('*', 0)
                self.send(calculator.KeyUp('*'), .1)
                self.c.press(curses.KEY_LEFT)
                self.assertEqual(grid_keys.strip_key(self.b), item)
                self.c.press(curses.KEY_RIGHT)
        self.assertFalse(self.c.menu.open)
        self.assertIsNone(self.router.owner)

    def test_hold_cancelled_when_target_changes(self):
        self.c.keymap['-'] = 'Navigate Down'
        self.send('-', 0)
        self.b.select_slot(1)
        self.router.tick(.9)
        self.assertEqual(self.b.levels[:2], [95, 100])
        self.assertIsNone(self.router.strip_repeat)
        self.send('-', 1)
        self.b.record_button.strip = True
        self.router.tick(1.7)
        self.assertIsNone(self.router.strip_repeat)
        self.assertFalse(self.c.menu.open)

    def test_headless_hold_and_disconnect(self):
        from test_standalone import fixture
        panel = fixture()
        self.addCleanup(panel.close)
        c = Controls(panel.b, panel.gain, True)
        router = Router(controllers.Hub(c, '', False, []), {}, headless=True)
        router.handle(('0', self.pad, 'pad:a'), 0)
        router.disconnect('pad:a')
        router.tick(1)
        self.assertFalse(panel.open)
        router.handle(('0', self.pad, 'pad:a'), 2)
        router.tick(2.6)
        router.handle((calculator.KeyUp('0'), self.pad, 'pad:a'), 2.7)
        self.assertTrue(panel.open)
        self.assertFalse(panel.inside)

    def test_headless_menu(self):
        from test_standalone import fixture
        panel = fixture()
        self.addCleanup(panel.close)
        c = Controls(panel.b, panel.gain, True)
        hub = controllers.Hub(c, '', False, [])
        router = Router(hub, {}, headless=True)
        c.keymap.update(dict(zip('/*+-', calculator.NAVIGATE)))
        from panel_view import snapshot
        router.handle(('*', self.pad, 'pad:a'), 0)
        self.assertFalse(panel.open)
        self.assertEqual(snapshot(panel, 0).title, 'CONTROL STRIP')
        self.assertEqual(panel.b.strip_index, 1)
        self.assertIsNone(router.owner)
        panel.b.record_button.strip = True
        router.handle(('*', self.pad, 'pad:a'), .1)
        from panel_view import compact
        view = snapshot(panel, .1)
        self.assertEqual(view.title, 'RECORD STRIP')
        self.assertEqual(compact(view, ('ARM  Choose pad', 'Input gain 100%')),
                         ('ARM  Choose pad', 'Input gain 100%'))
        self.assertEqual(panel.b.record_button.index, 1)
        self.assertNotEqual(snapshot(panel, panel.strip_until + .1).page, 'Strip')

    def test_menu_from_strip(self):
        self.pad['keys'].update(dict(zip('/*+-', calculator.NAVIGATE)))
        self.send('/', .1)
        self.send('-', .2)
        self.assertFalse(self.c.menu.open)
        self.send('+', .3)
        self.assertTrue(self.c.menu.open)
        self.assertEqual(self.router.owner, 'pad:a')
        self.router.tick(1)
        self.assertEqual(self.c.menu.group_row, 0)
        self.send('-', 1.1)
        self.assertEqual(self.c.menu.group_row, 1)
        self.send('/', 1.2)
        self.assertFalse(self.c.menu.open)
        self.assertIsNone(self.router.owner)

    def test_headless_strip_opens_panel(self):
        from test_standalone import fixture
        panel = fixture()
        self.addCleanup(panel.close)
        c = Controls(panel.b, panel.gain, True)
        router = Router(controllers.Hub(c, '', False, []), {}, headless=True)
        c.keymap.update(dict(zip('/*+-', calculator.NAVIGATE)))
        for i, key in enumerate(['/', '+', '-']):
            router.handle((key, self.pad, 'pad:a'), i)
        self.assertTrue(panel.open)
        self.assertEqual(panel.group, 1)
        router.handle(('/', self.pad, 'pad:a'), 3)
        self.assertFalse(panel.open)
        self.assertIsNone(router.owner)

    def test_double_and_timeout(self):
        self.router.options.update(nav_double=True, nav_timeout=10)
        for t in (1,1.15):
            self.send('0', t)
            self.send(calculator.KeyUp('0'), t+.05)
        self.assertTrue(self.c.menu.open)
        self.assertEqual(self.router.owner, 'pad:a')
        self.router.tick(12)
        self.assertIsNone(self.router.owner)
        self.assertFalse(self.c.menu.open)
        self.assertEqual(self.c.selected, 0)

    def test_navigation_play_key_triggers_on_press(self):
        self.b.positions[0] = self.b.lengths[0] = 8
        self.router.options.update(nav_hold='1', nav_double=True)
        self.send('1', 1)
        self.assertEqual(self.b.trigger_count, 1)
        self.assertEqual(self.b.positions[0], 0)
        self.send(calculator.KeyUp('1'), 1.1)
        self.router.tick(1.5)
        self.assertEqual(self.b.trigger_count, 1)

    def test_saved_menu_shortcut_and_record_strip(self):
        saved = dict(keypad_plus='Control strip', keypad_minus='Open menu',
                     extra_pads=[{'keys': {'0': 'Control strip'}}])
        preferences.upgrade_pad_actions(saved)
        self.assertEqual(saved['extra_pads'][0]['keys']['0'], 'Open menu')
        self.assertEqual(saved['keypad_minus'], 'Open menu')
        self.assertNotIn('Control strip', calculator.ACTIONS)
        self.c.keymap['+'] = saved['keypad_plus']
        self.c.press('+')
        self.assertTrue(self.c.menu.open)
        self.c.press(chr(27))
        self.c.keymap['*'] = 'Navigate Right'
        self.b.record_button.strip = True
        self.c.press('*')
        self.assertEqual(self.b.record_button.index, 1)
        self.assertEqual(self.b.strip_index, 0)
        self.assertFalse(self.c.menu.open)

    def test_panic(self):
        self.b.lengths[0] = 8
        self.b.toggle_loop(0)
        self.send('0', 1)
        self.send('Enter', 1.1)
        self.assertFalse(any(self.b.looping))
        self.assertIsNone(self.b.record_button.source)
        self.send(calculator.KeyUp('Enter'), 1.2)
        self.send(calculator.KeyUp('0'), 1.3)
        self.send('Enter', 2)
        self.assertIsNotNone(self.b.record_button.source)

    def test_midi_profile(self):
        self.assertEqual(port_id('Keys 20:0'), port_id('Keys 34:0'))
        self.assertNotEqual(port_id('Keys 20:0'), port_id('Keys 20:1'))
        profile = dict(alias='Kit', role='Pads', channel=2, mapping=dict(self.b.mapping, play=24))
        validate({'Keys':profile})
        self.b.lengths[0] = self.b.positions[0] = 8
        msg = SimpleNamespace(type='note_on', note=24, channel=0, velocity=100)
        self.b.midi(SimpleNamespace(type='note_on', note=48, channel=0, velocity=100), 'Keys', profile)
        self.assertEqual(self.b.positions[0], 0)
        self.b.stop()
        self.b.device_maps = True
        self.b.midi(msg, 'Keys', profile)
        self.assertEqual(self.b.positions[0], 8)
        msg.channel = 1
        self.b.midi(msg, 'Keys', profile)
        self.assertEqual(self.b.positions[0], 0)
        self.assertEqual(self.b.mapping['play'], 48)

    def test_legacy_menu_overrides_cannot_block_a_performance_map(self):
        prefs = preferences.defaults()
        self.assertFalse(any(k.startswith('nav_keypad_') for k in prefs))
        prefs.update(nav_enabled=True, nav_keypad_8='Disabled')
        preferences.validate(prefs)

    def test_clipboard_holds_expire_and_use_the_visible_page(self):
        b = self.b
        self.c.ssh = True  # A local HID still has real releases over SSH.
        self.pad['keys'].update({'0':'Copy pad', '-':'Paste pad', '1':'Page pad 1',
                                 '7':'Page pad 7', '8':'Page pad 8'})
        b.select_slot(9)
        b.positions[9] = b.lengths[9] = 8
        b.audio[9, :8] = 1500
        self.send('0', 0)
        self.send('1', .01)
        self.assertEqual(b.clipboard[0], 9)
        self.send(calculator.KeyUp('1'), .02)
        self.send('-', .03)
        self.send('7', .04)
        self.assertEqual(b.lengths[15], 0)
        self.send(calculator.KeyUp('7'), .05)
        self.send(calculator.KeyUp('0'), .06)
        self.send('8', .07)
        self.assertEqual(b.trigger_count, 0)
        self.send('7', .08)
        self.assertEqual(b.audio[15, 0], 1500)
        self.send(calculator.KeyUp('7'), .09)
        self.hub.key_held = MagicMock(return_value=False)
        self.send('7', .10)
        self.assertEqual(b.trigger_count, 1)
        self.assertFalse(b.clipboard_holds)
        self.send('-', .11)
        b.cancel_modifiers('pad:a')
        self.assertFalse(b.clipboard_holds)
        self.send('-', .12)
        self.hub.remap({'-':'Disabled'})
        self.assertFalse(b.clipboard_holds)

    def test_copy_and_paste_target_held_chords_and_confirm_before_replacing(self):
        from test_standalone import fixture
        import samples
        import numpy as np
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        c = p.controls = Controls(b, p.gain, True)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {'nav_enabled':True}, headless=True)
        self.pad['keys'] = calculator.DEFAULTS | {'+':'Copy pad', '-':'Paste pad', '*':'Undo'}

        def tap(key):
            for event in (key, calculator.KeyUp(key)):
                router.handle((event, self.pad, 'pad:a'), 1)
                p.poll()

        def chord(modifier, key):
            router.handle((modifier, self.pad, 'pad:a'), 1)
            tap(key)
            router.handle((calculator.KeyUp(modifier), self.pad, 'pad:a'), 1)
            p.poll()

        tap('+')
        self.assertIsNone(b.clipboard)
        chord('-', '8')
        self.assertIn('Copy a pad first', c.notice)
        b.select_slot(4)
        chord('+', '1')
        self.assertEqual(b.clipboard[0], 0)
        tap('-')
        self.assertFalse(b.audio[4,:12000].any())
        self.assertEqual(b.trigger_count, 0)
        chord('-', '8')
        self.assertFalse(b.trigger_count)
        self.assertFalse(p.modal)
        self.assertEqual(p.display[0], 'Pasted pad 08')
        self.assertEqual(b.bounds(7), b.bounds(0))
        np.testing.assert_array_equal(b.audio[7,:12000], b.audio[0,:12000])
        tap('*')
        self.assertEqual(b.lengths[7], 0)
        b.confirm_paste = True
        version = b.version
        for key in ('Left', 'Escape'):
            chord('-', '2')
            self.assertEqual(p.confirm, ('paste', 1, version))
            tap(key)
            self.assertEqual(c.notice, 'Paste cancelled')
            self.assertFalse(p.modal)
            self.assertEqual(b.version, version)
        chord('-', '2')
        tap('Enter')
        self.assertIsNone(b.record_button.source)
        self.assertEqual(b.bounds(1), b.bounds(0))
        self.assertFalse(p.modal)
        chord('-', '3')
        samples.edit(b, 2, 'settings', {'locked':True})
        tap('Right')
        self.assertIn('Project changed', c.notice)
        chord('-', '3')
        tap('Right')
        self.assertIn('Unlock', c.notice)
        self.assertFalse(p.modal)
        self.assertFalse(b.audio[2,:12000].any())

    def test_four_key_headless_quick_with_reconnecting_input(self):
        from input_router import Inputs
        from test_standalone import fixture
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        b.inputs = Inputs(b, 128, 'Mic', None, None)
        b.inputs.changed(False)
        c = Controls(b, p.gain, True)
        c.keymap.update(dict(zip('1234', calculator.NAVIGATE)))
        router = Router(controllers.Hub(c, '', False, []), {'nav_keypad_2':'Down'}, headless=True)
        router.open('pad:a', 0)
        for t, key in enumerate('4444222', 1):  # Settings > Shortcuts > Master
            router.handle((key, self.pad, 'pad:a'), t)
            p.poll()
        self.assertTrue(p.edit)
        self.assertIn('Input source  Offline', p.detail[1])
        router.tick(8)
        self.assertTrue(p.edit)  # Holding Right must never confirm again.
        for t, key in enumerate('143111', 9):
            router.handle((key, self.pad, 'pad:a'), t)
            p.poll()
            if t == 10:
                self.assertEqual(p.key, 'tempo')
            if t == 11:
                self.assertEqual(p.key, 'volume')
        self.assertFalse(p.modal)
        self.assertIsNone(router.owner)
        self.assertEqual(b.trigger_count, 0)

    def test_key_capture_keeps_the_wizard_alive_on_disconnect_only_during_learn(self):
        import keypad_config
        from pad_navigation import Window
        self.router.open('pad:a', 1)
        win = Window(self.c.win, self.router, lambda: True)
        with keypad_config.key_reader(win, preferences.defaults(), identify=True):
            self.hub.on_disconnect('pad:a')
            self.assertTrue(self.c.menu.open)
            self.assertIsNone(self.router.owner)
            self.assertFalse(self.router.lost)
        self.assertFalse(self.router.capturing_keys)
        self.router.owner = 'pad:a'
        self.hub.on_disconnect('pad:a')
        self.assertFalse(self.c.menu.open)
        self.assertTrue(self.router.lost)

    def test_disconnect_leaves_nested_prompt_without_accepting(self):
        from pad_navigation import Window, NavigationLost
        self.router.open('pad:a', 1)
        win = Window(self.c.win, self.router, lambda: True)
        self.hub.poll = lambda: self.hub.on_disconnect('pad:a')
        with self.assertRaises(NavigationLost):
            win.getch()
        self.c.win.getch.assert_not_called()
        self.assertFalse(self.c.menu.open)
        self.assertIsNone(self.router.owner)
