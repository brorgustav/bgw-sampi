"""Follow USB and Bluetooth MIDI inputs across disconnects and port changes."""
import argparse
from pathlib import Path
import re
import subprocess
import threading


class Inputs:
    def __init__(self, mido, bank, ble, usb=None, usb_filter=None):
        self.usb_filter = usb_filter
        self.mido, self.bank = mido, bank
        self.ble, self.usb = (ble or '').casefold().strip(), usb
        self.ports = {}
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
        self.bank.midi(message, source)

    def close(self, source):
        self.ports.pop(source).close()
        self.bank.disconnect(source)

    def poll(self):
        names = [n for n in self.mido.get_input_names() if not n.startswith('Midi Through')]
        matches = [n for n in names if self.ble and self.ble in n.casefold()]
        desired = {}
        if self.ble:
            desired['BLE'] = matches[0] if len(matches) == 1 else None
        available = [n for n in names if n not in matches]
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
            if port.closed or port.name != desired.get(source):
                self.close(source)
        states = []
        for source, name in desired.items():
            state = 'ambiguous' if source == 'BLE' and len(matches) > 1 else 'waiting'
            if name:
                if source not in self.ports:
                    try:
                        self.ports[source] = self.mido.open_input(
                            name, callback=lambda msg, src=source: self.receive(msg, src))
                    except (OSError, RuntimeError, ValueError):
                        state = 'retrying'
                if source in self.ports:
                    state = name.split(':')[0][:20]
            if self.usb != 'all' or source == 'BLE':
                label = 'USB/MIDI' if source == 'MIDI' else source
                states.append(f'{label} {state}')
        if self.usb == 'all':
            ports = [p.name.split(':')[0] for k, p in self.ports.items() if k != 'BLE']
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

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()
        for source in list(self.ports):
            self.close(source)


def main():
    parser = argparse.ArgumentParser(prog='sampi-ble')
    parser.add_argument('action', nargs='?', default='scan', choices=['status','scan','pair','connect','disconnect'])
    parser.add_argument('address', nargs='?')
    args = parser.parse_args()
    try:
        if args.action == 'status':
            model = Path('/proc/device-tree/model')
            if model.exists():
                print(model.read_text().rstrip('\0'), flush=True)
            subprocess.run(['bluetoothctl','list'], check=True)
            subprocess.run(['bluetoothctl','show'], check=True)
            subprocess.run(['aconnect','-i'], check=True)
        elif args.action == 'scan':
            import ble_picker
            ble_picker.run()
        else:
            if not re.fullmatch(r'(?:[\da-fA-F]{2}:){5}[\da-fA-F]{2}', args.address or ''):
                parser.error('Supply a Bluetooth address from sampi-ble scan')
            subprocess.run(['bluetoothctl',args.action,args.address], check=True)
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
