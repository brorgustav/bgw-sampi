"""Small snapshots of the playing pad for the grid and terminal layer controls."""
from typing import NamedTuple
import grid_keys
import loop_launch
from sound_layers import B_OFFSET


class Layers(NamedTuple):
    a: str
    b: str
    focus: str
    files: str
    balance: float | None

    @property
    def ratio(self):
        return '' if self.balance is None else f'{100-self.balance:g}:{self.balance:g}'


def layers(bank, *, include_empty=False):
    """Caller holds the bank lock. Legacy Key Mode pairs use their numbered pads."""
    if not bank.pad_ab or bank._legacy_layer is not None or not (include_empty or bank.has_b or bank.layers_linked):
        return None
    i = bank.control_slot
    def name(slot):
        return (bank.pads[slot].name or 'Ready') if bank.valid_sound(slot) and bank.lengths[slot] else ''
    return Layers(name(i), name(i+B_OFFSET), bank.layer_label, bank.edit_layer,
                  bank.layer_balance if bank.mix_partner is not None else None)


class Home(NamedTuple):
    pad: int
    name: str
    badge: str
    status: str
    tempo: str
    volume: str
    label: str
    value: str
    layers: Layers | None
    selecting: bool
    piano_detail: str = ''
    capacity: str = ''


def home(panel, now, flags, reduction, wav):
    b = panel.b
    pad = b.control_slot
    i = b.display_sound(pad)
    name = b.pads[i].name or ('Ready' if b.lengths[i] else 'Empty pad')
    badge = 'KEY' if b.chromatic is not None else 'PAD'
    if b._legacy_layer is not None:
        badge = b.key_pad_label()
    else:
        badge += f' {pad+1:02}'
    if panel.locked:
        badge = '*'+badge
    retry = getattr(getattr(b, 'inputs', None), 'error', '') and b.inputs.auto_retry
    status = (wav.strip() or ('SQ REC' if b.seq.overdub else '') or reduction or b.key_note
              or ('IN RETRY' if retry else '')
              or loop_launch.countdown(b, compact=True)
              or ('LOCK' if b.pads[b.edit_slot].locked else '')
              or ('MUTE' if pad in b.mute else 'SOLO' if pad in b.solo else '')
              or b.loop_label(i, compact=True).replace('Rest ', '+')
              or flags)
    if not status and (cue := b.seq.cue):
        status = f'CUE {cue[1]+1:02}'
    elif not status and b.seq.running:
        status = f'P{b.seq.pattern+1}:{max(1,b.seq.step+1):02}'
    _, _, label, value = grid_keys.strip_parts(panel)
    selecting = now < panel.until and panel.until == getattr(panel,'layer_focus_until',None)
    pair = layers(b, include_empty=selecting)
    if selecting and pair:
        label = 'Edit '+pair.focus
        value = 'Rec/file '+pair.files if pair.focus == 'A+B' else b.layer_title(pair.focus)
    detail = ''
    if b.pad_layout == 'Piano' and b._legacy_layer is None and not b.paired(pad):
        if not b.lengths[i]:
            detail = 'Empty pad' if b.readonly else 'Record or load a sound'
        elif pair and pair.focus != 'A+B' and i != b.edit_slot:
            detail = ('A' if i < B_OFFSET else 'B') + ' plays  ·  Edit ' + pair.focus
        else:
            start,end = b.loop_bounds(i) if b.looping[i] else b.bounds(i)
            mode = 'Loop' if b.looping[i] else b.pads[i].mode.capitalize()
            detail = f'{mode}  {(end-start)/(b.sample_rate*b.pads[i].speed):.2f}s'
    return Home(pad, name, badge, status, f'{b.tempo:g}' if b.tempo else '--',
                f'{panel.gain.level}%', label, value, pair, selecting, detail, b.chords.capacity)
