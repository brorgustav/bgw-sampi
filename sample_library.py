"""One library index per browser or held shortcut. Never scan while painting."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path
from threading import Lock
import wave

import audio_settings
from sound_layers import label as sound_label
import samples
from ui_errors import ERRORS, explain


STARS = 'sample-favorites.json'
LAST_SAMPLE = 'last-sample.json'
_star_lock = Lock()


class LibraryClosed(Exception):
    """Unwind a nested terminal editor to the grid after a performance key."""


def remember(bank, location):
    """Only a successful pad edit moves the bookmark. Never write on scrolling."""
    if location == bank.library_resume:
        return
    bank.library_resume = location
    try:
        audio_settings.save(LAST_SAMPLE, json.dumps(location))
    except OSError as exc:
        # A failed preference write must not report a successful pad edit as failed.
        bank.library_notice = (bank.take_id, 'Position not saved', str(exc))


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


def slot_for_key(bank, key, action, keymap=None, overrides=None):
    """Only note assignments may pass through a library menu."""
    import calculator
    import pad_layout
    if isinstance(key, int):
        return key-1 if 1 <= key <= bank.slot_count else None
    if action == 'Play selected':
        return bank.control_slot
    if action in ('Disabled', None) and bank.pad_layout == pad_layout.PIANO:
        if keymap is not None and key not in calculator.piano_shortcuts(keymap, overrides):
            return None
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
        return slot_for_key(bank, key, keymap[key], keymap)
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
    """Play from a plain terminal picker without changing the Key Mode instrument."""
    with bank.lock:
        if (bank.recording or bank.record_button.source is not None or bank.key_mode_holds
                or not 0 <= slot < bank.slot_count):
            return
        bank.preview_generation += 1  # Including a silent hit on an empty destination.
        if bank.library_preview is not None:
            bank.stop_preview(bank.library_preview)
        if bank.chromatic is not None:
            return bank.trigger(slot, key=gate or ('terminal', slot))
        bank.select_slot(slot)
        if bank.pad_ready(slot):
            # SSH has no key-up. A second press releases a gate as on the grid.
            button = gate or ('terminal', slot)
            second = bank.secondary_sound(slot)
            if gate is None and (bank.gates[slot] == button or (second is not None and bank.gates[second] == button)):
                bank.release_gate(button)
            else:
                bank.trigger(slot, key=button)


def _instrument(stem):
    """Compare older abbreviated pad names with exported, versioned WAVs."""
    words = stem.casefold().partition(' (')[0].split()
    return tuple('guitar' if word == 'gtr' else word for word in words)


class Library:
    def __init__(self, bank):
        self.bank = bank
        with bank.lock:
            self.project, self.version = bank.project, bank.version
            self.triggers = bank.trigger_count
        self.root = samples.library_path(bank)
        self.paths = samples.library_files(bank)
        self._folders = {}
        for path in self.paths:
            folder = path.parent
            if folder != self.root:
                self._folders.setdefault(folder.name, []).append(path)
        self.filters = ['All samples', 'Favorites'] + sorted(self._folders, key=str.casefold)
        try:
            self.favorites = _stars(self.root)
        except (OSError, ValueError):
            # Leave damaged settings untouched. Toggling reports the error.
            self.favorites = set()
        self.slot = None
        self.follow_pad()
        self.select(0)
        self.cursor = self._restore()

    @property
    def interrupted(self):
        return self.bank.trigger_count != self.triggers

    def follow_pad(self):
        """A page change retargets the marker without moving the browse cursor."""
        if self.bank.edit_slot == self.slot:
            return
        with self.bank.lock:
            self.slot = self.bank.edit_slot
            pad = self.bank.pads[self.slot]
            length = self.bank.lengths[self.slot]
        self.source = self._source(pad, length) if length else None
        self._labels = None

    def _indexed(self, name):
        # Compare only against the existing index. Never probe a path from
        # a project or bookmark, even if it looks like a valid WAV path.
        if not isinstance(name, str) or not name:
            return None
        path = self.root / name
        if path in self.paths and path.relative_to(self.root).as_posix() == name:
            return path

    def _source(self, pad, length):
        # A project may come from another machine. Only match the current
        # index, never open a path taken from project metadata.
        if pad.library_file:
            return self._indexed(pad.library_file)
        if pad.library_file == '' or not pad.name:
            return None
        # Older projects only stored the first 32 characters of the stem.
        exact = [p for p in self.paths if p.stem[:32] == pad.name]
        if len(exact) == 1:
            return exact[0]
        # An exported clip may include a version suffix, e.g. "(Original)".
        # Compare WAV headers only for competing takes of this sound.
        target = _instrument(pad.name)
        candidates = exact or [p for p in self.paths if _instrument(p.stem) == target]
        trimmed = (pad.trim_end or length) - pad.trim_start
        matches = {}
        for path in candidates:
            try:
                with wave.open(str(path), 'rb') as wav:
                    if not wav.getframerate():
                        continue
                    frames = round(wav.getnframes()*self.bank.sample_rate/wav.getframerate())
            except ERRORS:
                continue
            # Library exports use the trimmed audio. Prefer an exact match
            # before allowing one frame of sample-rate conversion rounding.
            score = min((abs(size-frames), rank) for rank, size in enumerate((trimmed, length)))
            if score[0] <= 1:
                matches.setdefault(score, []).append(path)
        if matches:
            best = matches[min(matches)]
            if len(best) == 1:
                return best[0]
        return None

    def _restore(self):
        state = self.bank.library_resume
        if state is None:
            try:
                state = json.loads(audio_settings.read(LAST_SAMPLE, '{}'))
            except (OSError, ValueError):
                state = {}
        if not isinstance(state, dict) or state.get('root') != str(self.root.absolute()):
            state = {}
        # Match only indexed files. A saved path is never opened directly.
        name = state.get('file')
        path = self.source or self._indexed(name)
        if path is None:
            return None
        if str(path.relative_to(self.root)) != name:
            state = {'category': path.parent.name}
        if state.get('favorites') and self.starred(path):
            self.select(1)
        elif path.parent != self.root and state.get('category') == path.parent.name:
            self.select(self.filters.index(path.parent.name, 2))
        return self.files.index(path)

    def location(self, path):
        return dict(root=str(self.root.absolute()), file=str(path.relative_to(self.root)),
                    favorites=self.index == 1, category=self.category)

    def copy(self, preview):
        return samples.copy_wav(self.bank, preview.complete(self.bank),
                                location=self.location(preview.path))

    def load(self, slot, preview):
        """Use the WAV we heard. A library paste never replaces the pad clipboard."""
        bank = self.bank
        wav = preview.complete(bank)
        location = self.location(wav.path)
        with bank.lock:
            self.install(slot, wav)
        remember(bank, location)
        return f'Loaded pad {sound_label(slot)}'

    def install(self, slot, wav):
        """Publish a fully decoded WAV under the caller's bank lock."""
        bank = self.bank
        if bank.project != self.project or bank.edit_slot != slot:
            raise ValueError('Project or pad changed. Try again.')
        if bank.record_button.source is not None or bank.pending_take[slot] is not None:
            raise ValueError('Finish recording first')
        samples.edit(bank, slot, 'import', wav, expected_version=self.version)
        # A new WAV invalidates slices of the old clip. A pitched instrument
        # keeps its pad, octave and layer selection across sound changes.
        if bank.slice_count:
            bank.key_mode(False)
        bank.select_slot(slot)
        # Return both displays to the grid, preserving the import's Undo entry.
        bank.load_generation += 1

    @property
    def category(self):
        return self.filters[self.index] if self.index >= 2 else None

    def select(self, index):
        self.index = index
        if index == 0:
            self.files = self.paths.copy()
        elif index == 1:
            self.files = [p for p in self.paths if self.starred(p)]
        else:
            self.files = self._folders[self.category].copy()
        self._labels = None

    @property
    def labels(self):
        # Holding Library and pressing +/- needs only the file list and cursor.
        # A visible browser builds the labels for its final filter once.
        if self._labels is None:
            self._labels = [self.label(p) for p in self.files]
        return self._labels

    def starred(self, path):
        return bool(self.favorites) and str(path.relative_to(self.root)) in self.favorites

    def label(self, path):
        label = path.stem
        if self.category is None and path.parent != self.root:
            label = path.parent.name + '/' + label
        source = f'[{sound_label(self.slot)}] ' if path == self.source else ''
        return source + ('* ' if self.starred(path) else '') + label

    def toggle(self, path):
        with _star_lock:
            stars = _stars(self.root)
            stars.symmetric_difference_update([str(path.relative_to(self.root))])
            audio_settings.save(STARS, json.dumps(sorted(stars)))
            self.favorites = stars
        self.select(self.index)
        return self.starred(path)


@dataclass(frozen=True)
class _Step:
    target: tuple
    button: tuple
    offset: int
    start: int
    automatic: bool = False


def _read_step(bank, request, library):
    """Worker only. A bad file still has a position we can step past."""
    if library is None:
        library = Library(bank)
        if not library.files:
            raise ValueError('No WAV files')
    start = library.cursor if library.cursor is not None else request.start
    index = (start + request.offset) % len(library.files)
    path = library.files[index]
    try:
        wav = samples.WavPreview.read(bank, path)
        return library, index, wav, wav.cue()
    except ERRORS as error:
        return library, index, None, explain(error)


class LibrarySteps:
    """Tap to browse, or hold and step through WAVs without opening the menu."""
    INTERVAL = .22  # Leave time to hear each WAV. Never queue a backlog of repeats.

    def __init__(self):
        self.button = self.pending = self.job = self.pool = None
        self.library = self.target = None
        self.repeat_key = None
        self.used = False

    def press(self, button):
        if self.button is None:
            self.button, self.used = button, False
            self.library = None

    def release(self, button):
        if self.button != button:
            return False
        self.stop_repeat()
        self.button = self.library = None
        return not self.used  # A completed chord never opens the browser on release.

    def cancel(self, source=None):
        if source is None or any(k and k[0] == source for k in (self.button, self.repeat_key)):
            self.stop_repeat()
        if self.button and (source is None or self.button[0] == source):
            self.button = self.library = None
        if self.pending and (source is None or self.pending.button[0] == source):
            self.pending = None

    @staticmethod
    def token(bank):
        return bank.preview_token(), bank.project, bank.version, bank.sample_dir, bank.chromatic

    def stop_repeat(self):
        self.repeat_key = None
        # A tap must finish even after release. A speculative next WAV must
        # never replace the one the player heard when they let go.
        if (pending := self.pending) and pending.automatic:
            self.pending = None

    def hold(self, bank, key, delta, now):
        from grid_keys import STRIP_DELAY, MAX_REPEAT_SECONDS
        with bank.lock:
            if self.button is None:
                return
            self.move(bank, delta)
            if self.pending:
                self.repeat_key = key
                self.delta = delta
                self.next_step = now + STRIP_DELAY
                self.expires = now + MAX_REPEAT_SECONDS

    def repeat(self, bank, now):
        """Only called while the physical chord is still down."""
        if not self.repeat_key or (now < self.next_step and not (self.pending or self.job)):
            return
        with bank.lock:
            if not self.repeat_key:
                return
            if now >= self.expires or self.target != self.token(bank):
                self.stop_repeat()
            elif self.job or self.pending:
                self.next_step = max(self.next_step, now + self.INTERVAL)
            elif now >= self.next_step:
                self.move(bank, self.delta, automatic=True)
                self.next_step = now + self.INTERVAL

    def move(self, bank, delta, *, automatic=False):
        """Called under the bank lock, including from MIDI. No disk I/O here."""
        if not automatic:
            self.stop_repeat()
        self.used = True
        slot = bank.edit_slot
        try:
            bank.check_library_preview()
            if bank.pending_take[slot] is not None:
                raise ValueError('Finishing take')
            if bank.pads[slot].locked:
                raise ValueError('Pad locked')
            if bank.readonly:
                raise ValueError('Read-only project')
        except ValueError as error:
            self.pending = None
            self.stop_repeat()
            bank.library_notice = (bank.take_id, f'Pad {sound_label(slot)} unchanged', str(error))
            return
        target = self.token(bank)
        if self.target != target:
            self.library = None
        self.target = target
        prior = self.pending
        # Combine quick taps relative to the last installed WAV. A slow read
        # must neither swallow a tap nor play an intermediate sound afterwards.
        start = -1 if delta > 0 else 0
        if prior and prior.target == target and prior.button == self.button:
            start = prior.start
            delta += prior.offset
        self.pending = _Step(target, self.button, delta, start, automatic)

    def poll(self, bank):
        """The control loop owns the single reader and commits only its latest result."""
        if self.job is not None:
            if not self.job.done():
                return
            job, self.job = self.job, None
            if self.pending is self.reading:
                self.finish(bank, job)
        with bank.lock:
            if self.pending is None:
                return
            self.reading, library = self.pending, self.library
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Library step')
        self.job = self.pool.submit(_read_step, bank, self.reading, library)

    def finish(self, bank, job):
        with bank.lock:
            if self.pending is not self.reading:
                return
            self.pending = None
            if self.reading.target != self.token(bank):
                return
            slot = bank.edit_slot
            try:
                library, index, wav, cue = job.result()
                if self.button == self.reading.button:
                    self.library = library
                    library.cursor = index
                if wav is None:
                    raise ValueError(cue)
                bank.check_library_preview()
                library.install(slot, wav)
                bank.audition_library(cue, slot=slot)
                library.version = bank.version
                self.target = self.token(bank)
                bank.library_notice = (bank.take_id, f'Pad {sound_label(slot)}', wav.path.stem)
            except ERRORS as error:
                self.stop_repeat()
                bank.library_notice = (bank.take_id, f'Pad {sound_label(slot)} unchanged', explain(error))
                return
        remember(bank, library.location(wav.path))

    def close(self):
        self.cancel()
        if self.pool is not None:
            self.pool.shutdown(wait=False, cancel_futures=True)
