"""Session-local, bounded pad and bank history, including controller edits."""
from dataclasses import replace
from itertools import count
import time

from effects import Bus
from samples import snapshot, put
from sound_layers import B_OFFSET, label as sound_label, pad_number

_order = count(1)


def stamp():
    # Order across two independent stacks without relying on timer resolution.
    return next(_order)


class Edit(list):
    """Sample rows and optional performance state. Never retain a live DSP bus."""
    def __init__(self, rows, label, merge=None, state=None):
        super().__init__(rows)
        self.label = label
        self.merge = merge
        self.state = state
        self.order = stamp()
        self.when = time.monotonic()

    @property
    def size(self):
        return sum(row[1].nbytes for row in self if row[1] is not None)

    def targets(self):
        sides = {row[0] for row in self}
        return ','.join(f'{i+1:02} A+B' if i in sides and i+B_OFFSET in sides else
                        sound_label(i if i in sides else i+B_OFFSET)
                        for i in dict.fromkeys(pad_number(row[0]) for row in self))


class EditHistory:
    def remember_edit(self, entries, label='Sample', *, merge=None, state=None):
        self.redo_stack.clear()
        previous = self.previous
        if isinstance(previous, Edit):
            if (merge and merge == previous.merge and time.monotonic()-previous.when < .5
                    and previous.order > self.seq.last_change(False)):
                previous.when = time.monotonic()
                return
            self.undo_stack.append(previous)
        self.previous = Edit(entries, label, merge, state)
        self._bound_history()

    def _bound_history(self):
        # The newest recording may be a view into the spare row. Always keep
        # that edit intact, even if a single long sample exceeds the budget.
        budget = 16 * 1024 * 1024
        size = sum(edit.size for edit in self.undo_stack) + sum(edit.size for edit in self.redo_stack)
        while size > budget and self.undo_stack:
            size -= self.undo_stack.popleft().size
        while size > budget and len(self.redo_stack) > 1:
            size -= self.redo_stack.popleft().size

    def detach_spare(self):
        # Knob moves can push a recording deeper in the stack. Only copy its
        # old PCM when a new take is actually about to overwrite that row.
        for edit in self.undo_stack:
            for n, (i, data, pad, level) in enumerate(edit):
                if data is not None and data.base is self.spare:
                    edit[n] = (i, data.copy(), pad, level)
                    return

    def remember_pad(self, i, key, *, merge=True):
        if self.readonly or self.recording:
            return
        label = key.replace('_', ' ').capitalize()
        self.remember_edit([(i, None, self.pads[i], self.levels[i])], label,
                           merge=(i, key) if merge else None)

    def remember_bank(self, key, value, *, merge=None):
        if not self.readonly and not self.recording:
            self.remember_edit([], key, merge=merge, state=(key, value))

    def _layer_state(self, pad=None):
        # A native B is inferred from the restored WAV. Snapshot the explicit
        # cross-pad pairing separately and only the affected pad's mix.
        mix = None if pad is None else (pad, self.pad_balances[pad])
        return (self.selected, self.chromatic, self._legacy_layer, self._legacy_balance,
                self.key_octave, self.slice_count, mix)

    def remember_layers(self, rows, label='Layer preset'):
        pad = rows[0][0] if rows[1][0] >= B_OFFSET else None
        self.remember_edit(rows, label, state=('Key Mode', self._layer_state(pad)))

    def _apply_metadata(self, i, pad, level, restart, *, defer_preview=False):
        old = self.pads[i]
        # An unlocked pad must stay unlocked after undoing a level move
        # captured while its recording was protected.
        if pad.locked != old.locked:
            pad = replace(pad, locked=old.locked)
        self.levels[i] = level
        if old == pad:
            return
        if old.mode != pad.mode:
            self.forget_voices(i)
            self._remove_loop(i)
            self.positions[i] = self.lengths[i]
        if (old.trim_start, old.trim_end, old.loop_start, old.loop_end) != (
                pad.trim_start, pad.trim_end, pad.loop_start, pad.loop_end):
            self._cancel_cut(i)
            self.trim_history[i].clear()
            self.auditions[i] = None
            self._anchor_repeat(i)
            old_start = self.key_bounds(i)[0]
            self.pads[i] = pad
            a, z = self.loop_bounds(i) if self.looping[i] else self.bounds(i)
            if (self.positions[i] != self.lengths[i] and not a <= self.positions[i] < z):
                self.positions[i] = a
            if i in self.key_group.groups:
                self.key_group.groups[i].rebase(old_start, *self.key_bounds(i))
            self.pads[i] = old
        self.apply_pad_settings(i, pad, restart=restart, defer_preview=defer_preview)

    def _swap_bank(self, state, prepared, prior_layers=None):
        key, value = state
        if key == 'Effects':
            inverse = self.bus.fx
            self.bus = prepared
        elif key == 'Tempo':
            inverse = self.tempo
            self.tempo = value
            self.taps.clear()
        elif key == 'Loop launch':
            slot, mode = value
            inverse = slot, self.loop_launch[slot]
            self.loop_launch[slot] = mode
            self.seq.launches.pop(slot, None)
        elif key == 'Layer balance':
            slot, balance = value
            inverse = slot, self.pad_balances[slot]
            self.pad_balances[slot] = balance
        elif key == 'Key Mode':
            selected, primary, secondary, balance, octave, slices, mix = value
            inverse = prior_layers
            if mix:
                self.pad_balances[mix[0]] = mix[1]
            if primary is None:
                self.key_mode(False)
                self.select_slot(selected)
            else:
                self.set_key_layers(primary, secondary)
            self._legacy_balance, self.key_octave, self.slice_count = balance, octave, slices
        else:
            index, mix = value
            inverse = index, self.seq.mute_groups[index]
            self.seq.mute_groups[index] = mix
        return key, inverse

    def _replay(self, redo, expected=None):
        with self.lock:
            edit = (self.redo_stack[-1] if self.redo_stack else None) if redo else self.previous
            if (self.recording or self.readonly or not isinstance(edit, Edit)
                    or (expected is not None and expected is not edit)):
                return False
            if any(self.pads[row[0]].locked for row in edit):
                return False
            if edit.state and edit.state[0] == 'Tempo' and any(self.looping):
                return False
            previous = self.bus
            fx = edit.state[1] if edit.state and edit.state[0] == 'Effects' else None
        prepared = Bus(fx, self.sample_rate, len(self.mix), previous) if fx is not None else None
        with self.lock:
            current = (self.redo_stack[-1] if self.redo_stack else None) if redo else self.previous
            if (self.recording or self.readonly or current is not edit or previous is not self.bus
                    or any(self.pads[row[0]].locked for row in edit)):
                return False
            if edit.state and edit.state[0] == 'Key Mode':
                if (self.record_button.source is not None or self.key_mode_holds
                        or any(self.pending_take[i] is not None for i, *_ in edit)
                        or (edit.state[1][2] is not None and self.max_voices < 2)):
                    return False
            inverse = Edit([], edit.label)
            prior_layers = None
            # Replacing a sound can end an old cross-pad pair. Snapshot the
            # attachment before replacing either row, so redo can recover it.
            if edit.state and edit.state[0] == 'Key Mode':
                mix = edit.state[1][-1]
                prior_layers = self._layer_state(mix[0] if mix else None)
            for i, data, pad, level in edit:
                if data is None:
                    inverse.append((i, None, self.pads[i], self.levels[i]))
                else:
                    inverse.append(snapshot(self, i))
            restart = {}
            for i, data, pad, level in edit:
                if data is None:
                    self._apply_metadata(i, pad, level, restart, defer_preview=len(edit) == 2)
                else:
                    put(self, i, data, pad, level)
                    self.raw = None
            # Key Mode can only select the restored pair once both pads exist.
            if edit.state:
                inverse.state = self._swap_bank(edit.state, prepared, prior_layers)
            self._finish_pad_edits(inverse, restart)
            if redo:
                self.redo_stack.pop()
                if isinstance(self.previous, Edit):
                    self.undo_stack.append(self.previous)
                self.previous = inverse
            else:
                self.redo_stack.append(inverse)
                self.previous = self.undo_stack.pop() if self.undo_stack else None
            if self.previous is not None:
                self.previous.merge = None
            self._bound_history()
            self.version += 1
            return True

    def redo(self):
        return self._replay(True)

    def history_rows(self):
        rows = ['Undo latest', 'Redo latest']
        with self.lock:
            undo = list(self.undo_stack)
            if isinstance(self.previous, Edit):
                undo.append(self.previous)
            for verb, edits, sequence in [('Undo', undo, self.seq._undo),
                                           ('Redo', self.redo_stack, self.seq._redo)]:
                items = [(order, 'SQ ' + label) for label, _, order in sequence]
                for edit in edits:
                    pads = edit.targets()
                    items.append((edit.order, (pads + ' ' if pads else '') + edit.label))
                rows.extend(f'{verb} {n}  {what}' for n, (_, what)
                            in enumerate(sorted(items, reverse=True), 1))
        return rows

    def latest_edit(self, redo=False):
        """Choose the most recent operation without disturbing scoped undo."""
        with self.lock:
            if self.readonly or self.recording:
                return 'Finish recording in a writable project'
            entry = (self.redo_stack[-1] if self.redo_stack else None) if redo else self.previous
            if self.seq.last_change(redo) > getattr(entry, 'order', 0):
                return self.seq.redo(self) if redo else self.seq.undo(self)
            if not isinstance(entry, Edit):
                return 'Nothing to redo' if redo else 'Nothing to undo'
            label = getattr(entry, 'label', 'Sample')
            if entry and isinstance(entry, Edit):
                label += ' #' + entry.targets()
        if self._replay(redo, entry):
            return ('Redid ' if redo else 'Undid ') + label
        return 'Edit blocked. Check locks and loops.'
