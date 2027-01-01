"""Compare Sampi with a local, unmodified BGW Arduino library. Developer use only."""
import argparse
from itertools import islice, permutations, product
from pathlib import Path
from random import Random
import subprocess
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bgwxchords as chords
from test_bgwxchords import pitches
from test_key_voices import instrument
from test_sequence_notes import note


def cases():
    # Preset IDs, scale order and chord types follow the BGW C++ enums.
    for preset, tonic, scale, pitch in product((3, 4), range(12), range(17), range(128)):
        yield (preset, tonic, scale, 0, 0, 0, 0, 0, 0, 12, pitch)
    for shape, intervals in enumerate(chords.SHAPES.values()):
        # The public API accepts third inversion for the three seventh chords.
        for ext, inv, pitch in product(range(16), range(len(intervals)), range(128)):
            yield (0, 0, 0, shape, ext, 0, inv, 0, 0, 12, pitch)
    rng = Random(8290)
    for _ in range(25000):
        mode = rng.choice((0, 3, 4))
        shape = rng.randrange(7) if mode == 0 else 0
        yield (mode, rng.randrange(12), rng.randrange(17), shape, rng.randrange(16),
               rng.randint(-12, 12), rng.randrange(3), rng.randrange(2), rng.randrange(2),
               rng.randint(-24, 24), rng.randrange(128))


def events():
    # Isolated key/button presses. n denotes a MIDI note. Minus means release.
    gestures = [
        'n60 37 -37 -n60 n64 -n64', 'n60 37 41 -41 -37 -n60 n64 -n64',
        'n60 -n60 37 41 -37 -41 45 -45', 'n60 37 36 -36 -37 45 -45 -n60',
        'n60 37 -37 41 -41 40 -40 -n60', 'n60 n64 37 -n60 -n64 -37 45 -45',
        'n61 n60 40 -40 37 -37 -n60 -n61', 'n60 41 -41 n64 -n60 -n64 45 -45',
        '37 n60 -37 n61 -n60 -n61', 'n60 n61 -n60 -n61',
        'n60 36 -36 37 -37 36 -36 45 -45', 'n60 37 -37 45 -45 39 -39 -n60',
        'n60 45 -45 39 -39 -n60', 'n60 n64 47 -47 -n64 -n60',
        'n60 37 -37 n62 -n62 -n60', 'n60 37 -37 -n60 41 -41 45 -45',
        'n60 45 -45 40 -40 -n60', 'n61 45 -45 40 -40 -n61',
        'n60 n61 45 -45 n64 -n64 -n61 -n60', 'n60 45 -45 47 -47 37 -37 -n60',
        'n60 37 -37 36 42 -36 38 -38 -42 -n60', 'n60 41 -41 37 -37 -n60',
        'n60 -n60 41 -41 45', 'n60 41 -41 42 -42 -n60',
        'n60 37 39 -39 41 -41 -37 -n60', 'n60 41 -41 n64 -n64 40 -40 -n60',
        'n60 n67 37 -37 41 -41 -n67 42 -42 -n60', 'n60 n61 n64 n69 -n61 -n60 -n64 -n69',
        'n60 37 -37 -n60 39 -39 -n60', 'n60 37 39 -39 -37 41 -41 -n60',
        'n60 37 39 -39 41 -41 -37 -n60 n64 -n64', 'n60 37 39 -39 n64 -37 -n60 -n64',
        'n60 37 39 -39 -37 41 36 -36 -41 -n60', 'n60 37 39 -37 -39 41 -41 -n60',
        'n60 37 39 -37 41 -41 -39 -n60', 'n60 37 -37 40 -40 39 40 -40 41 -41 -39 -n60',
        'n60 n61 45 -45 39 -39 41 -41 -n60 -n61',
    ]
    for a, b in permutations(range(36, 40), 2):
        for extension in range(40, 44):
            gestures.append(f'n60 {a} {b} -{b} {extension} -{extension} -{a} -n60 n64 -n64')
    for preset, gesture in product(range(5), gestures):
        yield 0, preset, 0
        for token in gesture.split():
            yield 1 if 'n' in token else 2, int(token.lstrip('-n')), 0 if '-' in token else 100


def advanced_events():
    # Each trace starts fresh. Compare both the sounding pitches and which
    # notes actually attacked, including the two separate Add button switches.
    switches = list(product(range(2), repeat=4))
    for cc_only, release, (full, up, held, remove) in product(range(2), range(3), switches):
        traces = [
            'n60 37 41 -41 -37 -n60',
            'n60 37 -37 41 -41 37 -37 -n60',
            'n60 37 39 -37 43 -43 -39 -n60',
            'n60 37 40 43 -40 -43 -37 -n60',
            'n60 37 -n60 -37 41 -41',
        ]
        if cc_only:
            traces.extend(('n60 41 -41 -n60', 'n60 -n60 41 -41 37 -37'))
        for trace in traces:
            yield (0, cc_only, release, 2, full, up, held, remove, 0, 0), trace
    for style in range(3):
        yield (0, 0, 0, style, 0, 0, 0, 1, 0, 0), 'n60 37 -37 n72 36 -36 -n60 -n72'
    for cc_only in range(2):
        yield (0, cc_only, 0, 2, 1, 1, 1, 0, 1, 1), 'n60 37 41 -41 41 -41 -37 37 -37 -n60'


def advanced(executable):
    rows = []
    for setup, gesture in advanced_events():
        rows.append(setup)
        for word in gesture.split():
            rows.append((1 if 'n' in word else 2, int(word.lstrip('-n')), 0 if '-' in word else 100))
    for index, (event, expected) in enumerate(reference([executable, 'advanced'], rows), 1):
        if event[0] == 0:
            setup = event
            _, cc_only, release, style, full, up, held, remove, repeat, drop = setup
            bank = instrument(attack=0, release=0)
            # Independent CC + Keep combines held types, like Sampi's CC Hold.
            preset = ('CC Hold' if release == 0 else 'CC Gate') if cc_only else 'Keys'
            settings = dict(chord_enabled=True, chord_preset=preset,
                            chord_release=('Keep chord', 'Stop chord', 'Restore root')[release],
                            chord_buttons=('Next keys', 'Plain keys', 'Held keys')[style],
                            chord_retrigger='Whole chord' if full else 'New notes',
                            chord_ext_retrigger=('New notes', 'Type up', 'Type held', 'Whole chord')[up+2*held],
                            chord_ext_release='Remove' if remove else 'Keep',
                            chord_repeat_stops=bool(repeat), chord_repeat_removes=bool(drop))
            bank.chords.configure(bank, settings)
            previous, trace = {}, []
        else:
            kind, number, value = event
            trace.append(event)
            previous = {k:v[3] for k,v in bank.voices.items()}
            if kind == 1:
                note(bank, number, value)
            else:
                bank.midi(SimpleNamespace(type='control_change', channel=0, control=number, value=value), 'USB')
        attacks = sorted(k[-1].pitch for k, v in bank.voices.items() if v[3] is not previous.get(k))
        actual = (*attacks, -1, *pitches(bank))
        if actual != expected:
            raise ValueError(f'Controls {setup} after {trace} gave {actual}, BGW gave {expected}')
    print(f'{index:,} advanced attack and release states matched')


def reference(command, rows):
    data = ''.join(' '.join(map(str, row)) + '\n' for row in rows)
    out = subprocess.run(command, input=data, text=True, stdout=subprocess.PIPE, check=True)
    return zip(rows, (tuple(map(int, row.split())) for row in out.stdout.splitlines()), strict=True)


def check(executable):
    count = 0
    inputs = cases()
    while rows := list(islice(inputs, 4096)):
        for row, expected in reference([executable], rows):
            mode, tonic, scale, shape, ext, voice, inv, bass, doubled, melody, pitch = row
            settings = dict(chords.DEFAULTS, chord_preset=chords.PRESETS[mode],
                            chord_tonic=chords.TONICS[tonic], chord_scale=tuple(chords.SCALES)[scale],
                            chord_shape=tuple(chords.SHAPES)[shape], chord_voicing=voice,
                            chord_inversion=inv, chord_bass=bass, chord_double=doubled, chord_melody=melody)
            actual = chords.harmony(pitch, settings, extensions=ext).notes
            if expected != actual:
                raise ValueError(f'{row} gave {actual}, BGW gave {expected}')
            count += 1
    print(f'{count:,} pitch sets matched')
    for index, (event, expected) in enumerate(reference([executable, 'buttons'], list(events())), 1):
        kind, number, value = event
        if kind == 0:
            bank = instrument()
            bank.chords.configure(bank, dict(chord_enabled=True, chord_preset=chords.PRESETS[number]))
        elif kind == 1:
            note(bank, number, value)
        else:
            bank.midi(SimpleNamespace(type='control_change', channel=0, control=number, value=value), 'USB')
        actual = tuple(pitches(bank))
        if expected != actual:
            raise ValueError(f'Event {index} {event} gave {actual}, BGW gave {expected}')
    print(f'{index:,} button and key states matched')
    advanced(executable)
    rows = list(product(range(2), (0, 1, 12, 127), (0, 12, 127), (0, 50, 100), range(2)))
    for row, expected in reference([executable, 'timing'], rows):
        human, roll, amount, base, bass = row
        b = instrument()
        # Arduino enables its minimum 2 ms gap whenever its roll clock is
        # running, even at 0% spacing. Sampi has a separate Humanize clock
        # where zero gap and zero variation explicitly disable timing.
        gap = (roll*base+50)//100
        if human and roll and not gap and not amount:
            gap = 2
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Korg', chord_bass=bool(bass),
                                   chord_timing='Humanize' if human else 'Roll', chord_roll=roll,
                                   chord_humanize=amount, chord_humanize_timing=gap))
        note(b, 61, 100)
        actual = tuple(round((v[3].delay or 0)*1000/b.sample_rate) for v in b.voices.values())
        if actual != expected:
            raise ValueError(f'Attack timing {row} gave {actual}, BGW gave {expected}')
    print(f'{len(rows):,} Korg attack patterns matched')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('library', type=Path, help='trusted bgwxmidichords library directory')
    src = parser.parse_args().library.expanduser().resolve()/'src'
    if not (src/'bgwxmidichords.cpp').is_file():
        parser.error('Expected src/bgwxmidichords.cpp in the library directory')
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp)/'reference'
        subprocess.run(['c++', '-std=c++17', '-O2', '-I', src,
                        Path(__file__).with_name('bgwxchords_reference.cpp'),
                        src/'bgwxmidichords.cpp', '-o', binary], check=True)
        check(binary)
