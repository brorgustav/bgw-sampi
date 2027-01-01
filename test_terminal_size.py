import curses
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import config_schema
import preferences
import terminal_size
from bank import Bank
from terminal_ui import Controls
from runtime_config import Runtime


class FixedTerminal(unittest.TestCase):
    def test_compact_header_shows_bank_and_unsaved_state(self):
        import interface
        from pathlib import Path
        bank = Bank(16, 8)
        bank.project = Path('/tmp/Drum Bank.zip')
        ui = Controls(bank, SimpleNamespace(level=50))
        lines = []
        interface.compact(lambda row, col, text, *a: lines.append((row, text)), ui,
                          [('EMPTY', 0)] * 16, 0, 'PROJECT UNSAVED', 40, 12)
        self.assertIn('Drum Bank', lines[0][1])
        self.assertIn('PROJECT UNSAVED', lines[0][1])

    def test_sizes(self):
        opts = preferences.defaults()
        self.assertIsNone(terminal_size.size(opts))
        self.assertFalse(config_schema.visible('terminal_columns', opts))
        for name in ('60x20', '80x24', '100x32', '120x40'):
            opts['terminal_size'] = name
            rows, cols = terminal_size.size(opts)
            self.assertEqual(f'{cols}x{rows}', name)
        opts.update(terminal_size='custom', terminal_rows=29, terminal_columns=81)
        self.assertTrue(config_schema.visible('terminal_rows', opts))
        self.assertEqual(terminal_size.size(opts), (29,81))
        with self.assertRaises(ValueError):
            preferences.FIELDS['terminal_columns'].check(0)

    @patch('terminal_size.curses.newpad')
    def test_resize(self, pad):
        screen = Mock()
        win = terminal_size.Canvas(screen, (24,80))
        screen.getmaxyx.return_value = (40,120)
        win.refresh()
        self.assertEqual(win.origin, (8,20))
        pad.return_value.overwrite.assert_called_with(screen,0,0,8,20,31,99)
        screen.getmaxyx.return_value = (20,65)
        win.refresh()
        self.assertEqual(win.getmaxyx(), (24,80))
        pad.return_value.overwrite.assert_called_with(screen,0,0,0,0,19,64)
        self.assertIn('Ctrl+L', screen.addnstr.call_args.args[2])

    @patch('terminal_size.curses.newpad')
    def test_edit_guard_uses_visible_portion_of_fixed_canvas(self, pad):
        from pad_navigation import Window
        ui = Controls(Bank(48000, 256), SimpleNamespace(level=50))
        screen = Mock()
        canvas = terminal_size.Canvas(screen, (24,80))
        ui.mode = 'trim'
        ui.bank.lengths[0] = 10000
        screen.getmaxyx.return_value = (12,40)
        for ui.win in (canvas, Window(canvas, Mock(), lambda: True)):
            ui.press(curses.KEY_RIGHT)
            self.assertEqual(ui.bank.bounds(0)[0],0)
        screen.getmaxyx.return_value = (16,60)
        ui.press(curses.KEY_RIGHT)
        self.assertEqual(ui.bank.bounds(0)[0],100)

    @patch('terminal_size.curses.newpad')
    def test_sequencer_lamp_fits_the_visible_canvas(self, pad):
        ui = Controls(Bank(16, 8), SimpleNamespace(level=50))
        ui.colors['REC'] = 512
        ui.bank.seq.record(True)
        screen = Mock()
        win = terminal_size.TransportWindow(terminal_size.Canvas(screen, (24,80)), ui)
        for cols in (50,100):
            screen.getmaxyx.return_value = (24,cols)
            win.refresh()
            pad.return_value.addnstr.assert_called_with(
                0,min(80,cols)-1,'●',1,512 | curses.A_BOLD)
        pad.return_value.addnstr.side_effect = [UnicodeError(), None]
        win.refresh()
        pad.return_value.addnstr.assert_called_with(0,79,'*',1,512 | curses.A_BOLD)

    @patch('terminal_size.curses.newpad')
    def test_live_and_mouse(self, pad):
        ui = Controls(Bank(16, 8), SimpleNamespace(level=50))
        runtime = Runtime(ui, None)
        runtime.apply({'terminal_size'}, {'terminal_size':'80x24'})
        self.assertEqual(terminal_size.size(ui.terminal_options), (24,80))
        ui.press(chr(12))
        self.assertTrue(ui.fit_terminal)
        ui.press(chr(12))
        self.assertFalse(ui.fit_terminal)
        ui.win = terminal_size.Canvas(Mock(), (24,80))
        ui.win.origin = (8,20)
        ui.monitor_button = (4,1,6)
        with patch.object(ui, 'toggle_input') as hit, patch('curses.getmouse',
                return_value=(0,22,12,0,curses.BUTTON1_PRESSED)):
            ui.press(curses.KEY_MOUSE)
            hit.assert_called_once()
