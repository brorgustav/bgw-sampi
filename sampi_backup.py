"""Back up and restore local Sampi data, preserving replaced directories."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import tempfile
import zipfile


def roots():
    home = Path.home()
    folders = {'settings': home/'.config'/'sampi', 'Sampi': home/'Sampi'}
    prefs = folders['settings']/'defaults.json'
    if prefs.exists():
        saved = json.loads(prefs.read_text())
        for key in ('sample_dir', 'project'):
            if saved.get(key):
                path = Path(saved[key]).expanduser().resolve()
                if path.exists() and not path.is_relative_to(folders['Sampi']):
                    folders[key] = path
    return folders


def backup(path):
    folders = roots()
    if any(path.resolve().is_relative_to(root.resolve()) for root in folders.values()):
        raise ValueError('Save the archive outside Sampi data folders.')
    with zipfile.ZipFile(path, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('sampi-backup.json', '{"version": 1}')
        for label, root in folders.items():
            files = [root] if root.is_file() else root.rglob('*')
            for file in files:
                if file.is_symlink() or not file.is_file():
                    continue
                if label == 'sample_dir' and file.suffix.lower() != '.wav':
                    continue
                relative = file.name if root.is_file() else file.relative_to(root)
                archive.write(file, str(Path(label)/relative))


def restore(path):
    home = Path.home()
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory(dir=home) as tmp:
        if json.loads(archive.read('sampi-backup.json')) != {'version': 1}:
            raise ValueError('Unsupported backup')
        for entry in archive.namelist():
            name = Path(entry)
            if name.is_absolute() or '..' in name.parts or not name.parts or name.parts[0] not in (
                    'settings', 'Sampi', 'sample_dir', 'project', 'sampi-backup.json'):
                raise ValueError('Invalid backup path')
        archive.extractall(tmp)
        stage = Path(tmp)
        prefs = stage/'settings'/'defaults.json'
        if prefs.exists():
            values = json.loads(prefs.read_text())
            for key in ('sample_dir', 'project'):
                source = stage/key
                if source.is_dir():
                    destination = Path('Sampi')/('restored-'+stamp)/key
                    (stage/destination).parent.mkdir(parents=True, exist_ok=True)
                    source.rename(stage/destination)
                    values[key] = str(home/destination if key == 'sample_dir' else
                                      home/destination/Path(values[key]).name)
            prefs.write_text(json.dumps(values))
        moved = []
        try:
            for label, target in [('Sampi', home/'Sampi'), ('settings', home/'.config'/'sampi')]:
                source = stage/label
                if not source.is_dir():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                previous = target.with_name(target.name+'.before-'+stamp)
                if target.exists():
                    target.rename(previous)
                moved.append((source, target, previous))
                source.rename(target)
        except OSError:
            for source, target, previous in reversed(moved):
                if target.exists():
                    target.rename(source)
                if previous.exists():
                    previous.rename(target)
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--restore', action='store_true')
    args = parser.parse_args()
    if args.restore:
        if input('Close Sampi first. Restore and move existing data aside? [y/N] ').lower() != 'y':
            raise SystemExit('Cancelled')
        restore(args.archive)
    else:
        backup(args.archive)
    print('Completed', args.archive)
