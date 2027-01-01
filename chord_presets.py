"""Named chord setups. The five performance modes keep their MIDI numbers."""
import json
import sys

import audio_settings
import bgwxchords as chords
from preset_files import PresetFiles, valid_name


FACTORY = {
    'Korg Classic': {},
    'Korg Double': dict(chord_double=True),
    'Minor Roll': dict(chord_scale='Natural Minor', chord_timing='Roll', chord_roll=28),
    'Dorian Ninths': dict(chord_preset='Scale Keys', chord_scale='Dorian',
                          chord_seventh=True, chord_ninth=True),
    'Major Triads': dict(chord_preset='Scale Keys'),
    'Minor Sevenths': dict(chord_preset='Keys', chord_shape='Min7'),
    'Soft Maj7': dict(chord_preset='Keys', chord_shape='Maj7',
                      chord_timing='Humanize', chord_humanize=4, chord_humanize_timing=8),
    'Sus4 and Bass': dict(chord_preset='Keys', chord_shape='Sus4', chord_bass=True),
}
FILES = PresetFiles('chord-presets', '.json')
DEFAULT = 'chord-default.json'
names = FILES.names


def snapshot(values):
    """Keep only generator parameters, including those hidden in the current mode."""
    import preferences
    result = {}
    for key in chords.OPTIONS:
        value = values.get(key)
        preferences.FIELDS[key].check(value)
        result[key] = value
    return result


def validated(values, *, legacy=True):
    """Only upgrade a complete older setup. Reject partial or unknown fields."""
    if not isinstance(values, dict):
        raise ValueError('Invalid chord settings')
    if legacy and values.keys() == chords.OPTIONS.keys() - chords.BUTTON_OPTIONS.keys():
        values = values | chords.BUTTON_DEFAULTS
    elif values.keys() != chords.OPTIONS.keys():
        raise ValueError('Invalid chord settings')
    return snapshot(values)


def freeze(values):
    """Validate embedded settings before a project or preset can go live."""
    return tuple(validated(values).items())


def current(bank):
    # MIDI and the control strip can change values after opening Settings.
    with bank.lock:
        return bank.chords.settings.copy()


def factory(name):
    if name not in FACTORY:
        raise ValueError('Unknown factory preset')
    return snapshot(dict(chords.DEFAULTS, chord_enabled=True, **FACTORY[name]))


def summary(values):
    parts = [values['chord_preset']]
    if parts[0] in chords.SCALED:
        parts.extend((values['chord_tonic'], values['chord_scale']))
    else:
        parts.append(values['chord_shape'])
    if values['chord_double']:
        parts.append('2 octaves')
    timing = values['chord_timing']
    if timing == 'Roll':
        gap = values['chord_sync']
        parts.append('Pre-roll ' + (gap if gap != 'Off' else f"{values['chord_roll']} ms"))
    elif timing == 'Humanize':
        parts.append(f"Humanize {values['chord_humanize_timing']} ms ±{values['chord_humanize']}")
    if not values['chord_enabled']:
        parts.insert(0, 'Off')
    return ' '.join(parts)


def suggestion(values):
    mode = values['chord_preset']
    base = (values['chord_tonic'] + ' ' + values['chord_scale'] if mode in chords.SCALED
            else mode + ' ' + values['chord_shape'])
    if values['chord_timing'] != 'Off':
        base += ' ' + values['chord_timing']
    if values['chord_double']:
        base += ' x2'
    return FILES.suggest(base)


def load(name, builtin=False):
    if builtin:
        return factory(name)
    path = FILES.path(name)
    if not path.is_file() or path.stat().st_size > 16384:
        raise ValueError('Missing or oversized chord preset')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, RecursionError) as exc:
        raise ValueError('Unreadable chord preset. Current settings kept.') from exc
    if not isinstance(data, dict) or type(data.get('version')) is not int or data['version'] not in (1, 2, 3):
        raise ValueError('Unknown chord preset version')
    values = data.get('settings')
    if data['version'] == 1 and isinstance(values, dict):
        chords.upgrade_timing(values)
        values.setdefault('chord_sync', 'Off')
    return validated(values, legacy=data['version'] < 3)


def save(name, values, *, replace=False):
    data = dict(version=3, settings=snapshot(values))
    with FILES.writing(name, replace) as out:
        out.write((json.dumps(data, sort_keys=True, indent=2)+'\n').encode())


def default():
    path = audio_settings.ROOT / DEFAULT
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
        raise ValueError('Invalid chord default file')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, RecursionError) as exc:
        raise ValueError('Unreadable chord default') from exc
    if (not isinstance(data, dict) or data.get('version') != 1
            or not valid_name(data.get('name')) or type(data.get('factory')) is not bool):
        raise ValueError('Invalid chord default')
    return data['name'], data['factory']


def set_default(name=None, builtin=False):
    if name is None:
        (audio_settings.ROOT / DEFAULT).unlink(missing_ok=True)
        return
    load(name, builtin)  # Reject a damaged preset before changing the startup choice.
    audio_settings.save(DEFAULT, json.dumps(dict(version=1, name=name, factory=builtin)))


def startup(fallback):
    try:
        selected = default()
        return load(*selected) if selected else fallback
    except (OSError, ValueError) as exc:
        print(f'Chord default unavailable ({exc}). Using saved Chords settings.', file=sys.stderr)
        return fallback


def delete(name):
    if default() == (name, False):
        raise ValueError('Clear or change the global default before deleting this preset')
    FILES.delete(name)
