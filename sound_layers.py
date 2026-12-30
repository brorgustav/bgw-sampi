"""Sound addresses for A/B pads. Grid, MIDI and sequence IDs stay logical."""
from pad_layout import MAX_SLOTS

LAYER_A = 'Layer A'
LAYER_B = 'Layer B'
ACTIONS = (LAYER_A, LAYER_B)
# Never relocate B when a 16-pad project is expanded to the 19-key layout.
B_OFFSET = MAX_SLOTS
SOUND_LIMIT = 2 * MAX_SLOTS


def balance_from_cc(raw):
    """Use all 128 knob positions with an exact center at CC value 64."""
    raw = max(0, min(127, raw))
    span = 64 if raw < 64 else 63
    return (500 + round((raw-64)*500/span)) / 10


def balance_to_cc(value):
    """Inverse of balance_from_cc for soft pickup on the strip knob."""
    return 64 + round((value-50)*(64 if value < 50 else 63)/50)


def pack_balance(value):
    """Keep the original whole percent for older readers, plus optional tenths."""
    if type(value) not in (int, float) or not 0 <= value <= 100 or round(value, 1) != value:
        raise ValueError('Invalid layer balance')
    fields = {'balance': round(value)}
    if value != fields['balance']:
        fields['balance_tenths'] = round(value*10)
    return fields


def unpack_balance(fields):
    whole = fields.get('balance')
    if type(whole) is not int or not 0 <= whole <= 100:
        raise ValueError('Invalid layer balance')
    if 'balance_tenths' not in fields:
        return whole
    units = fields['balance_tenths']
    if type(units) is not int or not 0 <= units <= 1000 or round(units/10) != whole:
        raise ValueError('Invalid layer balance precision')
    return units / 10


def pad_number(sound):
    """Zero-based pad ID for a sound address, including an optional target."""
    return sound - B_OFFSET if sound is not None and sound >= B_OFFSET else sound


def label(sound, *, padded=True):
    number = pad_number(sound) + 1
    return (f'{number:02}' if padded else str(number)) + ('B' if sound >= B_OFFSET else '')


def row_start(sound):
    """First sound address on the same side of the pad grid."""
    return B_OFFSET if sound >= B_OFFSET else 0


class PadLayers:
    """A is the original sound. Allocate the B rows only when first needed."""

    def reset_layers(self):
        self.edit_layer = 'A'
        self.layer_holds = set()
        self.solo_loop_pads = set()
        self.has_b = False
        self.pad_balances = [50] * MAX_SLOTS
        self._legacy_layer = None
        self._legacy_balance = 50

    def ensure_b(self):
        with self.lock:
            if not self.has_b:
                self.resize_slots(self.slot_count, include_b=True)

    def sound_slot(self, slot):
        """Resolve a pad for recording/editing. Playback uses both sounds."""
        return slot + B_OFFSET if self.edit_layer == 'B' and slot < B_OFFSET else slot

    @property
    def edit_slot(self):
        return self.sound_slot(self.control_slot)

    def valid_sound(self, sound):
        return (0 <= sound < self.slot_count or
                self.has_b and B_OFFSET <= sound < B_OFFSET + self.slot_count)

    def secondary_sound(self, slot):
        if self.has_b and slot < B_OFFSET and self.lengths[slot + B_OFFSET]:
            return slot + B_OFFSET

    def primary_sound(self, slot):
        """A pad with only B recorded is still playable."""
        if self.lengths[slot]:
            return slot
        return self.secondary_sound(slot) or slot

    def pad_ready(self, slot):
        return bool(self.lengths[slot] or self.secondary_sound(slot) is not None)

    def paired(self, slot):
        return bool(self.lengths[slot] and self.secondary_sound(slot) is not None)

    def key_limit(self, sound):
        """One playable note still needs both voices of its A+B pad."""
        if self.max_voices == 1 and self.has_b and self.paired(pad_number(sound)):
            return 2
        return self.max_voices

    def sound_replaced(self, sound):
        """A new B takes precedence over the old two-numbered-pad shortcut."""
        if self._legacy_layer is not None and pad_number(sound) in (self.chromatic, self._legacy_layer):
            if not self.lengths[sound] or sound >= B_OFFSET:
                self.forget_voices(self._legacy_layer)
                self._legacy_layer = None
                self._legacy_balance = 50
        if pad_number(sound) == self.control_slot:
            self.chords.follow(self)

    def sounds(self, slot):
        """Address both rows of a logical pad, including an empty recording target."""
        return (slot, slot + B_OFFSET) if self.has_b else (slot,)

    def display_sound(self, slot):
        """A grid can show the only occupied side even when the editor is empty."""
        i = self.sound_slot(slot)
        return i if self.lengths[i] or i == self.target else self.primary_sound(slot)

    def layer_title(self, side):
        i = self.control_slot + (B_OFFSET if side == 'B' else 0)
        return (self.pads[i].name or 'Ready') if self.valid_sound(i) and self.lengths[i] else 'Empty'

    @property
    def mix_partner(self):
        """A permanent pair can be balanced even outside Key Mode."""
        if self._legacy_layer is not None:
            return self._legacy_layer
        if not self.slice_count and self.paired(self.control_slot):
            return self.control_slot + B_OFFSET

    def sound_level(self, sound):
        """Balance a pad's own two sounds, with unity gain at the middle."""
        level = self.levels[sound]
        if self.has_b:
            i = pad_number(sound)
            balance = self.pad_balances[i]
            if balance != 50 and self.lengths[i] and self.lengths[i + B_OFFSET]:
                return level * min(1., (balance if sound >= B_OFFSET else 100-balance) / 50)
        return level

    def pad_has_level(self, slot):
        if not self.has_b:
            return bool(self.levels[slot])
        return bool((self.lengths[slot] and self.sound_level(slot)) or
                    (self.lengths[slot+B_OFFSET] and self.sound_level(slot+B_OFFSET)))

    @property
    def holding_b(self):
        return self.edit_layer == 'B' and bool(self.layer_holds)

    def select_layer(self, layer, *, button=None):
        """Changing edit focus must never move audio, retrigger or release notes."""
        if layer not in ('A', 'B'):
            raise ValueError('Choose Layer A or Layer B')
        with self.lock:
            if self.recording or self.record_button.source is not None or self.loop_pass or self.seq.bar_take:
                return self.show_layers('Finish recording')
            if layer == 'B':
                self.ensure_b()
            if self.edit_layer != layer:
                # The last side pressed wins, even if the other button is
                # still down. Releasing that older button cannot cancel it.
                self.layer_holds.clear()
                self.end_solo_loops()
                self.edit_layer = layer
                self.pickup_state.clear()
                self.arrow_holds.clear()
                self.strip_moves.clear()
                self.trim_flash = None
                if self.trim_lock is not None:
                    self.trim_lock = self.sound_slot(pad_number(self.trim_lock))
                self.library_steps.cancel()
                self.preview_generation += 1
            # Menu selections and terminal characters have no key-up.
            if button is not None:
                self.layer_holds.add(button)
            name = self.layer_title(layer)
            return self.show_layers(f'Pad {self.control_slot+1:02}  Layer {layer}'.ljust(16) + name[:16])

    def release_layer(self, button):
        """A release ends the modifier, leaving the edit side and sounding notes alone."""
        with self.lock:
            if button in self.layer_holds:
                self.layer_holds.remove(button)
                if not self.layer_holds:
                    self.end_solo_loops()

    def end_solo_loops(self):
        """Only stop loops started for the audition. Existing loops keep their phase."""
        for pad in self.solo_loop_pads:
            sound = pad + B_OFFSET
            if self.looping[sound] and self.envelopes[sound].solo_b:
                self.stop_pad_loop(sound)
                if self.pads[sound].mode != 'loop':
                    self.loop_ready.add(sound)
        self.solo_loop_pads.clear()

    def solo_b_sound(self, slot):
        """Resolve a live B audition without falling back to A or changing the mix."""
        sound = self.secondary_sound(slot)
        if sound is None or sound == self.target:
            self._count_trigger(slot, invalid=True)
            self.show_layers(f'Pad {slot+1:02}  B ' + ('empty' if sound is None else 'busy'))
            return None
        self._cancel_cut(slot)
        self._cancel_cut(sound)
        self.show_layers(f'Pad {slot+1:02}  B solo'.ljust(16) + self.pads[sound].name[:16])
        return sound

    def audition_b(self, slot, velocity, key):
        """A solo hit replaces this pad's tail without writing a paired sequence step."""
        sound = self.solo_b_sound(slot)
        if sound is None:
            return
        self._count_trigger(sound)
        if not self.looping[slot] and slot != self.target:
            self.positions[slot] = self.lengths[slot]
            self.gates[slot] = self.auditions[slot] = None
        if not self.looping[sound]:
            self._hit_sound(sound, velocity, key, False)
            self.envelopes[sound].solo_b = True
        if self.looping[slot] or self.looping[sound]:
            self.solo_loop_pads.add(slot)

    @property
    def layer_slot(self):
        # Older projects can still pair two separate grid pads in Key Mode.
        if self._legacy_layer is not None:
            return self._legacy_layer
        i = self.chromatic
        if i is not None and not self.slice_count and self.lengths[i]:
            return self.secondary_sound(i)

    @layer_slot.setter
    def layer_slot(self, value):
        self._legacy_layer = value if value is None or value < B_OFFSET else None

    @property
    def layer_balance(self):
        if self._legacy_layer is None and self.mix_partner is not None:
            return self.pad_balances[self.control_slot]
        return self._legacy_balance

    @layer_balance.setter
    def layer_balance(self, value):
        if self._legacy_layer is None and self.mix_partner is not None:
            self.pad_balances[self.control_slot] = value
        else:
            self._legacy_balance = value
