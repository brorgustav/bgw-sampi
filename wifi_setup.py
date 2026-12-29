"""NetworkManager Wi-Fi client. Only run device operations on a setup worker."""
from contextlib import contextmanager
from dataclasses import dataclass, replace
import string
import time
import uuid

NM = 'org.freedesktop.NetworkManager'
ROOT = '/org/freedesktop/NetworkManager'
DEVICE, RADIO = NM+'.Device', NM+'.Device.Wireless'
AP, ACTIVE = NM+'.AccessPoint', NM+'.Connection.Active'
SETTINGS, PROFILE = NM+'.Settings', NM+'.Settings.Connection'
PROPS = 'org.freedesktop.DBus.Properties'
WIFI = '802-11-wireless'
SEC = WIFI+'-security'
SECURITY = {'wpa-psk': 'WPA', 'sae': 'WPA3', 'open': 'Open', 'owe': 'Enhanced open',
            'other': 'Saved profile required'}
HIDDEN = ('wpa-psk', 'sae', 'open')
SWITCH_WARNING = 'Switching Wi-Fi can disconnect SSH.'
AUTH_ERROR = 'Connection failed. Check signal, password and NetworkManager permissions.'


def label(value):
    """Keep control characters and bidi overrides out of terminal and LCD rows."""
    return ''.join(c if c.isprintable() else '?' for c in value) or '(unnamed)'


@dataclass(frozen=True)
class Adapter:
    name: str
    path: str
    connected: str = ''
    active_uuid: str = ''
    enabled: bool = True

    @property
    def status(self):
        return (self.connected or 'Disconnected') if self.enabled else 'Wi-Fi off'


@dataclass(frozen=True)
class Network:
    ssid: bytes
    security: str
    profile: str = ''
    name: str = ''
    point: str = '/'
    strength: int = 0

    @property
    def title(self):
        return label(self.name or self.ssid.decode('utf-8', 'replace'))

    @property
    def description(self):
        info = 'Saved' if self.profile else SECURITY[self.security]
        if self.point != '/':
            info = f'{self.strength}% {info}'
        return f'{self.title}  {info}'

    @property
    def needs_password(self):
        return not self.profile and self.security in ('sae', 'wpa-psk')

    def validate(self, password=''):
        if self.profile:
            return
        if not 1 <= len(self.ssid) <= 32:
            raise ValueError('Enter a Wi-Fi name of 1 to 32 bytes.')
        if self.security == 'other':
            raise ValueError('Set up this network in NetworkManager, then choose Saved networks.')
        if self.needs_password:
            if not password or any(not c.isprintable() for c in password):
                raise ValueError('Enter a Wi-Fi password.')
            if self.security == 'wpa-psk' and not (
                    8 <= len(password.encode()) <= 63 or
                    len(password) == 64 and all(c in string.hexdigits for c in password)):
                raise ValueError('Use 8 to 63 bytes or a 64-digit hexadecimal key.')


def hidden(name, security):
    if security not in HIDDEN or not 1 <= len(name.encode()) <= 32:
        raise ValueError('Enter a Wi-Fi name of 1 to 32 bytes.')
    return Network(name.encode(), security)


def point_security(data):
    # NM80211ApSecurityFlags and NM80211ApFlags, including mixed WPA2/WPA3.
    flags = data['WpaFlags'] | data['RsnFlags']
    if flags & 0x100:
        return 'wpa-psk'
    if flags & 0x400:
        return 'sae'
    if flags & 0x800:
        return 'owe'
    if flags or data['Flags'] & 1:
        return 'other'
    return 'open'


def available(points, profiles):
    """One entry per SSID and protection type. Never reuse a PSK for an open AP."""
    strongest = {}
    for path, data in points:
        ssid = bytes(data['Ssid'])
        if not ssid or not any(ssid) or data['Mode'] != 2:  # Infrastructure only
            continue
        key = ssid, point_security(data)
        ap = Network(*key, point=path, strength=int(data['Strength']))
        if key not in strongest or strongest[key].strength < ap.strength:
            strongest[key] = ap
    for key, ap in strongest.items():
        matches = [p for p in profiles if (p.ssid, p.security) == key]
        if len(matches) == 1:
            strongest[key] = replace(ap, profile=matches[0].profile)
        elif matches:
            strongest[key] = replace(ap, security='other')
    return sorted(strongest.values(), key=lambda ap: (-ap.strength, ap.title.casefold()))


def error_text(exc):
    name = exc.get_dbus_name() or ''
    if name.endswith(('AccessDenied', 'PermissionDenied', 'NotAuthorized')):
        return 'NetworkManager denied access. Check this user’s network permissions.'
    if name.endswith(('ServiceUnknown', 'NameHasNoOwner')):
        return 'NetworkManager is not running. Check the Pi network service.'
    if name.endswith(('NoReply', 'Timeout')):
        return 'NetworkManager timed out. Check Wi-Fi status before retrying.'
    return 'NetworkManager could not complete this action. Refresh and retry.'


@contextmanager
def manager():
    try:
        import dbus
    except ImportError:
        raise RuntimeError('Wi-Fi needs NetworkManager and python3-dbus on the Pi.') from None
    try:
        bus = dbus.SystemBus(private=True)
        try:
            yield Client(dbus, bus)
        finally:
            bus.close()
    except dbus.DBusException as exc:
        # Never pass a request, credentials or raw bus error through to the UI.
        raise RuntimeError(error_text(exc)) from None


class Client:
    def __init__(self, dbus, bus):
        self.dbus, self.bus = dbus, bus
        self.nm = self.interface(ROOT, NM)
        self.settings = self.interface(ROOT+'/Settings', SETTINGS)

    def interface(self, path, kind):
        return self.dbus.Interface(self.bus.get_object(NM, path, introspect=False), kind)

    def get(self, path, kind, key):
        return self.interface(path, PROPS).Get(kind, key, timeout=4)

    def adapters(self):
        enabled = self.get(ROOT, NM, 'WirelessEnabled')
        result = []
        for path in self.nm.GetDevices(timeout=4):
            if self.get(path, DEVICE, 'DeviceType') != 2 or not self.get(path, DEVICE, 'Managed'):
                continue
            name = self.get(path, DEVICE, 'Interface')
            active = self.get(path, DEVICE, 'ActiveConnection')
            adapter = Adapter(str(name), str(path), enabled=bool(enabled))
            if active != '/' and self.get(active, ACTIVE, 'State') == 2:
                adapter = replace(adapter, connected=label(self.get(active, ACTIVE, 'Id')),
                                  active_uuid=str(self.get(active, ACTIVE, 'Uuid')))
            result.append(adapter)
        if not result:
            raise ValueError('No managed Wi-Fi adapter. Check the radio and NetworkManager.')
        return sorted(result, key=lambda a: (not a.connected, a.name))

    def saved(self, adapter):
        result = []
        for path in self.settings.ListConnections(timeout=4):
            try:
                fields = self.interface(path, PROFILE).GetSettings(timeout=4)
            except self.dbus.DBusException as exc:
                if not (exc.get_dbus_name() or '').endswith(('UnknownObject', 'PermissionDenied')):
                    raise
                continue  # Disappeared or belongs to a different user.
            conn = fields.get('connection', {})
            wifi = fields.get(WIFI, {})
            if (conn.get('type') != WIFI or not wifi.get('ssid') or
                    conn.get('interface-name', adapter.name) != adapter.name or
                    wifi.get('mode', 'infrastructure') != 'infrastructure'):
                continue
            security = fields[SEC].get('key-mgmt') if SEC in fields else 'open'
            result.append(Network(bytes(wifi['ssid']), security if security in SECURITY else 'other',
                                  str(conn['uuid']), str(conn['id'])))
        titles = [p.title for p in result]
        result = [replace(p, name=f'{p.title} ({p.profile[:8]})') if titles.count(p.title) > 1 else p
                  for p in result]
        return sorted(result, key=lambda n: (n.profile != adapter.active_uuid, n.title.casefold()))

    def scan(self, adapter):
        path = adapter.path
        last = self.get(path, RADIO, 'LastScan')
        try:
            self.interface(path, RADIO).RequestScan({}, signature='a{sv}', timeout=5)
        except self.dbus.DBusException as exc:
            # NetworkManager can rate-limit a second scan or have one in progress.
            if not (exc.get_dbus_name() or '').endswith('NotAllowed') or last < 0:
                raise
        else:
            deadline = time.monotonic() + 9
            while self.get(path, RADIO, 'LastScan') == last and time.monotonic() < deadline:
                time.sleep(.2)
        points = []
        for ap in self.get(path, RADIO, 'AccessPoints'):
            try:
                points.append((ap, self.interface(ap, PROPS).GetAll(AP, timeout=4)))
            except self.dbus.DBusException as exc:
                if not (exc.get_dbus_name() or '').endswith('UnknownObject'):
                    raise
        return available(points, self.saved(adapter))

    def profile_path(self, uid):
        return self.settings.GetConnectionByUuid(uid, timeout=4)

    def enable(self):
        if not self.get(ROOT, NM, 'WirelessHardwareEnabled'):
            raise ValueError('Wi-Fi is blocked by hardware. Check the radio and country settings.')
        self.interface(ROOT, PROPS).Set(NM, 'WirelessEnabled', True, signature='ssv', timeout=8)

    def activate(self, adapter, network, password):
        """Activate saved settings by UUID. Save a new profile only after activation."""
        network.validate(password)
        current = next((d for d in self.adapters() if d.path == adapter.path), None)
        if current != adapter:
            raise ValueError('Wi-Fi changed. Refresh before connecting.')
        if not current.enabled:
            raise ValueError('Enable Wi-Fi first.')
        if network.profile and network.profile == current.active_uuid:
            return 'Already connected to '+network.title
        if network.profile:
            profile = self.profile_path(network.profile)
            active = self.nm.ActivateConnection(profile, adapter.path, '/', signature='ooo', timeout=8)
        else:
            config = {'connection': {'type': WIFI, 'id': network.title, 'uuid': str(uuid.uuid4())},
                      WIFI: {'ssid': self.dbus.ByteArray(network.ssid), 'mode': 'infrastructure',
                             'hidden': network.point == '/'}}
            if network.security != 'open':
                config[SEC] = {'key-mgmt': network.security}
                if network.needs_password:
                    config[SEC]['psk'] = password
            profile, active, _ = self.nm.AddAndActivateConnection2(
                config, adapter.path, network.point, {'persist': 'volatile'},
                signature='a{sa{sv}}ooa{sv}', timeout=8)
        try:
            self.wait_for(active)
        except (ValueError, self.dbus.DBusException):
            self.recover(current, active)
            raise ValueError(AUTH_ERROR) from None
        if not network.profile:
            try:
                self.interface(profile, PROFILE).Save(timeout=8)
            except self.dbus.DBusException:
                return 'Connected for now. NetworkManager could not save this network.'
        return 'Connected to '+network.title

    def wait_for(self, active):
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            state = self.get(active, ACTIVE, 'State')
            if state == 2:
                return
            if state in (3, 4):
                break
            time.sleep(.25)
        raise ValueError(AUTH_ERROR)

    def recover(self, previous, active):
        """Only cancel our own failed attempt. Respect other network changes."""
        try:
            now = self.get(previous.path, DEVICE, 'ActiveConnection')
            if now == active:
                self.nm.DeactivateConnection(active, signature='o', timeout=5)
            if previous.active_uuid and now in ('/', active):
                old = self.profile_path(previous.active_uuid)
                self.nm.ActivateConnection(old, previous.path, '/', signature='ooo', timeout=5)
        except self.dbus.DBusException:
            raise ValueError('Connection failed. Check the previous Wi-Fi connection.') from None


def adapters(*, enable=False):
    with manager() as client:
        if enable:
            client.enable()
        return client.adapters()


def networks(adapter, *, scan):
    with manager() as client:
        return client.scan(adapter) if scan else client.saved(adapter)


def connect(adapter, network, password=''):
    with manager() as client:
        return client.activate(adapter, network, password)
