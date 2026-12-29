"""Private, named preset files shared by the standalone and terminal menus."""
from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import audio_settings
from durable import publish, publish_new


def valid_name(name):
    return (isinstance(name, str) and 0 < len(name) <= 32 and name == name.strip()
            and all(c.isalnum() or c in ' _-#' for c in name))


class PresetFiles:
    def __init__(self, directory, suffix):
        self.directory, self.suffix = directory, suffix

    @property
    def folder(self):
        path = audio_settings.ROOT / self.directory
        if path.is_symlink():
            raise ValueError('Choose a real presets folder')
        return path

    def path(self, name):
        if not valid_name(name):
            raise ValueError('Use 1–32 letters, numbers, spaces, #, - or _')
        path = self.folder / (name + self.suffix)
        if path.is_symlink():
            raise ValueError('Choose a real preset file')
        return path

    def names(self):
        folder = self.folder
        if not folder.exists():
            return []
        return sorted((p.stem for p in folder.iterdir() if p.suffix == self.suffix
                       and valid_name(p.stem) and not p.is_symlink() and p.is_file()), key=str.casefold)

    def suggest(self, base):
        base = ''.join(c if c.isalnum() or c in ' _-#' else ' ' for c in base)
        base = ' '.join(base.split())[:32].strip() or 'Preset'
        used = {name.casefold() for name in self.names()}
        if base.casefold() not in used:
            return base
        for i in range(2, len(used)+3):
            name = f'{base[:31-len(str(i))]} {i}'
            if name.casefold() not in used:
                return name

    @contextmanager
    def writing(self, name, replace=False):
        """Publish only a complete file. New names never clobber an existing one."""
        path = self.path(name)
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with TemporaryDirectory(dir=path.parent, prefix='.saving-') as tmp:
            draft = Path(tmp) / 'preset'
            with draft.open('xb') as out:
                draft.chmod(0o600)
                yield out
                out.flush()
                os.fsync(out.fileno())
            if replace:
                if not path.is_file() or path.is_symlink():
                    raise ValueError('Preset no longer available')
                publish(draft, path)
            else:
                try:
                    publish_new(draft, path)
                except FileExistsError as exc:
                    raise ValueError('Name in use. Choose another or use Replace.') from exc

    def delete(self, name):
        self.path(name).unlink()
