import curses as c
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

import numpy as np
from bank import Bank, KEYS
from terminal_ui import Controls
import sampler


class TerminalPads(unittest.TestCase):
    def setUp(self):
        self.b = Bank(16, 8)
        self.ui = Controls(self.b, SimpleNamespace(level=50))

    def keys(self, keys):
        for key in keys:
            self.ui.press(key)

    def note(self, number, velocity=100):
        self.b.midi(SimpleNamespace(type='note_on', channel=0, note=number, velocity=velocity))

    def cc(self, control, value):
        self.b.midi(SimpleNamespace(type='control_change', control=control, value=value))

    def test_all_pads(self):
        for i, key in enumerate(KEYS):
            self.keys([c.KEY_F1+i])
            self.keys(['R', c.KEY_F1+i])
            self.assertEqual(self.b.target, i)
            self.b.capture(np.array([i+1]*5, dtype=np.int16), 1)
            self.keys('r')
            self.note(48+i)
            self.assertEqual(self.ui.snapshot()[0][i][0], 'PLAY')
        out = np.empty(3, dtype=np.int16)
        self.b.render(out, 1)
        self.assertEqual(out.tolist(), [136]*3)
        self.keys(['0','8','l'])
        self.assertTrue(self.b.looping[7])
        self.note(71)
        self.assertFalse(self.b.looping[7])

    def test_cross_control(self):
        self.cc(64,127)
        self.note(63)
        self.keys('r')
        self.assertEqual(self.b.owner, self.b.record_button.owner)
        self.b.capture(bytes(10),1)
        self.note(63,0)
        self.assertFalse(self.b.recording)
        self.cc(64,0)
        self.keys([c.KEY_F1+15])
        self.assertEqual(self.b.positions[15], 0)
        self.keys(['r',c.KEY_F1])
        self.cc(64,0)
        self.assertEqual(self.b.owner,self.b.record_button.owner)
        self.b.capture(bytes(10),1)
        self.keys('r')
        self.cc(69,127)
        self.keys([c.KEY_F1+15,'l'])
        self.b.render(bytearray(2),1)
        self.note(64)
        self.assertEqual(self.ui.snapshot()[0][0][0], 'WAIT')
        self.keys('t')
        self.assertTrue(self.b.sync)
        self.keys('\x1bt')
        self.assertFalse(self.b.sync)
        self.assertFalse(any(self.b.looping))

    def test_cursor_follows_last_midi_hit(self):
        self.keys(['1','r','2'])
        self.assertEqual(self.b.target,1)
        self.b.capture(bytes(10),1)
        self.keys('r')
        self.note(49)
        self.assertEqual(self.ui.snapshot()[1],1)
        self.note(49, 0)
        self.assertEqual(self.ui.selected, 1)
        self.keys('s')
        self.assertEqual(self.b.positions[1],5)

    def test_quit_and_demo(self):
        self.keys('r1')
        self.b.capture(bytes(8),1)
        self.keys('r')
        self.assertIsNone(self.ui.press('q'))
        self.assertEqual(self.ui.press('q'), 'quit')
        self.assertEqual(self.ui.press('k'), 'save')
        self.b.readonly = True
        self.keys('r')
        self.assertFalse(self.b.recording)
        self.assertIsNone(self.ui.press('k'))

    def test_demo_dispatch(self):
        sd, ui = MagicMock(), MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .005
        with patch.dict('sys.modules', sounddevice=sd, terminal_ui=ui, mido=MagicMock()), patch(
                'sys.argv', ['sampler.py', '--tui', '--demo', '--sync']):
            sampler.main()
        sd.RawInputStream.assert_not_called()
        self.assertTrue(ui.run.call_args.args[0].sync)
        self.assertEqual(ui.run.call_args.args[-1].usb, 'all')

    @patch("sampler.output_device", return_value=None)
    def test_plain_tui_midi(self, _output):
        for flags, expected in [([], 'all'), (['--no-midi'], None), (['--midi','Keys'], 'Keys'),
                                (['--ble','nanoKEY'], None)]:
            sd, ui, midi = MagicMock(), MagicMock(), MagicMock()
            sd.RawOutputStream.return_value.__enter__.return_value.latency = .005
            sd.RawInputStream.return_value.__enter__.return_value.latency = .005
            with patch.dict('sys.modules', sounddevice=sd, terminal_ui=ui, mido=midi), \
                 patch('sys.argv', ['sampler.py', '--tui', *flags]), \
                 patch('pathlib.Path.exists', return_value=False):
                sampler.main()
            inputs = ui.run.call_args.args[-1]
            self.assertEqual(getattr(inputs, "usb", inputs), expected)
            if '--ble' in flags:
                self.assertEqual(inputs.ble, 'nanokey')
            if '--no-midi' in flags:
                self.assertIsNone(inputs)


class LogoLayout(unittest.TestCase):
    def test_resize_keeps_pads_and_footer_visible(self):
        from terminal_ui import draw, LOGO
        ui = Controls(Bank(16, 8), SimpleNamespace(level=50))
        win = MagicMock()
        for height, width in ((24, 80), (16, 80), (22, 60), (21, 60)):
            win.reset_mock()
            win.getmaxyx.return_value = (height, width)
            draw(win, ui, 48000, (0, 0), '', False)
            rows = [call.args for call in win.addnstr.call_args_list]
            self.assertIn('Q quit', rows[-1][2])
            self.assertLess(rows[-1][0], height)
            self.assertTrue(any('[01]' in text for _, _, text, *_ in rows))
            if height < 22:
                from version import VERSION
                self.assertIn('SAMPI ' + VERSION, rows[0][2])
            else:
                self.assertEqual(tuple(r[2] for r in rows[:len(LOGO)]), LOGO)
                for _, x, text, limit, *_ in rows[:len(LOGO)]:
                    self.assertGreaterEqual(x, 0)
                    self.assertLessEqual(len(text), limit)
                self.assertGreater(rows[len(LOGO)][0], len(LOGO)-1)


class GridLayout(unittest.TestCase):
    def test_input_and_shortcuts(self):
        from terminal_ui import draw
        ui = Controls(Bank(16, 8), SimpleNamespace(level=50))
        win = MagicMock()
        for width, height, view, calc in [(60, 16, 'beginner', False),
                                          (120, 32, 'beginner', True),
                                          (80, 16, 'performance', False)]:
            ui.view, ui.calculator = view, calc
            ui.virtual = SimpleNamespace(bluetooth=True, bt_status='Waiting for Bluetooth playback')
            win.reset_mock()
            win.getmaxyx.return_value = (height, width)
            draw(win, ui, 48000, (0, 0), 'Keys', False)
            rows = [call.args for call in win.addnstr.call_args_list]
            text = '\n'.join(t[:n] for y, x, t, n, style in rows)
            for label in ('BT WAIT', '0/16 pads', '[01]', 'G banks', 'Q quit'):
                self.assertIn(label, text)
            self.assertTrue(all(0 <= y < height for y, *_ in rows))
            self.assertTrue(any(x >= width//2 and 'EMPTY' in t for _, x, t, *_ in rows))
