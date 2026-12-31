import json
import performance_cc
from pad_layout import STANDARD_SLOTS
import bgwxchords
import audio_settings as settings

from live_controls import CONTROLS

NOTE_NAMES = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')


def note_name(number):
    """Use scientific pitch names (MIDI 60 is middle C, C4) on all screens."""
    octave, step = divmod(number, 12)
    return NOTE_NAMES[step] + str(octave-1)


def shift_note_name(name, semitones):
    """Shift a sounding note label, including sharp notes and negative octaves."""
    if not name:
        return name
    split = 2 if name[1:2] == '#' else 1
    number = (int(name[split:])+1)*12 + NOTE_NAMES.index(name[:split])
    return note_name(number + semitones)


CC_PRESS_MIN = 2
ARROW_PRESS_MIN = 120
ARROW_RELEASE_MAX = 110
ARROWS = {"left": (-1, 0), "right": (1, 0), "down": (0, 1), "up": (0, -1)}

STRIP_ARROWS = {'strip_' + k: delta for k, delta in ARROWS.items()}
OLD_SWITCHES = ('key_mode', 'solo', 'mute', 'velocity')

BASE = dict(play=48, loop=64, pedal=64, sync=69, root=60)
CC_DEFAULTS = {**{k: spec.cc for k, spec in CONTROLS.items()}, 'key_mode': 20, 'seq_play': 96, 'seq_record': 97,
               'seq_undo': 24, 'panel_menu': 68, 'strip_knob': 22, 'layer_a': 50, 'layer_b': 51,
               'strip_left': 90, 'strip_right': 91, 'strip_down': 92, 'strip_up': 93,
               'left': 98, 'right': 99, 'down': 101, 'up': 100, **{k:s[0] for k,s in performance_cc.FIELDS.items()},
               **{k: spec[0] for k, spec in bgwxchords.CC.items()}}
DEFAULTS = {**BASE, **CC_DEFAULTS}
CC_KEYS = ('pedal', 'sync', *CC_DEFAULTS)
PAD_LAYER_KEYS = ('layer_a', 'layer_b')


def mapping_fields(fields, pad_ab):
    """Hide the two side selectors while retaining the complete saved map."""
    return [k for k in fields if pad_ab or k not in PAD_LAYER_KEYS]


SPLIT_TITLE = 'Keyboard/Pad Channel split'
PAD_CHANNEL = 10


def validate_channels(pad_channel, keyboard_channel):
    """Public channels are one-based. Zero means all non-pad channels."""
    if type(pad_channel) is not int or not 1 <= pad_channel <= 16:
        raise ValueError('Pad channel must be 1 to 16')
    if type(keyboard_channel) is not int or not 0 <= keyboard_channel <= 16:
        raise ValueError('Keyboard channel must be 1 to 16 or 0 for all others')
    if keyboard_channel == pad_channel:
        raise ValueError('Choose different pad and keyboard channels')


def note_ranges(mapping, count):
    """Fit both ranges on MIDI 0–127 without rewriting saved controller maps."""
    play, loop = mapping['play'], mapping['loop']
    if count == STANDARD_SLOTS:
        return play, loop
    last = 128 - count
    play, loop = min(play, last), min(loop, last)
    if abs(play - loop) < count:
        # Keep play in place. Move loops to the nearest free range on
        # their original side, or across play if that would exceed 0–127.
        delta = count if mapping['loop'] > mapping['play'] else -count
        loop = play + delta if 0 <= play + delta <= last else play - delta
    return play, loop


def validate(mapping):
    if not isinstance(mapping, dict) or set(mapping) != set(DEFAULTS):
        raise ValueError('Missing or unknown MIDI assignment')
    for key,value in mapping.items():
        limit = 112 if key in ('play','loop') else 127
        if type(value) is not int or not 0 <= value <= limit:
            raise ValueError(f'{key} must be 0 to {limit}')
    if abs(mapping['play']-mapping['loop']) < STANDARD_SLOTS or len({mapping[k] for k in CC_KEYS}) != len(CC_KEYS):
        raise ValueError('Note ranges or CC assignments overlap')
    return mapping


def load():
    mapping = json.loads(settings.read('midi.json', json.dumps(DEFAULTS)))
    return upgrade(mapping)


def upgrade(mapping):
    if isinstance(mapping, dict) and BASE.keys() <= mapping.keys() <= DEFAULTS.keys():
        # Migrate only the complete old default block when its new range is free.
        if (not STRIP_ARROWS.keys() & mapping.keys()
                and all(mapping.get(k) == 90+i for i,k in enumerate(OLD_SWITCHES))
                and not {mapping.get(k) for k in CC_KEYS if k not in OLD_SWITCHES}
                .intersection(CC_DEFAULTS[k] for k in OLD_SWITCHES)):
            mapping.update({k: CC_DEFAULTS[k] for k in OLD_SWITCHES})
        # Keep custom pedals and reserve the other controls' defaults.
        used = [mapping[k] for k in CC_KEYS if k in mapping]
        spare = (n for n in (*range(102, 120), *range(20, 102), *range(20)) if n not in used and n not in CC_DEFAULTS.values())
        for key, cc in CC_DEFAULTS.items():
            if key not in mapping:
                mapping[key] = next(spare) if cc in used else cc
    return validate(mapping)


def assign(mapping, key, number, confirm):
    # Stage both sides together. Notes and CCs have independent namespaces.
    other = next((k for k in CC_KEYS if k != key and mapping[k] == number), None) if key in CC_KEYS else None
    proposal = dict(mapping, **{key: number})
    if other:
        title = f'Replace {LABELS[other]} {number}?'
        detail = f'{LABELS[key]} {number}, {LABELS[other]} {mapping[key]}'
        if not confirm(title, detail):
            return None
        proposal[other] = mapping[key]
    return proposal


def menu_assign(win, choose, mapping, key, number):
    def confirm(title, detail):
        return choose(win, title, ['Replace and swap', 'Cancel'], message=detail) == 0
    return assign(mapping, key, number, confirm)


def configure(mido):
    print('MIDI inputs:', *mido.get_input_names(), sep='\n  ')
    print('Enter a MIDI number or press Enter to keep the current value.')
    try:
        mapping = load()
    except ValueError:
        print('Invalid saved mapping. Starting with defaults.')
        mapping = DEFAULTS.copy()
    for key,label in LABELS.items():
        value = input(f'{label} [{mapping[key]}]: ').strip()
        if value:
            def confirm(title, detail):
                return input(f'{title} {detail} [y/N] ').strip().lower() in ('y', 'yes')
            mapping = assign(mapping, key, int(value), confirm) or mapping
    settings.save('midi.json',json.dumps(validate(mapping)))
    print('Saved MIDI settings.')


LABELS = {
    **{k: spec[1] + ' CC' for k, spec in bgwxchords.CC.items()},
    **{k:s[1] + ' CC' for k,s in performance_cc.FIELDS.items()},
    **{key: f'Menu {key} CC' for key in ARROWS},
    **{'strip_'+key: f'Strip {key} CC' for key in ARROWS},
    'strip_knob': 'Strip knob CC', 'panel_menu': 'Screen menu CC',
    'seq_play': 'Sequencer play/stop CC', 'seq_record': 'Sequencer record CC',
    'seq_undo': 'Sequencer undo CC',
    'layer_a': 'Layer A CC', 'layer_b': 'Layer B CC',
    'play': 'First play note', 'loop': 'First loop note',
    'pedal': 'Record CC', 'sync': 'Sync CC', 'root': 'Key Mode root', 'key_mode': 'Key Mode CC',
    **{k: spec.label + ' CC' for k, spec in CONTROLS.items()},
}


def learn_number(field, msg):
    if field in CC_KEYS:
        if msg.type == 'control_change' and msg.control < 120:
            return msg.control
    elif msg.type == 'note_on' and msg.velocity:
        return msg.note
    return None


class Editor:
    """Capture input while the mapping menu owns MIDI. Never write from callbacks."""

    def __init__(self, bank):
        self.bank = bank
        self.field = None
        self.pending = None
        self.latest = None

    def __enter__(self):
        with self.bank.lock:
            if self.bank.recording or self.bank.pedal or self.bank.sustain or self.bank.midi_editor is not None:
                raise ValueError('Release pedals and finish recording')
            self.bank.key_mode_holds.clear()
            self.bank.record_button.cancel_chord()
            self.bank.midi_editor = self
        return self

    def __exit__(self, *exc):
        with self.bank.lock:
            self.bank.midi_editor = None

    def arm(self, field):
        with self.bank.lock:
            self.field = field
            self.pending = None

    def receive(self, msg, source='MIDI', profile=None):
        # Bank.midi holds the lock. Only the UI resolves names or formats text.
        if msg.type == 'control_change' or (msg.type == 'note_on' and msg.velocity):
            self.latest = (msg, source, profile)
        if self.field is None:
            return
        value = learn_number(self.field, msg)
        if value is None:
            return
        self.pending = (self.field, value)
        self.field = None

    def activity(self, values):
        """Show the last input against the pending map or its device override."""
        latest = self.latest
        if not latest:
            return None, 'Play a note or move a CC', ''
        msg, source, profile = latest
        override = profile and profile.get('mapping')
        mapping = override or values
        name = (profile and profile.get('alias')) or source
        details = f"Ch {getattr(msg, 'channel', 0) + 1}  {name}"
        if override:
            details = 'Device map  ' + details
        key = None
        label = 'Unmapped'
        if msg.type == 'control_change':
            message = f'CC {msg.control}={msg.value}'
            key = next((k for k in CC_KEYS if mapping[k] == msg.control), None)
            if key in PAD_LAYER_KEYS and not self.bank.pad_ab:
                key, label = None, 'Per-pad A/B off'
            elif key:
                label = LABELS[key].removesuffix(' CC')
        else:
            message = f'Note {msg.note} v{msg.velocity}'
            first, loop = note_ranges(mapping, self.bank.slot_count)
            route = self.bank.note_route(getattr(msg, 'channel', 0))
            if route == 'ignore':
                label = 'Outside split'
            elif route == 'keys':
                key, label = 'root', f"Key {msg.note - mapping['root']:+d}"
            elif loop <= msg.note < loop + self.bank.slot_count:
                key, label = 'loop', f"Loop {msg.note - loop + 1:02d}"
            elif first <= msg.note < first + self.bank.slot_count:
                key, label = 'play', f'Pad {msg.note - first + 1:02d}'
            elif msg.note == mapping['root']:
                key, label = 'root', 'Key root'
        return key, f'{message}  {label}', details

    def take(self):
        with self.bank.lock:
            result, self.pending = self.pending, None
            return result
