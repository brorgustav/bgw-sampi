"""Startup, interactive recovery and callback-free retry behavior."""
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock, Mock

from audio_recovery import AudioStreams
import audio_settings
import midi_settings
import preferences
import runtime_config
import sampler
import startup_recovery as rescue
from startup_status import Status
from test_standalone import fixture


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for obj,key,value in [(audio_settings,'ROOT',self.root),(audio_settings,'safe_mode',False)]:
            p = patch.object(obj,key,value)
            p.start()
            self.addCleanup(p.stop)

    def test_terminal_works_before_preferences_or_session_replacement(self):
        with patch.object(sys,'argv',['sampler.py','--tui','--replace-session','--recovery']), \
                patch('os.isatty',return_value=True), patch.dict('os.environ',TERM='xterm'), \
                patch('boot_guard.launch'), patch('curses.wrapper',return_value=None) as prompt, \
                patch('sampi_quit.replace_session') as replace, patch('preferences.load') as load:
            rescue.launch(sampler.main)
        prompt.assert_called_once_with(rescue.terminal_menu,'')
        replace.assert_not_called()
        load.assert_not_called()

    def test_startup_error_retries_without_hiding_runtime_errors(self):
        main = Mock()
        def start(marker,state):
            state.parsed = True
            if main.call_count == 1:
                raise ValueError('Bad project')
            state.ready = True
            self.assertIn('--safe-mode',sys.argv)
            raise RuntimeError('Running session failed')
        main.side_effect = start
        with patch('sys.argv',['sampler.py','--tui']),patch('boot_guard.launch'), \
                patch('os.isatty',return_value=True),patch.dict('os.environ',TERM='xterm'), \
                patch('curses.wrapper',return_value='safe') as prompt, \
                self.assertRaisesRegex(RuntimeError,'Running session'):
            rescue.launch(main)
        prompt.assert_called_once_with(rescue.terminal_menu,'Bad project')

    def test_cancel_or_choose_another_bank(self):
        first = self.root/'Sampi'/'first.zip'
        first.parent.mkdir()
        first.touch()
        win = MagicMock()
        win.getmaxyx.return_value = (10,30)
        from curses import KEY_DOWN
        with patch.object(Path,'home',return_value=self.root), patch('curses.curs_set'):
            win.getch.side_effect = (KEY_DOWN,KEY_DOWN,10,10)
            self.assertEqual(rescue.terminal_menu(win,'Broken project'),first)
            win.getch.side_effect = (27,)
            self.assertIsNone(rescue.terminal_menu(win,''))

    def test_safe_mode_ignores_corruption_and_does_not_save_a_session(self):
        damaged = {'midi.json':'{','defaults.json':'{','block':'NaN','volume':'NaN','last-bank':'wrong'}
        for key,value in damaged.items():
            audio_settings.save(key,value)
        sd, ui = MagicMock(), MagicMock()
        for f in (sd.RawInputStream,sd.RawOutputStream):
            f.return_value.__enter__.return_value.latency = .01
        with patch.object(Path,'home',return_value=self.root), \
                patch('sys.argv',['sampler.py','--tui','--safe-mode','--project','broken.zip','--gpio','3','3']), \
                patch.dict('sys.modules',sounddevice=sd,terminal_ui=ui), \
                patch('ble_midi.Inputs',return_value=MagicMock()),patch('sampi_quit.replace_session'):
            sampler.main()
        bank,_,_,_,project,gain,*_ = ui.run.call_args.args
        self.assertEqual(gain.level,25)
        self.assertIsNone(project)
        self.assertEqual(bank.mapping,midi_settings.DEFAULTS)
        self.assertEqual(bank.panel.tool.page.title,'Safe mode')
        self.assertEqual({f.name:f.read_text().strip() for f in self.root.iterdir()},damaged)

    def test_retry_resets_only_missing_deadlines(self):
        monitor = MagicMock()
        streams = AudioStreams(Mock(),monitor)
        active = MagicMock()
        streams.specs = dict(input=(),output=())
        streams.streams['output'] = (active,Mock())
        streams.retry = dict(input=10,output=5)
        streams.next_scan = 7
        streams.retry_now()
        self.assertEqual(streams.retry,{'output':5})
        self.assertEqual(streams.next_scan,0)
        active.close.assert_not_called()
        self.assertFalse(streams.pending)
        streams.close()

    def test_panel_recovery_retry_then_return_to_grid(self):
        p = fixture()
        self.addCleanup(p.close)
        status = Status(p.b)
        audio = SimpleNamespace(specs={'input','output'},streams={'output':1},retry_now=Mock())
        status.ready(audio)
        p.open_startup()
        self.assertEqual(p.detail[0],'Recovery')
        self.assertIn('input',p.detail[3])
        p.tool.page.index = 3
        p.navigate('B')
        audio.retry_now.assert_called_once()
        p.navigate('A')
        audio.streams['input'] = 1
        p.tool.next_check = 0
        p.poll()
        self.assertEqual(p.detail[0],'Sampi ready')
        p.tool.page.index = 4
        p.navigate('B')
        self.assertEqual(p.tool.page.title,'Settings')
        p.navigate('A')
        p.poll()
        self.assertEqual(p.detail[0],'Sampi ready')
        p.navigate('A')
        self.assertFalse(p.modal)

    def test_panel_restart_blocks_changes_after_prompt(self):
        p = fixture()
        self.addCleanup(p.close)
        p.b.saved_version = p.b.version
        p.open_startup()
        p.tool.page.index = 5
        p.navigate('B')
        p.navigate('Y')
        p.b.version += 1
        p.navigate('B')
        self.assertIsNone(p.take_restart())
        self.assertIn('Project changed',p.display[0])

    def test_one_time_startup_is_removed_on_relaunch(self):
        argv = ['--tui','--startup','--recovery','--project','old.zip']
        args = runtime_config.launch_args(argv,runtime_config.Restart(frozenset(),'other.zip'))
        self.assertEqual(args,['--tui','--project','other.zip'])

    def test_config_persistent_startup(self):
        current = preferences.read_all()
        preferences.save(dict(current,startup_view='startup'),current)
        sd,ui = MagicMock(),MagicMock()
        for f in (sd.RawInputStream,sd.RawOutputStream):
            f.return_value.__enter__.return_value.latency=.01
        with patch.object(Path,'home',return_value=self.root), patch('sys.argv',['sampler.py','--tui','--no-midi']), \
                patch.dict('sys.modules',sounddevice=sd,terminal_ui=ui):
            sampler.main()
        self.assertTrue(ui.run.call_args.args[0].panel.modal)
