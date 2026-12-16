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

    def test_start_fails_after_open(self):
        bad, good = stream(), stream()
        bad.__enter__.side_effect = self.error
        with patch('audio_recovery.time.sleep'):
            self.audio.start('input', MagicMock(side_effect=[bad, good]))
        bad.close.assert_called_once()
