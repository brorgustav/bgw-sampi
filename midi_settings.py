import json
import audio_settings as settings

DEFAULTS = dict(play=48, loop=64, pedal=64, sync=80, root=60)


def validate(mapping):
    if not isinstance(mapping, dict) or set(mapping) != set(DEFAULTS):
        raise ValueError('Missing or unknown MIDI assignment')
    for key,value in mapping.items():
        limit = 112 if key in ('play','loop') else 127
        if type(value) is not int or not 0 <= value <= limit:
            raise ValueError(f'{key} must be 0 to {limit}')
    if abs(mapping['play']-mapping['loop'])<16 or mapping['pedal']==mapping['sync']:
        raise ValueError('Note ranges or CC assignments overlap')
    return mapping


def load():
    return validate(json.loads(settings.read('midi.json',json.dumps(DEFAULTS))))


def configure(mido):
    print('MIDI inputs:', *mido.get_input_names(), sep='\n  ')
    print('Enter a MIDI number or press Enter to keep the current value.')
    try:
        mapping = load()
    except ValueError:
        print('Invalid saved mapping. Starting with defaults.')
        mapping = DEFAULTS.copy()
    for key,label in zip(DEFAULTS,('First play note','First loop note','Record CC','Sync CC','Chromatic root')):
        value = input(f'{label} [{mapping[key]}]: ').strip()
        if value:
            mapping[key] = int(value)
    settings.save('midi.json',json.dumps(validate(mapping)))
    print('Saved MIDI settings.')


LABELS = {
    'play': 'First play note', 'loop': 'First loop note',
    'pedal': 'Record CC', 'sync': 'Sync CC', 'root': 'Chromatic root',
}


class Editor:
    """Capture input while the mapping menu owns MIDI. Never write from callbacks."""

    def __init__(self, bank):
        self.bank = bank
        self.field = None
        self.pending = None

    def __enter__(self):
        with self.bank.lock:
            if self.bank.recording or self.bank.pedal or self.bank.midi_editor is not None:
                raise ValueError('Release pedals and finish recording')
            self.bank.midi_editor = self
        return self

    def __exit__(self, *exc):
        with self.bank.lock:
            self.bank.midi_editor = None

    def arm(self, field):
        with self.bank.lock:
            self.field = field
            self.pending = None

    def receive(self, msg):
        # Bank.midi holds the lock. Capture only the first matching event.
        if self.field is None:
            return
        if self.field in ('pedal', 'sync'):
            if msg.type != 'control_change' or msg.control >= 120:
                return
            value = msg.control
        elif msg.type == 'note_on' and msg.velocity:
            value = msg.note
        else:
            return
        self.pending = (self.field, value)
        self.field = None

    def take(self):
        with self.bank.lock:
            result, self.pending = self.pending, None
            return result
