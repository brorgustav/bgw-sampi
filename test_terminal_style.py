import curses
from unittest import TestCase
from unittest.mock import patch, Mock

from terminal_ui import Controls,draw
import interface
import pad_layout
import terminal_style
import rgb_matrix
from test_standalone import fixture


class Style(TestCase):
    def setUp(self):
        for p in (patch.object(curses,'has_colors',return_value=True),
                  patch.object(curses,'init_pair'), patch.object(curses,'color_pair',side_effect=lambda n:n<<8),
                  patch.object(curses,'COLORS',256,create=True),patch.object(curses,'COLOR_PAIRS',64,create=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(terminal_style.stop)
        self.palette = interface.palette('studio')
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.c = Controls(self.b,self.p.gain)
        self.c.colors = self.palette

    def test_selected_pad_keeps_state_color_and_distinct_background(self):
        self.b.pad_colors = {'pad_1':rgb_matrix.RED}
        self.assertNotEqual(interface.pad_attr(self.c,0,'READY',True),interface.pad_attr(self.c,0,'PLAY',True))
        self.assertNotEqual(interface.pad_attr(self.c,0,'READY',True),interface.pad_attr(self.c,0,'READY',False))
        self.assertLess(curses.init_pair.call_count,64)
        self.assertEqual(interface.palette('mono'),{})
        self.assertEqual(terminal_style.current,{})

    def test_studio_shares_accents_without_recoloring_states(self):
        from screen_colors import ACCENTS
        for name, accent in ACCENTS.items():
            curses.init_pair.reset_mock()
            palette = interface.palette('studio', name)
            pairs = {n:(fg,bg) for n,fg,bg in (call.args for call in curses.init_pair.call_args_list)}
            self.assertEqual(pairs[palette['focus'] >> 8], (16, accent.xterm))
            self.assertEqual(pairs[palette['meter'] >> 8], (accent.xterm, 234))
            self.assertEqual(pairs[palette['record'] >> 8], (16, 210))
            self.assertEqual(pairs[palette['PLAY'] >> 8], (120, 236))
            self.assertEqual(interface.palette('mono', name), {})

    def test_resizing_and_quiet_grid_render(self):
        win = Mock()
        count = curses.init_pair.call_count
        for height,width in ((8,25),(12,34),(16,60),(24,80),(36,120)):
            for layout in pad_layout.LAYOUTS:
                self.b.pad_layout = layout
                win.reset_mock()
                win.getmaxyx.return_value = (height,width)
                draw(win,self.c,48000,(0,0),'MIDI controller with a very long label',False)
                drawn = [row.args for row in win.addnstr.call_args_list]
                self.assertTrue(all(0 <= y < height and 0 <= x < width for y,x,*_ in drawn))
                self.assertTrue(any(attr & self.palette['focus'] == self.palette['focus']
                                    for y,x,text,n,attr in drawn))
                self.assertFalse(any(text.rstrip().endswith(' |') for y,x,text,n,_ in drawn if y==1))
        self.assertEqual(curses.init_pair.call_count,count)

    def test_compact_spare_space_changes_from_pad_details_to_progress(self):
        import numpy as np
        from dataclasses import replace
        from types import SimpleNamespace
        self.b.pads[0] = replace(self.b.pads[0],name='Low tom')
        self.b.power = SimpleNamespace(reading=SimpleNamespace(badge='LOW 5%'))
        self.b.pad_layout = '3x3'
        win = Mock()
        def screen(height,width):
            win.reset_mock()
            win.getmaxyx.return_value = (height,width)
            draw(win,self.c,12000,(0,0),'',False)
            return {y:text for y,x,text,*_ in (row.args for row in win.addnstr.call_args_list)}
        home = screen(12,40)
        self.assertIn('Low tom',home[5])
        self.assertIn('LOW 5%',home[0])
        self.b.record(1, ('bar-take',16))
        self.b.capture(np.full(8,32767, np.int16),1)
        rec = screen(12,40)
        self.assertIn('CLIP',rec[5])
        self.assertEqual(rec[6],interface.bar(.5,39))
        self.assertIn('Browse', rec[11])
        self.b.pad_layout = '4x4'
        tiny = screen(8,25)
        self.assertIn('CLIP',tiny[1])
        self.assertIn('Help',tiny[7])
        self.assertNotIn(interface.bar(.5,24), tiny.values())

    def test_narrow_labels_and_countdown_stay_whole(self):
        import numpy as np
        win = Mock()
        win.getmaxyx.return_value = (8,25)
        self.b.pad_layout = '3x3'
        self.b.record(3, ('bar-take',16))
        self.b.capture(np.ones(8,np.int16),1)
        self.b.inputs = Mock(monitor_label='LIVE 25%',level=25,error='')
        draw(win,self.c,12000,(0,0),'',False)
        labels = [r.args[2].strip() for r in win.addnstr.call_args_list]
        self.assertIn('REC 04 50%', labels)
        self.assertIn('01PLAY',labels)
        self.assertIn('02LOOP',labels)
        self.assertIn('05+',labels)

    def test_basic_and_colorless_fallback(self):
        curses.COLORS = 8
        self.assertNotIn('focus',interface.palette('studio'))
        curses.has_colors.return_value = False
        self.assertFalse(interface.palette('studio'))
