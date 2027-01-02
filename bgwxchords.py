"""Note generation from BGW's bgwxmidichords 0.9.2, independent of I/O.

Keep the Arduino scale, preset and extension order. No compiler, MIDI loopback
or external keyboard is required on the Pi. See chord_player for key lifetime.
"""
from typing import NamedTuple


PRESETS = ('Keys', 'CC Gate', 'CC Hold', 'Scale Keys', 'Korg')
TRIGGERED = ('CC Gate', 'CC Hold')
SCALED = ('Scale Keys', 'Korg')
TONICS = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')
SCALES = {
    'Major': (0, 2, 4, 5, 7, 9, 11),
    'Natural Minor': (0, 2, 3, 5, 7, 8, 10),
    'Dorian': (0, 2, 3, 5, 7, 9, 10),
    'Phrygian': (0, 1, 3, 5, 7, 8, 10),
    'Lydian': (0, 2, 4, 6, 7, 9, 11),
    'Mixolydian': (0, 2, 4, 5, 7, 9, 10),
    'Locrian': (0, 1, 3, 5, 6, 8, 10),
    'Major Blues': (0, 2, 3, 4, 7, 9),
    'Minor Blues': (0, 3, 5, 6, 7, 10),
    'Major Pentatonic': (0, 2, 4, 7, 9),
    'Minor Pentatonic': (0, 3, 5, 7, 10),
    'Bhairav': (0, 1, 4, 5, 7, 8, 11),
    'Ryukyu': (0, 4, 5, 7, 11),
    'Chinese': (0, 4, 6, 7, 11),
    'Bass Line': (0, 7, 10),
    'Whole Tone': (0, 2, 4, 6, 8, 10),
    '5th Interval': (0, 7),
}
SHAPES = {
    'Major': (0, 4, 7), 'Minor': (0, 3, 7), '7': (0, 4, 7, 10),
    'Maj7': (0, 4, 7, 11), 'Min7': (0, 3, 7, 10),
    'Dim': (0, 3, 6), 'Sus4': (0, 5, 7),
}
EXTENSIONS = ('chord_sixth', 'chord_seventh', 'chord_major7', 'chord_ninth')
WHITE = (0, 2, 4, 5, 7, 9, 11)
BLACK = (1, 3, 6, 8, 10)

# Quarter-note beats between successive tones. T is a triplet subdivision.
DIVISIONS = {'1/64': 1/16, '1/32T': 1/12, '1/32': 1/8, '1/16T': 1/6,
             '1/16': 1/4, '1/8T': 1/3, '1/8': 1/2, '1/4T': 2/3, '1/4': 1}

# Keep the stored switch and CC polarity. Each label names the resulting sound.
CHORD_VOICES = ('Poly-chords', 'Mono-chords')

# Keep the previous five play modes intact. All overrides are optional and
# apply to performance events, independently of the pad's release envelope.
BUTTON_OPTIONS = {
    'chord_buttons': ('Chord buttons', 'Held keys', ('Held keys', 'Next keys', 'Plain keys'),
                      'Change held keys, select for future keys, or turn single notes into chords once.'),
    'chord_retrigger': ('Chord retrigger', 'Whole chord', ('Whole chord', 'New notes'),
                        'Restart each tone on schedule or let shared notes keep ringing.'),
    'chord_release': ('Chord release', 'Auto', ('Auto', 'Keep chord', 'Stop chord', 'Restore root'),
                      'When the triggering button lifts, follow the play mode, hold, stop or play held roots.'),
    'chord_repeat_stops': ('Repeat stops chord', False, (),
                           'Tap the same chord button again to stop the chord it started.'),
    'chord_ext_retrigger': ('Extension retrigger', 'Whole chord',
                            ('Whole chord', 'New notes', 'Type held', 'Type up'),
                            'Replay the chord always, only add notes, or replay with a type button held or up.'),
    'chord_ext_release': ('Extension release', 'Auto', ('Auto', 'Keep', 'Remove'),
                          'Release an Add button to keep or remove its added tones. Auto follows Chord release.'),
    'chord_repeat_removes': ('Repeat removes ext', False, (),
                             'Tap an Add button again to remove just its tones.'),
}

# Choices, bounds and descriptions are shared by the terminal and LCD.
OPTIONS = {
    'chord_enabled': ('Enable chords', False, (), 'Play a sample in Key Mode or use the keyboard split.'),
    'chord_preset': ('Play mode', 'Korg', PRESETS, ''),
    'chord_double': ('Two octaves', False, (), 'Play each chord tone again one octave up. Uses more voices.'),
    'chord_tonic': ('Tonic', 'C', TONICS, 'Home note of the scale.'),
    'chord_scale': ('Scale', 'Major', tuple(SCALES), 'Choose one of the 17 BGW scales.'),
    'chord_shape': ('Chord type', 'Major', tuple(SHAPES), 'Starting chord for each root.'),
    'chord_mono': ('Chord voices', False, (), 'Poly lets chords overlap. Mono plays the newest chord. Korg white keys stay polyphonic.'),
    'chord_melody': ('White keys (st)', 0, (-24, 24), 'Transpose only the Korg melody. 0 keeps the original octave.'),
    'chord_black': ('Black keys (st)', 0, (-24, 24), 'Transpose the entire Korg chord without changing the melody or chord type.'),
    **BUTTON_OPTIONS,
    'chord_timing': ('Timing', 'Off', ('Off', 'Roll', 'Humanize'), 'Off plays together. Pre-roll spaces the notes evenly. Humanize varies the gaps.'),
    'chord_sync': ('Sync to tempo', 'Off', ('Off', *DIVISIONS), 'Pre-roll gap in note lengths. T means triplet. Off uses the saved millisecond gap.'),
    'chord_roll': ('Pre-roll (ms)', 12, (0, 127), 'Time between tones. The first note plays immediately. Editing this selects Pre-roll.'),
    'chord_humanize_timing': ('Humanize timing (ms)', 3, (0, 127), 'Spacing in Humanize mode. Adjusting it leaves Pre-roll unchanged.'),
    'chord_humanize': ('Variation (ms)', 2, (0, 127), 'Maximum random shift around Humanize timing. Editing this selects Humanize.'),
    'chord_timed_release': ('Time releases', False, (), 'Release gated notes in order. Letting go cancels tones that have not started.'),
    'chord_release_percent': ('Release time (%)', 50, (0, 100), 'Spacing of releases relative to the attack pattern.'),
    'chord_voicing': ('Voicing (st)', 0, (-12, 12), 'Lowest allowed interval from the root. 0 is neutral.'),
    'chord_inversion': ('Inversion', 0, (0, 3), 'Raise the lowest chord tones one octave.'),
    'chord_sixth': ('Add 6', False, (), 'Add a sixth.'),
    'chord_seventh': ('Add 7', False, (), 'Scale seventh, or flat seventh in Keys.'),
    'chord_major7': ('Add Maj7', False, (), 'Major seventh for a fixed chord.'),
    'chord_ninth': ('Add 9', False, (), 'Add the second scale degree to the voicing.'),
    'chord_bass': ('Bass root', False, (), 'Add the root one octave below.'),
}
DEFAULTS = {k: spec[1] for k, spec in OPTIONS.items()}
BUTTON_DEFAULTS = {k: DEFAULTS[k] for k in BUTTON_OPTIONS}
TIMING = frozenset(('chord_timing', 'chord_sync', 'chord_roll', 'chord_humanize', 'chord_humanize_timing',
                    'chord_timed_release', 'chord_release_percent'))
PRESET_HELP = {
    'Keys': 'Play the selected chord type on each key.',
    'CC Gate': 'Choose a root. Hold a chord button to play.',
    'CC Hold': 'Choose a root. Tap a chord button. Stop chords ends it.',
    'Scale Keys': 'Every key plays a chord on the nearest scale note.',
    'Korg': 'White keys play melody. Black keys play chords.',
}


def fields(field, number):
    return {key: (number(title, default, *values) if type(default) is int
                  else field(title, default, (False, True), labels=CHORD_VOICES) if key == 'chord_mono'
                  else field(title, default, values, labels=('Off', 'Pre-roll', 'Humanize')) if key == 'chord_timing'
                  else field(title, default, values))
            for key, (title, default, values, _) in OPTIONS.items()}


def upgrade_timing(values):
    """Translate a saved percentage of Roll once, before filling any new defaults."""
    percent = values.pop('chord_humanize_base', None)
    if 'chord_humanize_timing' not in values and (percent is not None or values.get('chord_timing') == 'Humanize'):
        roll = values.get('chord_roll', 12)
        percent = 50 if percent is None else percent
        if type(roll) is not int or type(percent) is not int or not 0 <= percent <= 100:
            raise ValueError('Invalid legacy chord timing')
        values['chord_humanize_timing'] = (roll * percent + 50) // 100
        values.setdefault('chord_humanize', 12)


def visible(key, settings):
    if key == 'chord_enabled':
        return True
    if not settings['chord_enabled']:
        return False
    preset = settings['chord_preset']
    if key == 'chord_buttons':
        return preset in ('Keys', 'Scale Keys')
    if key in ('chord_release', 'chord_repeat_stops'):
        return preset != 'Korg'
    if key in ('chord_roll', 'chord_sync'):
        return (settings['chord_timing'] != 'Humanize'
                and (key == 'chord_sync' or settings['chord_sync'] == 'Off'))
    if key == 'chord_humanize_timing':
        return settings['chord_timing'] != 'Off'
    if key in ('chord_timed_release', 'chord_release_percent'):
        return settings['chord_timing'] != 'Off' and (
            key == 'chord_timed_release' or settings['chord_timed_release'])
    if key in ('chord_tonic', 'chord_scale', 'chord_mono'):
        return preset in SCALED
    if key in ('chord_shape', 'chord_major7'):
        return preset not in SCALED
    return key not in ('chord_melody', 'chord_black') or preset == 'Korg'


def hint(key, settings):
    if key == 'chord_preset':
        return PRESET_HELP[settings[key]]
    if key == 'chord_release' and settings[key] == 'Auto':
        return {'CC Gate': 'Last button up stops the chord.',
                'CC Hold': 'Keep until the next trigger or Stop chords.'}.get(
                    settings['chord_preset'], 'Keep until the root key lifts.')
    return OPTIONS[key][3]


def edit(settings, key, value):
    """Match the hardware amount controls without changing restored defaults."""
    changes = {key: value}
    if key == 'chord_sync' and value != 'Off' and value != settings[key]:
        changes['chord_timing'] = 'Roll'
    if key in ('chord_roll', 'chord_humanize') and value != settings[key]:
        mode = 'Roll' if key == 'chord_roll' else 'Humanize'
        if value or settings['chord_timing'] == mode:
            changes['chord_timing'] = mode if value else 'Off'
    return changes


def timing(settings, count, seed, *, release=False, tempo=0):
    """BGWxChords timing grid in milliseconds. One dispatch, both layers."""
    mode = settings['chord_timing']
    if count < 2 or mode == 'Off' or (release and not settings['chord_timed_release']):
        return (0,) * count
    if mode == 'Roll' and settings['chord_sync'] != 'Off':
        gap = 60000 * DIVISIONS[settings['chord_sync']] / (tempo or 120)
        if release:
            gap *= settings['chord_release_percent'] / 100
        # Round each absolute onset to a sample frame at the voice boundary.
        return tuple(i * gap for i in range(count))
    base = settings['chord_roll' if mode == 'Roll' else 'chord_humanize_timing']
    amount = settings['chord_humanize']
    if release:
        scale = settings['chord_release_percent']
        base = (base * scale + 50) // 100
        amount = (amount * scale + 50) // 100
    if mode == 'Roll' or not (base or amount):
        return tuple(i * base for i in range(count))
    # Position each attack on the original grid, so jitter never accumulates.
    # The Arduino generator rounds signed division toward zero.
    times = [0]
    for i in range(1, count):
        seed = (seed * 2053 + 13849) & 0xffff
        jitter = int(((seed >> 8) - 128) * amount / 128)
        times.append(max(times[-1] + 2, i * base + jitter))
    return tuple(times)


def voicing(raw):
    """Match the two CC half-ranges exactly. CC64 is the neutral position."""
    if raw <= 64:
        return -(((64-raw)*12 + 32)//64)
    return ((raw-64)*12 + 31)//63


def melody_key(note):
    return note % 12 in WHITE


def _root(note, preset, tonic, steps):
    if preset == 'Korg':
        # The two rows advance independently from middle C. Keep counting
        # through short scales instead of resetting at the next physical C.
        row = WHITE if melody_key(note) else BLACK
        degree = (note//12 - 5) * len(row) + row.index(note % 12)
        octave, index = divmod(degree, len(steps))
        return 60 + tonic + 12*octave + steps[index]
    for distance in range(12):
        for pitch in (note-distance, note+distance):  # Equal distance goes down.
            if 0 <= pitch <= 127 and (pitch-tonic) % 12 in steps:
                return pitch


def _scaled(root, steps, tonic, korg, shapes, extensions):
    degree = steps.index((root-tonic) % 12)

    def interval(offset):
        return (steps[(degree+offset) % len(steps)] - steps[degree]) % 12

    if korg:
        # Even scales can run out of distinct alternate degrees. Fill any
        # remaining space from adjacent degrees, up to four different tones.
        offsets = [i*2 for i in range(len(steps))] + list(range(len(steps)))
        tones = set(tuple(dict.fromkeys(map(interval, offsets)))[:4])
    else:
        auto = 'Dim' if interval(4) == 6 else 'Minor' if interval(2) == 3 else 'Major'
        tones = set(SHAPES[shapes[-1] if shapes else auto])
    for bit, offset in enumerate((5, 6, 6, 1)):
        if extensions & (1 << bit):
            tones.add(interval(offset))
    return tones


def _fixed(shapes, extensions):
    tones = set()
    for shape in shapes:
        tones.update(SHAPES[shape])
        for bit, pitch in enumerate((9, 9 if shape == 'Dim' else 10, 11, 2)):
            if extensions & (1 << bit):
                tones.add(pitch)
    return tones


SUFFIXES = {
    (0, 4, 7): 'maj', (0, 3, 7): 'm', (0, 3, 6): 'dim', (0, 5, 7): 'sus4',
    (0, 4, 7, 9): '6', (0, 3, 7, 9): 'm6', (0, 4, 7, 10): '7',
    (0, 4, 7, 11): 'maj7', (0, 3, 7, 10): 'm7', (0, 3, 6, 10): 'm7b5',
    (0, 3, 6, 9): 'dim7', (0, 7): '5', (0, 2, 4, 7): 'add9',
    (0, 2, 4, 7, 10): '9', (0, 2, 3, 7, 10): 'm9', (0, 2, 4, 7, 11): 'maj9',
}


class Harmony(NamedTuple):
    root: int
    notes: tuple
    suffix: str


def harmony(note, settings, shapes=(), extensions=0):
    """Map one physical MIDI note to sorted, unique pitches before pad tuning."""
    preset = settings['chord_preset']
    if not 0 <= note <= 127:
        return Harmony(note, (), '')
    for i, key in enumerate(EXTENSIONS):
        if settings[key] and (key != 'chord_major7' or preset not in SCALED):
            extensions |= 1 << i
    if preset in SCALED:
        tonic = TONICS.index(settings['chord_tonic'])
        steps = SCALES[settings['chord_scale']]
        root = _root(note, preset, tonic, steps)
        if not 0 <= root <= 127:
            return Harmony(root, (), '')
        if preset == 'Korg' and melody_key(note):
            pitch = root + settings['chord_melody']
            return Harmony(pitch, (pitch,) if 0 <= pitch <= 127 else (), '')
        tones = _scaled(root, steps, tonic, preset == 'Korg', shapes, extensions)
        if preset == 'Korg':
            # Choose the degree and chord quality on the original keyboard.
            root += settings.get('chord_black', 0)
            if not 0 <= root <= 127:
                return Harmony(root, (), '')
    else:
        root = note
        tones = _fixed(shapes or (settings['chord_shape'],), extensions)
    floor = root + settings['chord_voicing']
    pitches = sorted(floor + (root+t-floor) % 12 for t in tones)
    for _ in range(settings['chord_inversion']):
        pitches.append(pitches.pop(0)+12)
    notes = {n for n in pitches if 0 <= n <= 127}
    if settings['chord_double']:
        notes.update(n+12 for n in tuple(notes) if n <= 115)
    if settings['chord_bass'] and root >= 12:
        notes.add(root-12)
    suffix = SUFFIXES.get(tuple(sorted(tones)), f'({len(tones)})')
    return Harmony(root, tuple(sorted(notes)), suffix)


# 20–24 already drive Sampi. Keep BGW's performance buttons together and let
# MIDI Learn migrate any occupied defaults using the normal assignment rules.
CC = {
    'chord_voicing': (25, 'Chord voicing'),
    'chord_enabled': (26, 'Chord generator'),
    'chord_preset': (27, 'Chord preset'),
    'chord_tonic': (28, 'Chord tonic'),
    'chord_scale': (29, 'Chord scale'),
    'chord_inversion': (30, 'Chord inversion'),
    'chord_bass': (32, 'Chord bass'),
    'chord_double': (33, 'Chord double octave'),
    'chord_major': (36, 'Chord major'),
    'chord_minor': (37, 'Chord minor'),
    'chord_dim': (38, 'Chord diminished'),
    'chord_sus': (39, 'Chord suspended'),
    'chord_sixth': (40, 'Chord add 6'),
    'chord_seventh': (41, 'Chord add 7'),
    'chord_major7': (42, 'Chord add Maj7'),
    'chord_ninth': (43, 'Chord add 9'),
    'chord_next': (44, 'Next chord preset'),
    'chord_stop': (45, 'Stop chords'),
    'chord_mono': (47, 'Chord mono'),
}
TYPES = {'chord_major': 'Major', 'chord_minor': 'Minor', 'chord_dim': 'Dim', 'chord_sus': 'Sus4'}
SWITCHES = ('chord_enabled', 'chord_mono', 'chord_bass', 'chord_double')
BUTTONS = (*TYPES, *EXTENSIONS, 'chord_next', 'chord_stop')
ACTIONS = {CC[k][1]: k for k in (*SWITCHES, *BUTTONS)}
TAPS = tuple(CC[k][1] for k in ('chord_enabled', 'chord_next', 'chord_stop'))


def knob(key, raw):
    if key == 'chord_roll':
        return max(int(raw > 0), (raw*raw*127 + 8064)//16129)
    if key == 'chord_voicing':
        return voicing(raw)
    if key == 'chord_inversion':
        return raw//32
    choices = OPTIONS[key][2]
    return choices[raw*len(choices)//128]
