import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, call
import bluetooth_audio as bt
import virtual_input as vi


class Receiver(unittest.TestCase):
    def test_setup_repeat_and_backup(self):
        with tempfile.TemporaryDirectory() as root, patch.object(bt, 'check_conflicts'), \
                patch.object(bt, 'policy', return_value=Path(root)/'rule.conf') as path, \
                patch.object(bt, 'query', return_value='WirePlumber 0.5.8 PipeWire') as cmd:
            bt.setup()
            bt.setup()
            self.assertEqual(cmd.call_args_list.count(call('systemctl','--user','restart','wireplumber.service')), 1)
            self.assertIn('media-source-role = "input"', path().read_text())
            self.assertNotIn('bluez_output', path().read_text())
            path().write_text('# Managed by Sampi. old')
            bt.setup()
            self.assertEqual(next(Path(root).glob('*.backup-*')).read_text(), '# Managed by Sampi. old')
            path().write_text('custom')
            with self.assertRaises(RuntimeError):
                bt.setup()
            self.assertEqual(path().read_text(), 'custom')

    def test_wrong_version(self):
        with patch.object(bt, 'check_conflicts'), patch.object(bt, 'query', return_value='0.4.17'), \
                patch.object(bt, 'write_rule') as write, self.assertRaises(RuntimeError):
            bt.setup()
        write.assert_not_called()

    @patch('sys.stdin.isatty', return_value=True)
    def test_pair_timeout(self, tty):
        with patch.object(bt, 'query', return_value=bt.UUID) as cmd, patch.object(bt, 'phone_agent'), \
                patch.object(bt, 'paired_devices', return_value={}), \
                patch.object(bt.time, 'monotonic', side_effect=[0,181]):
            with self.assertRaisesRegex(RuntimeError, 'three minutes'):
                bt.pair('Sampi')
            self.assertEqual(cmd.call_args_list[-2:], [call('bluetoothctl','discoverable','off'),
                                                      call('bluetoothctl','pairable','off')])

    def test_phone_pair_trust_after_window_closes(self):
        with patch('sys.stdin.isatty', return_value=True), patch.object(bt, 'phone_agent') as agent, \
                patch.object(bt, 'paired_devices', side_effect=[{'A':'Old'}, {'A':'Old','B':'Phone'}]), \
                patch.object(bt, 'query', return_value=bt.UUID) as cmd, patch('builtins.input', return_value='y'):
            agent.return_value.__enter__.return_value.poll.return_value = None
            def while_registered(*args):
                agent.return_value.__exit__.assert_not_called()
                return 'y'
            with patch('builtins.input', side_effect=while_registered):
                bt.pair(None)
            self.assertEqual(cmd.call_args_list[-2:], [call('bluetoothctl','pairable','off'),
                                                       call('bluetoothctl','trust','B')])

    def test_tui_pairing(self):
        import input_view
        from types import SimpleNamespace
        for key in ('y', 'n', 27):
            controls = SimpleNamespace(bank=SimpleNamespace(inputs=None), input_row=0)
            with patch.object(bt, 'query', return_value=bt.UUID) as cmd, patch.object(
                    bt, 'phone_agent') as agent, patch.object(
                    bt, 'paired_devices', side_effect=[{}, {'A': 'Phone'}]):
                agent.return_value.__enter__.return_value.poll.return_value = None
                input_view.press(controls, 'B')
                session = controls.pair_session
                try:
                    for _ in range(100):
                        if session.screen[0] == 'Trust for reconnect?':
                            break
                        bt.time.sleep(.01)
                    self.assertEqual(session.screen[1], 'Phone')
                    cmd.assert_called_with('bluetoothctl', 'pairable', 'off')
                    input_view.press(controls, key)
                    session.join(1)
                    self.assertFalse(session.is_alive())
                    self.assertEqual(call('bluetoothctl', 'trust', 'A') in cmd.call_args_list,
                                     key == 'y')
                    input_view.press(controls, 27)
                    self.assertIsNone(controls.pair_session)
                finally:
                    session.stop()
                    session.join()

    def test_recover_paired_untrusted_phone(self):
        with patch.object(bt, 'query', return_value='Paired: yes\nTrusted: no') as cmd, \
                patch('builtins.input', side_effect=['n','y']), patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')) as run:
            self.assertFalse(bt.connect_audio('phone'))
            run.assert_not_called()
            self.assertTrue(bt.connect_audio('phone'))
            cmd.assert_called_with('bluetoothctl','trust','phone')
            run.assert_called_once()

    def test_missing_audio_key(self):
        failed = subprocess.CompletedProcess([], 1, '', 'br-connection-key-missing')
        with patch.object(subprocess, 'run', return_value=failed) as command:
            with self.assertRaisesRegex(RuntimeError, 'Forget the Pi'):
                bt.request_audio_profile('phone')
            self.assertIn('0000110a-0000-1000-8000-00805f9b34fb', command.call_args.args[0])

    def test_stale_loop_reused_id_and_new_source(self):
        source = vi.VirtualInput(None, 48000, 512)
        name = 'bluez_input.phone.0'
        rows = [dict(name=name, index=1, properties={'factory.name':'api.bluez5.a2dp.source'}),
                dict(name=name+'.monitor', properties={'api.bluez5.profile':'a2dp-source'}),
                dict(name='bluez_input.headset', properties={'api.bluez5.profile':'headset-head-unit'})]
        modules = {}
        def invoke(*args):
            if args[0] == '-f':
                return json.dumps(rows if args[-1]=='sources' else [])
            if args[0] == 'list':
                return '\n'.join(modules.values())
            if args[0] == 'load-module':
                self.assertIn('sink_dont_move=true', args)
                self.assertIn('source_dont_move=true', args)
                key = str(len(modules)+1)
                modules[key] = key+' '+' '.join(args[1:])
                return key
            if args[0] == 'unload-module':
                modules.pop(args[1])
        with patch.object(vi, 'pactl', side_effect=invoke):
            self.assertEqual(list(vi.bluetooth_sources()), [name])
            source.route_bluetooth()
            source.route_bluetooth()
            self.assertEqual(len(modules),1)
            modules['1'] = '1 module-loopback source=unrelated sink=other'
            source.route_bluetooth()
            self.assertEqual(source.loop, ('2',name))
            rows[0]['index'] = 5
            source.route_bluetooth()
            self.assertEqual(source.source_serial,5)
            source.close()
            self.assertEqual(list(modules), ['1'])

    def test_legacy_mute_only_our_sink(self):
        source = vi.VirtualInput(None,48000,512)
        source.sink_id = '4'
        source.legacy = True
        rows = [dict(index=i, sink=sink, properties={'node.name':name}) for i,sink,name in
                [(1,4,'bluez_input.phone'), (2,4,'music'), (3,5,'bluez_input.other')]]
        with patch.object(vi, 'pactl', return_value=json.dumps(rows)) as ctl:
            source.silence_legacy()
            self.assertEqual(ctl.call_args_list[1:], [call('set-sink-input-mute','1','1')])
