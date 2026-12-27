import unittest
from unittest.mock import MagicMock, patch

import midimon


class MonitorTests(unittest.TestCase):
    def test_port_race_keeps_monitor_alive(self):
        backend = MagicMock()
        backend.get_input_names.side_effect = [['Keys'], ValueError('Invalid port'), [], ['Keys'], KeyboardInterrupt()]
        first, second = MagicMock(), MagicMock()
        first.close.side_effect = ValueError('Already gone')
        backend.open_input.side_effect = [first, second]
        with patch('midimon.time.monotonic', side_effect=[0, 3, 6, 9, 12]), \
             patch('midimon.Queue') as queue, patch('builtins.print'):
            queue.return_value.get.side_effect = midimon.Empty
            with self.assertRaises(KeyboardInterrupt):
                midimon.monitor(backend, None, False)
        self.assertEqual(backend.open_input.call_count, 2)
        first.close.assert_called_once()
        second.close.assert_called_once()
