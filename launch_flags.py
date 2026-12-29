"""Keep generated service options neutral and make explicit overrides visible."""
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile


DEFAULT = b'OPTIONS="--bank"\n'
LEGACY = (b'OPTIONS="--bank --sync"\n', b'OPTIONS="--bank --sync --midi auto"\n')
ENV = Path(__file__).resolve().with_name('sampi.env')
MODES = {'--headless', '--bank', '--tui', '--gui', '--replace-session'}


def overrides(argv):
    """Report option names only. Paths, Bluetooth addresses and device names stay private."""
    names = []
    for i, word in enumerate(argv):
        flag, _, value = word.partition('=')
        if flag in MODES or not re.fullmatch(r'--[a-zA-Z0-9-]+', flag):
            continue
        if flag == '--midi':
            mode = value or (argv[i+1] if i+1 < len(argv) else '')
            if mode in ('all', 'auto'):
                flag += ' ' + mode
        names.append(flag)
    return tuple(names)


def active():
    flags = overrides(sys.argv[1:])
    if flags:
        print('Launch overrides:', ', '.join(flags), flush=True)
    return flags


def service_flags(path=ENV):
    """Inspect OPTIONS as data, without sourcing the user's environment file."""
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return ()
    except (OSError, UnicodeError):
        return ('Check sampi.env',)
    result = ()
    for line in lines:
        key, sep, value = line.partition('=')
        if sep and key.strip() == 'OPTIONS':
            try:
                # The outer quotes belong to the EnvironmentFile assignment.
                result = overrides(shlex.split(' '.join(shlex.split(value))))
            except ValueError:
                return ('Check sampi.env',)
    return result


def setup(path=ENV, *, create=False):
    """Only replace exact old installer output. Keep all custom OPTIONS intact."""
    if path.is_symlink():
        print('Keeping linked sampi.env. Check launch options in System.')
        return
    if not path.exists():
        if create:
            with path.open('xb') as f:
                f.write(DEFAULT)
        return
    old = path.read_bytes()
    if old not in LEGACY:
        flags = service_flags(path)
        if flags:
            print('Keeping custom sampi.env overrides:', ', '.join(flags))
        return
    folder = Path.home()/'.config/sampi'
    folder.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix='backup-startup-', dir=folder))/path.name
    shutil.copy2(path, backup)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(DEFAULT)
        out.flush()
        os.fsync(out.fileno())
    tmp = Path(out.name)
    try:
        if path.is_symlink() or path.read_bytes() != old or backup.read_bytes() != old:
            raise RuntimeError('sampi.env changed during setup. Check it and run setup again.')
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    print(f'Headless MIDI and loop sync now follow saved settings. Previous options: {backup}')


if __name__ == '__main__':
    setup(create=sys.argv[1:] == ['--create'])
