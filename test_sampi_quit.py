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
