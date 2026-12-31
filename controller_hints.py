"""Read the actual held modifiers, without consuming events or starting timers."""
from typing import NamedTuple

import calculator
from controller_setup import port_id
import sequence_controls as sq


class Hint(NamedTuple):
    title: str
    rows: tuple  # Up to four (key, action) pairs in priority order.
    short: tuple  # Two lines for the character LCD.

    def line(self, width):
        if width < 54 and self.title == 'Key Mode':
            lr, ud = (k for k, _ in self.rows[:2])
            text = f'{lr} st  {ud} oct'
            if len(text) <= width:
                return text + ('  Pad layer' if len(text)+11 <= width else '')
        parts = [self.title]
        for key, action in self.rows:
            piece = f'{key} {action}'
            if sum(map(len, parts)) + len(parts)*3 + len(piece) > width:
                break
            parts.append(piece)
        if len(parts) == 1:
            return '  '.join(self.short)[:width]
        return '   '.join(parts)


def _mapping(b, button, controls):
    if isinstance(button, tuple) and len(button) == 3:
        source = button[0]
        port = getattr(getattr(b, 'midi_host', None), 'ports', {}).get(source)
        name = getattr(port, 'name', source)
        profile = b.midi_devices.get(port_id(name)) if b.device_maps else None
        m = (profile or {}).get('mapping') or b.mapping
        return (('CC%d/%d' % (m['strip_left'], m['strip_right']),
                 'CC%d/%d' % (m['strip_up'], m['strip_down'])), {sq.PLAY: 'CC%d' % m['seq_play']})
    keys = getattr(controls, 'keymap', calculator.DEFAULTS)
    overrides = {}
    if isinstance(button, tuple):
        hub = getattr(b, 'pad_hub', None)
        for _, config, source in tuple(getattr(hub, 'queue', ())):
            if source == button[0]:
                overrides = config['keys']
                if config.get('gamepad'):
                    keys = {}
                break
    nav = calculator.navigation_keys(keys, overrides)
    def pair(a, z):
        x, y = (nav.get('Navigate '+name) for name in (a, z))
        if x and y and (x, y) != (a, z):
            return f'{x}/{y}'
        return a+'/'+z
    labels = {}
    for mapping in (overrides, keys):
        for key, action in mapping.items():
            if action in (sq.PLAY, sq.UNDO, 'Undo', 'Undo latest') and overrides.get(key, action) == action:
                labels.setdefault('Undo' if action == 'Undo latest' else action, key)
    return (pair('Left', 'Right'), pair('Up', 'Down')), labels


def _tempo_hint(lr, ud, labels, pattern, mode):
    action, short_action = {sq.CURSOR: ('Move cursor', 'cursor'),
                            sq.PREVIEW: ('Preview hits', 'preview'),
                            sq.JUMP: ('Jump / cue step', 'jump')}[mode]
    rows = [(ud, action), (lr, '0.1 BPM')]
    compact = []
    for action, text, short in (('Undo', 'SQ undo', 'undo'), (sq.UNDO, f'Clear P{pattern}', 'clear')):
        if action in labels:
            key = labels[action]
            rows.append((key, text))
            compact.append(key.removeprefix('Key ').replace('Row ', '#') + ' ' + short)
    lines = ((ud if len(ud)+len(short_action) < 16 else 'Up/Down') + ' ' + short_action,
             (lr if len(lr) <= 8 else 'L/R') + ' 0.1 BPM')
    if compact:
        keys = ' '.join(compact)
        lines = (lines[0], keys if len(keys) <= 16 else 'Undo / Clear P'+str(pattern))
    return Hint('Tap tempo', tuple(rows), lines)


def current(b, controls=None):
    """Call on the control loop. Never change which action a key will perform."""
    rec = b.record_button
    if b.recording or b.dialog_open or getattr(b, 'keypad_menu', None):
        return None
    if rec.source is not None:
        if rec.down is not None and not rec.used and not rec.latched and rec.pending:
            _, labels = _mapping(b, rec.source, controls)
            play = labels.get(sq.PLAY, 'Seq play')
            return Hint('Record', (('Hold pad', 'Sample'), (play, 'Record sequence')),
                        ('ARM Hold pad', 'Seq play=SQ rec'))
        return None
    if button := b.library_steps.button:
        (_, ud), _ = _mapping(b, button, controls)
        if button[0] == 'hat':
            ud = '+/-'
        return Hint('Sample library', ((ud, 'Next/prev WAV'),),
                    ('Sample library', 'Up next/Dn prev'))
    if b.clipboard_holds:
        actions = tuple(b.clipboard_holds.values())
        if len(actions) == 1:
            verb = actions[0].split()[0]
            target = 'Source' if verb == 'Copy' else 'Destination'
            if actions[0] in calculator.PAIR_ACTIONS:
                verb += ' A+B'
            return Hint(verb, (('Pad', target), ('Release', 'Cancel')),
                        (verb+' + pad', target+' pad'))
        if len(actions) == 2 and set(actions) == set(calculator.PAD_CLIPBOARD):
            sources = {src for src, _ in b.clipboard_holds}
            hub = getattr(b, 'pad_hub', None)
            if any(sources == {src} and getattr(pad, 'reboot_keys', None)
                   for pad, _, src in tuple(getattr(hub, 'queue', ()))):
                return Hint('Save & reboot', (('Add Undo', 'Hold for 3s'),),
                            ('Save & reboot', 'Add Undo for 3s'))
        return Hint('Clipboard', (('Hold', 'Only one key'),), ('Copy or paste', 'Hold one key'))
    if b.key_mode_holds or b.tempo_holds:
        with b.lock:
            tempo = bool(b.tempo_holds)
            button = next(reversed(b.tempo_holds or b.key_mode_holds), None)
        if button is None:
            return None
        (lr, ud), labels = _mapping(b, button, controls)
        if tempo:
            return _tempo_hint(lr, ud, labels, b.seq.edit+1, b.tempo_steps)
        layers = 'Pick layers' if b.max_voices >= 2 else 'Pick sample'
        if b.chromatic is not None and b.layer_slot is None and not b.slice_count and b.max_voices >= 2:
            layers = 'Add layer B' if b.pad_ab else 'Add second pad'
        a = lr if len(lr) <= 12 else 'L/R'
        z = ud if len(ud) <= 12 else 'U/D'
        return Hint('Key Mode', ((lr, 'Semitone'), (ud, 'Octave'), ('Pad', layers)),
                    (a+' st', z+' oct'))
    hat = getattr(getattr(b, 'panel', None), 'hat_hint', None)
    if hat:
        return hat
    router = getattr(controls, 'keypad_router', None)
    if router and router.held:
        key = str(router.held[1][0])
        rows = (('Hold', 'Menu'), ('Enter', 'Stop all'))
        if not router.headless:
            rows += (('9', 'Key Mode'),)
        return Hint('Shift ' + key, rows, ('Hold for menu', 'Enter Stop all'))
    return None


def hat_shift(gesture, key, chords):
    options = tuple((chord.replace(key, ''), action) for chord in chords if key in chord
                    and (action := gesture.binding(chord)) != 'Off')
    if options:
        short = tuple((k+' '+a)[:16] for k, a in options)
        return Hint(key+' Shift', options, (short[0], short[1] if len(short)>1 else ''))
