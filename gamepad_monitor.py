"""Read gamepad events without opening audio, grabbing input or sending sampler commands."""
import argparse
import time

import calculator
import gamepad
import local_hid
import pad_layout
import preferences


def monitor(values, *, once=False):
    discovery = local_hid.Discovery(bluetooth=values['bluetooth_enabled'], keyboards=False)
    count = pad_layout.configured_count(values)
    mapping = gamepad.bindings(values)
    readers, groups, status = {}, {}, {}
    next_scan, waiting = 0, None
    if not values['bluetooth_enabled']:
        print('USB only. For wireless play, enable Bluetooth > Bluetooth power in sampi-config.')
    if not gamepad.enabled(values['gamepad'], values['all_keyboards']):
        print('Gamepad input is off in Sampi. This test does not change it.')
    try:
        while True:
            if time.monotonic() >= next_scan:
                discovery.scan()
                for device in tuple(readers):
                    if device not in discovery.devices:
                        print(device.path, 'disconnected', flush=True)
                        groups.pop(device, None)
                        status.pop(device, None)
                local_hid.sync_readers(readers, discovery.devices, values, releases=True)
                if not readers:
                    message = discovery.error or 'No gamepad detected. Check pairing in sampi-config.'
                    if waiting != message:
                        print(message, flush=True)
                        waiting = message
                else:
                    waiting = None
                next_scan = time.monotonic() + 1
            for device, reader in readers.items():
                key = reader.poll()
                state = reader.status
                if reader.decoder:
                    layout = reader.decoder.layout
                    state += '  /  ' + gamepad.LAYOUT_NAMES[gamepad.LAYOUTS.index(layout)]
                if status.get(device) != state:
                    print(device.path, device.name, state, flush=True)
                    status[device] = state
                    groups[device] = 0
                if key is None or once:
                    continue
                up = isinstance(key, calculator.KeyUp)
                key = key.key if up else key
                action = mapping[key]
                if not up and action in (gamepad.NEXT, gamepad.PREVIOUS):
                    groups[device] = gamepad.next_group(groups[device], action, count)
                    action = gamepad.group_label({'offset': groups[device]}, count)
                elif not up and action in gamepad.GROUP:
                    slot = groups[device]+gamepad.GROUP.index(action)+1
                    action = f'Play slot {slot}' if slot <= count else 'Unused'
                print(device.path, 'up  ' if up else 'down', gamepad.label(key),
                      '' if up else '-> ' + action, flush=True)
            if once:
                return
            time.sleep(.005 if readers else .1)
    finally:
        for reader in readers.values():
            reader.close()


def main():
    parser = argparse.ArgumentParser(prog='sampi-gamepad', description=__doc__)
    parser.add_argument('--list', action='store_true', help='show current devices and exit')
    args = parser.parse_args()
    if not args.list:
        print('Gamepad monitor. Stop any running sampler for a silent test. Ctrl+C exits.', flush=True)
    try:
        values = preferences.load()
        for key, field in preferences.SECTIONS['Gamepad'].items():
            field.check(values[key])
        monitor(values, once=args.list)
    except KeyboardInterrupt:
        return
    except ImportError:
        parser.exit(1, 'Run bash setup-pi.sh --gamepad to install python3-evdev.\n')
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    main()
