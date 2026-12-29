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


def install(folder, library, rate, kit='Pocket Orchestra', *, fresh_copy=False):
    bpm = KITS[kit]
    source = SOURCE / kit if bpm else SOURCE
    prefix = kit if bpm else 'Pocket'
    files = sorted(source.glob(f'{prefix} *.wav'))
    if len(files) != 16:
        raise ValueError(f'Expected 16 WAVs for {kit}. Check the Sampi installation.')
    bank = Bank(rate * 4, 256, rate)
    bank.tempo = bpm
    tape = kit == 'Tape Cuts'
    for i, path in enumerate(files):
        data = samples.read_wav(path, rate, rate * 4)
        name = path.stem[len(prefix) + 4:]
        if bpm:
            # Switch between breaks or bass lines while keeping other layers.
            group = (1 if i < 4 else 2 if 8 <= i < 12 else 0) if tape else 0
            # Keep short fades on both kits, with looping opt-in.
            pad = samples.Pad(name=name, mode='gate' if tape else 'one-shot',
                              choke=group, attack=2, release=3)
        else:
            pad = samples.Pad(name=name, choke=int(i in (2, 3)))
        samples.put(bank, i, data, pad, 100)
    target = folder / f'{kit}.zip'
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / target.name
        # A factory kit has no user mix. Inherit the player's defaults on first open.
        storage.save(bank, rate, path, include_project=False)
        created = copy_new(path, target)
        number = 1
        while fresh_copy and not created:
            number += 1
            target = folder / f'{kit} {number}.zip'
            created = copy_new(path, target)
    count = sum(copy_new(p, library / p.name) for p in files)
    return target, created, count


def main(argv=None):
    import argparse
    import preferences
    from sampler import startup_bank
    parser = argparse.ArgumentParser(prog='sampi-kit', description=__doc__)
    parser.add_argument('--copy', choices=KITS, help='Install one fresh starter project. Keep existing copies.')
    args = parser.parse_args(argv)
    settings = preferences.read_all()
    project = Path(settings['project']).expanduser() if settings['project'] else startup_bank()
    library = Path(settings['sample_dir'] or samples.DEFAULT_LIBRARY).expanduser()
    for kit in ([args.copy] if args.copy else KITS):
        path, created, count = install(project.parent, library, settings['rate'], kit,
                                       fresh_copy=bool(args.copy))
        print('Created' if created else 'Kept existing project', path)
        print(f'Added {count} WAVs to {library}.')
    print('Open a starter project from Projects.')


if __name__ == '__main__':
    main()
