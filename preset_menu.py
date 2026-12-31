"""One preset browser for a four-button panel, the TUI and sampi-config."""
from functools import partial

import chord_presets as chords
from sound_layers import B_OFFSET, label as sound_label, pad_number
from panel_forms import Form, Item


class Presets(Form):
    direct = False
    ask_name = None

    def save_as(self, *, proposed=None, writer=None):
        suggested = self.files.suggest(proposed) if proposed else self.suggestion()
        write = writer or self.save

        def save(name):
            write(name)
            self.pop()
            self.message('Saved preset', name)

        def enter():
            if self.ask_name:
                name = self.ask_name()
                if name is not None:
                    save(name.strip())
            else:
                self.text('Preset name', '', save, on_back=False)

        self.push('Save preset', lambda: [
            Item('Save as '+suggested, partial(save, suggested), 'Use suggested name'),
            Item('Enter name', enter, 'Use up to 32 characters')])

    def manage(self, name, *, writer=None, allow_replace=True):
        def replace():
            (writer or self.save)(name, replace=True)
            self.pop()
            self.message('Replaced preset', name)

        def delete():
            self.files.delete(name)
            self.pop()
            self.message('Deleted preset', name)

        if allow_replace:
            yield Item('Replace', partial(self.confirm, 'Replace '+name+'?', 'Replace', replace,
                                         'Save both layers' if writer else 'Save current settings'))
        yield Item('Delete', partial(self.confirm, 'Delete '+name+'?', 'Delete', delete,
                                    'Remove preset file'))


class SlotPresets(Presets):
    def __init__(self, bank, slot):
        super().__init__()
        import slot_presets
        self.files = slot_presets.FILES
        self.bank, self.slot = bank, slot
        self.generation = bank.load_generation
        self.push(f'Pad {sound_label(slot)} presets', self.rows)

    def suggestion(self):
        return self.files.suggest(self.bank.pads[self.slot].name or f'Pad {sound_label(self.slot)}')

    def save(self, name, replace=False, *, second=None):
        import slot_presets
        slot_presets.save(self.bank, self.slot, name, second=second, replace=replace,
                          generation=self.generation)

    def rows(self):
        import slot_presets
        if self.bank.load_generation != self.generation:
            yield Item('Project changed', self.leave, 'Reopen Slot presets')
            return
        if self.bank.lengths[self.slot]:
            yield Item('Save current', self.save_as, 'Full WAV, pad settings and chords')
            second = slot_presets.layer_b(self.bank, self.slot)
            if second is not None and self.bank.lengths[second]:
                native = second >= B_OFFSET
                pads = f'{pad_number(self.slot)+1:02} AB' if native else f'{self.slot+1:02}-{second+1:02}'
                yield Item('Save both layers', partial(self.save_as, proposed=('Pad ' if native else 'Pads ')+pads,
                                                       writer=partial(self.save, second=second)),
                           f'{pads}  Both WAVs, tuning, balance and chords')
        if self.bank.pads[self.slot].chord_setup:
            yield Item('Use project chords', self.detach, 'Clear this pad’s chord override')
        names = self.files.names()
        if not names:
            yield Item('No presets yet', self.back, 'Save from a recorded pad')
        for name in names:
            yield Item(name, partial(self.push, name, partial(self.actions, name)),
                       f'Load on pad {sound_label(self.slot)}')

    def actions(self, name):
        import slot_presets
        try:
            pair = slot_presets.is_pair(name, self.bank.audio.shape[1])
        except (OSError, ValueError) as exc:
            yield Item('Cannot load', partial(self.message, 'Preset', str(exc)), str(exc))
            yield from self.manage(name, allow_replace=False)
            return
        if pair:
            pad = pad_number(self.slot)
            if self.bank.pad_ab:
                yield Item('Load A+B here', partial(self.load_pair, name, pad+B_OFFSET, self.bank.version),
                           f'Both sounds on pad {pad+1:02}')
            if self.slot == pad and self.bank.secondary_sound(pad) is None:
                yield Item(f'Load layers A {self.slot+1:02}', partial(self.choose_second, name),
                           'Choose another pad for B')
            second = slot_presets.layer_b(self.bank, self.slot)
            yield from self.manage(name, writer=partial(self.save, second=second),
                                   allow_replace=second is not None)
        else:
            yield Item(f'Load to pad {sound_label(self.slot)}', partial(self.load, name),
                       'Replace audio and settings. Undo available.')
            yield from self.manage(name)

    def choose_second(self, name):
        b = self.bank
        with b.lock:
            if self.generation != b.load_generation:
                raise ValueError('Project changed. Reopen Slot presets.')
            if b.pads[self.slot].locked:
                raise ValueError('Unlock pad A in Shortcuts')
            version = b.version
            targets = [(bool(b.lengths[i]), i, b.pads[i].name)
                       for i in range(b.slot_count) if i != self.slot
                       and b.secondary_sound(i) is None and not b.pads[i].locked and b.pending_take[i] is None]
        if not targets:
            raise ValueError('Unlock a second pad for layer B')

        def choices():
            for occupied, i, title in sorted(targets):
                label = (title or 'Recorded') if occupied else 'Empty'
                yield Item(f'{i+1:02}  {label}', partial(self.load_pair, name, i, version),
                           f'A {self.slot+1:02}  B {i+1:02}')

        self.push('Layer B pad', choices)

    def load_pair(self, name, second, version):
        import slot_presets
        first = pad_number(self.slot)
        native = second >= B_OFFSET
        pads = f'{first+1:02} A+B' if native else f'{first+1:02}+{second+1:02}'

        def apply():
            slot_presets.load(self.bank, first, name, second=second, generation=self.generation,
                              expected_version=version)
            self.direct = True
            return 'Loaded layers '+pads

        with self.bank.lock:
            if version != self.bank.version or self.generation != self.bank.load_generation:
                raise ValueError('Project changed. Reopen Slot presets.')
            used = [sound_label(i) for i in (first, second)
                    if self.bank.valid_sound(i) and self.bank.lengths[i]]
        if used:
            return self.confirm('Replace ' + (pads if native else '+'.join(used)) + '?', 'Load '+pads, apply,
                                'Undo restores both')
        return apply()

    def detach(self):
        import samples
        with self.bank.lock:
            if self.generation != self.bank.load_generation:
                raise ValueError('Project changed. Reopen Slot presets.')
            samples.edit(self.bank, self.slot, 'settings', dict(chord_setup=()))
        return 'Using project chords'

    def load(self, name):
        import slot_presets
        version = self.bank.version

        def apply():
            slot_presets.load(self.bank, self.slot, name, generation=self.generation,
                              expected_version=version)
            self.direct = True
            return f'Loaded {name} on pad {sound_label(self.slot)}'

        if self.bank.confirm_paste and self.bank.lengths[self.slot]:
            return self.confirm(f'Replace pad {sound_label(self.slot)}?', 'Load', apply, name)
        return apply()


class ChordPresets(Presets):
    files = chords

    def __init__(self, bank=None, values=None, original=None, *, direct=False):
        super().__init__()
        self.bank, self.values, self.original = bank, values, original
        self.direct = direct
        self.push('Chord presets', self.rows)

    def current(self):
        return chords.current(self.bank) if self.bank is not None else chords.snapshot(self.values)

    def suggestion(self):
        return chords.suggestion(self.current())

    def save(self, name, replace=False):
        chords.save(name, self.current(), replace=replace)

    def rows(self):
        yield Item('Save current', self.save_as, chords.summary(self.current()))
        try:
            self.default = chords.default()
        except (OSError, ValueError):
            self.default = ('Unreadable', None)
        if self.default:
            yield Item('Clear default  '+self.default[0], lambda:self.set_default(None),
                       'Use saved Chords at startup')
        yield Item('Factory presets', partial(self.push, 'Factory presets', self.factory_rows),
                   'Ready to play')
        for name in chords.names():
            yield self.entry(name, False)

    def factory_rows(self):
        for name in chords.FACTORY:
            yield self.entry(name, True)

    def entry(self, name, builtin):
        marker = '* ' if (name, builtin) == self.default else ''
        return Item(marker+name, partial(self.push, name, partial(self.actions, name, builtin)),
                    'Global default' if marker else 'Load or set as default')

    def actions(self, name, builtin):
        try:
            info = chords.summary(chords.load(name, builtin))
        except (OSError, ValueError) as exc:
            # A damaged file can still be removed or replaced from this menu.
            info = str(exc)
        yield Item('Load' if self.bank is None else 'Load now', partial(self.load, name, builtin), info)
        if self.default == (name, builtin):
            yield Item('Clear default', partial(self.set_default, None), 'Use saved Chords at startup')
        else:
            yield Item('Set as default', partial(self.set_default, name, builtin), 'Across projects, next launch')
        if not builtin:
            yield from self.manage(name)

    def load(self, name, builtin):
        values = chords.load(name, builtin)
        if self.bank is not None:
            with self.bank.lock:
                self.bank.chords.configure(self.bank, values)
            if self.original is not None:
                # The new live state is not an edit to the saved defaults.
                self.original.update(values)
        if self.values is not None:
            self.values.update(values)
        return 'Loaded '+name + ('  S to save' if self.bank is None else '')

    def set_default(self, name, builtin=False):
        chords.set_default(name, builtin)
        del self.stack[1:]
        self.refresh()
        self.message('Global default', name or 'Saved Chords settings')


def terminal(win, form):
    """Run the same actions with plain terminal name entry and an explicit Back row."""
    import curses
    from sampler_menu import CANCEL, ENTER, NAV, navigate, prompt, screen
    from sampi_config import next_key, settings_key
    form.ask_name = lambda: prompt(win, 'Preset name', hint='1–32 characters')
    try:
        while True:
            title, labels, index, hint = form.screen()
            screen(win, title, list(labels), index, hint, footer='Enter select  Esc back  Up/Down move')
            key = next_key(win) if form.kind == 'confirm' else settings_key(win)
            if key in NAV:
                form.page.focus(navigate(win, key, index, len(labels)))
                continue
            if key in CANCEL or key == curses.KEY_LEFT:
                result = form.key('A')
            elif key in ENTER or (key == curses.KEY_RIGHT and form.kind != 'confirm'):
                result = form.key('B')
            else:
                continue
            if result is not None:
                return result
    finally:
        form.close()
