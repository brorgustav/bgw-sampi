"""One preset browser for a four-button panel, the TUI and sampi-config."""
from functools import partial

import chord_presets as chords
from panel_forms import Form, Item


class Presets(Form):
    direct = False
    ask_name = None

    def save_as(self):
        suggested = self.suggestion()

        def save(name):
            self.save(name)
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

    def manage(self, name):
        def replace():
            self.save(name, replace=True)
            self.pop()
            self.message('Replaced preset', name)

        def delete():
            self.files.delete(name)
            self.pop()
            self.message('Deleted preset', name)

        yield Item('Replace', partial(self.confirm, 'Replace '+name+'?', 'Replace', replace,
                                     'Save current settings'))
        yield Item('Delete', partial(self.confirm, 'Delete '+name+'?', 'Delete', delete,
                                    'Remove preset file'))


class SlotPresets(Presets):
    def __init__(self, bank, slot):
        super().__init__()
        import slot_presets
        self.files = slot_presets.FILES
        self.bank, self.slot = bank, slot
        self.generation = bank.load_generation
        self.push(f'Pad {slot+1:02} presets', self.rows)

    def suggestion(self):
        return self.files.suggest(self.bank.pads[self.slot].name or f'Pad {self.slot+1:02}')

    def save(self, name, replace=False):
        import slot_presets
        slot_presets.save(self.bank, self.slot, name, replace=replace, generation=self.generation)

    def rows(self):
        if self.bank.lengths[self.slot]:
            yield Item('Save current', self.save_as, 'Full WAV, pad settings and chords')
        if self.bank.pads[self.slot].chord_setup:
            yield Item('Use project chords', self.detach, 'Clear this pad’s chord override')
        names = self.files.names()
        if not names:
            yield Item('No presets yet', self.back, 'Save from a recorded pad')
        for name in names:
            yield Item(name, partial(self.push, name, partial(self.actions, name)),
                       f'Load on pad {self.slot+1:02}')

    def actions(self, name):
        yield Item(f'Load to pad {self.slot+1:02}', partial(self.load, name),
                   'Replace audio and settings. Undo available.')
        yield from self.manage(name)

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
            return f'Loaded {name} on pad {self.slot+1:02}'

        if self.bank.confirm_paste and self.bank.lengths[self.slot]:
            return self.confirm(f'Replace pad {self.slot+1:02}?', 'Load', apply, name)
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
