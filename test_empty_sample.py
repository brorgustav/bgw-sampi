import unittest
import curses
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

    def test_record_action_arms_selected_pad(self):
        self.win.getch.side_effect = [curses.KEY_DOWN, 10]
        edit_menu(self.win, self.controls)
        self.assertEqual(self.bank.record_button.source, ('terminal', None))
        self.assertEqual(self.bank.control_slot, 8)
        self.assertTrue(self.bank.record_button.strip)
        self.assertFalse(self.bank.recording)

    def test_panel_empty_pad_can_open_library(self):
        self.panel.action('Wave editor')
        self.panel.poll()
        self.panel.navigate('X')
        self.assertFalse(self.panel.missing_sample)
        self.assertEqual(self.panel.tool.kind, 'library')

    def test_panel_can_arm_recording_from_empty_pad(self):
        self.panel.action('Wave editor')
        self.panel.navigate('Y')
        self.panel.poll()
        self.assertEqual(self.panel.display, ('Empty pad', 'Record'))
        self.panel.navigate('B')
        self.assertFalse(self.panel.missing_sample)
        self.assertEqual(self.bank.record_button.source, 'hat-latch')
        self.assertFalse(self.bank.recording)
        self.assertEqual(self.bank.control_slot, 8)

    def test_panel_can_paste_from_empty_pad(self):
        import samples
        samples.copy_slot(self.bank, 0)
        self.panel.action('Wave editor')
        self.panel.navigate('Y')
        self.panel.navigate('Y')
        self.panel.navigate('B')
        self.assertEqual(self.panel.confirm[0], 'paste')
        self.panel.navigate('B')
        self.assertEqual(self.bank.lengths[8], self.bank.lengths[0])

    def test_panel_can_open_usb_import(self):
        from unittest.mock import patch
        self.panel.action('Wave editor')
        self.panel.navigate('Y')
        self.panel.navigate('Y')
        self.panel.navigate('Y')
        with patch('standalone.Tools') as make:
            self.panel.navigate('B')
        self.assertEqual(make.call_args.args[1], 'usb_files')
        self.assertFalse(self.panel.missing_sample)

    def test_panel_shows_shortcut_after_error(self):
        import time
        self.panel.action('Wave editor')
        self.panel.missing_started = time.monotonic() - 3
        self.panel.poll()
        self.assertEqual(self.panel.display, ('ERROR 404', 'X Lib Y Options'))

    def test_panel_reports_recording_unavailable(self):
        self.bank.readonly = True
        self.panel.action('Wave editor')
        self.panel.navigate('Y')
        self.panel.navigate('B')
        self.panel.poll()
        self.assertTrue(self.panel.missing_sample)
        self.assertIn('Recording input', ' '.join(self.panel.display))
        self.assertIsNone(self.bank.record_button.source)

    def test_panel(self):
        self.panel.action('Wave editor')
        self.panel.poll()
        self.assertEqual(self.panel.display, ('ERROR 404','SAMPLE NOT FOUND'))
        self.panel.navigate('B')
        self.assertFalse(self.panel.modal)
