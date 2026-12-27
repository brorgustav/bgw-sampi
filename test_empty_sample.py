import unittest
from unittest.mock import MagicMock
from test_standalone import fixture
from terminal_ui import Controls, draw
from sampler_menu import edit_menu


class EmptySample(unittest.TestCase):
    def setUp(self):
        self.panel = fixture()
        self.addCleanup(self.panel.close)
        self.bank = self.panel.b
        self.bank.select_slot(8)
        self.controls = Controls(self.bank, self.panel.gain)
        self.win = MagicMock()
        self.win.getmaxyx.return_value = (16, 60)

    def check_error(self):
        text = ' '.join(call.args[2] for call in self.win.addnstr.call_args_list)
        self.assertIn('ERROR 404', text)
        self.assertIn('SAMPLE NOT FOUND', text)

    def test_wave(self):
        self.controls.press('z')
        draw(self.win,self.controls,48000,(0,0),None,False)
        self.check_error()
        self.controls.press(chr(10))
        self.assertEqual(self.controls.mode,'')

    def test_edit(self):
        self.win.getch.side_effect = [10]
        edit_menu(self.win,self.controls)
        self.check_error()
        self.assertFalse(self.bank.lengths[8])

    def test_panel(self):
        self.panel.action('Wave editor')
        self.panel.poll()
        self.assertEqual(self.panel.display, ('ERROR 404','SAMPLE NOT FOUND'))
        self.panel.navigate('B')
        self.assertFalse(self.panel.modal)
