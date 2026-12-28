"""Portable snapshots of shared performance and navigation bindings."""
import json
import os
from pathlib import Path
import tempfile

import audio_settings
import calculator
from durable import publish, publish_new
import pad_navigation as nav
import preferences


def _folder():
    folder = audio_settings.ROOT / 'keymaps'
    if folder.is_symlink():
        raise ValueError('Choose a real keymaps folder')
    return folder


def _valid(name):
    return (0 < len(name) <= 32 and name == name.strip()
            and all(c.isalnum() or c in ' _-' for c in name))


def _path(name):
    if not _valid(name):
        raise ValueError('Use 1–32 letters, numbers, spaces, - or _')
    path = _folder() / (name + '.json')
    if path.is_symlink():
        raise ValueError('Choose a real keymap file')
    return path


def names():
    folder = _folder()
    if not folder.exists():
        return []
    return sorted((p.stem for p in folder.iterdir() if p.suffix == '.json'
                   and _valid(p.stem) and not p.is_symlink() and p.is_file()), key=str.casefold)


def suggestion():
    used = {name.casefold() for name in names()}
    return next(f'Map {i}' for i in range(1, len(used)+2) if f'map {i}' not in used)


def _bindings(data, values):
    """Validate both layers before offering any changes to the editor."""
    if (not isinstance(data, dict) or type(data.get('version')) is not int
            or data['version'] != 1):
        raise ValueError('Unknown keymap version')
    keys, menu = data.get('performance'), data.get('menu')
    if (not isinstance(keys, dict) or not isinstance(menu, dict) or not keys
            or keys.keys() != menu.keys() or not keys.keys() <= calculator.DEFAULTS.keys()
            or not set(calculator.PAD_KEYS) <= keys.keys()):
        raise ValueError('Invalid keymap keys')
    # A key added in a newer release keeps its current assignment.
    bindings = {calculator.field(k): v for k,v in keys.items()}
    bindings.update({nav.field(k): v for k,v in menu.items()})
    bindings['nav_hold'] = data.get('menu_hold')
    preferences.upgrade_pad_actions(bindings)
    for field, value in bindings.items():
        preferences.FIELDS[field].check(value)
    preferences.validate_navigation({**values, **bindings})
    return bindings


def load(name, values):
    path = _path(name)
    if not path.is_file():
        raise ValueError('Keymap no longer available')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, RecursionError) as exc:
        raise ValueError('Unreadable keymap. Current keys kept.') from exc
    return _bindings(data, values)


def differences(name, values):
    return {k: v for k,v in load(name, values).items() if v != values[k]}


def save(name, values, *, replace=False):
    path = _path(name)
    data = dict(version=1, menu_hold=values['nav_hold'],
                performance={k: values[calculator.field(k)] for k in calculator.DEFAULTS},
                menu={k: values[nav.field(k)] for k in nav.DEFAULTS})
    _bindings(data, values)
    path.parent.mkdir(parents=True, exist_ok=True)
    if replace and not path.is_file():
        raise ValueError('Keymap no longer available')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.saving-') as tmp:
        draft = Path(tmp) / 'keys'
        with draft.open('x', encoding='utf-8') as out:
            json.dump(data, out, sort_keys=True, indent=2)
            out.write('\n')
            out.flush()
            os.fsync(out.fileno())
        if replace:
            publish(draft, path)
        else:
            try:
                publish_new(draft, path)
            except FileExistsError as exc:
                raise ValueError('Name in use. Choose Saved keymaps to replace it.') from exc


def delete(name):
    _path(name).unlink()
