from pathlib import Path
from types import SimpleNamespace
import signal
import unittest
from unittest.mock import patch, call

import sampi_quit as quit_cmd


class EmergencyStop(unittest.TestCase):
    def test_scope(self):
        match = quit_cmd.identify
        root = quit_cmd.ROOT
        self.assertEqual(match(['python3', '-u', 'sampler.py', '--headless'], root),
                         ('sampler.py', ['--headless']))
        self.assertIsNone(match(['python3', 'sampler.py'], root.parent))
        self.assertIsNone(match(['python3', '-c', 'sampler.py'], root))
        self.assertIsNone(match(['python3', 'other.py', 'sampler.py'], root))
        self.assertIsNone(match(['bash', 'sampler.py'], root))
        self.assertEqual(match(['python', str(root/'terminal_demo.py')], Path('/'))[0],
                         'terminal_demo.py')

    def test_frozen_only(self):
        targets = [(1, '12', 'sampler.py', []), (2, '13', 'terminal_demo.py', [])]
        with patch.object(signal, 'pidfd_send_signal', create=True) as send, \
                patch.object(quit_cmd, 'wait', side_effect=[{1}, set()]):
            self.assertTrue(quit_cmd.shutdown(targets))
            send.assert_has_calls([call(1, signal.SIGINT), call(2, signal.SIGINT),
                                   call(1, signal.SIGKILL)], any_order=True)
            self.assertEqual(send.call_count, 3)

    def test_missing_service(self):
        with patch.object(quit_cmd, 'systemctl', side_effect=[
                SimpleNamespace(stdout='not-found'), SimpleNamespace(stdout='loaded'),
                SimpleNamespace(returncode=0)]) as ctl:
            self.assertTrue(quit_cmd.stop_units())
            ctl.assert_called_with('--no-block', 'stop', 'sampi-nanokey.service')

    def test_orphan_input(self):
        modules = ('1 module-null-sink sink_name=other sink_properties=device.description=Sampi-Input\n'
                   '2 module-null-sink sink_name=sampi_input sink_properties=device.description=Sampi-Input\n'
                   '3 module-null-sink sink_name=sampi_input\n')
        with patch('virtual_input.pactl', return_value=modules) as pactl:
            quit_cmd.clear_input()
            self.assertEqual(pactl.call_args_list, [call('list', 'short', 'modules'),
                                                    call('unload-module', '2')])

    def test_lcd_override(self):
        for args, expected in [([], True), (['--no-lcd'], False), (['--no-defaults'], False)]:
            self.assertEqual(quit_cmd.requested([(1, '12', 'sampler.py', args)],
                                                {'lcd': True}, 'lcd'), expected)

    def test_replace_only_playback_and_wait_for_service(self):
        targets = [(31, '10', 'sampler.py', []), (32, '11', 'terminal_demo.py', []),
                   (33, '12', 'sampi_config.py', []), (34, '13', 'ble_midi.py', [])]
        with patch.object(quit_cmd.sys, 'platform', 'linux'), \
                patch.object(Path, 'is_dir', return_value=True), \
                patch.object(quit_cmd.os, 'pidfd_open', create=True), \
                patch.object(signal, 'pidfd_send_signal', create=True), \
                patch.object(quit_cmd, 'processes', return_value=targets), \
                patch.object(quit_cmd.os, 'close') as close, \
                patch.object(quit_cmd, 'systemctl', side_effect=[
                    SimpleNamespace(stdout='active'), SimpleNamespace(returncode=0)]) as ctl, \
                patch.object(quit_cmd, 'shutdown', return_value=True) as shutdown, \
                patch.object(quit_cmd, 'clear_input') as clear:
            quit_cmd.replace_session(True)
            ctl.assert_called_with('stop', 'sampi.service', timeout=15)
            shutdown.assert_called_once_with(targets[:2], grace=10)
            close.assert_has_calls([call(fd) for fd in range(31,35)], any_order=True)
            clear.assert_called_once()

    def test_interrupt_recovery_preserves_original(self):
        from tempfile import TemporaryDirectory
        from bank import Bank
        import storage
        with TemporaryDirectory() as tmp, patch.object(Path, 'home', return_value=Path(tmp)):
            b = Bank(64, 16, 48000)
            b.project = Path(tmp)/'Sampi/bank.zip'
            storage.save(b, 48000, b.project)
            original = b.project.read_bytes()
            quit_cmd.recover_interrupted(b, 48000)
            self.assertFalse(list(b.project.parent.glob('Recovered-*.zip')))
            b.levels[0] = 77
            b.version += 1
            quit_cmd.recover_interrupted(b, 48000)
            recovered, = b.project.parent.glob('Recovered-*.zip')
            storage.load(b, 48000, recovered)
            self.assertEqual(b.levels[0], 77)
            self.assertEqual(b.project.read_bytes(), original)
