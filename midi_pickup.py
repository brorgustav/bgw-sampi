"""Soft takeover for absolute controller values, scoped to a physical knob."""
import time
import live_controls as live
import performance_cc as cc
from sound_layers import balance_from_cc, balance_to_cc


def target(bank, key, strip=False):
    """Return a target identity and position in the physical knob's 0..127 range."""
    slot = bank.control_slot
    if key in live.FINE or key in ('slot','mode','monitor_mode','input_source','loop','free_loop','menu'):
        return None
    if key.startswith('transpose_') and bank.layer_slot is not None:
        value = bank.pads[bank.layer_slot if key == 'transpose_b' else slot].transpose
        return (key, (slot, bank.layer_slot)), round(64+value*(64 if value<0 else 63)/24), value
    if key == 'layer_balance':
        value = bank.layer_balance
        return (key, (slot, bank.mix_partner)), balance_to_cc(value), value
    slot = bank.setting_slot()
    if key == 'glide':
        from samples import MAX_GLIDE
        value = bank.pads[slot].glide
        return (key, slot), round(127*(value/MAX_GLIDE)**.5), value
    if key in live.TRIM:
        i = slot if strip else bank.trim_slot
        edge = int(key == 'trim_end')
        frame = bank.bounds(i)[edge]-edge
        position = frame * 127 / max(1, bank.lengths[i]-1)
        return (key, i), max(0, round(position)), frame
    if key in live.CONTROLS:
        spec = live.CONTROLS[key]
        low, high = spec.low, spec.high
        if high == 1 or key == 'rgb_mode':
            return None
        value = live.read(bank, key)
        scope = slot if key in live.SLOTS else None
        if spec.curve:
            return (key, scope), spec.curve_position(value), value
    elif key in cc.FIELDS:
        _, _, low, high = cc.FIELDS[key]
        scope = None
        if high == 1:
            return None
        if key in cc.PAD:
            value = getattr(bank.pads[slot], key)
            scope = slot
        elif key in cc.FX:
            value = getattr(bank.bus.fx, key)
        elif key == 'monitor':
            value = getattr(getattr(bank, 'inputs', None), 'level', 0)
        elif key == 'master':
            value = getattr(getattr(bank, 'output_gain', None), 'level', 100)
        elif key == 'swing':
            value = bank.seq.swing
        else:
            value = getattr(bank, key)
        value = bank.pending_cc.get(key, value)
    else:
        return None
    if high == 0:
        raw = 0 if not value else 1 + (value-low)*126/(-1-low)
    elif low > 0 and key in live.CONTROLS:
        raw = 0 if not value else 1 + (value-low)*126/(high-low)
    elif low == -high:
        raw = 64 + value*(64 if value < 0 else 63)/high
    else:
        raw = (value-low)*127/(high-low)
    return (key, scope), max(0, min(127, round(raw))), value


def mapped_value(bank, identity, raw):
    key, slot = identity
    if key.startswith('transpose_'):
        return round((raw-64)*24/(64 if raw<64 else 63))
    if key == 'layer_balance':
        return balance_from_cc(raw)
    if key == 'glide':
        from samples import MAX_GLIDE
        return round(MAX_GLIDE*(raw/127)**2)
    if key in live.TRIM:
        return round(raw * (bank.lengths[slot]-1) / 127)
    if key in live.CONTROLS:
        return live.CONTROLS[key].decode(raw)
    return cc.decode(key, raw)


def allow(bank, button, key, raw, *, strip=False):
    if not bank.knob_pickup:
        return True
    wanted = target(bank, key, strip)
    if wanted is None:
        return True
    identity, position, value = wanted
    previous = bank.pickup_state.get(button)
    near = abs(raw-position) <= 1
    if previous and previous[0] == identity:
        _, last, caught = previous
        # Several raw positions may represent one semitone, choke group,
        # etc. Stay caught throughout that range, until another control
        # changes the value or the knob is assigned a different target.
        near |= ((last-position)*(raw-position) <= 0 or
                 (caught and mapped_value(bank, identity, last) == value))
    bank.pickup_state[button] = (identity, raw, near)
    if near and previous and not previous[2] and previous[0] == identity:
        bank.last_adjustment = (time.monotonic(), 'Picked up ' + key.replace('_',' '))
    if not near:
        message = f'Pickup {key.replace("_"," ")}: {raw} {"up to" if raw < position else "down to"} {position}'
        bank.live_notice = message
        bank.last_adjustment = (time.monotonic(), message)
    return near
