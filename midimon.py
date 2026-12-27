"""Show incoming MIDI events without starting Sampi or opening audio devices."""
import argparse
from collections import Counter
from queue import Empty, Full, Queue
from datetime import datetime
import sys
import time


PORT_ERRORS = (OSError, RuntimeError, ValueError)


def close_port(port):
    try:
        port.close()
    except PORT_ERRORS as exc:
        print(f'MIDI close failed: {exc}', file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', action='store_true', help='list available MIDI inputs and exit')
    parser.add_argument('--port', metavar='TEXT', help='listen only to inputs whose name contains TEXT')
    parser.add_argument('--clock', action='store_true', help='also show clock and active-sensing messages')
    args = parser.parse_args()
    import mido

    if args.list:
        try:
            names = mido.get_input_names()
        except PORT_ERRORS as exc:
            parser.exit(1, f'MIDI scan failed: {exc}. Try again.\n')
        for name in names or ['No MIDI inputs available.']:
            print(name)
        return
    try:
        monitor(mido, args.port, args.clock)
    except KeyboardInterrupt:
        pass


def monitor(mido, fragment, clock):
    events = Queue(maxsize=1024)
    dropped = Counter()
    ports = {}
    next_scan = next_status = 0
    received = 0

    def receive(name, msg):
        if not clock and msg.type in ('clock', 'active_sensing'):
            return
        try:
            events.put_nowait((datetime.now(), name, msg))
        except Full:
            dropped[name] += 1

    print('Watching MIDI inputs. Ctrl+C exits.', flush=True)
    try:
        while True:
            now = time.monotonic()
            if now >= next_scan:
                next_scan = now + 2
                try:
                    names = mido.get_input_names()
                except PORT_ERRORS as exc:
                    print(f'MIDI scan failed: {exc}. Retrying.', file=sys.stderr, flush=True)
                else:
                    for name in list(ports):
                        if name not in names:
                            close_port(ports.pop(name))
                            print(f'Disconnected: {name}', flush=True)
                    for name in names:
                        matches = fragment.casefold() in name.casefold() if fragment else not name.startswith('Midi Through')
                        if not matches or name in ports:
                            continue
                        try:
                            ports[name] = mido.open_input(name, callback=lambda msg, src=name: receive(src, msg))
                        except PORT_ERRORS as exc:
                            print(f'Could not open {name}: {exc}. Retrying.', file=sys.stderr, flush=True)
                        else:
                            print(f'Listening on {name}', flush=True)
            if now >= next_status:
                next_status = now + 5
                print(f'Monitor active | {len(ports)} inputs | {received} events displayed | '
                      f'{sum(dropped.values())} dropped', flush=True)
            try:
                stamp, name, msg = events.get(timeout=.25)
            except Empty:
                continue
            fields = msg.dict()
            fields.pop('time')
            kind = fields.pop('type')
            if 'channel' in fields:
                fields['channel'] += 1
            details = ' '.join(f'{key}={value}' for key, value in fields.items())
            print(f'{stamp:%H:%M:%S}.{stamp.microsecond//1000:03d}  {name}  {kind}  {details}', flush=True)
            received += 1
    finally:
        for port in ports.values():
            close_port(port)


if __name__ == '__main__':
    main()
