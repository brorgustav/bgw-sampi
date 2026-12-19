import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock

import numpy as np

from bank import Bank
import preferences
import sampler
from terminal_ui import Controls
import virtual_input as vi


class AppAudio(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 16)
        self.source = vi.VirtualInput(self.b, 48000, 16)

    def test_phone_route_and_silence(self):
        rows = [dict(index=5, sink=4, properties={'node.name': 'bluez_input.phone'}),
                dict(index=6, sink=4, properties={'node.name': 'music'})]
        self.source.module = '9'
        self.source.sink_id = '7'
        with patch.object(vi, 'pactl', return_value=json.dumps(rows)) as ctl:
            self.source.route_bluetooth()
            ctl.assert_called_with('move-sink-input', '5', vi.SINK)
            rows[0]['sink'] = 7
            ctl.return_value = json.dumps(rows)
            self.source.close()
            ctl.assert_any_call('set-sink-input-mute', '5', '1')
            self.assertFalse(any(c.args == ('move-sink-input', '5', '4') for c in ctl.call_args_list))
            self.assertNotIn('6', self.source.routes)

    def test_phone_source_disconnect_and_reconnect(self):
        phone = 'bluez_source.phone.a2dp_source'
        mic = dict(name='bluez_input.headset')
        sources = [mic, dict(name=phone)]
        def ctl(*args):
            if args[0] == '-f':
                return json.dumps(sources if args[-1] == 'sources' else [])
            if args[0] == 'list':
                return f'9 module-loopback source={phone} sink=sampi_input'
            return '9'
        with patch.object(vi, 'pactl', side_effect=ctl) as calls:
            self.source.route_bluetooth()
            self.source.route_bluetooth()
            self.assertEqual(self.source.loop, ('9', phone))
            self.assertEqual(sum(c.args[0]=='load-module' for c in calls.call_args_list), 1)
            sources.pop()
            self.source.route_bluetooth()
            calls.assert_called_with('unload-module', '9')
            self.assertIsNone(self.source.loop)
            sources.append(dict(name=phone))
            self.source.route_bluetooth()
            self.assertEqual(self.source.loop, ('9', phone))

    def test_select_stream_and_restore(self):
        rows = [
            dict(index=2, client=1, sink=4, properties={'application.process.id': str(os.getpid())}),
            dict(index=5, client=2, sink=4, properties={'application.name': 'Player'}),
        ]
        calls = []

        def ctl(*args):
            calls.append(args)
            if args[0] == '-f':
                return json.dumps(rows)
            if args[0] == 'move-sink-input':
                rows[1]['sink'] = 7 if args[-1] == vi.SINK else 4
                return ''
            return '10\tmodule-null-sink\tsink_name=sampi_input channels=2'

        with patch.object(vi, 'pactl', side_effect=ctl):
            self.source.module = '10'
            self.source.sink_id = '7'
            apps = vi.applications()
            self.assertEqual([a.name for a in apps], ['Player'])
            win = MagicMock()
            win.getch.side_effect = [ord('R'), 10, 27]
            with patch('sampler_menu.screen'):
                vi.choose(win, self.source)
            self.assertEqual(rows[1]['sink'], 7)
            with self.assertRaises(RuntimeError):
                self.source.move(apps[0])
            self.source.close()
            self.assertEqual(rows[1]['sink'], 4)
            self.assertEqual(calls[-1], ('unload-module', '10'))

    def test_never_take_over_existing_sink(self):
        with patch('virtual_input.shutil.which', return_value='parec'), patch(
                'virtual_input.pactl', return_value='2 sampi_input') as ctl:
            with self.assertRaisesRegex(RuntimeError, 'already exists'):
                self.source.__enter__()
            self.assertEqual(ctl.call_count, 1)

    def test_failed_recorder_cleans_up_own_module(self):
        with patch('virtual_input.shutil.which', return_value='parec'), patch(
                'virtual_input.pactl', side_effect=['', '11', '8 sampi_input', '9 sampi_input.monitor',
                    '11 module-null-sink sink_name=sampi_input', '']) as ctl, patch(
                'virtual_input.subprocess.Popen', side_effect=OSError('missing')):
            with self.assertRaises(OSError):
                self.source.__enter__()
            self.assertEqual(ctl.call_args.args, ('unload-module', '11'))

    def test_unrelated_module_preserved(self):
        self.source.module = '11'
        with patch('virtual_input.pactl', return_value='11 module-null-sink sink_name=other') as ctl:
            self.source.close()
            ctl.assert_called_once_with('list', 'short', 'modules')

    def test_capture_uses_bank_and_detects_eof(self):
        signal = np.arange(64, dtype=np.int16) * 123
        self.source.process = MagicMock(stdout=io.BytesIO(signal.tobytes()))
        self.b.record(5)
        self.source.read()
        self.b.release()
        self.b.play(5)
        out = np.empty(16, dtype=np.int16)
        self.b.render(out, 1)
        np.testing.assert_array_equal(out, signal[:16])
        with self.assertRaisesRegex(RuntimeError, 'stopped'):
            _ = self.source.active

    def test_real_pipe_from_test_player(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            script = root / 'parec'
            script.write_text("""#!/bin/sh
case "$*" in
    *--device=sampi_input.monitor*--channels=1*--rate=48000*) ;;
    *) exit 2 ;;
esac
cat "$TEST_SIGNAL"
exec sleep 10
""")
            script.chmod(0o755)
            signal = np.arange(80, dtype=np.int16) * 150
            pcm = root / 'signal'
            pcm.write_bytes(signal.tobytes())
            done = threading.Event()
            capture = self.b.capture

            def feed(data, channels):
                capture(data, channels)
                if self.b.lengths[0] == 80:
                    done.set()

            self.b.record()
            with patch.dict(os.environ, PATH=d+os.pathsep+os.environ['PATH'], TEST_SIGNAL=str(pcm)), \
                 patch.object(self.b, 'capture', side_effect=feed), patch(
                     'virtual_input.pactl', side_effect=['', '3', '4 sampi_input', '5 sampi_input.monitor',
                                                        '3 module-null-sink sink_name=sampi_input', '']):
                with self.source:
                    self.assertTrue(done.wait(3))
                    self.assertTrue(self.source.active)
                self.assertFalse(self.source.thread.is_alive())
                self.assertIsNotNone(self.source.process.poll())
            self.b.release()
            np.testing.assert_array_equal(self.b.audio[0, :80], signal)

    def test_sampler_bypasses_mic_and_honors_override(self):
        sd, ui = MagicMock(), MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .01
        with tempfile.TemporaryDirectory() as d, patch('pathlib.Path.home', return_value=Path(d)), \
             patch.dict('sys.modules', sounddevice=sd, terminal_ui=ui), \
             patch('preferences.load', return_value=dict(preferences.defaults(), virtual_input=True)), \
             patch('virtual_input.VirtualInput') as factory:
            argv = ['sampler.py', '--tui', '--no-midi']
            with patch('sys.argv', argv):
                sampler.main()
            sd.RawInputStream.assert_not_called()
            with patch('sys.argv', argv + ['--bluetooth-audio']):
                sampler.main()
            self.assertTrue(factory.call_args.kwargs['bluetooth'])
            self.assertIs(ui.run.call_args.kwargs['virtual'], factory.return_value.__enter__.return_value)
            sd.RawInputStream.return_value.__enter__.return_value.latency = .01
            with patch('sys.argv', argv + ['--no-virtual-input']):
                sampler.main()
            sd.RawInputStream.assert_called_once()
            self.assertIsNone(ui.run.call_args.kwargs['virtual'])

            saved = dict(preferences.defaults(), mixed_input=True, virtual_input=True)
            with patch('preferences.load', return_value=saved), patch('sys.argv', argv):
                sampler.main()
            self.assertEqual(sd.RawInputStream.call_count, 2)
            self.assertIsNotNone(ui.run.call_args.kwargs['virtual'])
            with patch('preferences.load', return_value=saved), patch('sys.argv', argv + ['--virtual-input']):
                sampler.main()
            self.assertEqual(sd.RawInputStream.call_count, 2)

    def test_open_app_menu(self):
        controls = Controls(self.b, MagicMock())
        self.assertIsNone(controls.press('o'))
        controls.virtual = self.source
        self.assertEqual(controls.press('O'), 'routes')
