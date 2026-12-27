import curses
from unittest import TestCase
from unittest.mock import patch, Mock

from terminal_ui import Controls,draw
import interface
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

    def test_resizing_and_quiet_grid_render(self):
        win = Mock()
        count = curses.init_pair.call_count
        for height,width in ((8,25),(12,34),(16,60),(24,80),(36,120)):
            for layout in ('3x3','4x2','4x4'):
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

    def test_basic_and_colorless_fallback(self):
        curses.COLORS = 8
        self.assertNotIn('focus',interface.palette('studio'))
        curses.has_colors.return_value = False
        self.assertFalse(interface.palette('studio'))
