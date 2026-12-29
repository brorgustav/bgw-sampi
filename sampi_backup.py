"""Back up and restore local Sampi data, preserving replaced directories."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import tempfile
import zipfile

from durable import publish_new
from pad_layout import BANK_SIZES
from sample_library import STARS, portable_stars


def local(value):
    path = Path(value)
    if path.parts[:1] == ('~',):
        return Path.home().joinpath(*path.parts[1:])
    return path.expanduser().absolute()


def read_settings(folder):
    prefs = folder/'defaults.json'
    values = json.loads(prefs.read_text()) if prefs.is_file() else {}
    if not isinstance(values, dict):
        raise ValueError('Invalid Sampi settings')
    last = folder/'last-bank'
    session = folder/'last-session'
    current = last.read_text().strip() if last.is_file() else ''
    try:
        resume = json.loads(session.read_text()) if session.is_file() else {}
    except ValueError:
        resume = {}
    return values, current, resume if isinstance(resume, dict) else {}


def roots():
    home = Path.home()
    folders = {'settings': home/'.config'/'sampi', 'Sampi': home/'Sampi'}
    values, last, _ = read_settings(folders['settings'])
    for key in ('sample_dir', 'project'):
        value = values.get(key) or (last if key == 'project' else '')
        if value:
            path = local(value)
            if path.is_symlink() or path.is_relative_to(folders['Sampi']):
                continue
            if (path.is_dir() if key == 'sample_dir' else path.is_file()):
                folders[key] = path
    return folders


def bank_file(path):
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with zipfile.ZipFile(path) as bank:
            names = bank.namelist()
            return len(names) in BANK_SIZES and sorted(names) == [
                f'pad-{i:02}.wav' for i in range(1, len(names)+1)]
    except (OSError, zipfile.BadZipFile):
        return False


def external_banks(project):
    if project:
        folder = project.parent
        for parent in (folder, folder/'Templates'):
            if parent.is_symlink():
                continue
            for path in sorted(parent.glob('*.zip')):
                if path != project and bank_file(path):
                    yield path, Path('project') / path.relative_to(folder)


class Inventory:
    """Freeze the file list before printing the summary or opening the destination."""
    def __init__(self, include_banks=False):
        self.folders = roots()
        self.files = {}
        for label, root in self.folders.items():
            single = root.is_file()
            if root.is_symlink():
                raise ValueError(f'Choose a real folder for {label}')
            for file in ([root] if single else root.rglob('*')):
                if file.is_symlink() or not file.is_file():
                    continue
                if label == 'sample_dir' and file.suffix.lower() != '.wav':
                    continue
                self.files[file] = Path(label)/(file.name if single else file.relative_to(root))
        extras = dict(external_banks(self.folders.get('project')))
        self.omitted = len(extras) if not include_banks else 0
        if include_banks:
            self.files.update(extras)
        settings = self.folders['settings']
        saved, last, session = read_settings(settings)
        self.paths = {}
        self.warnings = []
        for field in ('sample_dir', 'project'):
            value = saved.get(field)
            if value and local(value).is_symlink():
                self.warnings.append(f'Symlink {field} excluded')
            elif value and not local(value).exists():
                self.warnings.append(f'Missing {field} excluded')
        for key, value in (('project', saved.get('project')), ('last-bank', last),
                           ('last-session', session.get('bank')), ('sample_dir', saved.get('sample_dir'))):
            if not value:
                continue
            p = local(value)
            if p in self.files:
                self.paths[key] = str(self.files[p])
            elif key == 'sample_dir' and p == self.folders.get('sample_dir'):
                self.paths[key] = 'sample_dir'
            elif key == 'sample_dir' and p.is_relative_to(self.folders['Sampi']):
                self.paths[key] = str(Path('Sampi')/p.relative_to(self.folders['Sampi']))
            elif key == 'last-bank':
                self.warnings.append('Last used project excluded')
        library = local(saved.get('sample_dir') or '~/Sampi/Samples')
        self.star_file = settings/STARS
        self.stars = None
        self.matched = 0
        if self.star_file in self.files:
            try:
                self.stars = portable_stars(self.star_file.read_text(), library)
                self.matched = sum(1 for fav in self.stars if library/fav in self.files)
            except ValueError:
                self.warnings.append('Unreadable favorites preserved without conversion')

    def summary(self):
        names = self.files.values()
        banks = [p for file, p in self.files.items()
                 if p.suffix.lower() == '.zip' and p.parts[0] in ('Sampi', 'project')
                 and not any(part.startswith('.') for part in p.parts) and bank_file(file)]
        templates = sum(p.parent.name == 'Templates' for p in banks)
        waves = sum(p.suffix.lower() == '.wav' for p in names)
        counts = (f'Projects {len(banks)-templates} | Templates {templates} | WAVs {waves} | '
                  f'Matched favorites {self.matched} | External projects/templates omitted {self.omitted}')
        return '\n'.join([counts, *self.warnings])

    def write(self, path):
        if any(path.resolve().is_relative_to(root.resolve()) for root in self.folders.values()):
            raise ValueError('Save the archive outside Sampi data folders.')
        # Write the completed archive first. A failed read or full drive must
        # not leave a partial backup with the requested name.
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            draft = Path(temp)/'backup.zip'
            with zipfile.ZipFile(draft, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('sampi-backup.json', json.dumps({'version': 2, 'paths': self.paths}))
                for file, relative in self.files.items():
                    if file.is_symlink():
                        raise ValueError(f'File changed during backup: {relative}')
                    if file == self.star_file and self.stars is not None:
                        archive.writestr(str(relative), json.dumps(sorted(self.stars)))
                    else:
                        archive.write(file, str(relative))
            with draft.open('rb') as f:
                os.fsync(f.fileno())
            publish_new(draft, path)


def backup(path, *, include_banks=False):
    Inventory(include_banks).write(path)


def legacy_location(stage, value):
    # Version 1 saved /old/home/Sampi/... literally. Only remap a suffix
    # present in the extracted archive, never search the host by basename.
    if value:
        parts = Path(value).parts
        if 'Sampi' in parts and '..' not in parts:
            candidate = Path(*parts[parts.index('Sampi'):])
            if (stage/candidate).exists():
                return candidate
    return None


def rebase(stage, home, stamp, paths, *, legacy=False):
    settings = stage/'settings'
    values, last, session = read_settings(settings)
    library = local(values.get('sample_dir') or '~/Sampi/Samples')
    if legacy:
        for key, value in (('project', values.get('project')), ('sample_dir', values.get('sample_dir')),
                           ('last-bank', last), ('last-session', session.get('bank'))):
            name = legacy_location(stage, value)
            if name is not None:
                paths[key] = str(name)
    stars = settings/STARS
    if stars.is_file():
        try:
            favorites = portable_stars(stars.read_text(), library)
        except ValueError:
            pass
        else:
            if legacy and not (stage/'sample_dir').exists():
                root = Path(paths.get('sample_dir', 'Sampi/Samples'))
                for favorite in tuple(favorites):
                    name = legacy_location(stage, favorite)
                    if name and name.is_relative_to(root):
                        favorites.remove(favorite)
                        favorites.add(str(name.relative_to(root)))
            stars.write_text(json.dumps(sorted(favorites)))
    external = Path('Sampi') / ('restored-'+stamp)
    for key in ('sample_dir', 'project'):
        source = stage/key
        if not source.is_dir():
            continue
        (stage/external).mkdir(parents=True, exist_ok=True)
        source.rename(stage/external/key)
        # Backups made before version 2 had no relative path manifest.
        if key == 'sample_dir':
            paths.setdefault(key, key)
        elif values.get('project'):
            dest = str(Path(key)/Path(values[key]).name)
            paths.setdefault(key, dest)
            if last == values[key]:
                paths.setdefault('last-bank', dest)
            if session.get('bank') == values[key]:
                paths.setdefault('last-session', dest)

    for key, relative in paths.items():
        if not isinstance(relative, str):
            raise ValueError('Invalid backup location')
        name = Path(relative)
        if (key not in ('sample_dir', 'project', 'last-bank', 'last-session')
                or name.is_absolute() or '..' in name.parts or not name.parts
                or name.parts[0] not in ('Sampi', 'sample_dir', 'project')):
            raise ValueError('Invalid backup location')
        if name.parts[0] != 'Sampi':
            name = external/name
        destination = str(home/name)
        if key == 'last-bank' and last:
            (settings/key).write_text(destination)
        elif key == 'last-session' and session:
            session['bank'] = destination
            (settings/key).write_text(json.dumps(session))
        elif key in ('sample_dir', 'project'):
            values[key] = destination
    if (settings/'defaults.json').exists():
        (settings/'defaults.json').write_text(json.dumps(values))


def restore(path):
    home = Path.home()
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory(dir=home) as tmp:
        header = json.loads(archive.read('sampi-backup.json'))
        if (not isinstance(header, dict) or header.get('version') not in (1, 2)
                or not isinstance(header.get('paths', {}), dict)):
            raise ValueError('Unsupported backup')
        for entry in archive.namelist():
            name = Path(entry)
            if name.is_absolute() or '..' in name.parts or not name.parts or name.parts[0] not in (
                    'settings', 'Sampi', 'sample_dir', 'project', 'sampi-backup.json'):
                raise ValueError('Invalid backup path')
        archive.extractall(tmp)
        stage = Path(tmp)
        rebase(stage, home, stamp, header.get('paths', {}), legacy=header['version'] == 1)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path, nargs='?')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--restore', action='store_true')
    mode.add_argument('--dry-run', action='store_true', help='show the inventory without writing')
    parser.add_argument('--include-project-folder', '--include-bank-folder',
                        dest='include_bank_folder', action='store_true',
                        help='include sibling Sampi projects and Templates next to the external project')
    args = parser.parse_args()
    if not args.dry_run and not args.archive:
        parser.error('Choose an archive filename')
    try:
        if args.restore:
            if args.include_bank_folder:
                parser.error('--include-project-folder is only for creating a backup')
            if input('Close Sampi first. Restore and move existing data aside? [y/N] ').lower() != 'y':
                raise SystemExit('Cancelled')
            restore(args.archive)
        else:
            inventory = Inventory(args.include_bank_folder)
            print(inventory.summary(), flush=True)
            if args.dry_run:
                return
            if (inventory.omitted and sys.stdin.isatty() and
                    input('Include those external projects and templates? [y/N] ').lower() == 'y'):
                inventory = Inventory(True)
                print(inventory.summary(), flush=True)
            inventory.write(args.archive)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    print('Completed', args.archive)


if __name__ == '__main__':
    main()
