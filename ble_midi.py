"""Follow ALSA MIDI controllers across disconnects and changing client IDs."""
import argparse
import re
import subprocess
import threading
import time
from controller_setup import port_id
import sys


class Inputs:
    def __init__(self, mido, bank, ble, usb=None, address=None, usb_filter=None):
        self.usb_filter = usb_filter
        self.mido, self.bank = mido, bank
        self.ble, self.usb = (ble or '').casefold().strip(), usb
        self.address = address
        if address:
            from ble_picker import ADDRESS
            if not re.fullmatch(ADDRESS,address):
                raise ValueError('Invalid Bluetooth address')
        self.ports = {}
        self.activity = {}
        self.heartbeat = {}
        self.connections = {}
        self.status = 'Waiting for MIDI'
        self.last_note = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)

    def __str__(self):
        note = '' if self.last_note is None else f'Note {self.last_note} | '
        return note + self.status

    def receive(self, message, source):
        if message.type == 'note_on' and message.velocity:
            self.last_note = message.note
        port = self.ports.get(source)
        name = port.name if port else source
        profile = self.bank.midi_devices.get(port_id(name))
        if message.type in ('note_on', 'control_change'):
            label = (profile or {}).get('alias') or name
            self.activity[source] = (time.monotonic(), label, str(message))
        if profile:
            self.bank.midi(message, source, profile)
        else:
            self.bank.midi(message, source)

    def close(self, source):
        self.connections.pop(source, None)
        self.activity.pop(source, None)
        self.heartbeat.pop(source, None)
        port = self.ports.pop(source)
        try:
            port.close()
        except (OSError, RuntimeError, ValueError):
            pass  # The kernel may have already removed the controller.
        finally:
            self.bank.disconnect(source)

    def poll(self):
        try:
            names = [n for n in self.mido.get_input_names() if not n.startswith('Midi Through')]
        except (OSError, RuntimeError, ValueError):
            # RtMidi InvalidPortError is a ValueError. Mido also enumerates
            # outputs here, so one disappearing port need not affect our inputs.
            self.status = 'MIDI scan failed, retrying'
            return
        # A local virtual clock output also appears as an ALSA MIDI source.
        # Never let auto mode pick it in place of a physical keyboard.
        if getattr(getattr(self.bank,'clock_out',None),'target',None) == 'Virtual: Sampi Clock':
            names = [n for n in names if not re.fullmatch(r'(?:[^:]+:)?Sampi Clock(?: [0-9]+:[0-9]+)?', n)]
        matches = [n for n in names if self.ble and self.ble in n.casefold()]
        desired = {}
        if self.ble:
            desired['BLE'] = matches[0] if len(matches) == 1 else None
        # Our advertising helper publishes an ALSA user port. Keep it alongside
        # physical controllers even when their discovery is restricted to USB.
        peripheral = [n for n in names if n not in matches and
                      re.fullmatch(r'(?:[^:]+:)?Sampi BLE(?: [0-9]+:[0-9]+)?', n)]
        desired.update({f'peripheral:{n}': n for n in peripheral})
        available = [n for n in names if n not in matches and n not in peripheral]
        usb_error = ''
        if self.usb_filter is not None:
            import usb_midi
            try:
                available = usb_midi.inputs(available, self.usb_filter)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                # Preserve open ports on a transient discovery failure.
                available = [p.name for k, p in self.ports.items()
                             if k != 'BLE' and p.name in available]
                usb_error = 'USB scan failed, check aconnect -i'
        if self.usb == 'all':
            desired.update({f'port:{n}': n for n in available})
        elif self.usb:
            desired['MIDI'] = next((n for n in available if self.usb in ('auto', n)), None)
        for source in list(self.ports):
            port = self.ports[source]
            try:
                beat = self.heartbeat.get(source)
                # Only watchdog a controller that explicitly sends Active Sensing.
                stale = (beat is not None and time.monotonic()-beat > 3) or port.closed or port.name != desired.get(source)
            except (OSError, RuntimeError, ValueError):
                stale = True
            if stale:
                self.close(source)
        states = []
        for source, name in desired.items():
            state = 'ambiguous' if source == 'BLE' and len(matches) > 1 else 'waiting'
            if name:
                if source not in self.ports:
                    token = self.connections[source] = object()

                    def receive(msg, src=source, current=token):
                        if self.connections.get(src) is current:
                            if msg.type == 'active_sensing' or src in self.heartbeat:
                                self.heartbeat[src] = time.monotonic()
                            self.receive(msg, src)

                    try:
                        self.ports[source] = self.mido.open_input(name, callback=receive)
                    except (OSError, RuntimeError, ValueError):
                        self.connections.pop(source, None)
                        state = 'retrying'
                if source in self.ports:
                    state = name.split(':')[0][:20]
            if self.usb != 'all' or source == 'BLE' or source.startswith('peripheral:'):
                label = 'BLE receiver' if source.startswith('peripheral:') else 'USB/MIDI' if source == 'MIDI' else source
                states.append(f'{label} {state}')
        if self.usb == 'all':
            ports = [p.name.split(':')[0] for k, p in self.ports.items() if k.startswith('port:')]
            prefix = 'USB ' if self.usb_filter is not None else ''
            if usb_error:
                states.append(usb_error)
            elif ports:
                states.append(f'{prefix}{len(ports)} connected: ' + ', '.join(ports))
            elif available:
                states.append('Cannot open MIDI input, retrying')
            else:
                states.append('Waiting for ' + prefix + 'controller')
        self.status = ' | '.join(states)

    def watch(self):
        while not self.stop.is_set():
            try:
                self.poll()
            except (OSError, RuntimeError, ImportError):
                self.status = 'unavailable, retrying'
            self.stop.wait(2)

    def reconnect(self):
        from hardware import model, bluetooth_profile
        _, interval = bluetooth_profile(model())
        while not self.stop.is_set():
            if 'BLE' not in self.ports:
                try:
                    from ble_picker import ctl
                    info = ctl('info', self.address, seconds=5)
                    if 'Connected: no' in info and not self.stop.is_set() and 'BLE' not in self.ports:
                        ctl('--timeout', '10', 'connect', self.address, seconds=12)
                except (OSError, RuntimeError, subprocess.TimeoutExpired):
                    pass
            self.stop.wait(interval)

    def __enter__(self):
        self.thread.start()
        if self.address:
            threading.Thread(target=self.reconnect,daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()
        for source in list(self.ports):
            self.close(source)


def main():
    import bluetooth_power
    if sys.argv[1:2] not in (['status'], ['stop-bridge'], ['disconnect'], ['--help'], ['-h']) and not bluetooth_power.enabled():
        if sys.argv[1:] == ['run-bridge']:
            return  # A disabled bridge must not trigger Restart=on-failure.
        sys.exit(bluetooth_power.OFF)
    if sys.argv[1:] == ['run-bridge']:
        from nanokey_bridge import serve
        return serve()
    if sys.argv[1:2] == ['advertise']:
        from ble_transport import advertise_midi
        return advertise_midi()
    parser = argparse.ArgumentParser(prog='sampi-ble', epilog='sampi-ble advertise starts the optional MIDI peripheral.')
    parser.add_argument('action', nargs='?', default='scan', choices=['status','scan','pair','connect','disconnect','bridge','stop-bridge'])
    parser.add_argument('address', nargs='?')
    args = parser.parse_args()
    try:
        if args.action == 'bridge':
            from nanokey_bridge import start
            start(args.address or '')
        elif args.action == 'stop-bridge':
            subprocess.run(['systemctl','--user','stop','sampi-nanokey.service'],check=True)
        elif args.action == 'status':
            from hardware import model, bluetooth_profile
            print(model(), bluetooth_profile(model()), flush=True)
            subprocess.run(['bluetoothctl','list'], check=True)
            from ble_picker import ctl
            print(ctl('show'))
            subprocess.run(['aconnect','-i'], check=True)
        elif args.action == 'scan':
            import ble_picker
            ble_picker.run()
        else:
            if not re.fullmatch(r'(?:[\da-fA-F]{2}:){5}[\da-fA-F]{2}', args.address or ''):
                parser.error('Supply a Bluetooth address from sampi-ble scan')
            import ble_picker
            if args.action == 'pair':
                info = ble_picker.ctl('info', args.address)
                if 'Paired: yes' not in info:
                    ble_picker.pair_device(args.address)
                print('Paired with', args.address)
            else:
                print(ble_picker.ctl(args.action, args.address, seconds=30))
    except KeyboardInterrupt:
        return
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
    except FileNotFoundError:
        parser.error('Install with bash setup-pi.sh --ble native')
    except subprocess.CalledProcessError:
        parser.error('Check Bluetooth power and pairing using bluetoothctl')


if __name__ == '__main__':
    main()
