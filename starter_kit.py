"""Install starter banks and individual library sounds without replacing user files."""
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


KITS = {'Pocket Orchestra': 0, 'Tape Cuts': 96, 'Slow Glass': 64}


def install(folder, library, rate, kit='Pocket Orchestra'):
    bpm = KITS[kit]
    source = SOURCE / kit if bpm else SOURCE
    prefix = kit if bpm else 'Pocket'
    files = sorted(source.glob(f'{prefix} *.wav'))
    if len(files) != 16:
        raise ValueError(f'Expected 16 WAVs for {kit}. Check the Sampi installation.')
    bank = Bank(rate * 4, 256, rate)
    bank.tempo = bpm
    for i, path in enumerate(files):
        data = samples.read_wav(path, rate, rate * 4)
        name = path.stem[len(prefix) + 4:]
        if bpm:
            # Switch between breaks or bass lines while keeping other layers.
            group = (1 if i < 4 else 2 if 8 <= i < 12 else 0) if kit == 'Tape Cuts' else 0
            # Short one-shot envelopes suppress the start/stop discontinuity.
            # Looping bypasses the natural-end release, preserving the loop join.
            pad = samples.Pad(name=name, mode='one-shot', choke=group, attack=2, release=3)
        else:
            pad = samples.Pad(name=name, choke=int(i in (2, 3)))
        samples.put(bank, i, data, pad, 100)
    target = folder / f'{kit}.zip'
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
    for kit in KITS:
        path, created, count = install(project.parent, library, settings['rate'], kit)
        print('Created' if created else 'Kept existing bank', path)
        print(f'Added {count} WAVs to {library}.')
    print('Open a starter bank from Banks.')
