"""Pad launch requests use the sequencer's actual sixteenth-note boundaries.

The project owns the per-pad choices. Only the running transport owns requests.
All access to the latter is under the bank lock.
"""
from dataclasses import dataclass

from sequence_notes import PAGE
from sound_layers import pad_number


MODES = ('Now', 'Next beat', 'Next bar')


@dataclass
class Launch:
    division: int
    sounds: tuple
    velocity: int
    key: object
    trigger: bool
    released: bool = False


def schedule(bank, sounds, velocity=127, key=None, *, trigger=False):
    """Return False when the normal immediate start should run instead."""
    i = pad_number(sounds[0])
    seq = bank.seq
    mode = bank.loop_launch[i]
    if mode == 'Now' or not seq.running or (seq.external and seq.source is None):
        return False
    if any(j == bank.target or not bank.lengths[j] or bank.looping[j] for j in sounds):
        return False
    bank.last_played_slot = i
    seq.launches[i] = Launch(4 if mode == 'Next beat' else PAGE, sounds, velocity, key, trigger)
    return True


def due(bank):
    """Called once at the new step, before reading hits including live overdubs."""
    seq = bank.seq
    for i, request in tuple(seq.launches.items()):
        if seq.step % request.division or seq.launches.pop(i, None) is None:
            continue
        if any(j == bank.target or not bank.lengths[j] or bank.looping[j] for j in request.sounds):
            continue
        if request.trigger:
            bank._play_pad(i, request.sounds, request.velocity, request.key,
                           scheduled=True, released=request.released)
        else:
            for j in request.sounds:
                bank._start_loop(j, request.velocity, scheduled=True)
        if isinstance(request.key, tuple) and len(request.key) == 3:
            for j in request.sounds:
                bank.envelopes[j].midi_channel = request.key[:2]


def countdown(bank, *, compact=False, slot=None):
    """Show sixteenths to the next boundary, including the opening downbeat."""
    with bank.lock:
        seq = bank.seq
        if not seq.launches:
            return ''
        i = bank.control_slot if slot is None else pad_number(slot)
        if i not in seq.launches:
            if slot is not None:
                return ''
            i = next(iter(seq.launches))
        div = seq.launches[i].division
        steps = (1 + (-seq._cue[1] % div) if seq._cue and not seq.bar_take
                 else div - seq.step % div)
        if compact:
            return f'Q{i+1:02}·{steps}'
        unit = 'beat' if div == 4 else 'bar'
        return f'Pad {i+1:02} · Next {unit} in {steps} step' + ('s' if steps != 1 else '')
