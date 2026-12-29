"""NetworkManager protocol tests. Never contact the machine's system bus."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch
import sys

import wifi_setup as w


class Fault(Exception):
    def get_dbus_name(self):
        return 'org.freedesktop.NetworkManager.PermissionDenied'


def access(ssid=b'Stage', *, flags=0x100, signal=80):
    return {'Ssid':ssid, 'WpaFlags':0, 'RsnFlags':flags, 'Flags':int(bool(flags)),
            'Strength':signal, 'Mode':2}


class NetworkManager(TestCase):
    def setUp(self):
        self.nm, self.settings, self.profile = Mock(), Mock(), Mock()
        self.nm.GetDevices.return_value = ('/lan','/wifi')
        self.nm.AddAndActivateConnection2.return_value = ('/new', '/join', {})
        self.nm.ActivateConnection.return_value = '/join'
        self.settings.GetConnectionByUuid.side_effect = lambda uid,**kw:'/profile/'+uid
        self.settings.ListConnections.return_value = ('/home','/wired','/ap','/usb')
        self.fields = {
            '/home': {'connection':{'type':w.WIFI,'id':'Home studio','uuid':'home'},
                      w.WIFI:{'ssid':b'Stage'}, w.SEC:{'key-mgmt':'wpa-psk'}},
            '/wired': {'connection':{'type':'802-3-ethernet'}},
            '/ap': {'connection':{'type':w.WIFI},w.WIFI:{'mode':'ap','ssid':b'AP'}},
            '/usb': {'connection':{'type':w.WIFI,'interface-name':'wlan1'}, w.WIFI:{'ssid':b'USB'}}}
        self.status = {
            w.ROOT:{'WirelessEnabled':True, 'WirelessHardwareEnabled':True},
            '/lan':{'DeviceType':1}, '/wifi':{'DeviceType':2,'Managed':True,
                    'ActiveConnection':'/active','Interface':'wlan0',
                    'AccessPoints':['/ap1','/ap2','/ap3']},
            '/active':{'Id':'Current','Uuid':'current','State':2},
            '/join':{'State':2},
            '/ap1':access(), '/ap2':access(signal=45), '/ap3':access(b'Guest',flags=0)}
        self.bus = Mock()
        self.bus.get_object.side_effect = lambda name,path,**kw:path
        self.props, self.radio = Mock(), Mock()
        self.dbus = NS(DBusException=Fault, Interface=self.interface, ByteArray=bytes,
                       SystemBus=Mock(return_value=self.bus))
        self.enterContext(patch.dict(sys.modules, dbus=self.dbus))
        self.enterContext(patch('wifi_setup.time.sleep'))
        self.adapter = w.adapters()[0]
        self.assertEqual(self.adapter, w.Adapter('wlan0','/wifi','Current','current'))
        self.personal = w.Network(b'Studio', 'wpa-psk', point='/studio')

    def interface(self, path, kind):
        if kind == w.NM:
            return self.nm
        if kind == w.SETTINGS:
            return self.settings
        if kind == w.PROPS:
            def get(iface, key, **kw):
                if key == 'LastScan':
                    return int(self.radio.RequestScan.called)
                return self.status[path][key]
            return NS(Get=get, Set=self.props.Set, GetAll=lambda iface, **kw:self.status[path])
        if kind == w.RADIO:
            return self.radio
        self.assertEqual(kind, w.PROFILE)
        if path == '/new':
            return self.profile
        return NS(GetSettings=lambda **kw:self.fields[path])

    def test_scan_deduplicates_and_reuses_uuid_without_requesting_saved_password(self):
        rows = w.networks(self.adapter, scan=True)
        self.radio.RequestScan.assert_called_once()
        self.assertEqual([r.title for r in rows],['Guest','Stage'])
        self.assertEqual(rows[1].strength,80)
        self.assertFalse(rows[1].needs_password)
        w.connect(self.adapter,rows[1])
        self.nm.ActivateConnection.assert_called_once_with('/profile/home','/wifi','/',
                                                           signature='ooo',timeout=8)
        self.nm.AddAndActivateConnection2.assert_not_called()
        self.profile.Save.assert_not_called()
        self.assertEqual(self.bus.close.call_count,3)

    def test_profile_names_and_no_scan_for_saved_networks(self):
        saved = w.networks(self.adapter,scan=False)
        self.assertEqual([s.title for s in saved], ['Home studio'])
        self.radio.RequestScan.assert_not_called()
        w.connect(self.adapter,saved[0])
        self.settings.GetConnectionByUuid.assert_called_once_with('home',timeout=4)

    def test_new_credentials_sent_only_in_private_request_then_saved(self):
        password = '  Long $:key! '
        self.assertEqual(w.connect(self.adapter,self.personal,password),'Connected to Studio')
        call = self.nm.AddAndActivateConnection2.call_args
        self.assertEqual(call.args[1:],('/wifi','/studio',{'persist':'volatile'}))
        self.assertEqual(call.kwargs['signature'],'a{sa{sv}}ooa{sv}')
        self.assertEqual(call.args[0][w.SEC],{'psk':password,'key-mgmt':'wpa-psk'})
        self.assertFalse(call.args[0][w.WIFI]['hidden'])
        self.profile.Save.assert_called_once()
        self.dbus.SystemBus.assert_called_with(private=True)

    def test_wrong_password_does_not_save_and_requests_previous_profile(self):
        self.status['/join']['State'] = 4
        def start(*args, **kw):
            self.status['/wifi']['ActiveConnection'] = '/'
            return '/new','/join',{}
        self.nm.AddAndActivateConnection2.side_effect = start
        with self.assertRaisesRegex(ValueError,'Connection failed'):
            w.connect(self.adapter,self.personal,'badSecret')
        self.profile.Save.assert_not_called()
        self.assertEqual(self.nm.ActivateConnection.call_args.args[0],'/profile/current')

    def test_timeout_removes_only_our_attempt_and_never_touches_unrelated_profile(self):
        for other in (False, True):
            with self.subTest(other=other):
                self.nm.reset_mock()
                self.status['/wifi']['ActiveConnection'] = '/active'
                def go(*args, **kw):
                    self.status['/wifi']['ActiveConnection'] = '/other' if other else '/join'
                    return '/new','/join',{}
                self.nm.AddAndActivateConnection2.side_effect = go
                with patch('wifi_setup.time.monotonic',side_effect=[0,40]), self.assertRaises(ValueError):
                    w.connect(self.adapter,self.personal,'password')
                self.assertEqual(self.nm.DeactivateConnection.called,not other)
                self.assertEqual(self.nm.ActivateConnection.called,not other)
                self.profile.Save.assert_not_called()

    def test_auth_failure_and_runtime_secrets_not_leaked(self):
        self.nm.AddAndActivateConnection2.side_effect = Fault('secret-text')
        with self.assertRaisesRegex(RuntimeError,'denied') as caught:
            w.connect(self.adapter,self.personal,'secret-text')
        self.assertNotIn('secret-text',str(caught.exception))
        self.bus.close.assert_called()

    def test_open_hidden_and_wpa3(self):
        w.connect(self.adapter,w.hidden(' Home  ','open'))
        profile = self.nm.AddAndActivateConnection2.call_args.args[0]
        self.assertNotIn(w.SEC,profile)
        self.assertTrue(profile[w.WIFI]['hidden'])
        self.assertEqual(profile[w.WIFI]['ssid'],b' Home  ')
        w.connect(self.adapter,w.hidden('Room','sae'),'key')
        self.assertEqual(self.nm.AddAndActivateConnection2.call_args.args[0][w.SEC]['key-mgmt'],'sae')

    def test_invalid_key_or_changed_adapter_never_started(self):
        for password in ('x', 'g'*64, 'newline\nkey'):
            with self.assertRaises(ValueError):
                w.connect(self.adapter,self.personal,password)
        self.personal.validate('f'*64)
        self.status['/wifi']['ActiveConnection'] = '/'
        with self.assertRaisesRegex(ValueError,'changed'):
            w.connect(self.adapter,self.personal,'sampletest')
        self.nm.AddAndActivateConnection2.assert_not_called()

    def test_security_matching_and_sanitized_names(self):
        points = [('/'+str(i),access(b'A\n\x1b',flags=flags)) for i,flags in enumerate(
            [0x100,0x500,0x400,0,0x800,0x200])]
        rows = w.available(points,[w.Network(b'A\n\x1b','wpa-psk','main')])
        self.assertEqual(len(rows),5)
        self.assertEqual([r.security for r in rows if r.profile],['wpa-psk'])
        self.assertTrue(all(r.title=='A??' for r in rows))
        with self.assertRaisesRegex(ValueError,'Saved networks'):
            next(r for r in rows if r.security=='other').validate()

    def test_radio_changes_only_on_request(self):
        self.status[w.ROOT]['WirelessEnabled'] = False
        self.assertFalse(w.adapters()[0].enabled)
        self.props.Set.assert_not_called()
        w.adapters(enable=True)
        self.props.Set.assert_called_once_with(w.NM,'WirelessEnabled',True,signature='ssv',timeout=8)

    def test_profile_save_failure_reports_temporary_connection(self):
        self.profile.Save.side_effect = Fault()
        self.assertIn('could not save',w.connect(self.adapter,self.personal,'sampletest'))
        self.nm.DeactivateConnection.assert_not_called()
