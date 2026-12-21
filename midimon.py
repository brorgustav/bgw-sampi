"""Show incoming MIDI events without starting Sampi or opening audio devices."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', action='store_true', help='list available MIDI inputs and exit')
    parser.add_argument('--port', metavar='TEXT', help='listen only to inputs whose name contains TEXT')
    parser.add_argument('--clock', action='store_true', help='also show clock and active-sensing messages')
    args = parser.parse_args()
    import mido

    names = mido.get_input_names()
    if args.list:
        for name in names:
            print(name)
        if not names:
            print('No MIDI inputs available.')
        return
    names = [name for name in names if (args.port.casefold() in name.casefold()
             if args.port else not name.startswith('Midi Through'))]
    if not names:
        raise SystemExit('No matching MIDI input. Connect the controller and run midimon.py --list.')

    def show(name, msg):
        if not args.clock and msg.type in ('clock', 'active_sensing'):
            return
        fields = msg.dict()
        fields.pop('time')
        kind = fields.pop('type')
        if 'channel' in fields:
            fields['channel'] += 1
        details = ' '.join(f'{key}={value}' for key, value in fields.items())
        stamp = datetime.now().strftime('%H:%M:%S.%f')[:-3]
        print(f'{stamp}  {name}  {kind}  {details}', flush=True)

    with ExitStack() as stack:
        opened = 0
        for name in names:
            try:
                stack.enter_context(mido.open_input(name, callback=lambda msg, src=name: show(src, msg)))
            except (OSError, RuntimeError) as exc:
                print(f'Could not open {name}: {exc}', file=sys.stderr)
                continue
            opened += 1
            print(f'Listening on {name}', flush=True)
        if not opened:
            raise SystemExit('No MIDI inputs could be opened.')
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
