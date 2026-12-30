"""Additional live MIDI assignments. Existing controller maps keep their numbers."""
from dataclasses import replace
import sequence_controls as sq

# (CC, label, minimum, maximum)
PAD = {
    'pitch': (86, 'Pad pitch (semitones)', -24, 24),
    'fine': (87, 'Pad fine tune (cents)', -100, 100),
    'mode': (102, 'Playback mode', 0, 2),
    'choke': (103, 'Choke group', 0, 16),
    'crossfade': (104, 'Loop crossfade (ms)', 0, 100),
    'transpose': (105, 'Key Mode transpose', -24, 24),
    'cents': (106, 'Key Mode fine tune', -100, 100),
}
OUTPUT = {'master': (88, 'Master volume', 0, 100), 'monitor': (89, 'Monitor level', 0, 100)}
FX = {name: (107+i, label, low, high) for i, (name, label, low, high) in enumerate((
    ('reverb','Reverb',0,100), ('delay','Delay',0,100), ('delay_ms','Delay time',10,2000),
    ('feedback','Delay feedback',0,90), ('lowpass','Low-pass',0,20000), ('highpass','High-pass',0,20000),
    ('compressor','Compressor',0,100), ('limiter','Limiter',0,100)))}
FIELDS = {**PAD, **OUTPUT, **FX, 'loop_latch': (115,'Loop latch',0,1),
          'metronome': (116,'Metronome',0,1), 'swing': (117,'Swing',0,50),
          'gate_ms': (118,'Gate duration threshold',0,60000), 'monitor_mode': (119,'Monitor mode',0,2)}


def decode(key, raw):
    _, _, low, high = FIELDS[key]
    if low < 0:
        return round((raw-64)*high/(64 if raw < 64 else 63))
    return low + round(raw*(high-low)/127)


def apply(bank, key, button, raw):
    label = FIELDS[key][1]
    value = decode(key, raw)
    i = bank.setting_slot()
    if key in PAD:
        from samples import edit
        if key == 'mode':
            value = ('one-shot','gate','loop')[raw*3//128]
        if getattr(bank.pads[i], key) != value or bank.linked_pair(i):
            try:
                edit(bank, i, 'settings', {key:value})
            except ValueError as exc:
                return str(exc)
    elif key in OUTPUT or key in FX or key == 'monitor_mode':
        bank.pending_cc[key] = value
    elif key in ('metronome','loop_latch'):
        current = (bank.seq.metronome if key == 'metronome' else
                   bank.control_slot in bank.seq.launches or any(bank.looping[j] for j in bank.linked_pair(i) or (i,)))
        value = bank._cc_switch(button, raw, current)
        if value is not None:
            if key == 'metronome' and value != current:
                return sq.perform(bank, sq.CLICK, value)
            if key == 'loop_latch' and not bank.control_loop(i, value):
                return 'Loop unavailable'
    elif key == 'swing':
        if bank.readonly:
            return 'Read-only project'
        bank.seq.set_swing(bank, value, button)
    else:
        bank.gate_ms = value
    return f'{label} {value}' if value is not None else ''


def flush(bank, gain, *, persist_volume=True):
    """Run storage, monitor locking and effect allocation on the control thread."""
    with bank.lock:
        if not bank.pending_cc:
            return
        changes, bank.pending_cc = bank.pending_cc, {}
    fx = {k:v for k,v in changes.items() if k in FX}
    if fx and any(getattr(bank.bus.fx,k) != v for k,v in fx.items()):
        bank.set_effects(replace(bank.bus.fx, **fx))
    for key, value in changes.items():
        if key == 'master':
            if not persist_volume:
                gain.level = value
                continue
            from audio_settings import adjust_master
            try:
                gain.level = adjust_master(gain, f'v {value}')
            except OSError as exc:
                bank.live_notice = str(exc)
        elif key in ('monitor','monitor_mode'):
            router = getattr(bank, 'inputs', None)
            if router is None:
                bank.live_notice = 'Monitoring requires an input'
            elif key == 'monitor':
                router.set_monitor(value)
            else:
                router.set_monitor(router.last_level if value else 0, value == 1)
