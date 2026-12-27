"""One foreground audio comparison. No UI, peripheral setup or persistence."""
import time


def configure(args):
    args.pirate_audio = args.oled = args.lcd = args.rgb = False
    args.pirate_buttons = 'off'
    args.joystick = args.button_matrix = False
    args.gpio = None
    args.bank_program = 'Off'
    args.autosave = args.sample_autosave = False
    args.audio_report = args.dropout_report = False


def dispatch(hub, event):
    """Use normal HID mapping, gates and releases without any modal actions."""
    import calculator
    key, profile, _ = event
    controls = hub.controls
    action = profile['keys'].get(key, controls.keymap.get(key))
    if action in calculator.NAVIGATE or action in ('Open menu', 'Save bank'):
        return
    if action in ('Volume up', 'Volume down'):
        level = controls.gain.level + (1 if action == 'Volume up' else -1)
        controls.gain.level = min(100, max(0, level))
        return
    hub.dispatch(event)


def run(stack, active, stopping, bank, gain, monitor, args, headless_pads):
    pads = None
    if headless_pads:
        from controllers import Hub
        from terminal_ui import Controls
        # Controls is the shared pad action model. No terminal session, menu
        # navigation, input echo handling or screen refresh is started.
        controls = Controls(bank, gain, args.calculator, args.keymap)
        controls.headless = True
        pads = Hub(controls, args.numpad, args.exclusive_numpad, args.extra_pads)
        stack.callback(pads.close)
    print(f'Audio diagnostic | {monitor.rate} Hz | {monitor.block} frames '
          f'({1000*monitor.block/monitor.rate:.2f} ms) | No screens', flush=True)
    print(f'Input {monitor.names[0]} | Output {monitor.names[1]}', flush=True)
    print('Changes and recordings stay in RAM. Ctrl+C stops and prints timing.', flush=True)
    previous = None
    check = 0.
    while active():
        if stopping():
            return
        now = time.monotonic()
        if now >= check:
            # Port labels can include the last note. Do not log every note.
            host = bank.midi_host
            state = (getattr(host, 'status', host) or 'off', pads.status() if pads else 'off',
                     monitor.reconnecting, getattr(getattr(bank, 'inputs', None), 'error', ''))
            if state != previous:
                midi, hid, retry, error = state
                print(f'MIDI {midi} | HID {hid}' + (f' | Reconnecting {retry}' if retry else '')
                      + (f' | Input offline {error}' if error else ''), flush=True)
                previous = state
            check = now + .5
        event = pads.poll() if pads else None
        if event:
            dispatch(pads, event)
        else:
            time.sleep(.01)
    raise RuntimeError('Audio stream stopped')


def summary(monitor, bank):
    """Format after stream shutdown, never from a callback."""
    lines = [f'Audio diagnostic ended after {time.monotonic()-monitor.start:.1f} s']
    for i, label in enumerate(('Input', 'Output')):
        stats = monitor.stats[i]
        lines.append(f'{label} {monitor.names[i]} | {stats.callbacks} callbacks | '
                     f'{stats.over_budget} over budget | {stats.exceptions} errors')
        if stats.callbacks:
            lines.append(stats.timing_line(label))
            lines.append(f'{label} peak {stats.longest*1000:.2f} ms | '
                         f'longest gap {stats.max_gap*1000:.2f} ms')
    lines.append(f'Input overflows {monitor.stats[0].counts[0]} | '
                 f'Output underflows {monitor.stats[1].counts[2]}')
    if any(monitor.losses):
        lines.append('Stream losses input/output ' + '/'.join(map(str,monitor.losses)))
    lines.append(f'Direct pad events {bank.trigger_count} | Rejected {bank.rejected}')
    print('\n'.join(lines), flush=True)
