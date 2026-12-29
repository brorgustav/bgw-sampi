import curses as c
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

import numpy as np
from bank import Bank, KEYS
from terminal_ui import Controls
import sampler
import pad_layout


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
    def test_large_logo_uses_current_version(self):
        from terminal_ui import LOGO
        from version import VERSION
        self.assertTrue(any(VERSION in line for line in LOGO))

    def test_resize_keeps_pads_and_footer_visible(self):
        from terminal_ui import draw, LOGO
        ui = Controls(Bank(16, 8), SimpleNamespace(level=50))
        win = MagicMock()
        for height, width in ((24, 80), (16, 80), (22, 60), (21, 60), (32, 80), (36, 80)):
            win.reset_mock()
            win.getmaxyx.return_value = (height, width)
            draw(win, ui, 48000, (0, 0), '', False)
            rows = [call.args for call in win.addnstr.call_args_list]
            self.assertIn('Q quit', rows[-1][2])
            self.assertLess(rows[-1][0], height)
            self.assertTrue(any('[01]' in text for _, _, text, *_ in rows))
            if height < 36:
                from version import VERSION
                self.assertIn('Vol 50%', rows[0][2])
                self.assertNotIn(VERSION, rows[0][2])
            else:
                self.assertEqual(tuple(r[2] for r in rows[:len(LOGO)]), LOGO)
                for _, x, text, limit, *_ in rows[:len(LOGO)]:
                    self.assertGreaterEqual(x, 0)
                    self.assertLessEqual(len(text), limit)
                self.assertGreater(rows[len(LOGO)][0], len(LOGO)-1)


class PadSpace(unittest.TestCase):
    def test_all_layouts_keep_pads_and_controls_visible(self):
        import re
        from terminal_ui import draw
        for layout in pad_layout.LAYOUTS:
            for height, width in ((16, 60), (22, 60), (24, 80), (32, 80), (36, 80)):
                with self.subTest(layout=layout, height=height, width=width):
                    b = Bank(64, 8, 48000)
                    b.pad_layout = layout
                    b.lengths[:] = b.positions[:] = [32]*16
                    ui = Controls(b, SimpleNamespace(level=50))
                    win = MagicMock()
                    win.getmaxyx.return_value = (height, width)
                    draw(win, ui, 48000, (0, 0), '', False)
                    rows = [call.args for call in win.addnstr.call_args_list]
                    if layout == pad_layout.PIANO:
                        headings = [row[2].strip() for row in rows
                                    if re.fullmatch(r'\s*(?:\[Z\]|[A-Z,]) \d{2}\s*', row[2])]
                        self.assertEqual(headings, ['[Z] 01'] +
                                         [f'{key} {n:02}' for n,key in enumerate('SXDCVGBHNJM,',2)])
                    else:
                        headings = [row[2].split()[0].strip('[]') for row in rows
                                    if re.fullmatch(r'\s*(?:\[\d{2}\]|\d{2})\s*(?:Key F1[0-2]|F1[0-2]→)?\s*', row[2])]
                        self.assertEqual(headings, [f'{i+1:02}' for i in pad_layout.grid(b).slots(0)])
                    self.assertFalse(any('READY' in row[2] for row in rows))
                    self.assertTrue(any('Sample #1' in row[2] for row in rows))
                    self.assertTrue(any('Q quit' in row[2][:row[3]] for row in rows))
                    self.assertTrue(all(0 <= row[0] < height for row in rows))

    def test_pad_positions_stay_fixed_when_sample_is_loaded(self):
        from terminal_ui import draw
        for layout in pad_layout.LAYOUTS:
            b = Bank(64, 8, 48000)
            b.pad_layout = layout
            ui = Controls(b, SimpleNamespace(level=50))
            win = MagicMock()
            win.getmaxyx.return_value = (24, 80)
            positions = []
            for loaded in (False, True):
                b.lengths[0] = b.positions[0] = 32 if loaded else 0
                win.reset_mock()
                draw(win, ui, 48000, (0, 0), '', False)
                selected = '[Z] 01' if layout == pad_layout.PIANO else '[01]'
                positions.append(next(call.args[0:2] for call in win.addnstr.call_args_list
                                      if selected in call.args[2]))
            self.assertEqual(*positions, msg=layout)

    def test_offline_devices_are_visible_on_main_screen(self):
        from input_router import Inputs
        from terminal_ui import draw
        from warning_monitor import WarningMonitor
        b = Bank(64, 8, 48000)
        b.inputs = Inputs(b, 8, 'Mic', MagicMock(), MagicMock())
        b.input_changed(False)
        ui = Controls(b, SimpleNamespace(level=50))
        win = MagicMock()
        win.getmaxyx.return_value = (24, 80)
        draw(win, ui, 48000, WarningMonitor(48000, 256), '', False)
        text = '\n'.join(call.args[2] for call in win.addnstr.call_args_list)
        self.assertIn('INPUT OFF', text)
        self.assertIn('OUTPUT OFF', text)

    def test_compact_audio_status_and_recording_prompt(self):
        from input_router import Inputs
        from terminal_ui import draw
        from warning_monitor import WarningMonitor
        b = Bank(64, 8, 48000)
        b.inputs = Inputs(b, 8, 'Mic', MagicMock(), MagicMock())
        b.input_changed(False)
        ui = Controls(b, SimpleNamespace(level=50))
        win = MagicMock()
        win.getmaxyx.return_value = (12, 40)
        warnings = WarningMonitor(48000, 256)

        def visible():
            win.reset_mock()
            draw(win, ui, 48000, warnings, '', False)
            return '\n'.join(call.args[2][:call.args[3]] for call in win.addnstr.call_args_list)

        self.assertIn('INPUT/OUTPUT OFF', visible())
        warnings.reconnecting = 'USB audio'
        self.assertIn('Reconnecting | W details', visible())
        b.input_changed(True)
        ui.press('r')
        self.assertIn(b.record_button.prompt[:20], visible())

    def test_numpad_page_hint_does_not_cover_pad_name(self):
        from dataclasses import replace
        from terminal_ui import draw
        for height in (22, 24):
            b = Bank(64, 8, 48000)
            b.lengths[0] = b.positions[0] = 32
            b.pads[0] = replace(b.pads[0], name='Visible Kick')
            ui = Controls(b, SimpleNamespace(level=50))
            ui.calculator = True
            win = MagicMock()
            win.getmaxyx.return_value = (height, 80)
            draw(win, ui, 48000, (0, 0), '', False)
            rows = [call.args for call in win.addnstr.call_args_list]
            name = next(row for row in rows if 'Visible Kick' in row[2])
            overlapping = [row for row in rows if row[0] == name[0] and row[1] == name[1]]
            self.assertEqual(overlapping, [name])
            self.assertTrue(any('Q quit' in row[2] for row in rows))

    def test_record_strip_uses_record_heading(self):
        from terminal_ui import draw
        b = Bank(64, 8, 48000)
        ui = Controls(b, SimpleNamespace(level=50))
        ui.press('r')
        win = MagicMock()
        win.getmaxyx.return_value = (24, 80)
        draw(win, ui, 48000, (0, 0), '', False)
        text = '\n'.join(call.args[2] for call in win.addnstr.call_args_list)
        self.assertIn('ARMED | Choose a pad', text)
        self.assertIn('R to finish', text)
        self.assertIn('Input  Default', text)
        self.assertNotIn('Sample #1', text)
        self.assertIn('Q quit', text)

    def test_common_terminal_prioritizes_pads_and_shows_mode(self):
        from dataclasses import replace
        from terminal_ui import draw, LOGO
        b = Bank(64, 8, 48000)
        b.lengths[0] = b.positions[0] = 32
        b.pads[0] = replace(b.pads[0], name='Kick', mode='gate', pitch=-2)
        ui = Controls(b, SimpleNamespace(level=50))
        win = MagicMock()
        win.getmaxyx.return_value = (24, 80)
        draw(win, ui, 48000, (0, 0), '', False)
        rows = [call.args for call in win.addnstr.call_args_list]
        self.assertNotEqual(tuple(row[2] for row in rows[:len(LOGO)]), LOGO)
        self.assertTrue(any('GATE' in text and '-2st' in text for _, _, text, *_ in rows))
        self.assertTrue(any('Sample #1' in text for _, _, text, *_ in rows))
        self.assertTrue(all(0 <= y < 24 for y, *_ in rows))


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
