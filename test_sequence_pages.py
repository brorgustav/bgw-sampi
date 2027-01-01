"""Multi-bar patterns, paged editing and bank compatibility."""
import curses
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
import zipfile

import numpy as np

from bank import Bank
import pad_layout
import panel_tools
from panel_view import snapshot
import rgb_matrix
from samples import Pad
from sequence_notes import Note, LENGTHS, MAX_LENGTH
from sequencer import Hit, Sequencer
import storage
from terminal_ui import Controls
from test_sequence_notes import render
from test_standalone import fixture


class Patterns(unittest.TestCase):
    def setUp(self):
        # 800 Hz, 120 BPM. Every sixteenth is exactly 100 frames.
        self.b = b = Bank(8000, 37, 800)
        b.pads[0] = Pad()
        b.lengths[0] = b.positions[0] = 1
        b.audio[0,0] = 500
        self.q = b.seq
        self.c = Controls(b, None)
        self.c.press(';')

    def test_all_lengths_wrap_exactly_and_chain_after_last_page(self):
        b, q = self.b, self.q
        q.chain = (0,1,2,3)
        expected = []
        step = 0
        for p, length in enumerate(LENGTHS):
            q.edit = p
            q.set_length(b, length)
            for s in sorted({0, 15, 16, length-1}):
                if s < length:
                    q.toggle_hit(b, s, 0)
                    expected.append(100*(step+s))
            step += length
        q.start()
        self.assertEqual(np.flatnonzero(render(b,step*100+1)).tolist(), expected+[step*100])
        self.assertEqual((q.pattern,q.link,q.step), (0,0,0))

    def test_midi_clock_swing_accents_and_continue_over_page_breaks(self):
        b, q = self.b, self.q
        q.set_length(b, 64)
        q.chain = (0,1)
        q.external = q.metronome = True
        q.swing = 35
        q.midi(b, 'USB', 'start')
        for tick in range(385):
            q.midi(b, 'USB', 'clock')
            if tick % 96 == 0:
                self.assertEqual((q.pattern,q.step), (tick//384,(tick//6)%64))
                self.assertTrue(q.accent)
                self.assertEqual(q.click_pos,0)
        q.midi(b, 'USB', 'stop')
        self.assertFalse(q.running)

    def test_count_in_and_click_retain_four_beat_bars(self):
        b, q = self.b, self.q
        q.set_length(b, 64)
        q.metronome = True
        self.c.press(curses.KEY_DOWN)
        self.c.press('y')
        self.assertTrue(q.bar_take)
        out = render(b,1600)
        self.assertEqual(out[::400,0].tolist(), [5500,3500,3500,3500])
        self.assertFalse(b.recording)
        self.assertEqual(render(b,1)[0,0],5500)
        self.assertEqual(b.owner, ('bar-take',1600))
        self.assertEqual(q.step,16)

    def test_quantization_across_pages_undoes_only_the_latest_overdub(self):
        b, q = self.b, self.q
        q.set_length(b,64)
        q.chain = (0,1)
        q.record(True)
        q.capture(b,0,93)
        q.record(False)
        before = q.notes.copy()
        q.record(True)
        q.period, q.left = 100, 1
        for step in (15,31,47,63):
            q.step = step
            q.capture(b,0,101)
        self.assertEqual(set(q.notes)-set(before),
                         {(0,16,0),(0,32,0),(0,48,0),(1,0,0)})
        self.assertEqual(q.undo(b),'SQ undid overdub')
        self.assertEqual(q.notes,before)
        self.assertTrue(q.overdub)
        self.assertEqual(q.step,63)

    def test_shortening_retains_locks_and_recovers_playhead_on_next_step(self):
        b,q = self.b,self.q
        q.set_length(b,64)
        q.page = 3
        q.set_hit(b,0,60,0,Hit(80,90,7,-24))
        q.start()
        render(b,5801)
        self.assertEqual(q.step,58)
        q.set_length(b,16)
        self.assertEqual(q.page,0)
        render(b,100)
        self.assertEqual(q.step,0)
        self.assertFalse(render(b,1700).any())
        self.assertEqual(q.undo(b),'SQ undid length')
        self.assertEqual(q.length,64)
        self.assertEqual(q.bars[0][60][0],Hit(80,90,7,-24))

    def test_terminal_crossing_pages_and_patterns_readonly_and_undo(self):
        b, c, q = self.b, self.c, self.q
        for k in ('.','.','.','.',curses.KEY_LEFT,'\n'):
            c.press(k)
        self.assertEqual((q.length,q.page,c.sequence.step), (64,3,63))
        self.assertEqual(q.bars[0][63], {0:Hit()})
        c.press(curses.KEY_RIGHT)
        self.assertEqual((q.page,c.sequence.step),(0,0))
        for key in ('>', curses.KEY_NPAGE, curses.KEY_PPAGE, ']'):
            c.press(key)
        self.assertEqual((q.edit,q.page,c.sequence.step), (1,0,0))
        c.press('[')
        self.assertEqual((q.page,c.sequence.step), (1,16))
        c.press(',')
        self.assertEqual(q.length,48)
        c.press('u')
        self.assertEqual(q.length,64)
        c.press('<')
        c.press(curses.KEY_LEFT)
        for width, height in ((25,8),(80,25)):
            rows = []
            c.sequence.draw(c, lambda y,x,s,*_: rows.append(s[:width-1-x]), height,width)
            self.assertIn('4/4',rows[0])
            self.assertIn('49',rows[1])
            self.assertTrue(any('01/64' in row for row in rows))
        b.readonly = True
        version = b.version
        for key in ('\n',',','>', 'u'):
            c.press(key)
        self.assertEqual((b.version,q.length,q.page), (version,64,0))

    def test_small_terminal_includes_tempo_while_playing_another_page(self):
        q = self.q
        q.set_length(self.b,64)
        q.page = 3
        q.start()
        q.step = 21
        for tempo in (120, 115.3):
            self.b.tempo = tempo
            lines = []
            self.c.sequence.draw(self.c, lambda y,x,s,*_: lines.append(s), 8,25)
            self.assertLess(len(lines[0]), 25)
            self.assertIn('4/4', lines[0])
            self.assertIn('1:22', lines[0])
            self.assertIn(str(tempo), lines[0])

    def test_panel_knob_and_displays_move_by_page(self):
        p = fixture()
        self.addCleanup(p.close)
        b, q = p.b, p.b.seq
        tool = panel_tools.Tools(b,'steps')
        self.addCleanup(tool.close)
        for row in (panel_tools.LENGTH_ROW, panel_tools.PAGE_ROW):
            tool.index = row
            tool.key('B')
            tool.knob(127)
            tool.key('B')
        self.assertEqual((q.length,q.page), (64,3))
        self.assertIn('4/4', tool.rows()[0])
        self.assertIn('64', tool.rows()[1][15])
        tool.knob(127)
        tool.key('B')
        self.assertIn(0,q.bars[0][63])
        self.assertFalse(q.bars[0][15])
        b.rgb_mode = 4
        p.select_page('Sequence')
        frame = snapshot(p,time.monotonic())
        self.assertEqual((frame.step_offset,len(frame.steps)),(48,16))
        self.assertEqual(frame.steps[15],(True,True,False))
        q.start()
        q.step = 16
        frame = snapshot(p,time.monotonic())
        self.assertEqual(frame.step_offset,16)
        self.assertIn('2/4',frame.title)
        self.assertTrue(frame.steps[0][2])
        self.assertEqual(q.page,3)
        pixels,_ = rgb_matrix.draw(b,0)
        self.assertTrue(all(pixels[i] == rgb_matrix.CYAN for i in pad_layout.pixels(0)))
        self.assertFalse(any(pixels[i] for i in pad_layout.pixels(15)))
        q.step = 63
        pixels,_ = rgb_matrix.draw(b,0)
        self.assertTrue(all(pixels[i] == rgb_matrix.YELLOW for i in pad_layout.pixels(15)))

    def test_new_projects_start_with_two_pages_and_preserve_explicit_lengths(self):
        self.assertEqual(self.q.lengths, [32]*4)
        with TemporaryDirectory() as folder:
            path = Path(folder)/'New.zip'
            storage.create_empty(path, 48000)
            b = Bank(8000, 37, 48000)
            storage.load(b, 48000, path)
            self.assertEqual(b.seq.lengths, [32]*4)
            for lengths in ([16,32,48,64], [16]*4):
                b.seq.lengths = lengths.copy()
                storage.save(b, 48000, path)
                storage.load(b, 48000, path)
                self.assertEqual(b.seq.lengths, lengths)

    def test_legacy_or_malformed_pattern_metadata(self):
        self.q.lengths = [16]*4
        raw = json.loads(json.dumps(self.q.snapshot(120)))
        self.assertNotIn('lengths',raw)
        self.assertEqual(Sequencer.load(raw)[0].lengths,[16]*4)
        for lengths in (None, True, [], [16]*3, [0]*4, [16.,16,16,16], [17]*4, [80]*4):
            with self.assertRaises(ValueError):
                Sequencer.load(dict(raw, lengths=lengths))
        for step in (-1,64,128):
            with self.assertRaises(ValueError):
                Sequencer.load(dict(raw, lengths=[64]*4, events=[[0,step,0,*Hit()]]))

    def test_dense_zip_and_missing_pages_reject_before_replacing_bank(self):
        b,q = self.b,self.q
        chord = tuple(Note(j-12, 100+j, 127, 1.2345678901234567, MAX_LENGTH) for j in range(16))
        for p in range(4):
            q.edit = p
            q.set_length(b,64)
            for j in range(64):
                for i in range(16):
                    q.bars[p][j][i] = Hit(115,100,3,-100)
                    q.notes[p,j,i] = chord
        q.set_length(b,16)
        q.notes[2,63,0] = (Note(None,127,99,1.,0),)
        q.bars[2][63][0] = Hit()
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'dense.zip'
            storage.save(b,800,path)
            other = Bank(8000,37,800)
            storage.load(other,800,path)
            self.assertEqual(other.seq.lengths,[64,64,64,16])
            self.assertEqual(other.seq.bars,q.bars)
            self.assertEqual(other.seq.notes,q.notes)
            other.seq.set_length(other,64)
            self.assertEqual(other.seq.notes[3,63,15],chord)
            with zipfile.ZipFile(path, 'a') as archive:
                self.assertEqual(len(archive.namelist()),16)
                self.assertIsNone(archive.testzip())
                first = json.loads(archive.getinfo(storage.name(1)).comment.split(b':',1)[1])
                self.assertTrue(all(hit[1] < 16 for hit in first['events']))
                archive.getinfo(storage.name(3)).extra = b''
                archive.comment = archive.comment
            previous = other.seq
            with self.assertRaisesRegex(ValueError,'pattern pages'):
                storage.load(other,800,path)
            self.assertIs(other.seq,previous)
