"""Exercise physical keypad events all the way to the standalone screen frames."""
import curses
from dataclasses import replace
from types import SimpleNamespace
from pathlib import Path
import time
import unittest
from unittest.mock import patch

import numpy as np
import calculator
import controllers
import grid_keys
from pad_navigation import Router
from panel_view import compact, snapshot, strip_lines
from terminal_ui import Controls
from test_standalone import fixture


class StripPreview(unittest.TestCase):
    def setUp(self):
        self.p = fixture(pad_ab=True)
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.c = self.p.controls = Controls(self.b, self.p.gain, True)
        hub = controllers.Hub(self.c, '', False, [])
        self.addCleanup(hub.close)
        self.router = Router(hub, {}, headless=True)
        self.pad = controllers.profile('test', True)
        self.pad['keys'] = calculator.DEFAULTS | {'*':'Navigate Right', '/':'Navigate Left',
                                                '+':'Navigate Up', '-':'Navigate Down'}

    def key(self, k):
        now = time.monotonic()
        self.router.handle((k, self.pad, 'pad:test'), now)
        self.router.handle((calculator.KeyUp(k), self.pad, 'pad:test'), now+.05)
        self.p.poll()
        return snapshot(self.p, now+.05)

    def test_layer_buttons_switch_the_displayed_wave_without_leaving_the_strip(self):
        import samples
        from sound_layers import B_OFFSET
        b = self.b
        self.pad['keys'].update({'Key A': 'Layer A', 'Key B': 'Layer B'})
        self.key('Key B')
        self.assertIn('Empty', self.p.display[1])
        samples.put(b, B_OFFSET, np.full(1800, 1000, 'i2'),
                    samples.Pad(name='Second', trim_start=30, trim_end=1710), 75)
        first = self.key('+')
        self.assertEqual((first.strip.target, first.bounds), ('Sample #1 B', (30, 1710)))
        other = self.key('Key A')
        self.assertEqual((other.page, other.strip.target, other.bounds),
                         ('Strip', 'Sample #1 A', (300, 11000)))
        self.assertNotEqual(first.wave, other.wave)
        self.assertEqual(self.key('Key B').wave, first.wave)
        balance = self.key('*').strip
        self.assertEqual((balance.key, balance.target), ('layer_balance', 'Sample #1 A+B'))
        grid_keys.adjust_strip(self.c, 1, fine=True)
        self.assertEqual(strip_lines(snapshot(self.p, time.monotonic()))[1], 'Blend 49.9:50.1')
        self.key('Key A')
        b.key_mode(True)
        b.strip_index = grid_keys.control_items(b).index('transpose_a')
        self.p.show_strip()
        second = self.key('Key B')
        self.assertEqual((second.strip.key, second.bounds), ('transpose_b', (30, 1710)))
        self.key('+')
        self.assertEqual((b.pads[0].transpose, b.pads[B_OFFSET].transpose), (0, 1))

    def test_wave_editor_changes_layer_before_a_quick_knob_turn(self):
        import samples
        from sound_layers import B_OFFSET
        b, p = self.b, self.p
        p.action('Wave editor')
        p.trim_snap = False
        b.select_layer('B')
        samples.put(b, B_OFFSET, np.full(1200, 300, 'i2'), samples.Pad(), 100)
        p.wave_press(None, 64)
        self.assertEqual(p.editor, B_OFFSET)
        self.assertGreater(b.bounds(B_OFFSET)[0], 500)
        self.assertEqual(b.bounds(0), (300, 11000))
        p.action('Layer A')
        p.poll()
        self.assertEqual(p.editor, 0)
        self.assertEqual(snapshot(p, time.monotonic()).bounds, (300, 11000))

    def test_linked_keypad_shows_two_fade_curves_and_tap_restores_one_side(self):
        import samples
        from sound_layers import B_OFFSET
        b = self.b
        b.ensure_b()
        samples.put(b, B_OFFSET, np.full(3600, 1000, 'i2'), samples.Pad(attack=140, release=5000), 75)
        self.pad['keys'].update({'Key A': 'Layer A', 'Key B': 'Layer B'})
        b.strip_index = grid_keys.control_items(b).index('attack')
        for key in ('Key A', 'Key B', calculator.KeyUp('Key A'), calculator.KeyUp('Key B')):
            self.router.handle((key, self.pad, 'pad:test'), time.monotonic())
        self.p.poll()
        view = self.key('+')
        self.assertEqual((view.strip.target, view.strip.value), ('Sample #1 A+B','6/141 ms'))
        self.assertEqual(view.guide.values, (6,141))
        self.assertTrue(view.guide.linked)
        self.assertGreater(view.guide.curves[0].detail_gain(.25), view.guide.curves[1].detail_gain(.25))
        self.assertTrue(all(len(line) <= 16 for line in compact(view, self.p.display)))
        self.key('Key B')
        view = self.key('+')
        self.assertEqual((view.strip.target, view.strip.value), ('Sample #1 B','150 ms'))
        self.assertEqual((view.guide.focus, view.guide.linked), (1,False))
        self.assertEqual(b.pads[0].attack, 6)

    def test_custom_loop_uses_the_same_buttons_in_pad_and_key_mode(self):
        b = self.b
        b.pad_layout = 'Piano'
        b.strip = ('level', 'pitch', 'trim_start', 'trim_end', 'mode', 'attack',
                   'release', 'mute', 'crossfade', 'loop', 'menu')
        self.pad['keys'].update({'Left shift': 'Navigate Up', 'Left Ctrl': 'Navigate Down'})
        self.key('/')
        self.assertEqual(self.key('/').strip.key, 'loop')
        self.assertIn('On', self.key('Left shift').strip.value)
        self.assertTrue(b.looping[0])
        self.assertEqual(self.key('Left Ctrl').strip.value, 'Off')
        self.assertFalse(b.looping[0])
        b.key_mode(True)
        self.assertEqual(grid_keys.strip_key(b), 'key_loop')
        view = self.key('Left shift')
        self.assertEqual((view.strip.label, view.strip.value), ('Key loop', 'On'))
        self.assertEqual(compact(view, self.p.display)[1], 'Key loop On')
        self.assertTrue(b.pads[0].key_loop)
        self.assertFalse(b.looping[0])
        self.assertTrue(b.looping[1])
        self.assertEqual(self.key('Left Ctrl').strip.value, 'Off')
        self.assertFalse(b.pads[0].key_loop)
        b.key_mode(False)
        self.assertEqual(grid_keys.strip_key(b), 'loop')
        self.assertEqual(self.key('/').strip.key, 'crossfade')
        self.assertEqual(b.strip[-2], 'loop')

    def test_live_loop_off_stays_focused_until_browsing_or_playing_another_pad(self):
        b = self.b
        b.toggle_loop(0)
        b.strip_index = grid_keys.control_items(b).index('loop')
        self.assertEqual(self.key('-').strip.key, 'loop')
        self.assertFalse(b.looping[0])
        self.key('+')
        self.assertTrue(b.looping[0])
        self.assertEqual(b.levels[0], 100)
        self.key('-')
        self.assertEqual(self.key('*').strip.key, 'menu')
        self.assertEqual(grid_keys.control_items(b), grid_keys.STRIP)
        b.toggle_loop(0)
        b.strip_index = grid_keys.control_items(b).index('loop')
        self.key('-')
        b.select_slot(3)
        self.assertEqual(grid_keys.control_items(b), grid_keys.STRIP)

    def test_explicit_key_loop_occurs_once_and_preserves_surrounding_controls(self):
        b = self.b
        b.strip = ('loop', 'level', 'key_loop', 'mute', 'menu')
        self.key('*')
        b.key_mode(True)
        keys = grid_keys.control_items(b)
        self.assertEqual(keys[:3], ('level', 'key_loop', 'mute'))
        self.assertEqual(keys.count('key_loop'),1)
        self.assertNotIn('loop',keys)
        self.assertEqual(keys[-1], 'menu')
        self.assertEqual(grid_keys.strip_key(b), 'level')
        self.key('*')
        grid_keys.set_strip_value(self.c, 127)
        self.assertTrue(b.pads[0].key_loop)
        grid_keys.reset_strip(self.c)
        self.assertFalse(b.pads[0].key_loop)
        self.assertEqual(self.key('*').strip.key, 'mute')
        b.key_mode(False)
        self.assertEqual(grid_keys.strip_key(b), 'mute')
        self.assertEqual(grid_keys.control_items(b), b.strip)

    def test_split_keyboard_does_not_steal_the_pad_loop(self):
        b = self.b
        b.configure_split(True)
        b.strip = ('loop', 'menu')
        b.trigger(0)
        self.assertEqual(b.key_slot, 0)
        self.assertEqual(self.key('+').strip.key, 'loop')
        self.assertTrue(b.looping[0])
        self.assertFalse(b.pads[0].key_loop)
        self.key('-')
        self.assertFalse(b.looping[0])

    def test_empty_loop_explains_blocked_edit_on_headless_display(self):
        self.b.strip = ('loop', 'level', 'menu')
        self.b.select_slot(12)
        view = self.key('+')
        self.assertIn('sample', ' '.join(view.menu[1]).lower())
        self.assertFalse(self.b.looping[12])
        self.assertEqual(self.key('*').strip.key, 'level')

    def test_control_and_trim_preview_share_terminal_state(self):
        pitch = self.key('*')
        self.assertEqual(pitch.page, 'Strip')
        self.assertEqual(pitch.strip, grid_keys.strip_view(self.c))
        self.assertEqual(pitch.strip.previous, 'Level')
        self.assertEqual(pitch.strip.following, 'Start')
        self.assertTrue(pitch.wave)
        self.assertEqual(max(pitch.wave), 100)
        start = self.key('*')
        self.assertEqual(start.strip.key, 'trim_start')
        moved = self.key('+')
        self.assertIs(moved.wave, pitch.wave)
        self.assertGreater(moved.markers[0], start.markers[0])
        self.assertEqual(moved.markers[-1], moved.markers[0])
        self.assertEqual(moved.strip.value, '0.035s')
        self.assertTrue(self.b.cut_preview)
        audio = bytearray(256)
        self.b.render(audio, 1)
        self.assertTrue(any(audio))
        self.assertGreater(snapshot(self.p, time.monotonic()).markers[-1], moved.markers[-1])
        end = self.key('*')
        adjusted = self.key('-')
        self.assertLess(adjusted.markers[1], end.markers[1])
        self.assertEqual(adjusted.strip, grid_keys.strip_view(self.c))
        self.assertEqual(adjusted.strip.target, 'Sample #1')
        self.assertIn(adjusted.strip.value, grid_keys.strip_text(self.c))

    def test_envelopes_follow_the_pad_across_keypad_terminal_and_lcd(self):
        for expected in ('menu', 'mute', 'release', 'attack'):
            self.assertEqual(self.key('/').strip.key, expected)
        view = self.key('+')
        self.assertEqual(compact(view, self.p.display)[1], 'Attack 6 ms')
        self.c.press('>')
        self.assertEqual(grid_keys.strip_view(self.c).value, '7 ms')
        self.c.press(curses.KEY_RIGHT)
        view = self.key('+')
        self.assertEqual(view.strip, grid_keys.strip_view(self.c))
        self.assertEqual(compact(view, self.p.display)[1], 'Release 6 ms')
        self.assertEqual((self.b.pads[0].attack, self.b.pads[0].release), (7, 6))
        self.b.select_slot(3)
        self.assertEqual(grid_keys.strip_view(self.c).value, '5 ms')
        self.assertEqual(self.b.pads[3].attack, 5)

    def test_mute_shares_terminal_keypad_and_lcd_state(self):
        other = self.b.mute.copy()
        self.key('/')
        self.assertEqual(self.key('/').strip.key, 'mute')
        view = self.key('+')
        self.assertEqual(compact(view, self.p.display)[1], 'Mute On')
        self.assertEqual(self.b.mute, other | {0})
        self.c.press(curses.KEY_DOWN)
        self.assertEqual(self.b.mute, other)
        self.assertEqual(self.key('-').strip.value, 'Off')
        self.assertEqual(self.b.mute, other)

    def test_terminal_and_keypad_match_with_locked_pages_and_text_view(self):
        self.b.lcd_view = 'text'
        self.p.locked = True
        self.p.base = 'Mixer'
        self.c.press(curses.KEY_RIGHT)
        self.p.poll()
        keyboard = snapshot(self.p, time.monotonic())
        self.key('/')
        keypad = self.key('*')
        self.assertEqual(keypad, keyboard)
        self.assertTrue(keypad.wave)
        self.assertEqual(self.p.base, 'Mixer')
        self.assertEqual(snapshot(self.p, self.p.strip_until+.1).page, 'Text')
        self.p.enter()
        self.p.poll()
        self.assertEqual(snapshot(self.p, time.monotonic()).page, 'Menu')

    def test_character_display_keeps_target_markers_and_value(self):
        self.key('*')
        view = self.key('*')
        top, bottom = compact(view, self.p.display)
        self.assertEqual(len(top), 16)
        self.assertTrue(top.startswith('#1 '))
        for mark in '[]|':
            self.assertIn(mark, top)
        self.assertEqual(bottom, 'Start 0.025s')
        self.key('*')
        view = self.key('*')
        self.assertEqual(compact(view,self.p.display)[1], 'Mode one-shot')
        self.b.select_slot(10)
        empty = self.key('*')
        self.assertFalse(empty.wave)
        self.assertEqual(empty.strip.target, 'Sample #11')
        self.assertEqual(compact(empty,self.p.display)[0], 'Sample #11')

    def test_record_strip_uses_live_input_instead_of_previous_sample(self):
        self.p.action('Record')
        self.p.release('Record')
        armed = self.key('*')
        self.assertEqual(armed.title, 'RECORD STRIP')
        self.assertEqual(armed.strip.target, 'ARMED')
        self.assertFalse(armed.wave)
        self.assertFalse(armed.markers)
        self.b.trigger(6, key=('pad',6))
        self.b.capture(np.full(2400, 16384, 'i2'), 1)
        view = self.key('*')
        self.assertEqual(view.strip.target, 'Sample #7')
        self.assertEqual(view.strip.label, 'Monitor level')
        self.assertTrue(view.wave)
        self.assertEqual(view.progress, (10,))
        self.assertTrue(view.status.startswith('REC'))
        top, bottom = compact(view, self.p.display)
        self.assertEqual(len(top), 16)
        self.assertTrue(top.startswith('#7 10% '))
        self.assertIn(chr(7), top)
        self.assertEqual(bottom, 'Monitor Disabled')
        self.b.release_gate(('pad',6))
        self.p.poll()
        self.assertFalse(self.b.recording)
        finished = snapshot(self.p, time.monotonic())
        self.assertEqual(finished.title, 'RECORD STRIP')
        self.assertEqual(finished.strip, view.strip)
        self.assertTrue(finished.wave)
        self.assertFalse(finished.levels)
        self.assertEqual(finished.markers[:2], (0,100))
        self.assertEqual(finished.info, '0.000 - 0.200s')
        self.b.trigger(6)
        self.p.poll()
        played = snapshot(self.p, time.monotonic())
        self.assertEqual((played.page, played.matrix.selected), ('Pads', 6))
        self.assertFalse(self.b.record_button.strip)
        self.assertEqual(self.key('*').title, 'CONTROL STRIP')

    def test_play_returns_to_grid_even_before_preview_times_out(self):
        for key in ('level', 'pitch', 'trim_start', 'trim_end'):
            with self.subTest(key=key):
                self.b.strip_index = grid_keys.STRIP.index(key)
                self.assertEqual(self.key('+').page, 'Strip')
                restored = self.key('1')
                self.assertEqual((restored.page, restored.matrix.selected), ('Pads', 0))
                self.assertTrue(restored.matrix.pads)
        self.assertEqual(self.key('*').page, 'Strip')
        self.assertEqual(self.key('4').matrix.selected, 3)

    def test_new_pad_follows_visible_envelope_and_retains_its_own_amount(self):
        b, p = self.b, self.p
        b.stop()
        for key in ('attack', 'release'):
            b.select_slot(0)
            b.strip_index = grid_keys.control_items(b).index(key)
            self.key('+')
            old = getattr(b.pads[0], key)
            view = self.key('2')
            self.assertEqual((view.page, view.strip.key, view.strip.target),
                             ('Strip', key, 'Sample #2'))
            new = getattr(b.pads[1], key)
            self.key('+')
            self.assertEqual(getattr(b.pads[0], key), old)
            self.assertEqual(getattr(b.pads[1], key), new + 1)
            p.strip_until = time.monotonic() - .1
            self.assertEqual(self.key('1').page, 'Pads')

    def test_held_fade_adjustment_survives_note_but_cannot_run_on_another_pad(self):
        b, r = self.b, self.router
        b.stop()
        b.strip_index = grid_keys.control_items(b).index('attack')
        r.handle(('+', self.pad, 'pad:test'), 1)
        first = b.pads[0].attack
        r.handle(('1', self.pad, 'pad:test'), 1.1)
        r.handle((calculator.KeyUp('1'), self.pad, 'pad:test'), 1.2)
        r.tick(1.5)
        self.assertGreater(b.pads[0].attack, first)
        other = b.pads[1].attack
        r.handle(('2', self.pad, 'pad:test'), 1.6)
        r.tick(2.1)
        self.assertEqual(b.pads[1].attack, other)
        self.assertIsNone(r.strip_repeat)

    def test_pad_hits_follow_editor_without_leaving_it(self):
        b,p,r = self.b,self.p,self.router
        b.stop()
        p.enter()
        p.group = tuple(p.groups).index('Pad')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Playback')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Envelope')
        p.navigate('B')
        p.row = p.groups['Pad'].index('attack')
        r.owner = 'pad:test'
        self.key('*')
        self.assertTrue(p.editing_fade)
        self.key('2')
        self.assertEqual(b.control_slot, 1)
        self.assertTrue(p.editing_fade)
        before = b.pads[1].attack
        self.key('+')
        self.assertEqual(b.pads[1].attack, before + 1)

    def test_mapped_notes_keep_attack_and_release_guide_only_while_active(self):
        from test_sequence_notes import render
        b, p = self.b, self.p
        b.stop()
        b.pads[0] = replace(b.pads[0], mode='gate', attack=4, release=5)
        b.key_mode(True)
        for key in ('attack','release'):
            b.strip_index = grid_keys.control_items(b).index(key)
            self.assertEqual(self.key('+').strip.key, key)
            self.router.handle(('2',self.pad,'pad:test'), time.monotonic())
            p.poll()
            v = snapshot(p, time.monotonic())
            self.assertEqual((v.page, v.strip.key, b.key_note), ('Strip', key, 'C#4'))
            self.assertTrue(np.any(render(b,128)))
            self.router.handle((calculator.KeyUp('2'),self.pad,'pad:test'), time.monotonic())
            out = render(b,128)
            self.assertTrue(np.any(out[:30]))
            self.assertFalse(np.any(out[72:]))
            self.assertFalse(b.voices)
            p.strip_until = time.monotonic() - .1
            self.assertEqual(self.key('3').page, 'Pads')
            render(b,128)

    def test_navigator_plays_notes_while_editing_and_releases_after_back(self):
        from test_bgwxchords import pitches
        from test_sequence_notes import render
        b, p, router = self.b, self.p, self.router
        b.stop()
        b.pads[0] = replace(b.pads[0], mode='gate', release=5)
        b.key_mode(True)
        p.enter()
        p.group = tuple(p.groups).index('Pad')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Playback')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Envelope')
        p.navigate('B')
        p.row = p.groups['Pad'].index('release')
        router.owner = 'pad:test'
        self.key('2')
        self.assertEqual(b.trigger_count, 1)
        self.assertFalse(pitches(b))
        self.key('*')
        self.assertTrue(p.editing_fade)
        self.key('+')
        self.assertEqual(b.pads[0].release, 6)
        for key in '15':
            router.handle((key,self.pad,'pad:test'), time.monotonic())
        self.assertEqual(pitches(b), [60,64])
        self.assertTrue(np.any(render(b,128)))
        self.assertTrue(p.editing_fade)
        self.key('/')
        self.assertFalse(p.editing_fade)
        for key in '15':
            router.handle((calculator.KeyUp(key),self.pad,'pad:test'), time.monotonic())
        render(b,128)
        self.assertFalse(b.voices)
        self.assertEqual(router.owner, 'pad:test')

    def test_terminal_and_nested_settings_keep_key_mode_and_their_cursor(self):
        from test_bgwxchords import pitches
        from pad_navigation import PollingWindow
        from sampi_config import settings_key
        b, c = self.b, self.c
        c.calculator = False
        b.pads[0] = replace(b.pads[0], mode='gate', release=0)
        b.pad_layout, b.piano_start = 'Piano', 60
        c.menu.open = True
        c.menu.group_row = 2
        c.press('C')
        c.press('c')  # The lowercase key is a piano note on this layout.
        self.assertEqual(pitches(b), [64])
        c.press('c')
        self.assertFalse(pitches(b))
        self.assertTrue(c.menu.open)
        self.assertEqual(c.menu.group_row, 2)
        c.menu.open = False
        b.dialog_open = True
        raw = iter([curses.KEY_F1, ord('4'), curses.KEY_F1, ord('C'), 27])
        win = PollingWindow(SimpleNamespace(getch=lambda:next(raw)), lambda:True)
        win.performance = c
        self.assertEqual(settings_key(win), ord('4'))
        self.assertEqual(pitches(b), [60])
        self.assertEqual(settings_key(win), 27)
        self.assertFalse(pitches(b))
        self.assertIsNone(b.chromatic)

    def test_key_mode_does_not_consume_menu_confirmations_or_typing(self):
        p, b, router = self.p, self.b, self.router
        self.pad['keys']['Row 9'] = 'Key Mode'
        p.enter()
        router.owner = 'pad:test'
        p.confirm = ('paste', 0, None)
        self.key('Row 9')
        self.assertIsNone(b.chromatic)
        p.confirm = None
        b.key_mode(True)
        self.assertEqual(router.handle(('1', self.pad, 'pad:test'), time.monotonic(),
                                       nested=True, typing=True), ord('1'))
        self.assertEqual(b.trigger_count, 0)

    def test_terminal_fade_editor_follows_new_pad_while_adjusting(self):
        import sampler_menu
        b, c = self.b, self.c
        c.calculator = False
        b.stop()
        b.dialog_open = True
        before = b.pads[1].attack
        titles = []
        keys = iter([9, ord('2'), ord('+'), 27])
        def read(win, title, *args, **kwargs):
            titles.append(title)
            return next(keys)
        with patch.object(sampler_menu, 'menu_key', side_effect=read):
            sampler_menu.edit_menu(SimpleNamespace(getmaxyx=lambda:(24,80)), c)
        self.assertIn('Pad 02', titles[-1])
        self.assertEqual((b.control_slot, b.pads[1].attack), (1, before+1))
        self.assertIsNone(c.envelope_slot)

    def test_terminal_envelope_and_mixer_play_piano_keys_without_leaving(self):
        import live_controls
        import sampler_menu
        from test_bgwxchords import pitches
        b,c = self.b, self.c
        c.calculator = False
        b.pads[0] = replace(b.pads[0], mode='gate', attack=5, release=0)
        b.pad_layout, b.piano_start = 'Piano', 57
        b.key_mode(True)
        c.mode, c.slot_page, c.live_row = 'live', True, list(live_controls.MIXER).index('attack')
        for k in ('z', 'd'):
            c.press(k)
        self.assertEqual(pitches(b), [57,60])
        c.press(curses.KEY_RIGHT)
        self.assertEqual(b.pads[0].attack, 6)
        c.press('z')
        c.press('d')
        self.assertFalse(pitches(b))
        self.assertEqual(c.mode, 'live')
        c.mode = ''
        b.dialog_open = True
        keys = iter([9, ord('z'), ord('+'), ord('z'), 27])
        heard = []
        def read(*args, **kwargs):
            heard.append(pitches(b))
            return next(keys)
        with patch.object(sampler_menu, 'menu_key', side_effect=read):
            sampler_menu.edit_menu(SimpleNamespace(getmaxyx=lambda:(24,80)), c)
        self.assertEqual(heard, [[],[],[57],[57],[]])
        self.assertEqual(b.pads[0].attack, 7)
        self.assertIsNone(c.envelope_slot)
        self.assertFalse(c.envelope_preview)
        self.assertEqual(b.chromatic, 0)

    def test_strip_expires_directly_to_grid_and_keeps_later_edits(self):
        self.b.strip_index = grid_keys.STRIP.index('trim_start')
        self.assertEqual(self.key('+').page, 'Strip')
        self.p.update_page(self.p.strip_until + .1)
        self.assertIsNotNone(snapshot(self.p, self.p.strip_until + .1).matrix)
        self.b.trigger(3)
        self.assertEqual(self.key('+').page, 'Strip')
        self.p.locked = True
        self.p.base = 'Mixer'
        self.assertEqual(self.key('*').page, 'Strip')
        self.assertEqual(self.key('1').page, 'Mixer')

    def test_short_clip_and_empty_pad_do_not_reuse_previous_wave(self):
        original = self.key('*')
        self.b.select_slot(9)
        self.b.lengths[9] = self.b.positions[9] = 1
        self.b.audio[9,0] = -32768
        tiny = self.key('*')
        self.assertEqual(tiny.wave, (100,))
        self.assertEqual(tiny.strip.value, '0fr')
        self.assertIsNot(tiny.wave, original.wave)
        top, bottom = compact(tiny, self.p.display)
        self.assertEqual((len(top), bottom), (16, 'Start 0fr'))
        self.assertTrue(top.startswith('#10 '))
        self.b.select_slot(10)
        empty = self.key('*')
        self.assertFalse(empty.wave)
        self.assertEqual(empty.markers, (-1,)*5)

    def test_optional_master_keeps_adaptive_strips_and_works_on_empty_pads(self):
        import preferences
        import performance_cc
        b, gain = self.b, self.p.gain
        gain.project_active = True
        prefs = preferences.defaults()
        self.assertEqual(preferences.FIELDS['strip_master'].title, 'Master volume')
        self.assertEqual(grid_keys.strip_order(prefs), grid_keys.STRIP)
        with patch('preferences.settings.read', return_value='{"strip_master": 1}'):
            b.strip = grid_keys.strip_order(preferences.load())
        self.assertEqual(b.strip, ('level', 'master', *grid_keys.STRIP[1:]))
        b.select_slot(15)
        view = self.key('*')
        self.assertEqual((view.strip.key, view.strip.value, view.guide.position), ('master', '75%', .75))
        self.assertEqual(self.key('+').strip.value, '76%')
        self.c.press(curses.KEY_HOME)
        self.assertEqual(gain.level, 76)
        grid_keys.set_strip_value(self.c, 0)
        performance_cc.flush(b, gain)
        self.assertEqual((gain.level, b.levels[15]), (0, 100))
        b.select_slot(1)
        self.assertEqual(grid_keys.strip_context(b), 'Loop')
        self.assertIn('free_loop', grid_keys.control_items(b))
        self.assertEqual(grid_keys.strip_key(b), 'master')
        b.key_mode(True)
        self.assertEqual(grid_keys.strip_context(b), 'Key')
        self.assertEqual(grid_keys.strip_key(b), 'master')
        self.assertIn('chord_settings', grid_keys.control_items(b))
        self.assertNotIn('master', grid_keys.RECORD_STRIP)
        b.chord_strip = True
        self.assertNotIn('master', grid_keys.control_items(b))

    def test_scales_and_switches_fit_the_last_pad(self):
        b = self.b
        b.select_slot(15)
        b.lengths[15] = b.positions[15] = 32
        b.audio[15,:32] = 100
        b.strip = grid_keys.STRIP_SETTINGS + ('menu',)
        b.pads[15] = replace(b.pads[15], attack=5000, release=5000, mode='loop', fine=-100)
        for key in b.strip:
            with self.subTest(key=key):
                b.strip_index = b.strip.index(key)
                self.p.show_strip()
                self.p.poll()
                view = snapshot(self.p, time.monotonic())
                top, bottom = compact(view, self.p.display)
                self.assertEqual(len(top), 16)
                self.assertTrue(top.startswith('#16 '))
                self.assertLessEqual(len(bottom), 16)
                self.assertTrue(bottom.endswith(view.strip.value))
                if key == 'mode':
                    self.assertIn('[Lp]', top)
                elif key == 'level':
                    self.assertAlmostEqual(view.guide.unity, 2/3)
                elif key == 'fine':
                    self.assertEqual(view.guide.position, 0)
                elif key == 'pan':
                    self.assertEqual(view.guide.position, .5)
                    self.assertTrue(top.endswith('R'))

    def test_navigate_reset_replays_pitch_and_flashes_confirmation(self):
        self.b.pads[0] = replace(self.b.pads[0], pitch=-8, pan=37)
        self.key('*')
        now = time.monotonic()
        for key in ('-', '+'):
            self.router.handle((key, self.pad, 'pad:test'), now)
        self.p.poll()
        view = snapshot(self.p, time.monotonic())
        self.assertEqual((view.status, view.strip.value, view.guide.position), ('RESET', '0 st', .5))
        self.assertEqual(self.b.pads[0].pan, 37)
        self.assertEqual(self.b.cut_preview.speed, 1)
        self.assertNotEqual(self.key('*').status, 'RESET')

    def test_terminal_home_only_resets_one_edge_or_value(self):
        b = self.b
        b.pads[0] = replace(b.pads[0], attack=100, release=200, mode='gate', fine=-19)
        b.strip = grid_keys.STRIP_SETTINGS + ('menu',)
        def reset(key):
            b.strip_index = b.strip.index(key)
            self.c.press(curses.KEY_HOME)
        reset('trim_start')
        self.assertEqual(b.bounds(0), (0, 11000))
        reset('trim_end')
        self.assertEqual(b.bounds(0), (0, 12000))
        reset('attack')
        self.assertEqual((b.pads[0].attack, b.pads[0].release), (5, 200))
        reset('fine')
        self.assertEqual((b.pads[0].fine, b.pads[0].mode), (0, 'gate'))
        reset('mode')
        self.assertEqual(b.pads[0].mode, 'one-shot')
        reset('menu')
        self.assertFalse(self.p.modal)
        self.assertFalse(self.c.menu.open)

    def test_record_strip_reset_preserves_pad_and_input(self):
        from input_router import Inputs
        b = self.b
        b.inputs = Inputs(b, 128, 'Mic', None, None)
        b.record_button.strip = True
        b.input_gain = 150
        b.trigger_db = -20
        b.inputs.set_monitor(25)
        b.levels[0] = 75
        for key in ('input_gain', 'monitor', 'trigger_db'):
            b.record_button.index = grid_keys.RECORD_STRIP.index(key)
            grid_keys.reset_strip(self.c)
        self.assertEqual((b.input_gain, b.inputs.level, b.trigger_db), (100, 0, 0))
        self.assertEqual((b.levels[0], b.inputs.mode), (75, 'Mic'))

    def test_fades_use_trimmed_duration_at_pad_pitch_and_multiply(self):
        b = self.b
        b.pads[0] = replace(b.pads[0], trim_start=1200, trim_end=10800, pitch=12,
                            attack=300, release=400)
        b.strip_index = grid_keys.STRIP.index('attack')
        self.p.show_strip()
        view = snapshot(self.p, time.monotonic())
        self.assertIn('0.40s', view.status)
        self.assertEqual(view.guide.gain(0), 0)
        self.assertAlmostEqual(view.guide.gain(.5), 1/3)
        self.assertEqual(view.guide.gain(1), 0)
        self.assertEqual(view.markers[:2], (10, 90))
        self.assertEqual(self.key('*').guide, view.guide)

    def test_fine_adjustment_and_strip_knob_wake_the_guide(self):
        self.c.press('>')
        level = snapshot(self.p, time.monotonic())
        self.assertEqual(level.strip.value, '101%')
        self.p.strip_until = 0
        self.b.strip_index = grid_keys.STRIP.index('pitch')
        self.b.midi(SimpleNamespace(type='control_change', channel=0,
                                  control=self.b.mapping['strip_knob'], value=127))
        self.b.poll_navigation(self.p)
        self.p.poll()
        tuned = snapshot(self.p, time.monotonic())
        self.assertEqual(tuned.strip.value, '24 st')
        self.assertEqual(tuned.guide.position, 1)
        self.assertIs(tuned.wave, level.wave)
        self.assertEqual(tuned.markers[-1], tuned.markers[0])

    def display_fonts(self):
        try:
            from PIL import ImageFont
        except ImportError:
            self.skipTest('Optional Pillow unavailable')
        import graphic_display
        import panel_draw
        if Path('/System/Library/Fonts/SFNSMono.ttf').exists():
            fonts = patch.object(graphic_display,'font_at',
                                 lambda px: ImageFont.truetype('/System/Library/Fonts/SFNSMono.ttf',px))
            fonts.start()
            self.addCleanup(fonts.stop)
        elif not Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf').exists():
            self.skipTest('Display font unavailable')
        return panel_draw.render

    def test_live_note_on_pad_lcd_oled_and_strip(self):
        render = self.display_fonts()
        b, p = self.b, self.p
        b.pads[0] = replace(b.pads[0], mode='gate', name='Recorded')
        b.key_mode(True)
        images = {True: [], False: []}
        for offset, note in ((0, 'C4'), (6, 'F#4')):
            b.trigger(offset, key=('keys', offset))
            p.poll()
            v = snapshot(p, time.monotonic())
            self.assertEqual(v.matrix.key_note, note)
            self.assertIn(note, p.display[0])
            self.assertLessEqual(len(p.display[0]), 16)
            for colour in images:
                images[colour].append(render(p.display, v, colour).tobytes())
        for first, second in images.values():
            self.assertNotEqual(first, second)
        revision = p.revision
        b.release_gate(('keys', 6))
        p.poll()
        self.assertGreater(p.revision, revision)
        self.assertEqual(snapshot(p, time.monotonic()).matrix.key_note, 'C4')
        p.show_strip()
        p.poll()
        self.assertIn('KEY C4', snapshot(p, time.monotonic()).status)
        b.release_gate(('keys', 0))
        p.poll()
        self.assertNotIn('C4', p.display[0])

    def test_panel_terminal_and_offline_keypad_share_key_mode_arrows(self):
        p, b = self.p, self.b
        p.monitor.reconnecting = 'output'
        p.poll()
        self.assertTrue(p.offline_menu)
        b.key_mode_button('hold', True)
        self.key('*')
        self.assertFalse(p.modal)
        self.assertEqual(b.pads[0].transpose, 1)
        p.move(0, -1)
        self.assertEqual(b.pads[0].transpose, 13)
        self.c.press(curses.KEY_LEFT)
        self.assertEqual(b.pads[0].transpose, 12)
        self.c.press(curses.KEY_DOWN)
        b.key_mode_button('hold', False)
        self.assertEqual((b.pads[0].transpose, b.strip_index, b.levels[0]), (0, 0, 100))
        self.assertIsNone(b.chromatic)

    def test_next_note_clears_transpose_notice(self):
        b, p = self.b, self.p
        b.key_mode(True)
        b.key_mode_button('shift', True)
        b.transpose_step(1)
        b.key_mode_button('shift', False)
        p.poll()
        self.assertIn('Transpose', p.display[1])
        b.trigger(0)
        p.poll()
        self.assertFalse(p.detail)
        self.assertIn('C#4', p.display[0])
        # A second transposition and the next note may arrive within one poll.
        b.key_mode_button('shift', True)
        b.transpose_step(1)
        b.key_mode_button('shift', False)
        b.trigger(0)
        p.poll()
        self.assertFalse(p.detail)
        self.assertIn('D4', p.display[0])

    def test_quiet_peak_reaches_top_on_both_displays_after_a_loud_cut(self):
        render = self.display_fonts()
        b = self.b
        b.audio[0, :12000] = 0
        b.audio[0, 299] = -32768
        b.audio[0, 7201] = 2
        b.strip_index = grid_keys.STRIP.index('trim_start')
        self.p.show_strip()
        view = snapshot(self.p, time.monotonic())
        self.assertEqual(view.wave[66], 100)
        for colour, top, width in ((True, 34, 240), (False, 12, 128)):
            pic = render(self.p.display, view, colour)
            x = 6 + round(66*(width-13)/109)
            self.assertNotEqual(pic.getpixel((x, top)), pic.getpixel((0, top)))

    def test_zoomed_cut_has_a_locator_and_a_visible_active_flag(self):
        render = self.display_fonts()
        b, p = self.b, self.p
        b.strip_index = grid_keys.control_items(b).index('trim_start')
        grid_keys.adjust_strip(self.c, 1, fine=True)
        p.poll()
        view = snapshot(p, time.monotonic())
        self.assertEqual(view.window.label, '1:1')
        self.assertEqual(view.markers[0], view.markers[4])
        self.assertEqual(view.markers[1], -1)
        for colour, width, mid, locator in ((True,240,64,98), (False,128,19,30)):
            im = render(p.display, view, colour)
            active = 6 + round((width-13)*view.markers[0]/100)
            ink = im.getpixel((active, mid))
            self.assertEqual(ink, (255,187,66) if colour else 1)
            position = 8 + (width-17)*view.window.first//view.window.length
            self.assertEqual(im.getpixel((position,locator-1)), ink)

    def test_layer_tuning_targets_b_wave_then_shows_the_pair_on_all_displays(self):
        b = self.b
        b.stop()
        b.set_key_layers(0,1)
        self.p.poll()
        b.audio[1,:12000] = 0
        b.audio[1,6000] = 10000
        b.strip_index = grid_keys.control_items(b).index('transpose_a')
        self.p.show_strip()
        self.p.poll()
        a = snapshot(self.p, time.monotonic())
        self.assertEqual(a.strip.target, 'Sample #1')
        second = self.key('*')
        self.assertEqual(second.strip.target, 'Sample #2')
        self.assertEqual(second.status, 'A 01 / B 02')
        self.assertNotEqual(second.wave, a.wave)
        self.assertEqual(sum(v > 0 for v in second.wave), 1)
        grid_keys.set_strip_value(self.c, 96)
        self.assertIn('Sample #2', grid_keys.strip_text(self.c))
        both = self.key('*')
        self.assertEqual(both.strip.target, 'Sample #1+#2')
        self.assertEqual(tuple(both.guide),(0,12))
        self.assertIn('B-A +12 st', both.status)
        moved = self.key('-')
        self.assertEqual(tuple(moved.guide),(-1,11))
        self.assertEqual(moved.strip.value,'-1 / +11')
        top, bottom = compact(moved, self.p.display)
        self.assertTrue(top.startswith('#1+#2 '))
        self.assertIn('A',top)
        self.assertIn('B',top)
        self.assertLessEqual(max(len(top),len(bottom)),16)
        self.assertEqual(bottom,'Both -1 / +11')
        render = self.display_fonts()
        for colour, region in ((True, (0,99,240,143)), (False, (0,32,128,48))):
            pixels = [render(self.p.display, frame, colour).crop(region).tobytes()
                      for frame in (both,moved)]
            self.assertNotEqual(*pixels)

    def test_graphics_show_guide_changes_below_waveform(self):
        render = self.display_fonts()
        b = self.b
        for key in ('level', 'pitch', 'pan', 'attack', 'release', 'mode', 'trim_start'):
            b.strip_index = grid_keys.STRIP.index(key)
            self.p.show_strip()
            before = snapshot(self.p, time.monotonic())
            after = self.key('+')
            for colour, region in ((True, (0,99,240,143)), (False, (0,32,128,48))):
                with self.subTest(key=key, colour=colour):
                    pixels = [render(self.p.display, frame, colour).crop(region).tobytes()
                              for frame in (before,after)]
                    self.assertNotEqual(*pixels)

    def test_graphics_show_wave_cursor_and_changes_at_both_resolutions(self):
        render = self.display_fonts()
        self.key('*')
        frame = self.key('*')
        self.b.positions[0] = 9000
        current = snapshot(self.p, time.monotonic())
        self.assertNotEqual(frame.markers, current.markers)
        for colour, size, region in ((True, (240,240), (5,34,235,114)),
                                     (False, (128,64), (5,12,123,37))):
            a = render(self.p.display, frame, colour)
            b = render(self.p.display, current, colour)
            self.assertEqual(a.size, size)
            self.assertNotEqual(a.crop(region).tobytes(), b.crop(region).tobytes())
            self.assertEqual(a.crop((0,region[3]+1,*size)).tobytes(),
                             b.crop((0,region[3]+1,*size)).tobytes())
