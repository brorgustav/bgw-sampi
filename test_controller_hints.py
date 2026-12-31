"""Control overlays follow releases and the same mapping as the action."""
import time
from types import SimpleNamespace
import unittest

import calculator
import controller_hints
import sequence_controls as sq
import controllers
import panel_view
from pad_navigation import Router
from panel_controls import Gestures
from terminal_ui import Controls, draw
from test_standalone import fixture
from test_ui_simplicity import Screen


class HeldButtons(unittest.TestCase):
    def setUp(self):
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.c = self.p.controls = Controls(self.b, self.p.gain, True)
        self.hub = controllers.Hub(self.c, '', False, [])
        self.router = Router(self.hub, {'nav_enabled':True})
        self.pad = controllers.profile('test', True)
        self.c.keymap.update({'*':'Key Mode', '+':'Tap tempo',
                              '4':'Navigate Left', '6':'Navigate Right',
                              '8':'Navigate Up', '2':'Navigate Down',
                              'Key V':'Paste pad', 'Key C':'Copy pad'})
        self.pad['keys'].update({'F3':'Navigate Up', 'F4':'Navigate Down',
                                 '4':'Navigate Left', '6':'Navigate Right',
                                 '*':'Key Mode', '+':'Tap tempo',
                                 'Key V':'Paste pad', 'Key C':'Copy pad'})
        self.hub.queue.append((None, self.pad, 'pad:test'))
        self.b.pad_hub = self.hub

    def send(self, key):
        self.router.handle((key, self.pad, 'pad:test'), time.monotonic())

    def screen(self):
        self.p.poll()
        return panel_view.snapshot(self.p, time.monotonic())

    def test_device_keys_shared_keys_and_cancel(self):
        self.send('*')
        hint = self.screen().shortcut
        self.assertIn(('4/6','Semitone'), hint.rows)
        self.assertIn(('F3/F4','Octave'), hint.rows)
        self.assertEqual(self.b.chromatic, None)
        self.b.cancel_modifiers('pad:test')
        self.assertIsNone(self.screen().shortcut)
        self.assertIsNone(self.b.chromatic)
        self.send('+')
        self.assertIn(('F3/F4','Move cursor'), self.screen().shortcut.rows)
        self.b.tempo_steps = sq.PREVIEW
        self.assertIn(('F3/F4','Preview hits'), self.screen().shortcut.rows)
        self.b.tempo_steps = sq.JUMP
        self.assertIn(('F3/F4','Jump / cue step'), self.screen().shortcut.rows)
        self.send(calculator.KeyUp('+'))
        self.assertIsNone(self.screen().shortcut)

    def test_tempo_shows_actual_undo_and_clear_keys_for_this_device(self):
        self.b.seq.edit = 2
        self.c.keymap.update({'Key U':'Undo latest', 'Key Q':'Sequencer undo'})
        self.pad['keys'].update({'Key Q':'Disabled', 'Key G':'Sequencer undo', 'Key U':'Undo latest'})
        self.send('+')
        hint = self.screen().shortcut
        self.assertEqual(hint.rows, (('F3/F4','Move cursor'), ('4/6','0.1 BPM'),
                                     ('Key U','SQ undo'), ('Key G','Clear P3')))
        self.assertEqual(hint.short, ('F3/F4 cursor', 'U undo G clear'))
        self.send(calculator.KeyUp('+'))
        self.assertIsNone(self.screen().shortcut)

    def test_midi_uses_senders_map_and_never_acts_on_release(self):
        b = self.b
        b.device_maps = True
        b.midi_host = SimpleNamespace(ports={'BLE':SimpleNamespace(name='Keys 112:1')})
        mapping = dict(b.mapping, strip_left=12, strip_right=13, key_mode=28)
        profile = dict(mapping=mapping, role='Normal', channel=0)
        b.midi_devices['Keys port 1'] = profile
        cc = SimpleNamespace(type='control_change', channel=0, control=28, value=127)
        b.midi(cc, 'BLE', profile)
        self.assertIn('CC12/13 Semitone', self.screen().shortcut.line(80))
        self.assertIsNone(b.chromatic)
        b.cancel_modifiers('BLE')
        self.assertIsNone(self.screen().shortcut)
        self.assertIsNone(b.chromatic)

    def test_copy_and_paste_never_obscure_menus_or_leave_a_hint(self):
        for key, title in (('Key C', 'Copy'), ('Key V', 'Paste')):
            self.send(key)
            view = self.screen()
            self.assertEqual(view.shortcut.title, title)
            self.assertTrue(all(len(line) <= 16 for line in panel_view.compact(view, self.p.display)))
            self.send(calculator.KeyUp(key))
            self.assertIsNone(self.screen().shortcut)
            self.assertFalse(self.p.detail)
        self.send('Key C')
        self.p.enter()
        self.assertTrue(self.screen().menu)

    def test_record_hint_only_during_physical_hold_before_capture(self):
        b = self.b
        b.record_button.press(b, ('pad:test','Enter'))
        self.assertIn(('Seq play','Record sequence'), self.screen().shortcut.rows)
        b.trigger(8, key=('pad:test','9'))
        self.assertTrue(b.recording)
        self.assertIsNone(self.screen().shortcut)
        b.release_gate(('pad:test','9'))
        b.record_button.release(b, ('pad:test','Enter'))
        self.assertIsNone(self.screen().shortcut)

    def test_hat_shift_respects_remap_and_yields_to_action(self):
        p = self.p
        p.options.update(hold_ms=450,hat_AY='Stop',hat_AB='Off')
        g = Gestures(p)
        g.update(set(), 0)
        g.update({'A'}, .1)
        self.assertIsNone(self.screen().shortcut)
        g.update({'A'}, .6)
        self.assertEqual(self.screen().shortcut.rows, (('X','Play'),('Y','Stop')))
        g.update({'A','X'}, .7)
        self.assertIsNone(self.screen().shortcut)
        self.assertEqual(self.b.positions[0], self.b.bounds(0)[0])
        g.update(set(), .8)
        g.update(set(), .9)
        self.assertIsNone(self.screen().shortcut)

    def test_terminal_uses_current_keys_and_preserves_warning(self):
        self.b.pad_hub = None
        self.b.key_mode_button(('pad:test','*'), True)
        self.p.monitor.streams[1] = SimpleNamespace(cpu_load=.03, latency=.008)
        win = Screen(80, 16)
        draw(win, self.c, 12000, self.p.monitor, 'Test', False)
        self.assertIn('4/6 Semitone', win.rows[-2])
        self.assertIn('8/2 Octave', win.rows[-2])
        self.p.notice('Pad locked')
        self.assertIsNone(self.screen().shortcut)
        self.assertIn('Pad locked', self.p.display[0])
