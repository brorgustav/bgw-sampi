"""One library index per browser. Never scan the disk while painting a screen."""
import json
from threading import Lock

import audio_settings
import samples


STARS = 'sample-favorites.json'
_star_lock = Lock()


def _stars():
    values = json.loads(audio_settings.read(STARS, '[]'))
    if not isinstance(values, list) or not all(isinstance(s, str) for s in values):
        raise ValueError('Invalid sample favorites file')
    return set(values)


class Library:
    def __init__(self, bank):
        self.root = samples.library_path(bank)
        self.paths = samples.library_files(bank)
        folders = {p.parent.name for p in self.paths if p.parent != self.root}
        self.filters = ['All samples', 'Favorites'] + sorted(folders, key=str.casefold)
        try:
            self.favorites = _stars()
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
        return str(path.absolute()) in self.favorites

    def label(self, path):
        label = path.stem
        if self.category is None and path.parent != self.root:
            label = path.parent.name + '/' + label
        return ('* ' if self.starred(path) else '') + label

    def toggle(self, path):
        with _star_lock:
            stars = _stars()
            stars.symmetric_difference_update([str(path.absolute())])
            audio_settings.save(STARS, json.dumps(sorted(stars)))
            self.favorites = stars
        self.select(self.index)
        return self.starred(path)
