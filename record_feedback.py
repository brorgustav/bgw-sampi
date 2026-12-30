"""Snapshot a take for any screen, including threshold and timed recordings."""
from dataclasses import dataclass
from sound_layers import label as sound_label
import time


@dataclass(frozen=True)
class Take:
    slot: int
    state: str
    frames: int
    limit: int
    rate: int
    clipped: bool
    silence_ms: int = 0

    @property
    def percent(self):
        return min(100, 100*self.frames // max(1,self.limit))

    @property
    def elapsed(self):
        return self.frames/self.rate

    @property
    def remaining(self):
        return max(0, self.limit-self.frames)/self.rate

    def short(self):
        clip = ' CLIP' if self.clipped else ''
        return f'{self.state} {sound_label(self.slot)} {self.percent}%{clip}'

    def detail(self):
        if self.state == 'WAIT':
            return f'WAIT {sound_label(self.slot)}  Listening for sound'
        return f'{self.state} {sound_label(self.slot)}  {self.elapsed:.1f}s  {self.remaining:.1f}s left'


def snapshot(bank, now=None):
    if now is None:
        now = time.monotonic()
    with bank.lock:
        i = bank.target
        if i is None:
            return None
        owner = bank.owner
        limit = bank.take_limit()
        state = 'WAIT' if bank.armed else 'MIX' if owner == 'resample' else 'REC'
        rate = max(1, bank.sample_rate)
        silence = bank.silence_frames * 1000 // rate if state == 'REC' else 0
        return Take(i, state, 0 if bank.armed else bank.lengths[i], limit,
                    rate, clipped(bank,now), silence)


def instruction(bank, controls=None, *, fixed_keys=False):
    """Short enough for a character LCD. Only advertise a control that can stop this take."""
    button = bank.record_button
    key = 'R'
    if not fixed_keys and controls is not None and hasattr(controls, 'letters'):
        from grid_keys import letter_tag
        key = letter_tag(controls, 'r')
        if key == '–':
            key = 'Record'
    if button.source is not None:
        return button.instruction(key, bank.armed)
    if bank.owner in ('terminal', 'resample'):
        return key + (' to cancel' if bank.armed else ' to finish')
    if bank.timed_take():
        return 'Timed take'
    return 'Use same control' if bank.recording else ''


def clipped(bank, now=None):
    now = time.monotonic() if now is None else now
    return (bank.recording and not bank.armed and bank.take_clipped) or now < bank.input_clip_until


def warning(bank, now=None):
    now = time.monotonic() if now is None else now
    incoming = clipped(bank, now)
    outgoing = now < bank.output_clip_until or bank.out_peak >= 32767
    if (incoming and bank.owner == 'resample') or now < bank.mix_clip_until:
        return 'MIX CLIP'
    if incoming and outgoing:
        return 'IN+OUT CLIP'
    return 'IN CLIP' if incoming else 'OUT CLIP' if outgoing else ''
