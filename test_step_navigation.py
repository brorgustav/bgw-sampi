"""Step jumps, the shared cursor and actual audio from a mapped Tempo chord."""
import curses
import time
import unittest
from types import SimpleNamespace

import calculator
import controllers
from bank import Bank
from pad_navigation import Router
from panel_tools import LOCKS_ROW, Tools
from panel_view import compact, snapshot
from samples import Pad
from sequencer import Hit, Section
from terminal_ui import Controls, draw
from test_sequence_notes import render
from test_standalone import fixture
from test_ui_simplicity import Screen


class StepNavigation(unittest.TestCase):
    def setUp(self):
        p = self.panel = fixture()
        self.addCleanup(p.close)
        self.b, self.q = p.b, p.b.seq
        self.c = p.controls = Controls(p.b, p.gain, True)
        self.hub = controllers.Hub(self.c, '', False, [])
        self.router = Router(self.hub, {'nav_enabled':True}, headless=True)
        self.config = controllers.profile('test', True)
        self.config['keys'] = {'Tab':'Tap tempo', 'F3':'Navigate Up', 'F4':'Navigate Down'}

    def press(self, *keys):
        for key in keys:
            self.router.handle((key, self.config, 'pad:test'), time.monotonic())

    def tap(self, key):
        self.press(key, calculator.KeyUp(key))

    def view(self):
        self.panel.poll()
        return snapshot(self.panel, time.monotonic())

    def test_literal_keys_wrap_all_lengths_and_seek_without_editing(self):
        b, q = self.b, self.q
        for length in (16, 32, 48, 64):
            q.set_length(b, length)
            q.cursor = 0
            q.start()
            render(b,1)
            before = b.version, q.snapshot(b.tempo), b.trigger_count, b.strip_index
            self.press('Tab')
            self.tap('-')
            render(b,1)
            self.assertEqual(q.step,length-1)
            self.assertEqual(q.cursor, length-1)
            self.assertEqual(self.view().step_focus.first, length-16)
            self.tap('+')
            render(b,1)
            self.assertEqual(q.step,0)
            self.assertEqual(q.cursor, 0)
            for i in range(1, length):
                self.tap('F3')
                self.assertEqual(q.cursor, i)
            self.press(calculator.KeyUp('Tab'))
            render(b,1)
            self.assertEqual((q.step, q.running), (length-1,True))
            self.assertFalse(b.taps or b.tempo_holds or self.router.strip_repeat)
            self.assertEqual((b.version, q.snapshot(b.tempo), b.trigger_count, b.strip_index), before)
            q.stop()

    def test_cursor_survives_opening_both_editors_and_toggle_uses_that_step(self):
        b, c, q, p = self.b, self.c, self.q, self.panel
        q.set_length(b, 32)
        q.cursor = 15
        self.press('Tab', 'F3', calculator.KeyUp('Tab'), calculator.KeyUp('F3'))
        self.router.tick(time.monotonic()+3)
        self.assertEqual((q.cursor, q.page), (16, 1))
        p.enter()
        p.open_tool(Tools(b,'steps'))
        self.assertEqual(p.tool.index, 0)
        self.press('Tab')
        self.tap('F4')
        self.assertEqual((p.tool.index, q.page), (15, 0))
        self.press(calculator.KeyUp('Tab'))
        self.assertTrue(self.view().editing)
        p.navigate('B')
        self.assertIn(0, q.bars[0][15])
        p.midi_menu(False)
        c.press(';')
        self.assertEqual(c.sequence.step, 15)
        c.press(curses.KEY_RIGHT)
        self.assertEqual(q.cursor, 16)
        self.press('Tab')
        self.tap('F3')
        self.press(calculator.KeyUp('Tab'))
        self.assertEqual(c.sequence.step, 17)
        c.press('\n')
        self.assertIn(0, q.bars[0][17])
        self.assertFalse(q.bars[0][16])

    def test_mapped_keys_and_midi_each_step_once_then_disconnect(self):
        b, q = self.b, self.q
        b.readonly = True
        self.press('Tab')
        for value in (127,125,0):
            b.midi(SimpleNamespace(type='control_change', channel=0,
                                   control=b.mapping['strip_up'],value=value))
        self.assertEqual(q.cursor,1)
        self.assertFalse(b.arrow_holds or b.strip_moves)
        self.hub.disconnect('pad:test')
        self.assertFalse(b.tempo_holds or b.taps)
        self.assertEqual(b.tempo,108)

    def test_scrolling_to_step_settings_preserves_the_jump_target(self):
        p,q = self.panel,self.q
        p.enter()
        p.open_tool(Tools(self.b,'steps'))
        self.press('Tab')
        self.tap('F3')
        self.press(calculator.KeyUp('Tab'))
        self.assertEqual(self.view().step_focus.transport, 'CUED')
        for _ in range(LOCKS_ROW-1):
            p.navigate('Y')
        p.navigate('B')
        self.assertEqual((p.tool.kind,p.tool.step),('step_locks',1))

    def test_idle_cue_remains_visible_until_play_or_stop(self):
        p,q = self.panel,self.q
        self.press('Tab')
        self.tap('F3')
        self.press(calculator.KeyUp('Tab'))
        q.browsed_at -= 2
        self.assertEqual(self.view().home.status, 'CUE 02')
        win = Screen()
        draw(win,self.c,12000,p.monitor,'USB',False)
        self.assertIn('SQ CUE  P1  Step 02','\n'.join(win.rows))
        self.c.press(chr(27))
        self.assertIsNone(q.cue)

    def test_step_hints_follow_selected_pad_and_clock_then_restore_the_grid(self):
        p, b, q = self.panel, self.b, self.q
        q.toggle_hit(b,1,0)
        q.toggle_hit(b,2,1)
        q.start()
        q.step = 2
        self.press('Tab')
        self.tap('F4')
        v = self.view()
        self.assertEqual(v.step_focus.column, 1)
        self.assertEqual(v.steps[1:3], ((True,True,False), (True,False,True)))
        self.assertEqual(compact(v,p.display), ('P1  Step 02/16','Pad 01 Hit'))
        render(b,1)
        self.assertEqual(self.view().steps[1:3], ((True,True,True), (True,False,False)))
        self.assertIsNotNone(snapshot(p,q.browsed_at+2).step_focus)
        self.press(calculator.KeyUp('Tab'))
        for width,height in ((25,8),(80,24)):
            win = Screen(width, height)
            draw(win,self.c,12000,p.monitor,'USB',False)
            self.assertIn('Step 02/16', '\n'.join(win.rows))
            self.assertIn('[X]', '\n'.join(win.rows))
        self.assertIsNone(snapshot(p,q.browsed_at+2).step_focus)

    def test_independent_pattern_cursors_clamp_when_shortening(self):
        b, q = self.b, self.q
        q.set_length(b,64)
        q.cursor = 62
        q.edit = 2
        self.assertEqual(q.cursor,0)
        q.cursor = -1
        q.edit = 0
        self.assertEqual(q.cursor,62)
        q.set_length(b,16)
        self.assertEqual(q.cursor,14)
        q.edit = 2
        self.assertEqual(q.cursor,15)


class StepPlayback(unittest.TestCase):
    def setUp(self):
        self.b = b = Bank(800, 37, 800)
        self.q = b.seq
        # A distinguishable single-frame impulse for each destination.
        for i in range(3):
            b.pads[i] = Pad()
            b.lengths[i] = b.positions[i] = 1
            b.audio[i,0] = 100*(i+1)
            b.seq.bars[0][i][i] = Hit()
        self.button = ('keyboard', 'Tab')

    def jump(self, delta=1):
        self.b.tempo_button(self.button, True)
        self.assertTrue(self.b.modifier_arrow(0,-delta))

    def test_jump_fires_once_then_runs_on_with_swing_and_no_old_rolls(self):
        b, q = self.b, self.q
        q.swing = 20
        q.bars[0][0][0] = Hit(ratchets=4)
        q.start()
        self.assertEqual(render(b, 5)[0,0],100)
        self.assertTrue(q.rolls)
        self.jump()
        audio = render(b,81)[:,0]
        self.assertEqual(audio.tolist(), [200]+[0]*79+[300])
        self.assertEqual(q.step,2)
        # With one hold, do not skip a step as playback progresses.
        self.jump()
        self.assertEqual(render(b,1)[0,0],300)
        b.tempo_button(self.button,False)
        render(b,119)
        render(b,1)
        self.assertEqual(q.step,3)
        self.jump(-1)
        self.assertEqual(render(b,1)[0,0],300)
        self.assertFalse(b.taps)

    def test_stopped_cues_start_once_and_stop_cancels_pending_jump(self):
        b, q = self.b, self.q
        self.jump()
        self.assertFalse(q.running or render(b,150).any())
        q.start()
        self.assertEqual(render(b,1)[0,0],200)
        self.jump()
        q.stop()
        q.start()
        self.assertEqual(render(b,1)[0,0],100)

    def test_external_jump_waits_for_next_clock_from_owner(self):
        b, q = self.b, self.q
        q.external = True
        q.midi(b,'M','start')
        q.midi(b,'M','clock')
        self.assertEqual(render(b,1)[0,0],100)
        self.jump()
        q.midi(b,'other','clock')
        self.assertFalse(render(b,25).any())
        q.midi(b,'M','clock')
        self.assertEqual(render(b,1)[0,0],200)
        self.assertEqual((q.step,q.left,q.source), (1,5,'M'))

    def test_song_seek_preserves_mix_and_section_and_does_not_change_edit_pattern(self):
        b,q = self.b,self.q
        q.bars[1][31][2] = Hit()
        q.lengths[1] = 32
        q.mute_groups[0] = frozenset([1]),frozenset()
        q.set_song(b, [Section(1,2,1),Section(0)], 'Once')
        self.jump(-1)
        q.start()
        self.assertEqual(render(b,1)[0,0],300)
        self.assertEqual((q.pattern,q.step,q.edit,b.mute),(1,31,0,{1}))
        self.jump()
        render(b,1)
        self.assertEqual((q.step,q.link,q.repeat),(0,0,0))
        q.stop()
        self.assertFalse(b.mute)

    def test_count_in_is_protected_and_overdub_uses_destination(self):
        b,q = self.b,self.q
        q.start()
        q.bar_take = (4,100,True)
        self.jump()
        self.assertIn('Count-in', b.live_notice)
        render(b,1)
        self.assertEqual((q.step,q.bar_take),(0,(4,100,False)))
        q.bar_take = None
        q.record(True)
        self.jump()
        q.capture(b,2,95)
        self.assertIn(2,q.bars[0][1])
        self.assertEqual(render(b,1)[0,0],200)  # No double-trigger of the live hit.
