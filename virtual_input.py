"""Receive a temporary PulseAudio / PipeWire-Pulse sink's monitor as mono PCM."""
from dataclasses import dataclass
import json
import os
import shutil
import subprocess
import sys
import threading
import time

SINK = 'sampi_input'
SOURCE = SINK + '.monitor'


def pactl(*args):
    try:
        result = subprocess.run(['pactl', *map(str, args)], capture_output=True,
                                text=True, errors='replace', timeout=4)
    except FileNotFoundError as exc:
        raise RuntimeError('Install pulseaudio-utils with bash setup-pi.sh') from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('Audio server timed out. Check pactl info.') from exc
    if result.returncode:
        reason = result.stderr.strip() or 'audio server unavailable'
        raise RuntimeError(f'{reason}. Check pactl info as the desktop user.')
    return result.stdout.strip()


def devices(kind):
    rows = (line.split() for line in pactl('list', 'short', kind).splitlines())
    return {row[1]: row[0] for row in rows if len(row) >= 2}


@dataclass(frozen=True)
class App:
    index: str
    client: str
    pid: str
    name: str
    output: str
    bluetooth: bool = False
    serial: str = ''
    muted: bool = False


def a2dp(props):
    profile = props.get('api.bluez5.profile')
    if profile:
        return profile in ('a2dp-source', 'a2dp_source')
    return props.get('factory.name') == 'api.bluez5.a2dp.source'


def bluetooth_sources():
    from bluetooth_adapter import routing_filter
    matches = routing_filter()
    sources = {}
    for row in json.loads(pactl('-f', 'json', 'list', 'sources')):
        props = row.get('properties') or {}
        name = row.get('name', '')
        if (name.startswith(('bluez_source.', 'bluez_input.')) and not name.endswith('.monitor')
                and (a2dp(props) or 'a2dp_source' in name or 'a2dp-source' in name) and matches(props, name)):
            sources[name] = props.get('object.serial', row.get('index'))
    return sources


def applications(bluetooth_only=False, *, all_radios=False):
    from bluetooth_adapter import routing_filter
    matches = routing_filter() if bluetooth_only and not all_radios else None
    rows = json.loads(pactl('-f', 'json', 'list', 'sink-inputs'))
    results = []
    for row in rows:
        props = row.get('properties') or {}
        bt = a2dp(props) or (not props.get('api.bluez5.profile') and
                             str(props.get('node.name', '')).startswith(('bluez_input.', 'bluez_source.')))
        if bluetooth_only and (not bt or (matches and not matches(props, props.get('node.name','')))):
            continue
        pid = str(props.get('application.process.id', ''))
        name = str(props.get('application.name') or props.get('application.process.binary')
                   or 'Audio stream')
        if pid == str(os.getpid()) or name.casefold().startswith('sampi'):
            continue
        name = ''.join(c for c in name if c.isprintable())
        results.append(App(str(row['index']), str(row.get('client', '')), pid, name, str(row['sink']),
                           bt, str(props.get('object.serial', '')), bool(row.get('mute'))))
    return results


class VirtualInput:
    virtual_name = 'Sampi Input (app audio)'

    def __init__(self, bank, rate, block, bluetooth=False):
        self.bank, self.rate, self.block = bank, rate, block
        self.last_pcm = None
        self.module = self.process = self.thread = None
        self.sink_id = None
        self.routes = {}
        self.error = ''
        self.closing = False
        self.bluetooth = bluetooth
        self.connector = None
        self.next_connect = 0
        self.connection_status = ""
        self.bt_stop = threading.Event()
        self.bt_wake = threading.Event()
        self.bt_muted = set()
        self.source_serial = None
        self.legacy = False
        self.bt_thread = self.loop = None
        self.bt_status = 'Waiting for Bluetooth playback' if bluetooth else ''
        if bluetooth:
            self.virtual_name = 'Sampi Input (Bluetooth + apps)'

    def __enter__(self):
        if not shutil.which('parec'):
            raise RuntimeError('Install pulseaudio-utils with bash setup-pi.sh')
        if SINK in devices('sinks'):
            raise RuntimeError('Sampi Input already exists. Close the other sampler first.')
        try:
            module = pactl('load-module', 'module-null-sink', f'sink_name={SINK}',
                           'sink_properties=device.description=Sampi-Input',
                           f'rate={self.rate}', 'channels=2')
            if not module.isdecimal():
                raise RuntimeError('Audio server returned an invalid module ID')
            self.module = module
            for _ in range(20):
                self.sink_id = devices('sinks').get(SINK)
                if self.sink_id is not None and SOURCE in devices('sources'):
                    break
                time.sleep(.05)
            else:
                raise RuntimeError('Sampi Input monitor did not appear')
            self.process = subprocess.Popen(
                ['parec', '--raw', '--client-name=Sampi', '--device=' + SOURCE,
                 '--format=s16ne', '--channels=1', f'--rate={self.rate}', '--latency-msec=20'],
                stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.last_pcm = time.monotonic()
            self.thread = threading.Thread(target=self.read, name='Sampi input', daemon=True)
            self.thread.start()
            if self.bluetooth:
                self.bt_thread = threading.Thread(target=self.watch_bluetooth, daemon=True)
                self.bt_thread.start()
            return self
        except BaseException:
            self.close()
            raise

    def loop_present(self):
        module, source = self.loop
        for line in pactl('list', 'short', 'modules').splitlines():
            parts = line.split()
            if (parts[:2] == [module, 'module-loopback'] and
                    f'source={source}' in parts and f'sink={SINK}' in parts):
                return True
        return False

    def drop_loop(self):
        if self.loop:
            if self.loop_present():
                pactl('unload-module', self.loop[0])
            self.loop = None

    def silence_legacy(self):
        # A legacy playback stream may migrate to HDMI when the null sink
        # disappears. Mute only phone streams currently on our sink.
        if self.legacy:
            for app in applications(bluetooth_only=True, all_radios=True):
                if app.output == self.sink_id and not app.muted:
                    pactl('set-sink-input-mute', app.index, '1')
                    if app.serial:
                        self.bt_muted.add((app.index, app.serial))

    def route_bluetooth(self):
        streams = applications(bluetooth_only=True)
        if streams:
            self.legacy = True
            self.drop_loop()
            for app in streams:
                if app.output != self.sink_id:
                    self.move(app)
                identity = app.index, app.serial
                if identity in self.bt_muted:
                    current = applications(bluetooth_only=True)
                    if any((a.index, a.serial, a.output) == (*identity, self.sink_id) for a in current):
                        pactl('set-sink-input-mute', app.index, '0')
                        self.bt_muted.discard(identity)
            return 'Legacy Bluetooth playback. Check sampi-a2dp status'
        sources = bluetooth_sources()
        source = next(iter(sources), None)
        if self.loop and (self.loop[1] != source or self.source_serial != sources.get(source)):
            self.drop_loop()
        if not source:
            return 'Waiting for Bluetooth playback'
        if self.loop and not self.loop_present():
            self.loop = None
        if not self.loop:
            module = pactl('load-module', 'module-loopback', f'source={source}',
                           f'sink={SINK}', 'latency_msec=40', 'source_dont_move=true',
                           'sink_dont_move=true', 'sink_input_properties=node.dont-fallback=true',
                           'source_output_properties=node.dont-fallback=true')
            if not module.isdecimal():
                raise RuntimeError('Invalid Bluetooth loopback ID')
            self.loop = module, source
            self.source_serial = sources[source]
        return 'Bluetooth routed'

    def set_bluetooth(self, enabled):
        # Inputs.switch checks radio policy before taking either audio lock.
        # Reading the preferences here would stall capture and playback.
        if enabled == self.bluetooth:
            return
        self.bluetooth = enabled
        self.bt_status = 'Waiting for Bluetooth playback' if enabled else ''
        if self.bt_thread is None:
            self.bt_thread = threading.Thread(target=self.watch_bluetooth, daemon=True)
            self.bt_thread.start()
        self.bt_wake.set()

    def connect_peer(self):
        import bluetooth_audio
        try:
            self.connection_status = bluetooth_audio.reconnect_audio()
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            self.connection_status = str(exc)
        self.bt_wake.set()

    def watch_bluetooth(self):
        while not self.bt_stop.is_set():
            self.bt_wake.clear()
            try:
                if self.bluetooth:
                    status = self.route_bluetooth()
                    if status == 'Waiting for Bluetooth playback':
                        import bluetooth_audio
                        import time
                        if time.monotonic() >= self.next_connect:
                            self.next_connect = time.monotonic() + 60
                            if bluetooth_audio.reconnect_path().exists() and not (
                                    self.connector and self.connector.is_alive()):
                                self.connector = threading.Thread(target=self.connect_peer, daemon=True)
                                self.connector.start()
                        status = self.connection_status or status
                    else:
                        self.next_connect = 0
                        self.connection_status = ""
                    self.bt_status = status
                else:
                    self.drop_loop()
                    self.silence_legacy()
                    self.bt_status = ''
                    # Once cleanup succeeds, sleep until enabled or closed.
                    if not self.bt_stop.is_set():
                        self.bt_wake.wait()
                    continue
            except (RuntimeError, ValueError, OSError) as exc:
                self.bt_status = f'Bluetooth retrying – {exc}'
            self.bt_wake.wait(5 if self.bt_status == 'Bluetooth routed' else 2)

    def read(self):
        try:
            while not self.closing:
                data = self.process.stdout.read(self.block * 2)
                if not data:
                    break
                if len(data) % 2:
                    raise ValueError('Truncated PCM frame')
                self.last_pcm = time.monotonic()
                self.bank.capture(data, 1)
        except Exception as exc:
            self.error = str(exc)
        if not self.closing and not self.error:
            self.error = 'App audio stopped. Check pactl info and restart Sampi.'

    @property
    def stalled(self):
        # Even all-zero samples are a healthy PCM stream.
        return (self.last_pcm is not None and not self.closing and
                time.monotonic() - self.last_pcm > max(3., 8*self.block/self.rate))

    @property
    def active(self):
        if self.error:
            raise RuntimeError(self.error)
        return self.thread.is_alive()

    def move(self, app):
        if app not in applications():
            raise RuntimeError('Stream changed. Refresh the list.')
        if app.bluetooth:
            if app.output != self.sink_id:
                pactl('move-sink-input', app.index, SINK)
            return
        if app.output == self.sink_id:
            original = self.routes.get(app.index)
            target = original.output if original else '@DEFAULT_SINK@'
            if target == self.sink_id:
                raise RuntimeError('Select a physical output in the desktop mixer.')
            pactl('move-sink-input', app.index, target)
            self.routes.pop(app.index, None)
        else:
            pactl('move-sink-input', app.index, SINK)
            self.routes[app.index] = app

    def close(self):
        self.closing = True
        self.bt_stop.set()
        self.bt_wake.set()
        if self.bt_thread and self.bt_thread.ident is not None:
            self.bt_thread.join()
        try:
            self.drop_loop()
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            if self.thread and self.thread.ident is not None:
                self.thread.join(timeout=2)
            self.process.stdout.close()
        if self.module is None:
            return
        try:
            self.silence_legacy()
        except (ValueError, RuntimeError) as exc:
            print(f'Could not silence Bluetooth. Keeping Sampi-Input until manual cleanup. {exc}', file=sys.stderr)
            return
        if self.loop:
            print('Bluetooth loopback still present. Keeping Sampi-Input until manual cleanup.', file=sys.stderr)
            return
        try:
            if self.routes:
                for app in applications():
                    original = self.routes.get(app.index)
                    if original and not app.bluetooth and original.serial == app.serial and app.output == self.sink_id and (
                            app.pid, app.client, app.name) == (original.pid, original.client, original.name):
                        try:
                            pactl('move-sink-input', app.index, original.output)
                        except RuntimeError as exc:
                            print(exc, file=sys.stderr)
        except (ValueError, RuntimeError) as exc:
            print(exc, file=sys.stderr)
        try:
            # Never unload an unrelated module after an audio server restart.
            for line in pactl('list', 'short', 'modules').splitlines():
                parts = line.split()
                if parts[:2] == [self.module, 'module-null-sink'] and f'sink_name={SINK}' in parts:
                    pactl('unload-module', self.module)
                    break
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
        self.module = None

    def __exit__(self, *exc):
        self.close()


def choose(win, source):
    import curses
    from sampler_menu import menu_key, screen, ENTER, CANCEL
    index = 0
    message = ''
    refresh = True
    while True:
        if refresh:
            apps = [app for app in applications() if not app.bluetooth]
            index = max(0, min(index, len(apps)-1))
            refresh = False
        rows = [f'{"[IN]" if a.output == source.sink_id else "[  ]"} {a.index} {a.name}' for a in apps]
        code = menu_key(win, 'Sampi Input | Enter routes or returns an app',
               rows or ['Play audio in another app, then press R.'], index,
               message or source.bt_status or 'R refresh | Routed apps leave their speakers')
        if code in CANCEL:
            return
        if code in (ord('r'), ord('R')):
            refresh = True
            message = ''
        elif apps and code in (curses.KEY_HOME, curses.KEY_END):
            index = 0 if code == curses.KEY_HOME else len(apps)-1
        elif apps and code in (curses.KEY_UP, curses.KEY_DOWN):
            index = (index + (1 if code == curses.KEY_DOWN else -1)) % len(apps)
        elif apps and code in ENTER:
            try:
                source.move(apps[index])
                message = 'Routing updated. Esc to record.'
            except RuntimeError as exc:
                message = str(exc)
            refresh = True
