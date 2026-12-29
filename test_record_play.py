"""Record + Sequencer Play must never eat the first pad of an overdub."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bank import Bank
import calculator
import controllers
from pad_navigation import Router
import sequence_controls as sq
from terminal_ui import Controls


class RecordPlay(unittest.TestCase):
    def setUp(self):
        self.b = b = Bank(2048, 64, 800)
        b.lengths[0] = b.positions[0] = 100
        b.audio[0, :100] = 1200
        self.c = Controls(b, SimpleNamespace(level=60))
        self.q = b.seq
        self.r = b.record_button
        timer = patch('record_button.time.monotonic', return_value=2.)
        self.clock = timer.start()
        self.addCleanup(timer.stop)

    def cc(self, key, value=127, source='USB', ch=0):
        self.b.midi(SimpleNamespace(type='control_change', channel=ch,
                                    control=self.b.mapping[key], value=value), source)

    def assert_overdub(self):
        self.assertTrue(self.q.running and self.q.overdub)
        self.assertFalse(self.b.recording or self.r.strip or self.r.latched)
        self.assertIsNone(self.r.source)
        self.assertIsNone(self.r.pad_key)

    def test_pedal_and_play_either_order_capture_notes_only(self):
        for first, second in [('pedal','seq_play'), ('seq_play','pedal')]:
            with self.subTest(first=first):
                self.b.stop()
                self.cc(first, 2)
                self.clock.return_value += 1  # Held buttons can overlap for longer than a tap.
                self.cc(second)
                self.assert_overdub()
                generation = self.q.generation
                self.cc('pedal', 100)
                self.cc('seq_play', 88)
                self.cc(second, 1)
                self.cc(first, 0)
                self.assert_overdub()
                self.assertEqual(self.q.generation, generation)
                self.b.trigger(0, 81, ('pad', 1))
                self.assertEqual(self.q.bars[0][0][0].velocity, 81)
                self.assertFalse(self.b.recording)
                self.assertEqual(self.b.lengths[0], 100)
                self.cc('seq_undo')
                self.assertEqual(self.q.bars[0][0], {})
                self.cc('seq_play')
                self.assertFalse(self.q.running or self.q.overdub)

    def test_record_first_joins_existing_playback_without_rewinding(self):
        self.q.start()
        self.q.advance(self.b)
        self.q.advance(self.b)
        before = self.q.generation, self.q.step, self.q.left
        self.cc('pedal')
        self.cc('seq_play')
        self.assert_overdub()
        self.assertEqual((self.q.generation, self.q.step, self.q.left), before)
        self.cc('pedal', 0)
        self.cc('seq_play', 0)
        self.cc('seq_record')
        self.assertTrue(self.q.running and not self.q.overdub)

    def test_released_keys_are_separate_actions_even_if_fast(self):
        for first, second in [('pedal','seq_play'), ('seq_play','pedal')]:
            with self.subTest(first=first):
                self.b.stop()
                self.cc(first)
                self.cc(first, 0)
                self.cc(second)
                self.cc(second, 0)
                self.assertTrue(self.q.running and not self.q.overdub)
                self.assertTrue(self.r.strip)
                self.b.trigger(1, key=('pad', 2))
                self.assertEqual(self.b.target, 1)
                self.b.release_gate(('pad', 2))

    def test_no_chord_after_audio_capture_begins(self):
        self.cc('pedal')
        self.b.trigger(1, key=('pad', 2))
        self.b.capture(bytes(24), 1)
        self.cc('seq_play')
        self.assertTrue(self.q.running and not self.q.overdub)
        self.assertEqual(self.b.target, 1)
        self.cc('pedal', 0)
        self.b.release_gate(('pad', 2))
        self.assertEqual(self.b.lengths[1], 12)

    def test_input_offline_can_record_notes_but_readonly_cannot(self):
        self.b.input_changed(False)
        self.cc('pedal')
        self.assertIn('No audio input', self.b.record_error)
        self.cc('seq_play')
        self.assertIsNone(self.b.record_error)
        self.assert_overdub()
        self.b.stop()
        self.b.readonly = True
        self.cc('pedal')
        self.cc('seq_play')
        self.assertFalse(self.q.overdub or self.r.source)

    def test_stop_disconnect_and_sustain_do_not_leave_a_modifier(self):
        for cancel in (lambda: self.b.disconnect('USB'), self.b.stop):
            self.b.stop()
            self.cc('seq_play')
            cancel()
            self.cc('pedal', source='BLE')
            self.assertTrue(self.r.source)
            self.assertFalse(self.q.overdub)
        self.b.stop()
        self.b.pedal_action = 'Sustain'
        self.cc('pedal')
        self.cc('seq_play')
        self.assertFalse(self.q.overdub)
        self.assertIn(('USB', 0), self.b.sustain)

    def test_mapped_numpad_grid_and_headless(self):
        hub = controllers.Hub(self.c, '', False, [])
        self.addCleanup(hub.close)
        config = controllers.profile('test', True)
        config['keys'] = {'Enter':'Record / finish', '+':sq.PLAY, '1':'Page pad 1'}
        for headless in (False, True):
            router = Router(hub, {}, headless=headless)
            for pair in (('Enter','+'), ('+','Enter')):
                with self.subTest(headless=headless, pair=pair):
                    self.b.stop()
                    for key in (*pair, *map(calculator.KeyUp, pair)):
                        router.handle((key,config,'pad:test'), self.clock.return_value)
                    self.assert_overdub()
                    router.handle(('1',config,'pad:test'), 3)
                    router.handle((calculator.KeyUp('1'),config,'pad:test'), 3.1)
                    self.assertIn(0, self.q.bars[0][0])
                    self.assertFalse(self.b.recording)
                    self.q.undo(self.b)

    def test_terminal_mapped_play_and_record_are_time_limited(self):
        self.c.letters['f'] = sq.PLAY
        for keys in ('rf', 'fr'):
            for gap in (.1, .3):
                with self.subTest(keys=keys, gap=gap):
                    self.b.stop()
                    self.c.press(keys[0])
                    self.clock.return_value += gap
                    self.c.press(keys[1])
                    if gap == .1:
                        self.assert_overdub()
                    else:
                        self.assertTrue(self.q.running and not self.q.overdub)
                        self.assertTrue(self.r.source)

    def test_remapped_cc_and_footswitch_across_devices(self):
        from physical_controls import Controls as Physical
        import preferences
        from test_standalone import fixture
        panel = fixture()
        self.addCleanup(panel.close)
        b = panel.b
        b.mapping = dict(b.mapping, seq_play=12, pedal=14)
        io = Physical(b, panel, dict(preferences.defaults(), foot_action=sq.PLAY))
        self.addCleanup(io.close)
        io.foot(True)
        self.clock.return_value += .5
        b.midi(SimpleNamespace(type='control_change', channel=1, control=14, value=127), 'BLE')
        io.foot(False)
        b.midi(SimpleNamespace(type='control_change', channel=1, control=14, value=0), 'BLE')
        self.assertTrue(b.seq.overdub and not b.record_button.source)
        b.stop()
        io.options['foot_action'] = 'Record'
        io.foot(True)
        b.midi(SimpleNamespace(type='control_change', channel=1, control=12, value=127), 'USB')
        io.foot(False)
        self.assertTrue(b.seq.overdub and not b.record_button.source)

    def test_pirate_buttons_and_sequence_screen(self):
        from panel_controls import Gestures
        from panel_view import compact, snapshot
        from test_standalone import fixture
        for first in ('', 'A', 'B'):
            with self.subTest(first=first):
                p = fixture()
                self.addCleanup(p.close)
                p.options.update(hat_A='Record', hat_B=sq.PLAY, auto_screen=True)
                g = Gestures(p)
                g.update(set(), 0)
                if first:
                    g.update({first}, .1)
                    p.poll()
                g.update(set('AB'), .2)
                g.update(set(), .25)
                g.update(set(), .29)
                p.poll()
                self.assertEqual(p.b.seq.generation, 1)
                self.assertTrue(p.b.seq.overdub and not p.b.record_button.source)
                self.clock.return_value += 1.7
                p.poll()
                frame = snapshot(p, self.clock.return_value)
                self.assertEqual(frame.page, 'Sequence')
                self.assertIn('SQ REC', frame.title)
                self.assertIn('SQ REC', compact(frame, p.display)[1])
                self.assertIn('SQ REC', p.display[0])
                self.assertFalse(g.releases)

    def test_delayed_hat_play_tap_cannot_pair_with_later_record(self):
        from panel_controls import Gestures
        from test_standalone import fixture
        p = fixture()
        self.addCleanup(p.close)
        p.options.update(hat_A='Record', hat_B=sq.PLAY, hat_double_tap=True, double_ms=230)
        g = Gestures(p)
        for keys, t in [('', 0), ('B', .1), ('', .15), ('', .2),
                        ('A', .26), ('A', .55), ('', .6), ('', .7)]:
            g.update(set(keys), t)
        self.assertTrue(p.b.seq.running)
        self.assertFalse(p.b.seq.overdub)
        self.assertEqual(p.b.record_button.source, 'hat')

    def test_pirate_play_keeps_hold_and_accepts_a_separate_pedal(self):
        from panel_controls import Gestures
        from test_standalone import fixture
        p = fixture()
        self.addCleanup(p.close)
        p.options.update(hat_B=sq.PLAY, hat_hold_B='Menu', hold_ms=450)
        g = Gestures(p)
        g.update(set(), 0)
        g.update({'B'}, .1)
        g.update({'B'}, .7)
        self.assertTrue(p.modal)
        self.assertFalse(p.b.seq.running)
        g.update(set(), .8)
        g.update(set(), .9)
        p.midi_menu(False)
        g.update({'B'}, 1)
        p.b.record_button.press(p.b, 'footswitch')
        g.update({'B'}, 1.1)
        p.b.record_button.release(p.b, 'footswitch')
        g.update(set(), 1.2)
        g.update(set(), 1.3)
        g.update(set(), 1.7)
        self.assertTrue(p.b.seq.overdub and not p.b.record_button.source)

    def test_value_mode_and_terminal_fallback_do_not_leave_play_held(self):
        self.b.cc_mode = 'value'
        self.cc('seq_play')
        self.cc('pedal')
        self.assert_overdub()
        self.cc('pedal', 0)
        self.cc('seq_play', 0)
        self.assertFalse(self.q.running)
        self.cc('seq_play')
        self.clock.return_value += 1
        self.cc('seq_play', 88)  # Still latched, not a second press.
        self.cc('pedal')
        self.assertFalse(self.q.overdub)
        self.assertTrue(self.r.source)
        self.b.stop()
        self.cc('seq_play')
        self.cc('seq_play', 0)
        self.cc('pedal')
        self.assertFalse(self.q.overdub)
        self.assertTrue(self.r.source)

    def test_fresh_midi_play_switch_can_join_existing_transport(self):
        self.b.cc_mode = 'value'
        self.q.start()
        self.cc('pedal')
        self.cc('seq_play')
        self.assert_overdub()
        self.assertEqual(self.q.generation, 1)
        self.cc('pedal', 0)
        self.cc('seq_play', 0)
        self.assertFalse(self.q.running)

    def test_help_tracks_assigned_buttons_and_sustain(self):
        import grid_keys
        self.b.mapping = dict(self.b.mapping, seq_play=12, pedal=14)
        self.c.help_page = list(grid_keys.HELP).index('Sequencer (;)')
        for action in ('Record', 'Sustain'):
            self.b.pedal_action = action
            lines = []
            grid_keys.draw_help(self.c, lambda y,x,s,*a: lines.append(s), 32, 90)
            self.assertEqual(any('CC14 + CC12' in s for s in lines), action == 'Record')

    def test_double_record_latch_keeps_intended_audio_arm(self):
        self.c.letters['f'] = sq.PLAY
        self.c.press('r')
        self.clock.return_value += .05
        self.c.press('r')
        self.c.press('f')
        self.assertTrue(self.r.latched and self.q.running)
        self.assertFalse(self.q.overdub)

    def test_editor_space_and_record_in_either_order(self):
        self.c.press(';')
        for keys in ('r ', ' r'):
            with self.subTest(keys=keys):
                self.b.stop()
                self.c.press(keys[0])
                self.clock.return_value += .05
                self.c.press(keys[1])
                self.assert_overdub()
                self.clock.return_value += .3
                self.c.press(' ')
                self.assertFalse(self.q.running or self.q.overdub)

    def test_navigation_hold_assignment_does_not_swallow_sequencer_play(self):
        hub = controllers.Hub(self.c, '', False, [])
        self.addCleanup(hub.close)
        config = controllers.profile('test', True)
        config['keys'] = {'Enter':'Record / finish', '0':sq.PLAY}
        router = Router(hub, {'nav_enabled':True, 'nav_hold':'0'}, headless=True)
        for key in ('0','Enter',calculator.KeyUp('Enter'),calculator.KeyUp('0')):
            router.handle((key,config,'pad:test'), self.clock.return_value)
        self.assert_overdub()

    def test_grid_record_and_sample_play_still_record_audio(self):
        self.c.press('r')
        self.c.press(' ')
        self.assertEqual(self.b.target, 0)
        self.assertFalse(self.q.overdub or self.q.running)
