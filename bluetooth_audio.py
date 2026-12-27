"""Manage the receiver outside Sampi's audio process, as the login user."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import threading

UUID = '0000110b-0000-1000-8000-00805f9b34fb'
SERVICES = ('pipewire.socket', 'pipewire-pulse.socket', 'wireplumber.service')
RULE = '''# Managed by Sampi. Incoming A2DP is capture-only, including before login to Sampi.
monitor.bluez.rules = [
  {
    matches = [
      { factory.name = "api.bluez5.a2dp.source" api.bluez5.profile = "a2dp-source" }
      { api.bluez5.profile = "a2dp-source" node.name = "~bluez_input.*" }
    ]
    actions = {
      update-props = {
        bluez5.media-source-role = "input"
        node.autoconnect = false
      }
    }
  }
]
'''


def policy():
    base = Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')
    return base/'wireplumber/wireplumber.conf.d/90-sampi-a2dp.conf'


def query(*args):
    if args[0] == 'bluetoothctl':
        import bluetooth_adapter as bt
        wanted = bt.selected()
        if wanted:
            return bt.command(wanted, *args[1:])
    result = subprocess.run(args, capture_output=True, text=True, errors='replace',
                            timeout=6, env=dict(os.environ, LC_ALL='C'))
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or ' '.join(args)+' failed')
    return result.stdout.strip()


def check_conflicts():
    units = query('systemctl', 'list-units', '--state=active,activating', '--no-legend',
                  '--no-pager', 'bluealsa.service', 'bluealsa-aplay.service')
    if units:
        raise RuntimeError('Conflicting Bluetooth service. Check bluealsa and bluealsa-aplay.')
    for name in ('bluealsa', 'bluealsa-aplay'):
        result = subprocess.run(['pgrep', '-x', name], capture_output=True, timeout=5)
        if result.returncode != 1:
            raise RuntimeError(f'Check for a running {name} process before setup.')


def write_rule(path):
    if path.is_symlink():
        raise RuntimeError(f'Refusing to replace symlink {path}')
    if path.exists():
        if path.read_text() == RULE:
            return False
        if not path.read_text().startswith('# Managed by Sampi.'):
            raise RuntimeError(f'Existing custom file at {path}. Review it before setup.')
        backup = path.with_suffix(f'.backup-{time.time_ns()}')
        shutil.copy2(path, backup)
        print('Previous rule backed up to', backup)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as f:
        f.write(RULE)
    os.replace(f.name, path)
    return True


def setup():
    check_conflicts()
    version = query('wireplumber', '--version')
    if not re.search(r'\b0\.5\.\d+', version):
        raise RuntimeError('Receiver policy requires WirePlumber 0.5.x. Check wireplumber --version.')
    query('systemctl', '--user', 'show', '-p', 'Version')
    changed = write_rule(policy())
    query('systemctl', '--user', 'enable', '--now', *SERVICES)
    if changed:
        query('systemctl', '--user', 'restart', 'wireplumber.service')
    query('systemctl', '--user', 'start', 'pipewire.service', 'pipewire-pulse.service')
    if 'pipewire' not in query('pactl', 'info').lower():
        raise RuntimeError('pactl is not connected to PipeWire-Pulse.')
    print('Receiver policy installed for this user. Reconnect your phone and check sampi-a2dp status.')


def status():
    import virtual_input as vi
    ok = True
    def inspect(*args):
        nonlocal ok
        try:
            return query(*args)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print(args[0], exc)
            ok = False
            return ''
    path = policy()
    installed = path.is_file() and path.read_text() == RULE
    print('Capture-only rule on disk', 'present' if installed else 'missing or changed')
    print(inspect('wireplumber', '--version'))
    for unit in ('pipewire', 'pipewire-pulse', 'wireplumber'):
        print(unit, inspect('systemctl', '--user', 'is-active', unit))
    try:
        check_conflicts()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(exc)
        ok = False
    info = inspect('pactl', 'info')
    print(next((s for s in info.splitlines() if s.startswith('Server Name:')), 'No audio server'))
    controller = inspect('bluetoothctl', 'show')
    for line in controller.splitlines():
        if line.strip().startswith(('Powered:', 'Alias:', 'Discoverable:', 'Pairable:')):
            print(line.strip())
    advertised = UUID in controller.lower()
    print('A2DP Audio Sink', 'advertised' if advertised else 'MISSING')
    for kind in ('Paired', 'Connected'):
        print(kind, inspect('bluetoothctl', 'devices', kind) or 'none listed')
    sinks = vi.devices('sinks')
    print('Sampi-Input', 'online' if vi.SINK in sinks else 'absent (normal when stopped)')
    sources = vi.bluetooth_sources()
    print('A2DP capture sources', len(sources))
    streams = vi.applications(bluetooth_only=True)
    if streams:
        print('WARNING Bluetooth playback stream detected. Outside playback possible. Disconnect and check policy.')
        ok = False
    for line in vi.pactl('list', 'short', 'modules').splitlines():
        if 'module-loopback' in line and 'sink='+vi.SINK in line:
            print(line)
    if not sources:
        print('Start phone playback and repeat to verify capture mode.')
    return ok and advertised and installed and 'pipewire' in info.lower()


@contextmanager
def phone_agent():
    """Keep BlueZ's interactive agent registered throughout phone pairing."""
    master, slave = pty.openpty()
    try:
        proc = subprocess.Popen(['bluetoothctl', '--agent', 'NoInputNoOutput'],
                                stdin=slave, stdout=slave, stderr=slave,
                                env=dict(os.environ, LC_ALL='C'))
        try:
            def wait_for(marker):
                deadline = time.monotonic() + 8
                output = b''
                while time.monotonic() < deadline and proc.poll() is None:
                    if select.select([master], [], [], .25)[0]:
                        output = (output + os.read(master, 4096))[-8192:]
                        if marker in output:
                            return
                raise RuntimeError('Bluetooth pairing agent did not become ready.')
            wait_for(b'Agent registered')
            os.write(master, b'default-agent\n')
            wait_for(b'Default agent request successful')
            yield proc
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


def paired_devices():
    rows = query('bluetoothctl', 'devices', 'Paired').splitlines()
    devices = {}
    for row in rows:
        match = re.fullmatch(r'Device ((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})(?: (.*))?', row)
        if match:
            devices[match[1]] = match[2] or 'Unnamed device'
    return devices


def pair(alias):
    if not sys.stdin.isatty():
        raise RuntimeError('Pairing requires an interactive terminal.')
    def stop(*args):
        raise KeyboardInterrupt
    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        _pair(alias)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _pair(alias, ui=None):
    from bluetooth_power import require_enabled
    require_enabled()
    query('bluetoothctl', 'power', 'on')
    info = query('bluetoothctl', 'show')
    if UUID not in info.lower():
        raise RuntimeError('Audio Sink is missing. Run sampi-a2dp status first.')
    if alias:
        if not alias.isprintable() or alias.startswith('-'):
            raise ValueError('Choose a printable receiver name.')
        query('bluetoothctl', 'system-alias', alias)
    known = set(paired_devices())
    if ui and ui.cancel.is_set():
        return
    with phone_agent() as agent:
        try:
            if ui and ui.cancel.is_set():
                return
            query('bluetoothctl', 'pairable', 'on')
            query('bluetoothctl', 'discoverable', 'on')
            if ui:
                match = re.search(r'Alias: (.+)', info)
                ui.screen = ('Select on phone', match[1] if match else 'This Pi')
            else:
                print('Select this receiver in your phone’s Bluetooth settings. Ctrl+C cancels.', flush=True)
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                if agent.poll() is not None:
                    raise RuntimeError('Bluetooth pairing agent stopped.')
                devices = paired_devices()
                new = devices.keys() - known
                if new:
                    break
                if ui:
                    if ui.cancel.wait(1):
                        return
                else:
                    time.sleep(1)
            else:
                raise RuntimeError('No new device paired within three minutes.')
        finally:
            try:
                query('bluetoothctl', 'discoverable', 'off')
            finally:
                query('bluetoothctl', 'pairable', 'off')
        for address in sorted(new):
            name = devices[address]
            if ui:
                if ui.cancel.is_set():
                    return
                ui.screen = ('Trust for reconnect?', name, address, 'Y trust   N skip')
                if not ui.answer.wait(60) or ui.cancel.is_set():
                    return
                trust = ui.trust
                ui.screen = ('Finishing...',)
                ui.answer.clear()
            else:
                trust = input(f'Trust {name} ({address}) for reconnection? [y/N] ').lower() == 'y'
            if trust:
                query('bluetoothctl', 'trust', address)
                if not ui:
                    print('Trusted', name)
        if ui:
            ui.screen = ('Paired', 'Select Bluetooth input to record')


class PairSession(threading.Thread):
    """Run BlueZ off the UI thread. Only the UI reads terminal keys."""
    def __init__(self):
        super().__init__(daemon=False)
        self.cancel = threading.Event()
        self.answer = threading.Event()
        self.screen = ('Starting receiver...',)

    def stop(self):
        self.cancel.set()
        self.answer.set()

    def run(self):
        try:
            _pair(None, self)
            if self.cancel.is_set():
                self.screen = ('Pairing closed',)
            elif self.screen[0] == 'Trust for reconnect?':
                self.screen = ('Trust prompt expired',)
        except Exception as exc:
            self.screen = ('Pairing error', str(exc))


def request_audio_profile(address):
    # A BLE connection can exist even when the Classic audio bond has failed.
    import bluetooth_adapter as bt
    wanted = bt.selected()
    args = ('--timeout', '20', 'connect', address, '0000110a-0000-1000-8000-00805f9b34fb')
    if wanted:
        try:
            bt.command(wanted, *args, seconds=25)
            return
        except RuntimeError as exc:
            output, failed = str(exc), True
    else:
        result = subprocess.run(['bluetoothctl', *args], capture_output=True, text=True, timeout=25)
        output, failed = result.stdout + result.stderr, result.returncode
    if 'br-connection-key-missing' in output:
        raise RuntimeError('Audio pairing key missing. Forget the Pi on the phone or tablet, '
                           'forget this device in Bluetooth > Devices, then use Pair phone.')
    if failed or 'Failed to connect' in output:
        raise RuntimeError(output.strip() or 'Audio connection failed.')


def reconnect_path():
    return policy().parents[2] / 'sampi' / 'audio-peer'


def reconnect_audio():
    path = reconnect_path()
    if not path.exists():
        return 'Waiting for Bluetooth playback'
    address = path.read_text().strip()
    if not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', address):
        raise ValueError('Invalid saved Bluetooth address')
    state = query('bluetoothctl', 'info', address)
    if 'Trusted: yes' not in state or 'Paired: yes' not in state:
        return 'Pair and trust the saved device in sampi-config'
    if 'Connected: yes' in state and 'ServicesResolved: yes' in state:
        return 'Connected. Start audio playback'
    request_audio_profile(address)
    return 'Connected. Start audio playback'


def connect_audio(address):
    from bluetooth_power import require_enabled
    require_enabled()
    state = query('bluetoothctl', 'info', address)
    if re.search(r'^\s*Paired: yes$', state, re.M) and re.search(r'^\s*Trusted: no$', state, re.M):
        if input(f'Trust paired device {address} for audio reconnection? [y/N] ').strip().lower() != 'y':
            return False
        query('bluetoothctl', 'trust', address)
    request_audio_profile(address)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', nargs='?', default='status',
                        choices=('status','setup','pair','connect','disconnect','remove','preflight'))
    parser.add_argument('device', nargs='?', help='optional receiver name for pair, address for device actions')
    args = parser.parse_args()
    if args.action == 'status':
        return 0 if status() else 1
    if args.action == 'setup':
        setup()
    elif args.action == 'preflight':
        check_conflicts()
    elif args.action == 'pair':
        pair(args.device)
    else:
        if not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', args.device or ''):
            parser.error('Specify one Bluetooth device address from status.')
        if args.action == 'connect':
            return 0 if connect_audio(args.device) else 1
        if args.action == 'remove' and input(f'Forget {args.device}? Type yes to confirm ') != 'yes':
            return 1
        from ble_picker import ctl
        ctl(args.action, args.device, seconds=30)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit('Receiver task interrupted.')
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, EOFError) as exc:
        sys.exit(f'Receiver error: {exc}')
