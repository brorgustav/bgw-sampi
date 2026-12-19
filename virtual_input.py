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


def applications(bluetooth_only=False):
    rows = json.loads(pactl('-f', 'json', 'list', 'sink-inputs'))
    results = []
    for row in rows:
        props = row.get('properties') or {}
        if bluetooth_only and not (
                str(props.get('node.name', '')).startswith(('bluez_input.', 'bluez_source.'))
                or props.get('api.bluez5.profile') == 'a2dp-source'):
            continue
        pid = str(props.get('application.process.id', ''))
        name = str(props.get('application.name') or props.get('application.process.binary')
                   or 'Audio stream')
        if pid == str(os.getpid()) or name.casefold().startswith('sampi'):
            continue
        name = ''.join(c for c in name if c.isprintable())
        results.append(App(str(row['index']), str(row.get('client', '')), pid, name, str(row['sink'])))
    return results


class VirtualInput:
    virtual_name = 'Sampi Input (app audio)'

    def __init__(self, bank, rate, block, bluetooth=False):
        self.bank, self.rate, self.block = bank, rate, block
        self.module = self.process = self.thread = None
        self.sink_id = None
        self.routes = {}
        self.error = ''
        self.closing = False
        self.bluetooth = bluetooth
        self.bt_stop = threading.Event()
        self.bt_wake = threading.Event()
        self.bt_moved = set()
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
            self.thread = threading.Thread(target=self.read, name='Sampi input', daemon=True)
            self.thread.start()
            if self.bluetooth:
                self.bt_thread = threading.Thread(target=self.watch_bluetooth, daemon=True)
                self.bt_thread.start()
            return self
        except BaseException:
            self.close()
            raise

    def drop_loop(self):
        if self.loop:
            module, source = self.loop
            for line in pactl('list', 'short', 'modules').splitlines():
                parts = line.split()
                if (parts[:2] == [module, 'module-loopback'] and
                        f'source={source}' in parts and f'sink={SINK}' in parts):
                    pactl('unload-module', module)
                    break
            self.loop = None

    def route_bluetooth(self):
        # PipeWire can publish phone playback directly as a sink input.
        streams = applications(bluetooth_only=True)
        if streams:
            self.drop_loop()
            for app in streams:
                if app.output != self.sink_id:
                    self.move(app)
                    self.bt_moved.add(app.index)
            return 'Bluetooth routed'
        # Other servers expose a capture source instead. Ignore headset mics.
        source = None
        for row in json.loads(pactl('-f', 'json', 'list', 'sources')):
            name = row.get('name', '')
            props = row.get('properties') or {}
            if (name.startswith(('bluez_source.', 'bluez_input.'))
                    and not name.endswith('.monitor')
                    and ('a2dp_source' in name or 'a2dp-source' in name
                         or props.get('api.bluez5.profile') == 'a2dp-source')):
                source = name
                break
        if self.loop and self.loop[1] != source:
            self.drop_loop()
        if not source:
            return 'Waiting for Bluetooth playback'
        if not self.loop:
            module = pactl('load-module', 'module-loopback', f'source={source}',
                           f'sink={SINK}', 'latency_msec=40')
            if not module.isdecimal():
                raise RuntimeError('Invalid Bluetooth loopback ID')
            self.loop = module, source
        return 'Bluetooth routed'

    def set_bluetooth(self, enabled):
        if enabled == self.bluetooth:
            return
        self.bluetooth = enabled
        self.bt_status = 'Waiting for Bluetooth playback' if enabled else ''
        if self.bt_thread is None:
            self.bt_thread = threading.Thread(target=self.watch_bluetooth, daemon=True)
            self.bt_thread.start()
        self.bt_wake.set()

    def watch_bluetooth(self):
        while not self.bt_stop.is_set():
            self.bt_wake.clear()
            try:
                if self.bluetooth:
                    self.bt_status = self.route_bluetooth()
                else:
                    self.drop_loop()
                    if self.bt_moved:
                        for app in applications():
                            original = self.routes.get(app.index)
                            if (app.index in self.bt_moved and original and app.output == self.sink_id
                                    and (app.pid, app.client, app.name) ==
                                    (original.pid, original.client, original.name)):
                                self.move(app)
                        self.bt_moved.clear()
                    self.bt_status = ''
            except (RuntimeError, ValueError, OSError) as exc:
                self.bt_status = f'Bluetooth retrying – {exc}'
            self.bt_wake.wait(2)

    def read(self):
        try:
            while not self.closing:
                data = self.process.stdout.read(self.block * 2)
                if not data:
                    break
                if len(data) % 2:
                    raise ValueError('Truncated PCM frame')
                self.bank.capture(data, 1)
        except Exception as exc:
            self.error = str(exc)
        if not self.closing and not self.error:
            self.error = 'App audio stopped. Check pactl info and restart Sampi.'

    @property
    def active(self):
        if self.error:
            raise RuntimeError(self.error)
        return self.thread.is_alive()

    def move(self, app):
        if app not in applications():
            raise RuntimeError('Stream changed. Refresh the list.')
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
            if self.routes:
                for app in applications():
                    original = self.routes.get(app.index)
                    if original and app.output == self.sink_id and (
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
    from sampler_menu import screen, ENTER, CANCEL
    index = 0
    message = ''
    refresh = True
    while True:
        if refresh:
            apps = applications()
            index = max(0, min(index, len(apps)-1))
            refresh = False
        rows = [f'{"[IN]" if a.output == source.sink_id else "[  ]"} {a.index} {a.name}' for a in apps]
        screen(win, 'Sampi Input | Enter routes or returns an app',
               rows or ['Play audio in another app, then press R.'], index,
               message or source.bt_status or 'R refresh | Routed apps leave their speakers')
        code = win.getch()
        if code in CANCEL:
            return
        if code in (ord('r'), ord('R')):
            refresh = True
            message = ''
        elif apps and code in (curses.KEY_UP, curses.KEY_DOWN):
            index = (index + (1 if code == curses.KEY_DOWN else -1)) % len(apps)
        elif apps and code in ENTER:
            try:
                source.move(apps[index])
                message = 'Routing updated. Esc to record.'
            except RuntimeError as exc:
                message = str(exc)
            refresh = True
