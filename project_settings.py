"""Musical project state, separate from device preferences and live transport.

The sampler owns the live values. Snapshots are taken under its lock on the
control or storage thread. No callback reads a file or serializes a setting.
"""
import chord_presets
import loop_launch
from pad_layout import MAX_SLOTS, PIANO_SIZE, bank_size
from sound_layers import pack_balance, unpack_balance


def mix(bank):
    # Song sections can temporarily substitute a mute group. Store the mix
    # that Stop will restore, independent of which step was playing at Save.
    initial = bank.seq._initial_mix
    return initial[1:] if initial else (bank.mute, bank.solo)


def _master(bank):
    gain = getattr(bank, 'output_gain', None)
    return gain.level if gain is not None else getattr(bank, 'project_master', None)


def _layers(bank):
    primary = bank.chromatic
    if primary is None or not bank.pad_ready(primary):
        return None, None, 50, 0, 0
    # Native A+B is already attached to this pad. Only the older cross-pad
    # pairing belongs in the list of numbered Key Mode assignments.
    second = bank._legacy_layer
    if second is not None and not bank.lengths[second]:
        second = None
    return (primary, second, bank.layer_balance if second is not None else 50,
            bank.key_octave, bank.slice_count)


def _saved_layers(bank):
    """Keep an inactive assignment across autosaves until the player changes it."""
    if bank.parked_keys is None:
        return _layers(bank)
    first, second, balance, octave, slices = bank.parked_keys
    for i in (first, second):
        if i is not None and not bank.pad_ready(i):
            if i not in bank.parked_b or not bank.parked_b[i].frames:
                return _layers(bank)
    if bank.chromatic == first:
        return first, second, balance, bank.key_octave, bank.slice_count
    if bank.chromatic is None and not bank.pad_ready(first):
        return first, second, balance, octave, slices
    return _layers(bank)


def snapshot(bank, slots=None):
    mute, solo = mix(bank)
    primary, secondary, balance, octave, slices = _saved_layers(bank)
    return dict(version=1, master=_master(bank), sync=bank.sync, muted_choke=bank.muted_choke,
                metronome=bank.seq.metronome, mute=sorted(mute), solo=sorted(solo),
                chords=bank.chords.project_settings.copy(), primary=primary, secondary=secondary,
                octave=octave, slices=slices, loop_launch=bank.loop_launch[:max(PIANO_SIZE, slots or bank.slot_count)],
                **pack_balance(balance))


def _signature(bank):
    mute, solo = mix(bank)
    layers = _layers(bank)
    # A solo pad audition is a performance gesture, like selecting a pad.
    # Save it on explicit Save, without blocking the next Program Change.
    if layers[1] is None and bank.layer_slot is None and not layers[4]:
        layers = None
    return (_master(bank), bank.sync, bank.muted_choke, bank.seq.metronome,
            frozenset(mute), frozenset(solo), layers, tuple(bank.pad_balances),
            tuple(bank.chords.project_settings.values()))


def initialize(bank):
    """Capture launch defaults once, before the first file replaces them."""
    if bank.project and hasattr(bank, 'output_gain'):
        bank.output_gain.project_active = True
    bank.project_defaults = dict(snapshot(bank), primary=None, secondary=None, balance=50,
                                 octave=0, slices=0, metronome=False, mute=[], solo=[])
    bank.project_defaults.pop('balance_tenths', None)
    bank.project_defaults['loop_launch'] = ['Now'] * MAX_SLOTS
    baseline(bank)


def baseline(bank):
    bank.project_signature = _signature(bank)


def launch(bank, keys, sync, chords):
    """Explicit command-line choices outrank a saved project at startup."""
    if keys:
        if keys > bank.slot_count:
            bank.resize_slots(bank_size(keys))
        bank.parked_keys = None
        bank.selected = bank.chromatic = keys - 1
        bank.layer_slot, bank._legacy_balance = None, 50
        bank.key_octave = bank.slice_count = 0
        bank.chords.follow(bank)
    if sync is not None:
        bank.set_sync(sync)
    if chords is not None:
        bank.chords._apply(bank, {'chord_enabled': chords})
    baseline(bank)


def observe(bank):
    """Include mixer-only edits in the existing dirty, autosave and race guards."""
    if not hasattr(bank, 'project_signature') or bank.readonly:
        return
    with bank.lock:
        current = _signature(bank)
        if bank.project_signature != current:
            bank.project_signature = current
            bank.version += 1


def validate(data, lengths):
    """Check all references and ranges before stopping the current project."""
    def integer(value, low, high):
        return type(value) is int and low <= value <= high

    def valid_pad(value):
        return integer(value, 0, len(lengths)-1)

    if not isinstance(data, dict) or not integer(data.get('version'), 1, 1):
        raise ValueError('Unknown project settings version')
    if (any(type(data.get(k)) is not bool for k in ('sync', 'metronome', 'muted_choke'))
            or ('master' not in data or data['master'] is not None and not integer(data['master'], 0, 100))):
        raise ValueError('Invalid project mixer settings')
    for key in ('mute', 'solo'):
        pads = data.get(key)
        if (not isinstance(pads, list) or len(pads) > len(lengths)
                or not all(map(valid_pad, pads)) or len(set(pads)) != len(pads)):
            raise ValueError('Invalid project mute or solo slots')
    launches = data.get('loop_launch', [])
    if (not isinstance(launches, list) or len(launches) > MAX_SLOTS or
            any(mode not in loop_launch.MODES for mode in launches)):
        raise ValueError('Invalid project loop launch settings')
    a, b = data.get('primary'), data.get('secondary')
    unpack_balance(data)
    if (any(i is not None and (not valid_pad(i) or not lengths[i]) for i in (a, b))
            or not integer(data.get('octave'), 0, 1)
            or type(data.get('slices')) is not int or data['slices'] not in (0, 4, 8, 16)
            or (b is not None and (a is None or b == a or data['slices']))
            or (a is None and (data['slices'] or data['octave']))):
        raise ValueError('Invalid project Key Mode layers')
    return dict(data, chords=dict(chord_presets.freeze(data.get('chords'))))


def install(bank, data):
    """Publish a validated mix when the new audio, pads and sequencer are ready."""
    values = data or bank.project_defaults
    master = values['master']
    if master is None:
        master = bank.project_defaults['master']
    bank.project_master = master
    if master is not None and hasattr(bank, 'output_gain'):
        bank.output_gain.level = master
    bank.sync, bank.muted_choke = values['sync'], values['muted_choke']
    bank.mute, bank.solo = set(values['mute']), set(values['solo'])
    bank.seq.metronome = values['metronome']
    modes = values.get('loop_launch', [])
    bank.loop_launch = modes + ['Now'] * (MAX_SLOTS - len(modes))
    bank.chromatic, bank.layer_slot = values['primary'], values['secondary']
    bank.selected = bank.chromatic if bank.chromatic is not None else 0
    bank._legacy_balance = unpack_balance(values)
    bank.key_octave, bank.slice_count = values['octave'], values['slices']
    first, second = bank.chromatic, bank._legacy_layer
    hidden = first is not None and not bank.pad_ready(first)
    conflict = second is not None and (not bank.lengths[second] or
              bank.secondary_sound(first) is not None or bank.secondary_sound(second) is not None)
    bank.parked_keys = None
    if hidden or conflict:
        # Don't lock keys to a hidden B-only pad or play three sounds on re-enable.
        bank.parked_keys = (first, second, bank._legacy_balance, bank.key_octave, bank.slice_count)
        bank.layer_slot = None
        if hidden:
            bank.chromatic = None
            bank.key_octave = bank.slice_count = 0
    bank.chord_strip = False
    bank.chords.shared = bank.chords.bound = None
    bank.chords.settings = values['chords'].copy()
    bank.chords.follow(bank)
    baseline(bank)
