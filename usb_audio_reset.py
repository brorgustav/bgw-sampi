"""Select one Linux USB sound card for a confirmed, device-specific reset."""
import argparse
from dataclasses import dataclass, field, replace
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ALSA = Path('/proc/asound')
USB = Path('/sys/bus/usb/devices')
NO_CARDS = 'No USB sound card detected. Check the cable, power and lsusb, then refresh.'
BUSY = 'Card in use. Stop other audio apps or use A > Reset USB audio in Sampi.'
ERRORS = (OSError, RuntimeError, subprocess.SubprocessError)


def text(path):
    return path.read_text(errors='replace').strip()


def clean(value):
    return ''.join(c if c.isprintable() else ' ' for c in value).strip()[:100]


@dataclass(frozen=True)
class Card:
    number: int
    name: str
    port: str
    address: str
    usbid: str
    serial: str = field(repr=False)
    outputs: tuple
    inputs: tuple
    state: str = field(compare=False)

    @property
    def label(self):
        side = 'In/Out' if self.inputs and self.outputs else 'Out' if self.outputs else 'In'
        return f'Card {self.number}  Port {self.port}  {side}  {self.state}  {self.name}'

    def check(self, running=False):
        if self.state != 'Idle' and not (running and self.state == 'Sampi'):
            if self.state == 'Shared':
                raise RuntimeError('Several ALSA cards share this USB device. Reset skipped.')
            if self.state == 'Unknown':
                raise RuntimeError('Cannot check whether the card is busy. Reset skipped.')
            raise RuntimeError(BUSY)


def stream_state(pcms, owner_pid=None):
    """ALSA can report a thread ID rather than the main process ID."""
    tasks = Path('/proc/self/task' if owner_pid is None else f'/proc/{owner_pid}/task')
    state = 'Idle'
    for pcm in pcms:
        statuses = list(pcm.glob('sub[0-9]*/status'))
        if not statuses:
            return 'Unknown'
        for status in statuses:
            try:
                info = text(status)
            except OSError:
                return 'Unknown'
            if info == 'closed':
                continue
            owner = re.search(r'owner_pid\s*:\s*(\d+)', info)
            if not owner or not (tasks / owner[1]).exists():
                return 'Busy'
            state = 'Sampi'
    return state


def cards(*, owner_pid=None):
    """Only show PCM devices confirmed by both ALSA and the physical USB bus."""
    ports = {}
    for port in USB.glob('[0-9]*-*'):
        if not re.fullmatch(r'\d+-\d+(\.\d+)*', port.name):
            continue  # Exclude root hubs and interface entries.
        try:
            address = f"{int(text(port/'busnum')):03}/{int(text(port/'devnum')):03}"
            usbid = (text(port/'idVendor') + ':' + text(port/'idProduct')).lower()
            ports[address, usbid] = port
        except (OSError, ValueError):
            continue
    found = []
    for path in ALSA.glob('card[0-9]*'):
        try:
            address, usbid = text(path/'usbbus'), text(path/'usbid').lower()
            port = ports.get((address, usbid))
            if port is None or not re.fullmatch(r'[0-9]{3}/[0-9]{3}', address):
                continue
            pcms = [p for p in path.glob('pcm*') if re.fullmatch(r'pcm\d+[cp]', p.name)]
            if not pcms:
                continue
            outputs, inputs = (tuple(sorted(int(p.name[3:-1]) for p in pcms
                                            if p.name.endswith(side))) for side in 'pc')
            name = text(port/'product') if (port/'product').exists() else text(path/'id')
            serial = text(port/'serial') if (port/'serial').exists() else ''
            state = stream_state(pcms, owner_pid)
            found.append(Card(int(path.name[4:]), clean(name), port.name, address, usbid,
                              serial, outputs, inputs, state))
        except (OSError, ValueError):
            continue  # Device unplugged mid-scan.
    addresses = [card.address for card in found]
    return [card if addresses.count(card.address) == 1 else replace(card, state='Shared')
            for card in sorted(found, key=lambda item: item.number)]


def verify(card, running=False, *, owner_pid=None):
    current = cards(owner_pid=owner_pid)
    for candidate in current:
        if candidate == card:
            candidate.check(running)
            return
    raise RuntimeError('USB card changed or disconnected. Refresh and select it again.')


def reset_command():
    tool = shutil.which('usbreset', path='/usr/bin:/usr/sbin:/bin:/sbin')
    if not tool:
        raise RuntimeError('Missing usbreset. Run sudo apt install usbutils first.')
    return [tool] if os.geteuid() == 0 else ['sudo', '-n', tool]


def run(args, *, data=None, timeout=4):
    result = subprocess.run(args, input=data, capture_output=True, timeout=timeout,
                            env=dict(os.environ, LC_ALL='C'))
    out = result.stdout.decode(errors='replace').strip()
    if result.returncode:
        reason = result.stderr.decode(errors='replace').strip() or out
        raise RuntimeError(f'{args[0]} failed. {clean(reason)}')
    return out


def levels(card):
    """Keep the original raw L/R gains and mute switches, excluding mic monitoring."""
    controls = {}
    output = run(['amixer', '-c', str(card.number), 'contents'])
    for block in re.split(r'^numid=', output, flags=re.M)[1:]:
        control = re.match(r"(\d+),iface=MIXER,name='((?:Master|Speaker|Headphone|PCM|"
                           r"Digital|DAC|Line Out) Playback (?:Volume|Switch))'(,index=\d+)?$", block, re.M)
        values = re.search(r'^\s*: values=((?:-?\d+|on|off)(?:,(?:-?\d+|on|off))*)$', block, re.M)
        if control and values and re.search(r'type=(INTEGER|BOOLEAN),access=rw', block):
            controls[control[2], control[3]] = (control[1], values[1])
    return controls


def restore(card, saved):
    if not saved:
        return
    current = levels(card)
    if saved.keys() - current.keys():
        raise RuntimeError('Playback mixer changed. Check volume and mute before playing.')
    # Restore volumes before enabling any previously unmuted output.
    for key in sorted(saved, key=lambda k: k[0].endswith('Switch')):
        number, value = current[key]
        if value != saved[key][1]:
            verify(card)
            run(['amixer', '-q', '-c', str(card.number), 'cset', 'numid=' + number, saved[key][1]])
    if current != saved:
        check = levels(card)
        if any(check.get(k, (None, None))[1] != v[1] for k, v in saved.items()):
            raise RuntimeError('Could not restore the previous playback volume or mute.')


def returned(card):
    """Card index and bus address can change on reconnect. Never follow a sibling."""
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        time.sleep(.25)
        for candidate in cards():
            if ((candidate.port, candidate.usbid, candidate.serial) ==
                    (card.port, card.usbid, card.serial) and
                    (candidate.inputs, candidate.outputs) == (card.inputs, card.outputs)):
                verify(candidate)
                return candidate
    raise RuntimeError('Card did not return on its USB port. Check power and reconnect it.')


def reset(card, *, interactive=True):
    cmd = reset_command()
    verify(card)
    if interactive and cmd[0] == 'sudo':
        subprocess.run(['sudo', '-v'], check=True, timeout=90)
    verify(card)
    saved = levels(card) if card.outputs else {}
    verify(card)
    # usbutils 018 may exit zero on ioctl/open failure. Check its result too.
    result = run([*cmd, card.address], timeout=10)
    if not result.endswith('... ok'):
        raise RuntimeError('USB reset unconfirmed. ' + clean(result))
    try:
        current = returned(card)
        restore(current, saved)
        if current.outputs:
            verify(current)
            pcm = f'plughw:{current.number},{current.outputs[0]}'
            run(['aplay', '-q', '-N', '-D', pcm, '-t', 'raw', '-f', 'S16_LE',
                 '-r', '48000', '-c', '2'], data=bytes(19200))
    except ERRORS as error:
        raise RuntimeError(f'USB reset completed but the follow-up check failed. {error}') from error
    check = 'Silent playback test passed.' if card.outputs else 'Capture device detected.'
    return f'Reset {current.name} on port {current.port} (card {current.number}). {check}'


def unattended(card):
    """Always let the sampler return, even if sudo or the USB device fails."""
    try:
        return 'USB reset OK. ' + reset(card, interactive=False)
    except ERRORS + (KeyboardInterrupt,) as error:
        reason = str(error) or 'Interrupted.'
        if reason.startswith('sudo failed'):
            reason = 'Check sudo permission with sampi-audio-reset. ' + reason
        return 'USB reset failed. ' + clean(reason)


def confirmed(card, *, restart=False):
    """Run after confirmation, with curses down and any Sampi streams closed."""
    try:
        print(reset(card))
    except ERRORS as error:
        print(str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('Interrupted. Check the USB card status.')
        return 130
    finally:
        if restart and sys.stdin.isatty():
            try:
                input('Press Enter to restart Sampi.')
            except (EOFError, KeyboardInterrupt):
                pass
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='Select and reset one Linux USB sound card.')
    parser.add_argument('--list', action='store_true', help='list cards without changing anything')
    args = parser.parse_args(argv)
    while True:
        devices = cards()
        print('USB sound cards' if devices else NO_CARDS)
        for i, card in enumerate(devices, 1):
            print(f'{i}. {card.label}  USB {card.address}  {card.usbid}')
        if args.list:
            return 0
        try:
            answer = input('List number to reset, R refresh, Enter back > ').strip().lower()
            if answer in ('', 'q', 'back'):
                return 0
            if answer == 'r':
                continue
            if answer not in {str(n) for n in range(1, len(devices)+1)}:
                print('Choose a listed number.')
                continue
            card = devices[int(answer)-1]
            verify(card)
            reset_command()
            print('This briefly disconnects all functions of the selected USB device.')
            if input(f'Reset {card.label}? [y/N] ').strip().lower() not in ('y', 'yes'):
                return 0
            return confirmed(card)
        except (EOFError, KeyboardInterrupt):
            print('Cancelled.')
            return 0
        except ERRORS as error:
            print(str(error), file=sys.stderr)
            return 1


if __name__ == '__main__':
    sys.exit(main())
