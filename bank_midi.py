"""MIDI event routing and controller lifetime for Bank."""
import time
from dataclasses import dataclass
import live_controls as live
import performance_cc
import sequence_controls as sq
import midi_pickup
from midi_settings import ARROW_PRESS_MIN, ARROW_RELEASE_MAX
from midi_settings import ARROWS, STRIP_ARROWS, CC_PRESS_MIN

HOLD_SECONDS = 0.6
KEYS = '1234qwerasdfzxcv'


@dataclass(frozen=True)
class StripValue:
    raw: int
    slot: int
    recording_strip: bool
    button: tuple = ()


class MidiRouting:
    def disconnect(self, source):
        with self.lock:
            if self.seq.source == source:
                self.seq.stop()
            for key in list(self.voices):
                if key[0] == source:
                    del self.voices[key]
            for key in self.gates.copy():
                if key is not None and key[0] == source:
                    self.release_gate(key)
            for button in tuple(self.arrow_holds):
                if button[0] == source:
                    del self.arrow_holds[button]
            self.held_cc = {key for key in self.held_cc if key[0] != source}
            self.cancel_key_mode_button(source)
            recorder = self.record_button
            recorder.cancel_chord(source)
            if (recorder.source == source
                    or (isinstance(recorder.source, tuple) and recorder.source[0] == source)
                    or (recorder.pad_key is not None and recorder.pad_key[0] == source)):
                self.release(self.record_button.owner)
                self.record_button.reset()
            self.pedals.discard(source)
            self.sustain = {k for k in self.sustain if k[0] != source}
            self.deferred_off = {k for k in self.deferred_off if k[0] != source}
            for state in (self.bends, self.pickup_state):
                for key in tuple(state):
                    if key[0] == source:
                        del state[key]
            if isinstance(self.owner, tuple) and self.owner[0] == source:
                self.release(self.owner)

    def _arrow_release(self, button):
        hold = self.arrow_holds.pop(button, None)
        if hold and self.midi_editor is None:
            direction, _, deadline = hold
            if direction in ('left', 'right'):
                # A release can arrive before a delayed control-loop tick.
                self.strip_moves.append(direction if time.monotonic() >= deadline else ARROWS[direction])

    def poll_navigation(self, menu):
        """Resolve gestures under the bank lock, then run UI actions outside it."""
        if not self.strip_moves and not self.arrow_holds:
            return
        with self.lock:
            if menu is None or self.dialog_open or self.midi_editor is not None:
                self.arrow_holds.clear()
                self.strip_moves.clear()
                return
            moves = list(self.strip_moves)
            self.strip_moves.clear()
            now = time.monotonic()
            for button, (direction, start, deadline) in tuple(self.arrow_holds.items()):
                if now < deadline:
                    continue
                moves.append(direction)
                if direction in ('left', 'right'):
                    del self.arrow_holds[button]
                else:
                    # Skip missed repeats rather than replaying a burst after a stall.
                    interval = max(.055, .18 - .08 * (now-start-HOLD_SECONDS))
                    self.arrow_holds[button] = direction, start, now+interval
        for move in moves:
            if isinstance(move, StripValue):
                # Respect arrow/knob order even when both arrived in one tick.
                if getattr(menu, 'modal', False):
                    menu.menu_knob(move.raw)
                elif (not menu.open and move.slot == self.control_slot
                      and move.recording_strip == self.record_button.strip):
                    import grid_keys
                    with self.lock:
                        accept = midi_pickup.allow(self, move.button, grid_keys.strip_key(self),
                                                   move.raw, strip=True)
                    if accept:
                        grid_keys.set_strip_value(menu, move.raw)
            elif move in STRIP_ARROWS:
                # Dedicated buttons must never confirm a menu prompt.
                if getattr(menu, 'modal', False) or menu.open:
                    import grid_keys
                    grid_keys.move_strip(menu, *STRIP_ARROWS[move])
                else:
                    menu.move(*STRIP_ARROWS[move])
            elif isinstance(move, tuple):
                menu.move(*move)
            elif move in ('left', 'right'):
                if hasattr(menu, 'midi_menu'):
                    menu.midi_menu(move == 'right')
                else:
                    menu.move(*ARROWS[move])
            elif not hasattr(menu, 'repeat_allowed') or menu.repeat_allowed():
                menu.move(*ARROWS[move])

    def first_play_note(self, channel, mapping=None):
        return (mapping or self.mapping)['play']

    def _cc_switch(self, button, value, current):
        if self.cc_mode == 'value':
            return value >= CC_PRESS_MIN
        if value < CC_PRESS_MIN or button in self.held_cc:
            return None
        self.held_cc.add(button)
        return not current

    def midi(self, msg, source='MIDI', profile=None):
        mapping = self.mapping
        if profile and profile['role'] == 'Disabled':
            return
        if msg.type in ('start', 'continue', 'stop', 'clock'):
            with self.lock:
                self.seq.midi(self, source, msg.type)
            return
        if not self.device_maps:
            profile = None
        if profile:
            role = profile['role']
            channel = profile['channel']
            if channel and getattr(msg, 'channel', -1) != channel-1:
                return
            if role == 'Controls only' and msg.type not in ('control_change','program_change'):
                return
            if role == 'Notes only' and msg.type not in ('note_on','note_off','pitchwheel'):
                return
            mapping = profile['mapping'] or mapping
        with self.lock:
            self.midi_activity = getattr(self,'midi_activity',0)+1
            channel_key = (source, getattr(msg, 'channel', 0))
            if msg.type == 'note_off' or (msg.type == 'note_on' and not msg.velocity):
                key = (*channel_key, msg.note)
                # The record pad must always end a held take immediately.
                if (channel_key in self.sustain and key != self.record_button.pad_key
                        and (key in self.voices or key in self.gates)):
                    self.deferred_off.add(key)
                else:
                    self.release_gate(key)
                self.release(key)
                return
            if msg.type == 'control_change':
                button = (source, getattr(msg, 'channel', 0), msg.control)
                # Releases also rearm buttons while MIDI Learn owns the input.
                arrow = next((key for key in ARROWS if mapping[key] == msg.control), None)
                if not arrow:
                    arrow = next((k for k in STRIP_ARROWS if mapping.get(k) == msg.control), None)
                if msg.control == mapping.get('panel_menu'):
                    arrow = 'panel_menu'
                # A centered joystick must release a held arrow. Ignore jitter
                # between the release and press thresholds.
                directional = arrow in ARROWS or arrow in STRIP_ARROWS
                release_max = ARROW_RELEASE_MAX if directional else CC_PRESS_MIN - 1
                if msg.value <= release_max:
                    self.held_cc.discard(button)
                    self._arrow_release(button)
                    if msg.value < CC_PRESS_MIN:
                        self.record_button.release(self, button)
                if (msg.control == mapping['pedal'] and self.pedal_action == 'Sustain'
                        and msg.value < CC_PRESS_MIN):
                    self.sustain.discard(channel_key)
                    for key in tuple(self.deferred_off):
                        if key[:2] == channel_key:
                            self.deferred_off.remove(key)
                            self._release_gate(key)
            if self.midi_editor is not None:
                self.midi_editor.receive(msg, source, profile)
                return
            if msg.type == 'program_change':
                if self.bank_program != 'Off' and not self.dialog_open:
                    self.program_request = (msg.program, self.version, self.project)
                return
            if msg.type == 'pitchwheel':
                if self.bend_range and msg.pitch:
                    span = 8192 if msg.pitch < 0 else 8191
                    self.bends[channel_key] = 2 ** (self.bend_range * msg.pitch / (12*span))
                else:
                    self.bends.pop(channel_key, None)
                return
            if msg.type == 'note_on':
                self.deferred_off.discard((*channel_key, msg.note))
                self.last_midi_note = (str(source), getattr(msg, 'channel', 0) + 1, msg.note)
                self.last_device_map = profile['mapping'] if profile else None
                self.last_note_channel = getattr(msg, 'channel', 0)
                first = self.first_play_note(self.last_note_channel, mapping)
            if msg.type == 'control_change' and msg.control == mapping['sync']:
                enabled = self._cc_switch(button, msg.value, self.sync)
                if enabled is not None:
                    self.set_sync(enabled)
            elif msg.type == 'control_change' and msg.control == mapping['pedal']:
                if self.pedal_action != 'Record':
                    if self.pedal_action == 'Sustain' and msg.value >= CC_PRESS_MIN:
                        self.sustain.add(channel_key)
                    return
                if msg.value >= CC_PRESS_MIN:
                    self.pedals.add(source)
                    self.live_notice = self.record_button.press(self, button)
                else:
                    self.pedals.discard(source)
            elif msg.type == 'control_change' and msg.control in (
                    mapping['seq_play'], mapping['seq_record'], mapping['seq_undo']):
                if msg.control == mapping['seq_undo']:
                    # Undo is a single press, even for value-mode switches.
                    if msg.value < CC_PRESS_MIN or button in self.held_cc:
                        return
                    self.held_cc.add(button)
                    action, enabled = sq.UNDO, None
                else:
                    play = msg.control == mapping['seq_play']
                    action = sq.PLAY if play else sq.RECORD
                    current = self.seq.running if play else self.seq.overdub
                    enabled = self._cc_switch(button, msg.value, current)
                    if play and self.cc_mode == 'value' and enabled:
                        # A fresh high can join an already playing pattern.
                        # Repeated high values must not renew the chord window.
                        if current and button in self.held_cc:
                            return
                        self.held_cc.add(button)
                    elif enabled is None or enabled == current:
                        return
                press = button if action == sq.PLAY and msg.value >= CC_PRESS_MIN else None
                self.live_notice = sq.perform(self, action, enabled, button=press)
                if self.meter_enabled:
                    self.last_adjustment = (time.monotonic(), self.live_notice)
            elif msg.type == 'control_change' and msg.control == mapping['key_mode']:
                if self.cc_mode == 'value':
                    # A latching switch has no separate physical release event.
                    self.live_notice = self.key_mode(msg.value >= CC_PRESS_MIN)
                else:
                    self.key_mode_button(button, msg.value >= CC_PRESS_MIN)
            elif msg.type == 'control_change':
                if msg.control == mapping.get('strip_knob'):
                    # Collapse a sweep between navigation events to its final value.
                    event = StripValue(msg.value, self.control_slot, self.record_button.strip, button)
                    if (not self.knob_pickup and self.strip_moves and isinstance(self.strip_moves[-1], StripValue)):
                        self.strip_moves[-1] = event
                    else:
                        self.strip_moves.append(event)
                    return
                if arrow:
                    press_min = ARROW_PRESS_MIN if directional else CC_PRESS_MIN
                    if msg.value >= press_min and button not in self.held_cc:
                        self.held_cc.add(button)
                        # Resolve chords before queuing. Both releases can arrive
                        # before the next panel tick. Never repeat into the strip.
                        if (self.key_mode_holds and arrow in ('up','down','strip_up','strip_down')
                                and not self.dialog_open and not getattr(getattr(self, 'panel', None), 'modal', False)):
                            self.transpose_step(1 if arrow.endswith('up') else -1)
                            return
                        if arrow != 'panel_menu':
                            now = time.monotonic()
                            self.arrow_holds[button] = arrow, now, now+HOLD_SECONDS
                        if arrow in STRIP_ARROWS:
                            self.strip_moves.append(arrow)
                        elif arrow not in ('left', 'right'):
                            self.strip_moves.append(ARROWS.get(arrow,(0,0)))
                    return
                for key in performance_cc.FIELDS:
                    if msg.control == mapping[key]:
                        if not midi_pickup.allow(self, button, key, msg.value):
                            return
                        self.live_notice = performance_cc.apply(self, key, button, msg.value)
                        return
                for key, spec in live.CONTROLS.items():
                    if msg.control == mapping[key]:
                        if not midi_pickup.allow(self, button, key, msg.value):
                            return
                        if spec.low == 0 and spec.high == 1:
                            value = self._cc_switch(button, msg.value, live.read(self, key))
                            if value is None:
                                return
                        else:
                            value = spec.decode(msg.value)
                        self.live_notice = live.apply(self, key, value)
                        if self.meter_enabled:
                            self.last_adjustment = (time.monotonic(), self.live_notice or
                                                    f'{spec.label}  {spec.format(live.read(self, key))}')
                        break
            elif msg.type == 'note_on' and self.chromatic is not None:
                key = (source, getattr(msg, 'channel', 0), msg.note)
                self.trigger(msg.note - mapping['root'], msg.velocity, key)
            elif msg.type == 'note_on' and mapping['loop'] <= msg.note < mapping["loop"] + len(KEYS) and msg.velocity:
                i = msg.note - mapping['loop']
                self._count_trigger(i, stopping=self.looping[i])
                if self.pads[i].velocity:
                    self.toggle_loop(i, msg.velocity)
                else:
                    self.toggle_loop(i)
                if self.looping[i]:
                    self.envelopes[i].midi_channel = channel_key
            elif msg.type == 'note_on' and first <= msg.note < first + len(KEYS):
                key = (source, getattr(msg, 'channel', 0), msg.note)
                slot = msg.note - first
                previous = self.envelopes[slot]
                self.trigger(slot, msg.velocity, key)
                if self.envelopes[slot] is not previous:
                    self.envelopes[slot].midi_channel = channel_key
