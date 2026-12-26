"""Install a separate Pocket Orchestra bank and individual library hits."""
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil

from bank import Bank
import samples
import storage

SOURCE = Path(__file__).resolve().parent / 'starter'


def copy_new(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open('xb') as out, source.open('rb') as src:
            shutil.copyfileobj(src, out)
    except FileExistsError:
        return False
    return True


def install(folder, library, rate):
    files = sorted(SOURCE.glob('Pocket *.wav'))
    if len(files) != 16:
        raise ValueError('Expected 16 starter WAVs. Check the Sampi installation.')
    bank = Bank(rate * 4, 256, rate)
    for i, path in enumerate(files):
        data = samples.read_wav(path, rate, rate * 4)
        pad = samples.Pad(name=path.stem.split(' ', 2)[2], choke=int(i in (2, 3)))
        samples.put(bank, i, data, pad, 100)
    target = folder / 'Pocket Orchestra.zip'
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / target.name
        storage.save(bank, rate, path)
        created = copy_new(path, target)
    count = sum(copy_new(p, library / p.name) for p in files)
    return target, created, count


if __name__ == '__main__':
    import preferences
    from sampler import startup_bank
    settings = preferences.read_all()
    project = Path(settings['project']).expanduser() if settings['project'] else startup_bank()
    library = Path(settings['sample_dir'] or samples.DEFAULT_LIBRARY).expanduser()
    path, created, count = install(project.parent, library, settings['rate'])
    print('Created' if created else 'Kept existing bank', path)
    print(f'Added {count} WAVs to {library}. Open Pocket Orchestra from Banks.')
