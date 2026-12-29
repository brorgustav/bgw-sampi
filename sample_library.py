"""One library index per browser. Never scan the disk while painting a screen."""
import json
from pathlib import Path
from threading import Lock

import audio_settings
import samples


STARS = 'sample-favorites.json'
_star_lock = Lock()


def portable_stars(text, root):
    values = json.loads(text)
    if not isinstance(values, list) or not all(isinstance(s, str) for s in values):
        raise ValueError('Invalid sample favorites file')
    # Pre-portability builds stored absolute paths. Only migrate entries
    # inside this library, leaving favorites from other locations untouched.
    base = Path(root).absolute()
    return {str(Path(x).relative_to(base)) if Path(x).is_relative_to(base) else x
            for x in values}


def _stars(root):
    return portable_stars(audio_settings.read(STARS, '[]'), root)


def slot_for_key(bank, key, action):
    """Only note assignments may pass through a library menu."""
    import calculator
    import pad_layout
    if isinstance(key, int):
        return key-1 if 1 <= key <= bank.slot_count else None
    if action == 'Play selected':
        return bank.control_slot
    if action in ('Disabled', None) and bank.pad_layout == pad_layout.PIANO:
        return calculator.PIANO_HID.get(key)
    if action and action.startswith(('Page pad ', 'Page slot ', 'Play slot ')):
        index = int(action.split()[-1])-1
        slots = (range(bank.slot_count) if action.startswith('Play slot ') else
                 pad_layout.grid(bank).slots(bank.control_slot))
        if 0 <= index < len(slots):
            return slots[index]
    return None


def terminal_slot(bank, key, keymap=None, shortcuts=None):
    import curses
    import pad_layout
    if isinstance(key, int):
        if curses.KEY_F1 <= key < curses.KEY_F1 + bank.slot_count:
            return key - curses.KEY_F1
        key = chr(key) if 0 <= key < 128 else None
    if not key:
        return None
    if bank.pad_layout == pad_layout.PIANO and key in pad_layout.PIANO_KEYS:
        return pad_layout.PIANO_KEYS.index(key)
    if keymap and key in keymap:
        return slot_for_key(bank, key, keymap[key])
    if key in '123456789':
        action = shortcuts.get(key) if shortcuts else 'Page slot ' + key
        return slot_for_key(bank, key, action)
    return None


def next_page(bank):
    import pad_layout
    with bank.lock:
        if bank.chromatic is None:
            bank.select_slot(pad_layout.grid(bank).turn(bank.control_slot))


def play_pad(bank, slot, gate=None):
    """An explicit library pad hit addresses a slot even on a pitched grid."""
    with bank.lock:
        if (bank.recording or bank.record_button.source is not None or bank.key_mode_holds
                or not 0 <= slot < bank.slot_count):
            return
        if bank.chromatic is not None:
            bank.key_mode(False)
        if bank.library_preview is not None:
            bank.stop_preview(bank.library_preview)
        bank.select_slot(slot)
        if bank.lengths[slot]:
            # SSH has no key-up. A second press releases a gate as on the grid.
            button = gate or ('terminal', slot)
            if gate is None and bank.gates[slot] == button:
                bank.release_gate(button)
            else:
                bank.trigger(slot, key=button, replay_loop=True)


class Library:
    def __init__(self, bank):
        self.bank = bank
        self.project, self.version = bank.project, bank.version
        self.root = samples.library_path(bank)
        self.paths = samples.library_files(bank)
        folders = {p.parent.name for p in self.paths if p.parent != self.root}
        self.filters = ['All samples', 'Favorites'] + sorted(folders, key=str.casefold)
        try:
            self.favorites = _stars(self.root)
        except (OSError, ValueError):
            # Leave damaged settings untouched. Toggling reports the error.
            self.favorites = set()
        self.select(0)

    def load(self, slot, preview):
        """Use the WAV we heard. A library paste never replaces the pad clipboard."""
        bank = self.bank
        with bank.lock:
            if bank.project != self.project or bank.control_slot != slot:
                raise ValueError('Bank or pad changed. Try again.')
            if bank.record_button.source is not None or bank.pending_take[slot] is not None:
                raise ValueError('Finish recording first')
            samples.edit(bank, slot, 'import', preview, expected_version=self.version)
            if bank.chromatic is not None:
                bank.key_mode(False)
            bank.select_slot(slot)
            # Share the bank-load screen transition. This dismisses parent
            # menus on both displays without touching other pads or history.
            bank.load_generation += 1
        return f'Loaded pad {slot+1:02}'

    @property
    def category(self):
        return self.filters[self.index] if self.index >= 2 else None

    def select(self, index):
        self.index = index
        self.files = [p for p in self.paths if index == 0 or
                      (index == 1 and self.starred(p)) or
                      (index >= 2 and p.parent == self.root / self.category)]
        self.labels = [self.label(p) for p in self.files]

    def starred(self, path):
        return str(path.relative_to(self.root)) in self.favorites

    def label(self, path):
        label = path.stem
        if self.category is None and path.parent != self.root:
            label = path.parent.name + '/' + label
        return ('* ' if self.starred(path) else '') + label

    def toggle(self, path):
        with _star_lock:
            stars = _stars(self.root)
            stars.symmetric_difference_update([str(path.relative_to(self.root))])
            audio_settings.save(STARS, json.dumps(sorted(stars)))
            self.favorites = stars
        self.select(self.index)
        return self.starred(path)
