import contextlib
import curses
from unittest import TestCase
from unittest.mock import Mock, patch

import ble_picker
import bluetooth_adapter as bt
import bluetooth_audio
import bluetooth_dashboard as dashboard
import preferences
import virtual_input

A, B = 'AA:22:33:44:55:66', 'BB:11:22:33:44:55'
PHONE, KEYS = '10:20:30:40:50:60', 'AB:0F:01:02:03:04'
H0, H2 = '/org/bluez/hci0', '/org/bluez/hci2'
P, K = H2+'/dev_phone', H0+'/dev_keys'


def inventory():
    return {
        H0: {bt.ADAPTER: dict(Address=A, Alias='Internal', Powered=True)},
        H2: {bt.ADAPTER: dict(Address=B, Alias='USB', Powered=True)},
        P: {bt.DEVICE: dict(Address=PHONE, Alias='Phone', Connected=True, Paired=True, Trusted=True,
                            Adapter=H2, RSSI=-60, UUIDs=['0000110a-test']), bt.BATTERY: {'Percentage':0}},
        K: {bt.DEVICE: dict(Address=KEYS, Alias='Pad', Paired=True, Connected=False,
                            Adapter=H0, UUIDs=[ble_picker.MIDI_UUID])}}


class AdapterTests(TestCase):
    def setUp(self):
        self.objects = inventory()
        self.api = Mock()
        self.dbus = Mock(Boolean=bool, ObjectPath=str)
        def interface(path, kind):
            return getattr(self.api, path + kind)
        self.interface = interface
        def bus():
            return contextlib.nullcontext((self.dbus, interface, lambda:self.objects))
        for p in (patch.object(bt,'bluez',bus), patch.object(bt,'selected',return_value=B)):
            p.start()
            self.addCleanup(p.stop)

    def test_strict_scope(self):
        self.assertIn('USB', bluetooth_audio.query('bluetoothctl', 'show'))
        self.assertEqual(bt.hci(), 'hci2')
        self.assertEqual(bluetooth_audio.paired_devices(), {PHONE:'Phone'})
        self.assertIn('Battery Percentage: 0%', ble_picker.ctl('info', PHONE))
        with self.assertRaisesRegex(RuntimeError,'not found'):
            ble_picker.ctl('remove', KEYS)
        self.assertFalse(self.api.mock_calls)
        ble_picker.ctl('trust', PHONE)
        self.interface(P, 'org.freedesktop.DBus.Properties').Set.assert_called_once_with(
            bt.DEVICE, 'Trusted', True, signature='ssv', timeout=6)
        ble_picker.ctl('power','on')
        self.interface(H2, 'org.freedesktop.DBus.Properties').Set.assert_called_once_with(
            bt.ADAPTER, 'Powered', True, signature='ssv', timeout=6)
        bluetooth_audio.request_audio_profile(PHONE)
        self.interface(P,bt.DEVICE).ConnectProfile.assert_called_once_with(
            '0000110a-0000-1000-8000-00805f9b34fb',timeout=20)
        ble_picker.ctl('remove', PHONE)
        self.interface(H2,bt.ADAPTER).RemoveDevice.assert_called_once_with(P,timeout=6)

    def test_unplug_no_default_fallback(self):
        del self.objects[H2]
        with patch('subprocess.run') as run:
            with self.assertRaisesRegex(RuntimeError,'missing'):
                bluetooth_audio.query('bluetoothctl','connect',PHONE)
            run.assert_not_called()
        self.assertFalse(self.api.mock_calls)
        with self.assertRaises(ValueError):
            preferences.validate(dict(preferences.defaults(), bluetooth_adapter='wrong'))

    def test_discovery_ends_even_on_cancel(self):
        with patch.object(bt.time, 'sleep', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                ble_picker.ctl('--timeout','8','scan','le',seconds=10)
        self.interface(H2,bt.ADAPTER).StopDiscovery.assert_called_once_with(timeout=4)

    def test_matching_pipewire_nodes_only(self):
        name = 'bluez_input.' + PHONE.replace(':','_')
        valid = bt.routing_filter()
        self.assertTrue(valid({}, name))
        self.assertFalse(valid({'api.bluez5.path':K}, name))
        self.assertFalse(valid({}, 'bluez_input.unknown'))
        self.objects[K][bt.DEVICE].update(Address=PHONE,Connected=True)
        self.assertFalse(bt.routing_filter()({},name))
        listing = '[{"index":1,"name":"bluez_input.x","properties":{"api.bluez5.path":"'+P+'","api.bluez5.profile":"a2dp-source"}},' \
                  '{"index":2,"name":"bluez_input.y","properties":{"api.bluez5.path":"'+K+'","api.bluez5.profile":"a2dp-source"}}]'
        with patch.object(virtual_input,'pactl',return_value=listing):
            self.assertEqual(virtual_input.bluetooth_sources(), {'bluez_input.x':1})

    def test_live_dashboard_and_offline(self):
        rows = dashboard.describe(self.objects,'')
        self.assertIn('+ Audio Phone 0%', rows)
        self.assertIn('- MIDI Pad', rows)
        self.assertNotIn('- MIDI Pad',dashboard.describe(self.objects,B))
        view = dashboard.Dashboard()
        with patch('bluetooth_power.enabled',return_value=False), patch.object(bt, 'inventory') as poll:
            view.refresh()
            self.assertEqual(view.read(), ('Bluetooth off',))
            poll.assert_not_called()
        with patch.object(dashboard, 'snapshot', side_effect=RuntimeError('gone')):
            view.refresh()
            self.assertIn('gone', view.read())

    def test_navigation_restores_timeout_and_handles_disconnect(self):
        win = Mock()
        win.getdelay.return_value = -1
        win.getch.side_effect = [curses.KEY_DOWN, -1, 27]
        with patch('sampler_menu.screen'), patch.object(dashboard.dashboard,'read',
                side_effect=[('a','b'), ('a',), ('off',)]):
            dashboard.show(win)
        win.timeout.assert_called_with(-1)
