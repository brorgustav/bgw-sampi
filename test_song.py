"""Offline audio checks for probability, subdivisions and song arrangement."""
import curses
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from bank import Bank
import panel_tools
from samples import Pad
from sequencer import Hit, Section, Sequencer
from sequence_notes import Note
from sequence_pages import Song
import storage
from terminal_ui import Controls
from test_sequence_notes import render
from test_standalone import fixture


class SongTests(unittest.TestCase):
    def setUp(self):
        self.b = b = Bank(800, 37, 800)
        for i in (0, 1):
            b.pads[i] = Pad()
            b.lengths[i] = b.positions[i] = 1
            b.audio[i, 0] = 100*(i+1)
        self.q = b.seq

    def test_swing_over_blocks_and_different_counts(self):
        q = self.q
        q.swing = 20
        q.bars[0][0][0] = Hit(ratchets=3)
        q.bars[0][0][1] = Hit(ratchets=2)
        q.bars[0][1][0] = Hit(ratchets=4)
        q.bars[0][2][0] = Hit()
        q.start()
        out = render(self.b, 201)
        self.assertEqual(np.flatnonzero(out).tolist(), [0,40,60,80,120,140,160,180,200])
        self.assertEqual(out[0,0], 300)
        self.assertEqual(out[60,0], 200)

    def test_one_probability_roll_for_entire_group_including_chords(self):
        q = self.q
        for s in range(2):
            q.bars[0][s][0] = Hit(chance=50, pitch=12, ratchets=3)
            q.notes[0,s,0] = (Note(0,127,127,1.,0), Note(12,127,127,2.,0))
        q.start()
        with patch('sequencer.random', side_effect=[.5,.49]) as draw:
            out = render(self.b,200)
        self.assertEqual(draw.call_count, 2)
        self.assertEqual(np.flatnonzero(out).tolist(), [100,133,167])
        self.assertTrue(all(out[k,0] == 200 for k in (100,133,167)))

    def test_cancel_roll_on_stop_or_pad_replacement(self):
        b, q = self.b, self.q
        q.bars[0][0][0] = Hit(ratchets=4)
        q.start()
        render(b,10)
        self.assertTrue(q.rolls)
        q.stop()
        self.assertFalse(q.rolls)
        q.start()
        render(b,10)
        b.edit(0,'reverse')
        self.assertFalse(render(b,100).any())

    def test_midi_clock_uses_clock_pulses(self):
        b, q = self.b, self.q
        q.bars[0][0][0] = Hit(ratchets=3)
        q.external = True
        q.midi(b,'M','start')
        pulses = []
        for tick in range(7):
            q.midi(b,'M','clock')
            if render(b,5).any():
                pulses.append(tick)
        self.assertEqual(pulses, [0,2,4])

    def test_song_repeats_mixes_stops_and_restores_live_mix(self):
        b, q = self.b, self.q
        q.lengths = [16]*4  # One bar per section for this arrangement.
        b.mute.add(1)
        q.chain = (2,)
        q.mute_groups[0] = frozenset([0]), frozenset()
        for p in (0,1):
            q.bars[p][0].update({0: Hit(), 1: Hit()})
        q.set_song(b, [Section(1,2,1),Section(0,1,5)], 'Once')
        q.start()
        self.assertEqual(render(b,1)[0,0], 200)
        self.assertEqual(q.next_bar(),1)
        # Editing the arrangement must never change the playing list underfoot.
        q.set_song(b, [Section(2)], 'Loop')
        out = render(b, 4800)
        self.assertEqual(out[1599,0],200)
        self.assertEqual(out[3199,0],300)
        self.assertEqual(out[4799,0],0)
        self.assertFalse(q.running)
        self.assertEqual(b.mute,{1})
        q.start()
        self.assertEqual(q.pattern,2)

    def test_song_loop_on_full_pattern_and_quantized_capture(self):
        b, q = self.b, self.q
        q.lengths[:2] = [16, 32]
        q.set_song(b,[Section(1,2), Section(0)],'Loop')
        q.record(True)
        render(b,3190)
        q.capture(b,0,74)
        self.assertEqual(q.bars[1][0][0].velocity,74)
        render(b,3200)
        q.capture(b,0,88)
        self.assertEqual(q.bars[0][0][0].velocity,88)
        render(b,1611)
        self.assertEqual((q.link,q.pattern,q.repeat,q.step), (0,1,0,0))

    def test_editor_and_redo(self):
        b, q = self.b, self.q
        c = Controls(b, None)
        for k in ';\n*c':
            c.press(k)
        self.assertEqual(q.bars[0][0][0],Hit(chance=95,ratchets=2))
        c.press('u')
        self.assertEqual(q.bars[0][0][0].chance,100)
        c.press(chr(25))
        self.assertEqual(q.bars[0][0][0].chance,95)
        for k in ('\t',curses.KEY_DOWN,curses.KEY_DOWN,'\n',curses.KEY_DOWN,'\n',chr(27)):
            c.press(k)
        self.assertEqual(q.bars[0][0][0].chance,90)
        c.press('/')
        self.assertIsInstance(c.sequence.page,Song)
        for k in (curses.KEY_DOWN,curses.KEY_DOWN,'\n',curses.KEY_DOWN,'\n',curses.KEY_UP,'\n',
                  chr(27),chr(27)):
            c.press(k)
        self.assertEqual(q.song,(Section(0,2),))
        self.assertIsNone(c.sequence.page)
        q.undo(b)
        self.assertEqual(q.song,(Section(0),))
        q.redo(b)
        self.assertEqual(q.song,(Section(0,2),))

    def test_panel_step_and_song(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        p.enter()
        tool = p.tool = panel_tools.Tools(b,'steps')
        p.navigate('B')
        tool.index = panel_tools.LOCKS_ROW
        for key in 'BYYYBXBA':
            p.navigate(key)
        self.assertEqual(b.seq.bars[0][0][0].ratchets,2)
        tool.index = panel_tools.SONG_ROW
        for key in 'BYYBBXBAY':
            p.navigate(key)
        self.assertEqual(b.seq.song, (Section(1),))
        p.navigate('A')
        self.assertIs(p.tool,tool)

    def test_bank_roundtrip_dense_piano_and_legacy_events(self):
        b, q = self.b, self.q
        b.pad_layout = 'Piano'
        q.lengths = [64]*4
        for bar in q.bars:
            for row in bar:
                row.update({i: Hit(127,75,-120,-100,4) for i in range(19)})
        q.set_song(b, [Section(n%4,16,n%6) for n in range(64)], 'Once')
        snapshot = q.snapshot(0)
        self.assertTrue(all(len(r)==7 for r in snapshot['events']))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/'song.zip'
            storage.save(b,800,path)
            storage.load(b,800,path)
        self.assertEqual(b.seq.snapshot(0),snapshot)
        self.assertFalse(b.seq.running)
        legacy = json.loads(json.dumps(snapshot))
        for key in ('ratchets','song','song_mode'):
            legacy.pop(key)
        restored,_ = Sequencer.load(legacy,19)
        self.assertEqual(restored.bars[3][63][18].ratchets,1)
        self.assertEqual(restored.song_mode,'Off')

    def test_invalid_metadata(self):
        raw = json.loads(json.dumps(self.q.snapshot(0)))
        for data in [dict(song=[[4,1,0]]),dict(song=[[0,0,0]]),dict(song=[[0,1,6]]),
                     dict(song_mode='Loop'),dict(song_mode=1),dict(ratchets='2'),
                     dict(ratchets='0'),dict(ratchets='1'*4865),dict(ratchets=True)]:
            with self.assertRaises(ValueError):
                Sequencer.load(dict(raw,**data))
