"""Live Key Mode controls shared by four-way navigation and the strip knob."""
import bgwxchords as chords
from midi_settings import CC_PRESS_MIN
from sound_layers import balance_from_cc

BALANCE = 'layer_balance'
TRANSPOSE = ('transpose_a', 'transpose_b', 'transpose_both')
CHORD_MENU = 'chord_settings'
CHORD_BACK = 'chord_back'
PRESETS = 'chord_presets'
PAGES = (CHORD_MENU, PRESETS, CHORD_BACK)
CHORDS = tuple(chords.OPTIONS)
LABELS = {k: chords.OPTIONS[k][0] for k in CHORDS}
LABELS.update(transpose_a='Transpose A', transpose_b='Transpose B', transpose_both='Transpose both',
              layer_balance='Layer balance', chord_enabled='Chord mode',
              chord_preset='Play mode', chord_voicing='Voicing',
              chord_melody='White keys', chord_black='Black keys',
              chord_settings='Chord settings', chord_presets='Chord presets', chord_back='Back',
              chord_ext_retrigger='Ext retrigger', chord_ext_release='Ext release',
              chord_repeat_stops='Repeat stops', chord_repeat_removes='Repeat drops ext',
              chord_roll='Pre-roll', chord_humanize='Variation', chord_humanize_timing='Humanize timing',
              chord_release_percent='Release time')
DISCRETE = frozenset(PAGES) | {k for k in CHORDS if type(chords.DEFAULTS[k]) is not int}


def chord_items(bank):
    keys = [k for k in CHORDS if chords.visible(k, bank.chords.settings)]
    keys.insert(2, PRESETS)
    return (*keys, CHORD_BACK)


def items(bank, order):
    """Expand only relevant controls, leaving a saved custom order untouched."""
    slot = bank.setting_slot()
    slots = bank.linked_pair(slot) or (slot,)
    seen = set()
    for key in order:
        if key == 'menu' or key in seen:
            continue
        if key == BALANCE and bank.layer_slot is None:
            continue
        if (key == 'glide' and all(bank.pads[i].key_voice == 'poly' for i in slots) or
                key == 'crossfade' and not any(bank.pads[i].key_loop for i in slots) or key == 'free_loop'):
            continue
        if key == 'loop':
            if 'key_loop' in order:
                continue
            key = 'key_loop'
        seen.add(key)
        if key == 'transpose' and bank.layer_slot is not None:
            if bank.layers_linked:
                yield 'transpose_both'
            else:
                yield from TRANSPOSE
        else:
            yield key
    yield 'menu'


def display(bank, key):
    if key in (CHORD_MENU, PRESETS):
        return 'Up to open'
    if key == CHORD_BACK:
        return 'Key Mode'
    if key in TRANSPOSE:
        a = bank.pads[bank.control_slot].transpose
        if bank.layer_slot is None:
            return f'{a:+d} st'
        b = bank.pads[bank.layer_slot].transpose
        if key == 'transpose_both':
            return f'{a:+d} / {b:+d}'
        return f'{a if key == "transpose_a" else b:+d} st'
    if key == BALANCE:
        value = bank.layer_balance
        return f'{100-value:g}:{value:g}'
    value = bank.chords.settings[key]
    if key == 'chord_mono':
        return chords.CHORD_VOICES[value]
    if type(value) is bool:
        return 'On' if value else 'Off'
    if key == 'chord_timing' and value == 'Roll':
        return 'Pre-roll'
    if key in ('chord_roll', 'chord_humanize', 'chord_humanize_timing'):
        return f'{value} ms'
    if key == 'chord_release_percent':
        return f'{value}%'
    return f'{value:+d} st' if key in ('chord_voicing', 'chord_melody', 'chord_black') else str(value)


def adjust(bank, key, delta=0, *, fine=False, raw=None, reset=False):
    """Called with the bank lock. These controls have no disk or port I/O."""
    if (bank.chromatic is None and key != BALANCE) or bank.slice_count:
        return
    if key in PAGES:
        if key == PRESETS:
            return  # The preset browser opens outside the audio lock.
        # Page changes are actions. A strip knob or a held arrow cannot enter.
        if raw is None and not reset and not fine and (delta > 0 or key == CHORD_BACK):
            bank.chord_strip = key == CHORD_MENU
        return
    if key in TRANSPOSE:
        if bank.layer_slot is None:
            return
        from samples import edit
        slot = bank.layer_slot if key == 'transpose_b' else bank.chromatic
        current = bank.pads[slot].transpose
        target = (0 if reset else round((raw-64)*24/(64 if raw<64 else 63))
                  if raw is not None else min(24,max(-24,current+delta)))
        if key == 'transpose_both':
            bank.transpose_pair(target-current)
        elif target != current:
            edit(bank, slot, 'settings', {'transpose':target})
        return
    if key == BALANCE:
        if bank.mix_partner is not None:
            if reset:
                value = 50
            elif raw is not None:
                value = balance_from_cc(raw)
            else:
                # Count tenths to prevent cumulative drift around 50:50.
                units = round(bank.layer_balance*10) + delta*(1 if fine else 10)
                value = min(1000, max(0, units)) / 10
            if value != bank.layer_balance:
                if bank._legacy_layer is None and not bank.readonly:
                    bank.remember_bank('Layer balance', (bank.control_slot, bank.layer_balance),
                                       merge=(bank.control_slot, 'layer_balance'))
                    bank.version += 1
                bank.layer_balance = value
                bank.preview_layers()
        return
    settings = bank.chords.settings
    if not chords.visible(key, settings):
        return
    current = settings[key]
    _, default, choices, _ = chords.OPTIONS[key]
    if reset:
        value = default
    elif type(default) is bool:
        value = delta > 0 if raw is None else raw >= CC_PRESS_MIN
    elif type(default) is int:
        lo, hi = choices
        if raw is None:
            value = min(hi, max(lo, current+delta))
        else:
            value = (chords.knob(key, raw) if key in ('chord_inversion','chord_voicing','chord_roll')
                     else lo+round(raw*(hi-lo)/127))
    elif raw is not None:
        value = chords.knob(key, raw)
    else:
        value = choices[(choices.index(current)+delta) % len(choices)]
    bank.chords.configure(bank, chords.edit(settings, key, value))
