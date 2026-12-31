"""Learn one assignment from any connected MIDI input without opening audio."""
from contextlib import ExitStack
import time

import midi_settings as midi
from pad_layout import STANDARD_SLOTS
from sampler_menu import CANCEL, navigation_key, screen


def capture(win, devices, key, channel, current, delay):
    port = next(iter(devices)) if len(devices) == 1 else f'All MIDI inputs ({len(devices)})'
    kind = 'Move a knob or press a pedal' if key in midi.CC_KEYS else 'Play a note'
    scope = f'Channel {channel}' if channel else 'All channels'
    deadline = time.monotonic() + 30
    try:
        win.timeout(40)
        while time.monotonic() < deadline:
            screen(win, 'MIDI Learn / ' + midi.LABELS[key],
                   [port, scope, f'Current assignment  {current}'],
                   message=kind, footer='← or Esc cancel   Listening for 30 seconds')
            if navigation_key(win.getch()) in CANCEL:
                return None
            # Poll one message per input per round so clock traffic cannot
            # starve another controller or keep Esc from being processed.
            active = list(devices)
            for _ in range(64):
                busy = []
                for name in active:
                    try:
                        msg = devices[name].poll()
                    except (OSError, RuntimeError, ValueError, EOFError):
                        del devices[name]
                        if not devices:
                            raise ValueError('MIDI inputs disconnected. Reconnect and retry.')
                        continue
                    if msg is None:
                        continue
                    busy.append(name)
                    if channel and getattr(msg, 'channel', -1) != channel - 1:
                        continue
                    number = midi.learn_number(key, msg)
                    if number is not None:
                        return number, msg.channel + 1, name
                if not busy:
                    break
                active = busy
        raise ValueError('No matching MIDI input in 30 seconds. Check the channel and device.')
    finally:
        win.timeout(delay)


def learn(win, choose, key, mapping, port=None, channel=0, delay=-1, *, slot_count=STANDARD_SLOTS):
    import mido
    ports = [port] if port is not None else [
        name for name in mido.get_input_names() if not name.startswith('Midi Through')]
    if not ports:
        raise ValueError('No MIDI input found. Connect a controller and retry.')
    with ExitStack() as stack:
        devices = {}
        for name in dict.fromkeys(ports):
            try:
                devices[name] = stack.enter_context(mido.open_input(name))
            except (OSError, RuntimeError, ValueError, EOFError) as exc:
                problem = str(exc)
        if not devices:
            raise ValueError(f'Cannot open MIDI inputs: {problem}')
        event = capture(win, devices, key, channel, mapping[key], delay)
    if event is None:
        return None
    number, received, port = event

    label = midi.LABELS[key]
    if key in ('play', 'loop'):
        if number > 112:
            raise ValueError('Choose a first note from 0 to 112.')
        first, loop = midi.note_ranges({**mapping, key: number}, slot_count)
        detail = f'Play {first}–{first+slot_count-1}  Loop {loop}–{loop+slot_count-1}'
    elif key in midi.CC_KEYS:
        detail = f'CC {number}'
    else:
        detail = f'Note {number}'
    accept = f'Assign {label}  {mapping[key]} -> {number}'
    proposal = midi.menu_assign(win, choose, mapping, key, number)
    if proposal is None:
        return None
    midi.validate(proposal)
    # A two-control swap was already confirmed in menu_assign.
    if any(proposal[k] != mapping[k] for k in midi.CC_KEYS if k != key):
        return proposal
    if choose(win, 'MIDI Learn / ' + label, [accept, 'Cancel'],
              message=f'{detail}  Ch {received}  {port}') == 0:
        return proposal
    return None
