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


class Library:
    def __init__(self, bank):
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
