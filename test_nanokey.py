import os
import subprocess
import unittest
from unittest.mock import patch
from ble_picker import Device, run
import nanokey_bridge as bridge


class NanoKey(unittest.TestCase):
    def test_running_status_chord_and_release(self):
        data = bytes.fromhex('80 81 90 3c 60 40 60 82 43 60 83 f8 84 80 3c 00 40 00 43 00')
        self.assertEqual(list(bridge.messages(data)), [
            [144,60,96],[144,64,96],[144,67,96],
            [128,60,0],[128,64,0],[128,67,0]])
        self.assertEqual(list(bridge.messages(b'\x80\x80\x90\x12')), [])

    def test_handshake(self):
        chunks = [b'[test][LE]>', b'Connection suc', b'cessful\r\n',
                  b'Characteristic value was written successfully\r\n',
                  b'Notification handle = 0x001b value: 80 82 90 ',
                  b'3c 7f\r\nNotification handle = 0x001b value: 80 83 80 3c 00\n']
        with patch('select.select',return_value=([7],[],[])), patch('os.read',side_effect=chunks), patch('os.write') as write:
            packets = bridge.packets(7)
            self.assertIsNone(next(packets))
            self.assertEqual(next(packets), bytes.fromhex('80 82 90 3c 7f'))
            self.assertEqual(next(packets), bytes.fromhex('80 83 80 3c 00'))
            self.assertEqual([x.args[1] for x in write.call_args_list],
                             [b'connect\n',b'char-write-req 0x001c 0100\n'])

    def test_busy_retries(self):
        with patch('select.select',return_value=([7],[],[])), patch('os.read',return_value=b'Device or resource busy\n'):
            with self.assertRaisesRegex(RuntimeError,'busy'):
                next(bridge.packets(7))

    @patch.dict(os.environ,TERM='xterm')
    @patch('sys.stdin.isatty',return_value=True)
    @patch('sys.stdout.isatty',return_value=True)
    def test_failed_pair_fallback(self,*_):
        d = Device('00:00:00:00:00:01','nanoKEY Studio',True,False,False,True)
        with patch('ble_picker.scan',return_value=[d]), patch('curses.wrapper',return_value=('pair',d)), \
             patch('builtins.input',return_value='g'), patch('ble_picker.apply',side_effect=[
                 subprocess.CalledProcessError(1,'bluetoothctl'),True]) as apply:
            run()
            self.assertEqual(apply.call_args.args, ('bridge',d))

    @patch('nanokey_bridge.shutil.which',return_value='/usr/bin/gatttool')
    def test_no_changes_on_cancel(self,_):
        with patch('builtins.input',return_value='n'),patch('subprocess.run') as cmd:
            self.assertFalse(bridge.start('00:00:00:00:00:01'))
            cmd.assert_not_called()
