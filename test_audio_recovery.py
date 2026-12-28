from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from audio_recovery import AudioStreams
from warning_monitor import WarningMonitor


class HostError(Exception):
    pass


def stream():
    obj = MagicMock()
    obj.__enter__.return_value = obj
    obj.active = True
    obj.latency = .005
    obj.cpu_load = .2
    return obj


class Recovery(unittest.TestCase):
    def setUp(self):
        self.monitor = WarningMonitor(48000, 256)
        self.audio = AudioStreams(SimpleNamespace(PortAudioError=HostError), self.monitor)
        self.addCleanup(self.audio.close)
        self.error = HostError('Error opening RawOutputStream', -9999, (0, -32, 'Broken pipe'))

    @patch('audio_recovery.time.sleep')
    def test_broken_pipe_fallback(self, sleep):
        out = stream()
        factory = MagicMock(side_effect=[self.error, self.error, out])
        self.assertIs(self.audio.start('output', factory, device=4, latency='low'), out)
        self.assertEqual([x.kwargs['latency'] for x in factory.call_args_list], ['low','low','high'])
        self.assertEqual(factory.call_args.kwargs['device'], 4)

    @patch('audio_recovery.time.sleep')
    def test_permanent_failure_bounded(self, sleep):
        factory = MagicMock(side_effect=self.error)
        with self.assertRaisesRegex(SystemExit, 'sampi --devices'):
            self.audio.start('output', factory)
        self.assertEqual(factory.call_count, 4)
        factory = MagicMock(side_effect=HostError('unsupported', -9994))
        with self.assertRaisesRegex(SystemExit, 'unsupported'):
            self.audio.start('output', factory)
        self.assertEqual(factory.call_count, 1)

    def test_refresh_cached_audio_only_when_idle(self):
        a = self.audio
        sd = a.sd
        sd._initialized = 1
        sd._initialize, sd._terminate = MagicMock(), MagicMock()
        out = stream()
        a.start('output',lambda:out)
        a.identities['output'] = ('USB', 0)
        a.specs['input'] = (MagicMock(),{})
        a.devices = 'old'
        with patch('audio_recovery.topology',return_value='new'):
            a.pending['input'] = MagicMock()
            a.refresh_devices(3)
            sd._terminate.assert_not_called()
            a.pending.clear()
            a.refresh_devices(5)
            out.close.assert_called_once()
            sd._terminate.assert_called_once()
            sd._initialize.assert_called_once()
            a.refresh_devices(7)
            sd._initialize.assert_called_once()

    def test_reconnect_only_failed_side(self):
        first, mic, replacement = stream(), stream(), stream()
        first.active = False
        first.close.side_effect = self.error
        factory = MagicMock(side_effect=[first, self.error, replacement])
        self.audio.start('input', lambda: mic)
        self.audio.start('output', factory)
        self.monitor.streams = [mic, first]
        self.audio.poll()
        self.assertEqual(self.monitor.reconnecting, 'output')
        self.assertEqual(self.monitor.streams, [mic, None])
        with self.assertRaises(HostError):
            self.audio.pending['output'].result(timeout=2)
        self.audio.poll()
        self.assertFalse(self.audio.pending)
        self.audio.retry['output'] = 0
        self.audio.poll()
        self.audio.pending['output'].result(timeout=2)
        self.audio.poll()
        self.assertEqual(self.monitor.streams, [mic, replacement])
        self.assertFalse(self.monitor.reconnecting)
        mic.close.assert_not_called()
        first.close.assert_called_once()

    def test_reindexed_usb_output_reports_the_reopened_card(self):
        import audio_status
        old, new = stream(), stream()
        old.device, new.device = 0, 1
        old.channels = new.channels = 2
        old.active = False
        sd, m = self.audio.sd, self.monitor
        devices = [dict(name='USB DAC (hw:1,0)', hostapi=0, max_output_channels=2)]
        sd.query_devices = lambda i=None: devices if i is None else devices[i]
        changed = []
        self.audio.output_changed = changed.append
        self.audio.start('output', MagicMock(side_effect=[old,new]), channels=2)
        m.attach(sd, None, old)
        m.automatic = {'output'}
        bank = SimpleNamespace(sample_rate=48000)
        audio_status.refresh(bank, m, save=False)
        devices[:] = [dict(name='HDMI', hostapi=0, max_output_channels=2),
                      dict(name='USB DAC (hw:5,0)', hostapi=0, max_output_channels=2)]
        self.audio.poll()
        self.audio.pending['output'].result(2)
        self.audio.poll()
        audio_status.refresh(bank, m, save=False)
        self.assertIs(m.streams[1], new)
        self.assertIn('Output: USB DAC (hw:5,0) (Auto)', audio_status.route(bank, m))
        self.assertEqual(self.audio.identities['output'], ('USB DAC (hw:5,0)',0))
        self.assertEqual(changed, ['USB DAC (hw:1,0)', None, 'USB DAC (hw:5,0)'])

    def test_start_fails_after_open(self):
        bad, good = stream(), stream()
        bad.__enter__.side_effect = self.error
        with patch('audio_recovery.time.sleep'):
            self.audio.start('input', MagicMock(side_effect=[bad, good]))
        bad.close.assert_called_once()

    def test_retired_callbacks_cannot_touch_bank(self):
        for side in ('input', 'output'):
            first, second = stream(), stream()
            factory = MagicMock(side_effect=[first, second])
            callback = MagicMock()
            self.audio.start(side, factory, callback=callback)
            stale = factory.call_args.kwargs['callback']
            first.active = False
            self.audio.poll()
            self.audio.pending[side].result(2)
            self.audio.poll()
            data = bytearray([1]*32)
            stale(data, 16, None, None)
            callback.assert_not_called()
            self.assertEqual(data, bytearray(32) if side == 'output' else bytearray([1]*32))
            factory.call_args.kwargs['callback'](data, 16, None, None)
            callback.assert_called_once()
        self.assertEqual(self.monitor.losses, [1,1])
        self.assertEqual(self.monitor.restored, [1,1])
        self.assertIn('input lost inactive', '\n'.join(self.monitor.report()))

    def test_callback_duration_uses_actual_frames(self):
        factory = MagicMock(return_value=stream())
        self.audio.start('input', factory, callback=lambda *args: None)
        callback = factory.call_args.kwargs['callback']
        with patch('audio_recovery.time.monotonic', side_effect=[1.,1.002,2.,2.004]):
            callback(bytes(96), 48, None, None)
            callback(bytes(512), 256, None, None)
        stats = self.monitor.stats[0]
        self.assertEqual(stats.callbacks, 2)
        self.assertEqual(stats.over_budget, 1)
        self.assertAlmostEqual(stats.longest, .004)
        self.monitor.reset()
        self.assertEqual(self.monitor.stats[0].callbacks, 0)

    def test_slow_open_gets_full_watchdog_interval(self):
        with patch('audio_recovery.time.monotonic', side_effect=[0, 5, 6]):
            self.audio.start('input', MagicMock(return_value=stream()), callback=MagicMock())
            self.audio.poll()
        self.assertFalse(self.audio.pending)

    def test_reconnect_requires_identity_host_and_channels(self):
        sd = self.audio.sd
        sd.query_devices = MagicMock(return_value={'name':'DAC (hw:1,0)', 'hostapi':1})
        factory = MagicMock(side_effect=[stream(), stream()])
        self.audio.start('output', factory, device=1, channels=2)
        match = dict(name='DAC (hw:5,0)', hostapi=1, max_output_channels=2)
        sd.query_devices.return_value = [dict(match, hostapi=2), dict(match, max_output_channels=1)]
        with self.assertRaises(OSError):
            self.audio._replace('output', None)
        sd.query_devices.return_value.extend([match, match])
        with self.assertRaises(OSError):
            self.audio._replace('output', None)
        sd.query_devices.return_value.pop()
        self.audio._replace('output', None)
        self.assertEqual(factory.call_args.kwargs['device'], 2)
        self.audio.identities.clear()
        with self.assertRaisesRegex(OSError, 'unknown'):
            self.audio._replace('output', None)
