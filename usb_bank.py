"""Read one numbered WAV set from a mounted USB volume."""
import io
import json
from durable import publish_new, remove_created
import re
import shutil
from pathlib import Path
import subprocess
import tempfile
import wave
import zipfile

import samples
from pad_layout import STANDARD_SLOTS, MAX_SLOTS
import storage


def mount_candidates(disk):
    # Only ordinary sample media. Exclude entire drives containing a mounted OS.
    if disk.get('tran') != 'usb' or disk.get('type') != 'disk':
        return []
    parts = disk.get('children') or [disk]
    if any(p.get('children') or any(p.get('mountpoints') or []) for p in parts):
        return []
    return [p['name'] for p in parts if p.get('fstype') in ('vfat','exfat','ntfs')
            and re.fullmatch(r'sd[a-z]+[0-9]*', p.get('name',''))]


def volumes(automount=True):
    try:
        result = subprocess.run(
            ['lsblk', '--json', '--tree', '-o', 'NAME,TYPE,TRAN,FSTYPE,MOUNTPOINTS'],
            capture_output=True, text=True, timeout=5, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError('Cannot list USB drives. Check lsblk.') from exc

    def mounted(node, usb=False):
        usb = usb or node.get('tran') == 'usb'
        if usb:
            for path in node.get('mountpoints') or []:
                if path and path.startswith('/') and path not in ('/', '/boot', '/boot/firmware'):
                    yield Path(path)
        for child in node.get('children', []):
            yield from mounted(child, usb)

    disks = json.loads(result.stdout)['blockdevices']
    if automount and shutil.which('udisksctl'):
        names = [name for disk in disks for name in mount_candidates(disk)]
        if names:
            errors = []
            for name in names:
                try:
                    subprocess.run(['udisksctl','mount','--no-user-interaction','-b','/dev/'+name,
                                    '-o','ro,nosuid,nodev,noexec'], check=True, timeout=8,
                                   capture_output=True)
                except (OSError, subprocess.SubprocessError):
                    errors.append(name)
            roots = volumes(False)
            if errors and not roots:
                raise ValueError('Mount USB manually: '+', '.join(errors))
            return roots
    return sorted({path for disk in disks
                   for path in mounted(disk)})


def loose_samples():
    files = []
    for drive in volumes():
        for directory in (drive, drive/'SAMPI'):
            if directory.is_symlink() or not directory.is_dir():
                continue
            files.extend(path for path in directory.iterdir()
                         if path.suffix.casefold() == '.wav' and not path.is_symlink()
                         and path.is_file() and path.name.isprintable())
    return sorted(files, key=lambda p: str(p).casefold())


def tracks(root):
    folder = root / 'SAMPI'
    if folder.is_symlink():
        raise ValueError('SAMPI must be a real folder')
    if not folder.is_dir():
        folder = root
    files = {}
    numbers = {str(i) for i in range(1, MAX_SLOTS+1)} | {f'{i:02}' for i in range(1, 10)}
    for path in folder.iterdir():
        if path.suffix.lower() != '.wav' or path.is_symlink() or not path.is_file():
            continue
        if path.stem not in numbers:
            continue
        slot = int(path.stem)
        if slot in files:
            raise ValueError(f'Two WAV files for pad {slot}')
        files[slot] = path
    count = MAX_SLOTS if any(i > STANDARD_SLOTS for i in files) else STANDARD_SLOTS
    for i in range(1, count+1):
        if i not in files:
            raise ValueError(f'Missing {i:02}.wav in {folder.name}')
    return [files[i] for i in range(1, count+1)]


def import_bank(bank, rate, root, path):
    with bank.storage_lock:
        if bank.readonly or bank.recording or any(bank.pending_take) or bank.version != bank.saved_version:
            raise ValueError('Use a writable project. Finish recording and save with K first.')
        if path.parent != Path(bank.project).parent or path.suffix != '.zip' or path.exists():
            raise ValueError('Choose an unused project name')
        files = tracks(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            staged = Path(temp) / 'import.zip'
            with zipfile.ZipFile(staged, 'w') as archive:
                for i, source in enumerate(files):
                    try:
                        pcm = samples.read_wav(source, rate, bank.audio.shape[1])
                    except (ValueError, EOFError, wave.Error, OSError) as exc:
                        raise ValueError(f'{source.name}: {exc or "Invalid WAV"}') from exc
                    buffer = io.BytesIO()
                    with wave.open(buffer, 'wb') as wav:
                        wav.setparams((1, 2, rate, len(pcm), 'NONE', ''))
                        wav.writeframes(pcm.astype('<i2', copy=False).tobytes())
                    archive.writestr(storage.name(i), buffer.getvalue())
            identity = publish_new(staged, path)
        try:
            storage._load(bank, rate, path, switching=True)
        except BaseException:
            remove_created(path, identity)
            raise
