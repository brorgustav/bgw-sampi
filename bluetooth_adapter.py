"""Scope BlueZ management to a saved adapter address, even after HCI renumbering."""
from contextlib import contextmanager
import json
import os
import pty
import re
import select
import subprocess
import sys
import time

import audio_settings

ADAPTER = 'org.bluez.Adapter1'
DEVICE = 'org.bluez.Device1'
BATTERY = 'org.bluez.Battery1'
MAC = re.compile(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}')


def selected():
    try:
        address = json.loads(audio_settings.read('defaults.json', '{}')).get('bluetooth_adapter', '')
    except (ValueError, AttributeError) as exc:
        raise RuntimeError('Cannot read the Bluetooth adapter setting') from exc
    if not isinstance(address, str) or (address and not MAC.fullmatch(address)):
        raise RuntimeError('Invalid Bluetooth adapter address')
    return address.upper()


def text(value):
    return ''.join(ch for ch in str(value) if ch.isprintable())


def address(props):
    return str(props.get('Address', '')).upper()


def adapters(objects):
    return {address(obj[ADAPTER]): (str(path), obj[ADAPTER]) for path, obj in objects.items()
            if ADAPTER in obj and MAC.fullmatch(address(obj[ADAPTER]))}


def radio(objects, wanted):
    rows = adapters(objects)
    if not rows:
        raise RuntimeError('No Bluetooth adapter found')
    if not wanted:
        return next(iter(rows.values()))
    if wanted.upper() not in rows:
        raise RuntimeError('Adapter ' + wanted + ' missing. Reconnect it or select Auto.')
    return rows[wanted.upper()]


def devices(objects, path):
    return {address(obj[DEVICE]): (str(key), obj[DEVICE]) for key, obj in objects.items()
            if DEVICE in obj and obj[DEVICE].get('Adapter') == path and MAC.fullmatch(address(obj[DEVICE]))}


@contextmanager
def bluez():
    try:
        import dbus
    except ImportError as exc:
        raise RuntimeError('Bluetooth adapter tools require python3-dbus. Run setup-pi.sh.') from exc
    try:
        bus = dbus.SystemBus(private=True)
        try:
            def interface(path, kind):
                return dbus.Interface(bus.get_object('org.bluez', path, introspect=False), kind)

            def snapshot():
                return interface('/', 'org.freedesktop.DBus.ObjectManager').GetManagedObjects(timeout=4)

            yield dbus, interface, snapshot
        finally:
            bus.close()
    except dbus.DBusException as exc:
        raise RuntimeError('Bluetooth: ' + str(exc)) from exc


def inventory():
    with bluez() as (_, _interface, snapshot):
        return snapshot()


def hci():
    wanted = selected()
    if not wanted:
        return 'hci0'  # Existing gatttool bridge default.
    path, _ = radio(inventory(), wanted)
    return path.rsplit('/', 1)[-1]


def routing_filter():
    """Only claim PipeWire nodes known to belong to the requested radio."""
    wanted = selected()
    if not wanted:
        return lambda props, name: True
    objects = inventory()
    path, _ = radio(objects, wanted)
    here, other = set(), set()
    for key, obj in objects.items():
        remote = obj.get(DEVICE, {})
        if remote.get('Connected'):
            (here if remote.get('Adapter') == path else other).add(address(remote))
    unambiguous = here - other

    def matches(props, name):
        for key in ('api.bluez5.path', 'device.path', 'object.path'):
            obj = str(props.get(key, ''))
            if '/org/bluez/hci' in obj:
                return path + '/' in obj
        names = ' '.join((str(props.get('api.bluez5.address', '')), str(name))).upper().replace('_', ':')
        return any(addr in names for addr in unambiguous if addr)
    return matches


def _properties(props, battery=None):
    rows = []
    for key in ('Name', 'Alias', 'Powered', 'Discoverable', 'Pairable', 'Paired', 'Trusted',
                'Connected', 'ServicesResolved', 'RSSI', 'Icon'):
        if key in props:
            value = props[key]
            if key not in ('Name','Alias','RSSI','Icon'):
                value = 'yes' if value else 'no'
            rows.append(f'{key}: {text(value)}')
    if battery is not None:
        rows.append(f'Battery Percentage: {battery}%')
    rows.extend('UUID: ' + text(uuid) for uuid in props.get('UUIDs', ()))
    return '\n'.join(rows)


def command(wanted, *args, seconds=6):
    """The subset of bluetoothctl used by Sampi. Never fall back to another radio."""
    if not MAC.fullmatch(wanted):
        raise RuntimeError('Invalid Bluetooth adapter')
    while args and args[0] in ('--agent', '--timeout'):
        if args[0] == '--timeout':
            seconds = min(seconds, int(args[1]))
        args = args[2:]
    action, *rest = args
    with bluez() as (dbus, interface, snapshot):
        objects = snapshot()
        path, adapter = radio(objects, wanted)
        peers = devices(objects, path)
        local = interface(path, ADAPTER)
        if action == 'show':
            return f'Controller {wanted}\n' + _properties(adapter)
        if action == 'scan':
            kind = 'le' if rest and rest[0] == 'le' else 'auto'
            local.SetDiscoveryFilter(dbus.Dictionary({'Transport': kind}, signature='sv'), timeout=4)
            local.StartDiscovery(timeout=4)
            try:
                time.sleep(seconds)
                peers = {a: v for a, v in devices(snapshot(), path).items() if 'RSSI' in v[1]}
            finally:
                local.StopDiscovery(timeout=4)
            rest = []
        if action in ('devices', 'scan'):
            return '\n'.join('Device ' + mac + ' ' + text(p.get('Alias') or p.get('Name') or mac)
                             for mac, (_, p) in peers.items() if not rest or p.get(rest[0]))
        keys = {'power':'Powered','discoverable':'Discoverable','pairable':'Pairable','system-alias':'Alias'}
        if action in keys:
            value = dbus.String(rest[0]) if action == 'system-alias' else dbus.Boolean(rest[0]=='on')
            interface(path, 'org.freedesktop.DBus.Properties').Set(ADAPTER, keys[action], value, signature='ssv', timeout=seconds)
            return ''
        mac = rest[0].upper() if rest else ''
        if mac not in peers:
            raise RuntimeError('Device not found on adapter ' + wanted)
        obj, props = peers[mac]
        remote = interface(obj, DEVICE)
        if action == 'info':
            return _properties(props, objects[obj].get(BATTERY, {}).get('Percentage'))
        if action == 'pair':
            return pair(wanted, mac, seconds)
        if action == 'remove':
            local.RemoveDevice(dbus.ObjectPath(obj), timeout=seconds)
        elif action in ('trust','untrust'):
            interface(obj, 'org.freedesktop.DBus.Properties').Set(
                DEVICE, 'Trusted', dbus.Boolean(action=='trust'), signature='ssv', timeout=seconds)
        elif action == 'connect' and len(rest) > 1:
            remote.ConnectProfile(rest[1], timeout=seconds)
        elif action == 'connect':
            remote.Connect(timeout=seconds)
        elif action == 'disconnect':
            remote.Disconnect(timeout=seconds)
        else:
            raise RuntimeError('Unsupported Bluetooth operation ' + action)
        return ''


def pair(wanted, mac, seconds):
    """Keep the passkey agent, verified adapter and pair command in one session."""
    if not MAC.fullmatch(wanted) or not MAC.fullmatch(mac):
        raise ValueError('Invalid Bluetooth address')
    from ble_picker import ANSI
    master, slave = pty.openpty()
    try:
        proc = subprocess.Popen(['bluetoothctl', '--agent', 'KeyboardDisplay'],
                                stdin=slave, stdout=slave, stderr=slave, env=dict(os.environ, LC_ALL='C'))
        try:
            def until(pattern, timeout, relay=False):
                deadline = time.monotonic() + timeout
                output = ''
                inputs = [master]
                if relay and sys.stdin.isatty():
                    inputs.append(sys.stdin.fileno())
                while proc.poll() is None and time.monotonic() < deadline:
                    for fd in select.select(inputs, [], [], .2)[0]:
                        data = os.read(fd, 4096)
                        if not data:
                            raise RuntimeError('Bluetooth pairing session ended')
                        if fd != master:
                            os.write(master, data)
                            continue
                        value = data.decode(errors='replace')
                        if relay:
                            print(value, end='', flush=True)
                        output = (output + value)[-8192:]
                        hit = re.search(pattern, ANSI.sub('', output), re.I)
                        if hit:
                            return hit[0]
                raise RuntimeError('Timed out waiting for Bluetooth pairing')

            until('Agent registered', 6)
            os.write(master, f'select {wanted}\nshow\n'.encode())
            current = until(r'Controller ' + MAC.pattern + r'(?=[ \r\n])', 6)
            if current.split()[-1].upper() != wanted.upper():
                raise RuntimeError('Could not select the Bluetooth adapter')
            os.write(master, f'pair {mac}\n'.encode())
            return until(r'Pairing successful|Failed to pair[^\r\n]*|Device .* not available', seconds, True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    finally:
        os.close(slave)
        os.close(master)
