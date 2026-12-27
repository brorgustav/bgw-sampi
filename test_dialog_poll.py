import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from midi_transport import Programs
from pad_navigation import Window, PollingWindow
import performance_cc
import terminal_ui
from test_standalone import fixture
from test_ui_simplicity import Screen


class Maintenance(unittest.TestCase):
    def test_idle_control_changes_reach_the_engine_inside_dialogs(self):
        from audio_recovery import AudioStreams
        from test_audio_recovery import HostError, stream
        for key in ('g', 'e', 'y', chr(2)):
            with self.subTest(key=key):
                panel = fixture()
                self.addCleanup(panel.close)
                b = panel.b
                b.project = Path('working.zip')
                b.saved_version = b.version
                b.available_pads = ('Fake keypad',)
                b.bank_program = 'On'
                audio = AudioStreams(SimpleNamespace(PortAudioError=HostError), panel.monitor)
                self.addCleanup(audio.close)
                mic, recovered = stream(), stream()
                audio.start('input', Mock(side_effect=(mic, recovered)))
                audio.input_changed = b.input_changed
                win = Screen()
                win.keypad = win.timeout = lambda value: None
                keys = iter([ord(key)] + [-1]*10 + [27, ord('q'), ord('q')])
                seen = []

                def active():
                    audio.poll(allow_refresh=False)
                    performance_cc.flush(b, panel.gain)
                    return len(seen) < 20

                def read():
                    if len(seen) == 1:
                        self.assertTrue(b.dialog_open)
                        with self.assertRaisesRegex(ValueError, 'Close menu'):
                            Programs.check(SimpleNamespace(bank=b), (0, b.version, b.project))
                        performance_cc.apply(b, 'limiter', None, 64)
                        mic.active = False
                    elif len(seen) == 2:
                        self.assertTrue(b.input_offline)
                        audio.pending['input'].result(timeout=2)
                    elif len(seen) == 3:
                        self.assertTrue(b.dialog_open)
                        self.assertFalse(b.input_offline)
                        self.assertIs(panel.monitor.streams[0], recovered)
                    elif len(seen) == 11:
                        # Arrives as the dialog closes, after its last poll.
                        b.midi(SimpleNamespace(type='program_change', channel=0, program=3))
                        self.assertIsNone(b.program_request)
                    seen.append(b.bus.fx.limiter)
                    return next(keys)

                win.getch = read
                with patch('curses.wrapper', side_effect=lambda f:f(win)), patch('curses.curs_set'), \
                        patch('curses.set_escdelay', create=True):
                    terminal_ui.run(b, 12000, active, panel.monitor, b.project, panel.gain,
                                    None, interface_settings={'theme':'mono'})
                self.assertEqual(seen[2:12], [50]*10)
                self.assertFalse(b.dialog_open)

    def test_maintenance_once_per_read_both_windows(self):
        raw = Mock()
        raw.getch.return_value = -1
        router = Mock()
        router.handle.return_value = None
        active = Mock(return_value=True)
        for dialog in (Window(raw, router, active), PollingWindow(raw, active)):
            self.assertEqual(dialog.getch(), -1)
        self.assertEqual(active.call_count, 2)
        self.assertEqual(router.handle.call_count, 1)
        active.return_value = False
        with self.assertRaises(RuntimeError):
            dialog.getch()
