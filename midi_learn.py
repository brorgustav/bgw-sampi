"""Learn one assignment from a selected MIDI port without opening audio."""
import time

import midi_settings as midi
from sampler_menu import CANCEL, screen


def capture(win, device, port, key, channel, current, delay):
    kind = 'Move a knob or press a pedal' if key in midi.CC_KEYS else 'Play a note'
    scope = f'Channel {channel}' if channel else 'All channels'
    deadline = time.monotonic() + 30
    try:
        win.timeout(40)
        while time.monotonic() < deadline:
            screen(win, 'MIDI Learn / ' + midi.LABELS[key],
                   [port, scope, f'Current assignment  {current}'],
                   message=kind, footer='Esc cancel   Listening for 30 seconds')
            if win.getch() in CANCEL:
                return None
            # Bound work even if MIDI clock or aftertouch is flooding the port.
            for _ in range(64):
                msg = device.poll()
                if msg is None:
                    break
                if channel and getattr(msg, 'channel', -1) != channel - 1:
                    continue
                number = midi.learn_number(key, msg)
                if number is not None:
                    return number, msg.channel + 1
        raise ValueError('No matching MIDI input in 30 seconds. Check the channel and device.')
    finally:
        win.timeout(delay)


def learn(win, choose, key, mapping, port=None, channel=0, delay=-1):
    import mido
    if port is None:
        ports = [p for p in mido.get_input_names() if not p.startswith('Midi Through')]
        if not ports:
            raise ValueError('No MIDI input found. Connect a controller and retry.')
        if len(ports) == 1:
            port = ports[0]
        else:
            index = choose(win, 'MIDI Learn / Select input', ports)
            if index is None:
                return None
            port = ports[index]
    with mido.open_input(port) as device:
        event = capture(win, device, port, key, channel, mapping[key], delay)
    if event is None:
        return None
    number, received = event
    proposal = dict(mapping, **{key: number})
    label = midi.LABELS[key]
    if key in ('play', 'loop'):
        if number > 112:
            raise ValueError('Choose note 0 to 112 to leave room for all 16 pads.')
        detail = f'Notes {number} to {number+15}'
    elif key in midi.CC_KEYS:
        detail = f'CC {number}'
    else:
        detail = f'Note {number}'
    accept = f'Assign {label}  {mapping[key]} -> {number}'
    if key in midi.CC_KEYS:
        other = next((k for k in midi.CC_KEYS if k != key and mapping[k] == number), None)
        if other:
            proposal[other] = mapping[key]
            accept = f'Swap with {midi.LABELS[other]} ({number} -> {mapping[key]})'
    midi.validate(proposal)
    if choose(win, 'MIDI Learn / ' + label, [accept, 'Cancel'],
              message=f'{detail}  Ch {received}  {port}') == 0:
        return proposal
    return None
