"""Small, immutable control guides for the graphic and character displays."""
from typing import NamedTuple

import live_controls as live
import performance_cc
from sound_layers import B_OFFSET, LINK_CONTROLS, pad_number, pair_labels


class Scale(NamedTuple):
    position: float
    left: str
    right: str
    center: str = ''
    unity: float | None = None

    def offset(self, span):
        # Reserve the exact center for zero, even on a ten-cell LCD track.
        pixel = round(span * self.position)
        if self.center and self.position != .5 and pixel == round(span / 2):
            pixel += 1 if self.position > .5 else -1
        return pixel


class LayerPitch(NamedTuple):
    a: int
    b: int

    def markers(self, span):
        return tuple(round((st+24)*span/48) for st in self)


class LayerWave(NamedTuple):
    """A fixed-size preview, with cut points and cursor in its own time base."""
    name: str
    bars: tuple
    start: float
    end: float
    cursor: float


class LayerEdit(NamedTuple):
    side: str
    values: tuple = ()


def layer_edit(bank, slot, key):
    """Name the waveform source even when an adjustment changes both sounds."""
    if not bank.pad_ab and bank._legacy_layer is None:
        return
    if key not in LINK_CONTROLS and key not in ('transpose_a','transpose_b','transpose_both'):
        return
    side = 'B' if slot >= B_OFFSET or slot == bank._legacy_layer else 'A'
    if key == 'transpose_both' and bank.layer_slot is not None:
        pair = bank.control_slot, bank.layer_slot
        return LayerEdit(side, tuple(f'{bank.pads[i].transpose:+d} st' for i in pair))
    if key in LINK_CONTROLS and (pair := bank.linked_pair(slot)):
        return LayerEdit(side, pair_labels(key,bank.layer_values(key,pair)))
    return LayerEdit(side)


class Fades(NamedTuple):
    # Durations as fractions of the trimmed clip, not of the stored recording.
    attack: float
    release: float
    first: float = 0.
    span: float = 1.
    window_ms: int = 0

    def detail_gain(self, t):
        """The lower guide can magnify one edge. The waveform stays full length."""
        return self.gain(self.first + t*self.span)

    def gain(self, t):
        """The two linear fades multiply when the ramps overlap."""
        up = t / self.attack if self.attack and t < self.attack else 1.
        down = (1-t) / self.release if self.release and 1-t < self.release else 1.
        return up * down


class LayerFades(NamedTuple):
    """Only scalars cross to the display thread. The wave follows the file side."""
    curves: tuple[Fades, Fades]
    values: tuple[int, int]
    focus: int
    linked: bool

    def gain(self, t):
        return self.curves[self.focus].gain(t)


def _fade(pad, rate, frames, key, window):
    step = rate * pad.speed / (1000 * frames)
    if window and window * step < 1:
        span = window * step
        start = 0. if key == 'attack' else 1. - span
        return Fades(pad.attack * step, pad.release * step, start, span, window)
    return Fades(pad.attack * step, pad.release * step)


class Choices(NamedTuple):
    labels: tuple
    selected: int


def guide(bank, slot, key, frames):
    """Snapshot only scalar values under the bank lock. No text parsing or DSP."""
    pad = bank.pads[slot]
    if key == 'layer_balance' and bank.mix_partner is not None:
        if bank._legacy_layer is None:
            return Scale(bank.layer_balance/100, 'A', 'B', '50:50')
        return Scale(bank.layer_balance/100, f'A {slot+1:02}', f'B {bank.layer_slot+1:02}', '50:50')
    if key.startswith('transpose_') and bank.layer_slot is not None:
        if key == 'transpose_both':
            return LayerPitch(pad.transpose, bank.pads[bank.layer_slot].transpose)
        i = bank.layer_slot if key == 'transpose_b' else slot
        return Scale((bank.pads[i].transpose+24)/48, '-24', '+24', '0')
    if key == 'key_loop' and bank._legacy_layer is not None and pad.key_loop != bank.pads[bank.layer_slot].key_loop:
        return Choices(('A', 'B'), int(not pad.key_loop))
    if key.startswith('chord_') and key in bank.chords.settings:
        import bgwxchords
        value = bank.chords.settings[key]
        if key == 'chord_mono':
            return Choices(bgwxchords.CHORD_VOICES, int(value))
        if type(value) is bool:
            return Choices(('Off', 'On'), int(value))
        options = bgwxchords.OPTIONS[key][2]
        if type(value) is int:
            lo,hi = options
            return Scale((value-lo)/(hi-lo), str(lo), str(hi), '0' if lo<0 else '')
        return Scale(options.index(value)/(len(options)-1), '1', str(len(options)))
    if key in ('attack', 'release') and frames:
        partner = bank.mix_partner
        if partner is not None and slot in (bank.control_slot, partner):
            pair = bank.control_slot, partner
            values = bank.layer_values(key, pair)
            # Use the same time window on both tracks when possible. A short
            # sample can show its entire clip, including overlapping fades.
            window = max(20, round(max(values) * 1.25))
            curves = []
            for i in pair:
                a, z = bank.bounds(i)
                curves.append(_fade(bank.pads[i], bank.sample_rate, z-a, key, window))
            return LayerFades(tuple(curves), values, pair.index(slot), bank.layers_linked)
        active = getattr(pad, key)
        window = 20 if active <= 10 else 100 if active <= 50 else 0
        return _fade(pad, bank.sample_rate, frames, key, window)
    if key in ('pitch', 'fine', 'transpose', 'cents', 'pan'):
        limit = live.SLOTS[key].high if key == 'pan' else performance_cc.PAD[key][3]
        position = (getattr(pad, key) + limit) / (2 * limit)
        if key == 'pan':
            return Scale(position, 'L', 'R', 'C')
        return Scale(position, f'-{limit}', f'+{limit}', '0')
    if key == 'level':
        highest = live.SLOTS[key].high
        return Scale(bank.levels[slot]/highest, '0', f'{highest}%', unity=100/highest)
    if key in ('crossfade', 'choke'):
        highest = performance_cc.PAD[key][3]
        return Scale(getattr(pad, key)/highest, 'Off', str(highest))
    if key == 'mode':
        return Choices(('Once', 'Gate', 'Loop'), ('one-shot', 'gate', 'loop').index(pad.mode))
    if key == 'key_voice':
        from samples import KEY_VOICES
        return Choices(('Poly', 'Mono', 'Legato'), KEY_VOICES.index(pad.key_voice))
    if key == 'glide':
        from samples import MAX_GLIDE
        return Scale((pad.glide/MAX_GLIDE)**.5, 'Off', '2s')
    if key in ('velocity', 'key_loop', 'free_loop', 'mute', 'solo', 'loop'):
        if key in ('mute', 'solo'):
            on = pad_number(slot) in getattr(bank, key)
        elif key == 'loop':
            on = bank.looping[slot]
        else:
            on = getattr(pad, key)
        return Choices(('Off', 'On'), int(on))


def character_guide(visual, width):
    """Fit the guide beside the pad number using the LCD's existing bar glyphs."""
    if isinstance(visual, LayerFades):
        if visual.linked and width >= 6:
            mid = width // 2
            return ('A' + character_guide(visual.curves[0], mid-1) +
                    'B' + character_guide(visual.curves[1], width-mid-1))
        visual = visual.curves[visual.focus]
    if isinstance(visual, LayerPitch):
        cells = ['.'] * width
        cells[round((width-1)/2)] = '|'
        a, b = visual.markers(width-1)
        cells[a], cells[b] = 'A', 'B' if a != b else '='
        return ''.join(cells)
    if isinstance(visual, Fades):
        return ''.join(chr(max(1, round(7 * visual.detail_gain(i/(width-1)))))
                       for i in range(width))
    if isinstance(visual, Scale):
        if visual.center:
            cells = list(visual.left[0] + '.' * (width-2) + visual.right[0])
            cells[1 + round((width-3)/2)] = '|'
            cells[1 + visual.offset(width-3)] = chr(7)
            return ''.join(cells)
        filled = round((width-2) * visual.position)
        return '[' + (chr(7)*filled).ljust(width-2, '.') + ']'
    if isinstance(visual, Choices):
        labels = visual.labels
        if labels == ('Once', 'Gate', 'Loop'):
            labels = ('1x', 'Gate', 'Lp')
        elif labels == ('Poly', 'Mono', 'Legato'):
            labels = ('Pl', 'Mo', 'Lg')
        elif labels == ('Poly-chords', 'Mono-chords') and width < 25:
            return labels[visual.selected].center(width)
        return ' '.join(f'[{s}]' if j == visual.selected else s
                        for j,s in enumerate(labels)).center(width)
