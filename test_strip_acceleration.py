"""Use simulated button times, including a slow standalone control loop."""
import curses
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import calculator
import controllers
import grid_keys
from joystick import Stick
from pad_navigation import Router
from panel_controls import Gestures
from terminal_ui import Controls
from test_standalone import fixture


class StripHold(unittest.TestCase):
    def setUp(self):
        self.panel = fixture(pad_ab=True)
        self.addCleanup(self.panel.close)
        self.b = self.panel.b
        self.c = Controls(self.b, self.panel.gain, True)
        self.panel.controls = self.c
        hub = controllers.Hub(self.c, '', False, [])
        self.addCleanup(hub.close)
        self.router = Router(hub, {}, headless=True)
        self.pad = controllers.profile('test', True)
        self.pad['keys'].update({'+': 'Navigate Up', '-': 'Navigate Down'})
        self.select('release')

    def select(self, key):
        self.b.strip_index = grid_keys.control_items(self.b).index(key)

    def send(self, key, now):
        self.router.handle((key, self.pad, 'hid'), now)

    def test_holding_adjustment_does_not_spill_onto_another_layer(self):
        from sound_layers import B_OFFSET
        self.select('pan')
        self.send('+', 0)
        initial = self.b.pads[0].pan
        self.b.select_layer('B')
        self.router.tick(.6)
        self.assertIsNone(self.router.strip_repeat)
        self.assertEqual((self.b.pads[0].pan, self.b.pads[B_OFFSET].pan), (initial, 0))

    def test_blend_taps_are_precise_and_holds_reach_the_old_sweep_speed(self):
        b = self.b
        b.set_key_layers(0, 1)
        self.select('layer_balance')
        self.send('+', 0)
        self.assertEqual(b.layer_balance, 51)
        self.router.tick(.4)
        self.assertEqual(b.layer_balance, 52)
        self.router.tick(3)
        self.assertEqual(b.layer_balance, 57)
        self.send(calculator.KeyUp('+'), 3.1)
        self.router.tick(4)
        self.send('-', 4.1)
        self.assertEqual(b.layer_balance, 56)

    def test_master_hold_survives_hit_and_release_across_pads_and_keeps_acceleration(self):
        b, p = self.b, self.panel
        b.strip = ('level', 'master', 'menu')
        p.gain.project_active = True
        self.select('master')
        self.send('-', 0)
        self.assertEqual(p.gain.level, 74)
        for i, t in enumerate((.5, 1., 2.), 1):
            self.send(str(i), t-.1)
            p.poll()
            self.assertTrue(p.strip_until)
            self.assertEqual(b.control_slot, i-1)
            self.send(calculator.KeyUp(str(i)), t-.05)
            self.router.tick(t)
        self.assertEqual(p.gain.level, 70)
        self.assertEqual(b.trigger_count, 3)
        self.send(calculator.KeyUp('-'), 2.1)
        self.router.tick(5)
        self.assertEqual(p.gain.level, 70)
        self.assertIsNone(self.router.strip_repeat)

    def test_same_pad_and_key_mode_notes_keep_repeat_but_another_pad_is_protected(self):
        b = self.b
        self.select('pan')
        self.send('+', 0)
        first = b.pads[0].pan
        self.send('1', .1)
        self.panel.poll()
        self.assertTrue(self.panel.strip_until)
        self.router.tick(.5)
        self.assertGreater(b.pads[0].pan, first)
        self.send('2', .6)
        self.router.tick(1)
        self.assertIsNone(self.router.strip_repeat)
        self.assertEqual(b.pads[1].pan, 0)
        self.send(calculator.KeyUp('+'), 1.1)
        b.select_slot(0)
        b.key_mode(True)
        b.pad_layout = 'Piano'
        self.select('pan')
        self.send('-', 2)
        before = b.pads[0].pan
        self.send('Key Z', 2.1)
        self.send('Key X', 2.15)
        self.send(calculator.KeyUp('Key Z'), 2.25)
        self.router.tick(2.5)
        self.assertLess(b.pads[0].pan, before)
        self.send(calculator.KeyUp('-'), 2.6)
        self.send(calculator.KeyUp('Key X'), 2.7)
        self.assertIsNone(self.router.strip_repeat)

    def test_midi_master_hold_ignores_pad_changes_but_stops_on_strip_change(self):
        b, p = self.b, self.panel
        b.strip = ('level', 'master', 'menu')
        self.select('master')
        p.gain.project_active = True
        event = SimpleNamespace(type='control_change', channel=0, control=b.mapping['strip_up'], value=127)
        with patch('bank_midi.time') as clock:
            clock.monotonic.return_value = 0
            b.midi(event)
            b.trigger(2)
            b.poll_navigation(p)
            self.assertEqual(p.gain.level, 76)
            b.trigger(3)
            clock.monotonic.return_value = 2
            b.poll_navigation(p)
            self.assertEqual(p.gain.level, 78)
            self.select('level')
            clock.monotonic.return_value = 3
            b.poll_navigation(p)
            self.assertFalse(b.arrow_holds)
            self.assertEqual(b.levels[3], 100)

    def test_release_and_attack_accelerate_both_ways_even_at_ten_polls_per_second(self):
        for key in ('attack', 'release'):
            self.select(key)
            for button, start, end in (('+', 0, 5000), ('-', 5000, 0)):
                self.b.pads[0] = replace(self.b.pads[0], **{key: start})
                self.send(button, 0)
                values = [getattr(self.b.pads[0], key)]
                for tick in range(1, 41):
                    self.router.tick(tick/10)
                    values.append(getattr(self.b.pads[0], key))
                self.assertEqual(abs(values[0]-start), 1 if start == 0 else 10)
                self.assertEqual(values[-1], end)
                self.assertLessEqual(max(abs(x-y) for x, y in zip(values, values[1:])), 250)
                self.send(calculator.KeyUp(button), 4.01)
                self.assertIsNone(self.router.strip_repeat)

    def test_elapsed_hold_has_one_bounded_edit_then_release_restores_precision(self):
        self.b.pads[0] = replace(self.b.pads[0], release=500)
        self.send('+', 0)
        self.assertEqual(self.b.pads[0].release, 510)
        self.router.tick(3)
        self.router.tick(3)
        self.assertEqual(self.b.pads[0].release, 760)
        self.send(calculator.KeyUp('+'), 3.01)
        self.router.tick(4)
        self.send('-', 4)
        self.assertEqual(self.b.pads[0].release, 750)
        self.b.select_slot(1)
        other = self.b.pads[1].release
        self.router.tick(7)
        self.assertIsNone(self.router.strip_repeat)
        self.assertEqual(self.b.pads[1].release, other)

    def test_doubling_and_different_limits_for_different_ranges(self):
        self.assertEqual([grid_keys.hold_steps('release', .55+.32*i) for i in range(7)],
                         [1, 2, 4, 8, 16, 25, 25])
        for key, limit in [('trim_start', 3), ('master', 2), ('pitch', 1), ('pan', 8),
                           ('transpose_a', 1), ('chord_humanize_timing', 5)]:
            self.assertEqual(grid_keys.hold_steps(key, 10), limit)
        for key, cap in grid_keys.FINE_HOLD_LIMITS.items():
            self.assertEqual(grid_keys.hold_steps(key, .4, fine=True), 1)
            self.assertEqual(grid_keys.hold_steps(key, 10, fine=True), cap)
        self.b.strip = ('trim_start', 'master', 'mode', 'menu')
        self.select('trim_start')
        start = self.b.bounds(0)[0]
        grid_keys.move_strip(self.c, 0, -1, held=3)
        self.assertEqual(self.b.bounds(0)[0], start + 360)
        self.select('master')
        self.panel.gain.project_active = True
        grid_keys.move_strip(self.c, 0, 1, held=3)
        self.assertEqual(self.panel.gain.level, 73)
        self.select('mode')
        grid_keys.move_strip(self.c, 0, -1, held=3)
        self.assertEqual(self.b.pads[0].mode, 'one-shot')

    def test_navigate_faster_without_skipping_controls_or_opening_menu(self):
        self.assertGreater(grid_keys.repeat_interval(.36, browsing=True),
                           grid_keys.repeat_interval(2, browsing=True))
        self.send('Right', 0)
        for now in (.4, 1, 1.6, 2, 3, 5):
            i = self.b.strip_index
            self.router.tick(now)
            self.assertEqual(self.b.strip_index, (i+1) % len(grid_keys.control_items(self.b)))
            self.assertFalse(self.panel.modal)

    def test_terminal_uses_only_arriving_key_codes_and_forgets_direction_and_gaps(self):
        self.b.pads[0] = replace(self.b.pads[0], release=100)
        with patch('terminal_ui.time') as clock:
            for i in range(21):
                clock.monotonic.return_value = i/10
                self.c.press('+' if i % 2 else curses.KEY_UP, physical=False, keyboard=True)
            value = self.b.pads[0].release
            self.assertGreater(value, 500)
            clock.monotonic.return_value = 2.01
            self.c.press('-', physical=False, keyboard=True)
            self.assertEqual(self.b.pads[0].release, value-10)
            clock.monotonic.return_value = 3.0
            self.c.press(curses.KEY_DOWN, physical=False, keyboard=True)
            self.assertEqual(self.b.pads[0].release, value-20)
            self.c.press('>')
            self.assertEqual(self.b.pads[0].release, value-19)

    def test_midi_both_navigation_maps_repeat_only_on_the_original_strip_target(self):
        for cc in ('strip_up', 'up'):
            self.b.pads[0] = replace(self.b.pads[0], release=100)
            self.select('release')
            msg = SimpleNamespace(type='control_change', channel=0, control=self.b.mapping[cc], value=127)
            with patch('bank_midi.time') as clock:
                clock.monotonic.return_value = 0
                self.b.midi(msg)
                self.b.poll_navigation(self.panel)
                self.assertEqual(self.b.pads[0].release, 110)
                clock.monotonic.return_value = 3
                self.b.poll_navigation(self.panel)
                self.assertEqual(self.b.pads[0].release, 360)
                self.select('attack')
                old = self.b.pads[0].attack
                clock.monotonic.return_value = 4
                self.b.poll_navigation(self.panel)
                self.assertEqual(self.b.pads[0].attack, old)
                self.assertFalse(self.b.arrow_holds)
                msg.value = 0
                self.b.midi(msg)

    def test_hat_and_joystick_stop_at_release_and_neutral(self):
        b, p = self.b, self.panel
        hat = Gestures(p)
        hat.update(set(), 0)
        hat.update({'X'}, .1)
        for i in range(2, 41):
            hat.update({'X'}, i/10)
        self.assertEqual(b.pads[0].release, 5000)
        hat.update(set(), 4.1)
        hat.update(set(), 4.2)
        self.assertFalse(hat.repeat)
        stick = Stick()
        stick.update(512, 512, 0)
        for i in range(1, 46):
            stick.update(512, 1023, i/10)
            stick.lcd(p)
        self.assertEqual(b.pads[0].release, 0)
        for t in (4.6, 4.7):
            stick.update(512, 512, t)
        for t in (4.8, 4.9):
            stick.update(512, 0, t)
        stick.lcd(p)
        self.assertEqual(b.pads[0].release, 1)
