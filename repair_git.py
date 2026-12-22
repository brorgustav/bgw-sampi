"""Repair empty loose Git objects from an independently checked origin clone."""
from pathlib import Path
import re
import subprocess
import tempfile


def git(*args, cwd=None):
    return subprocess.check_output(['git', *args], cwd=cwd).decode().strip()


def repair():
    objects = Path(git('rev-parse', '--git-path', 'objects'))
    missing = [p for p in objects.glob('??/*') if p.is_file() and not p.is_symlink()
               and re.fullmatch('[a-f0-9]{2}/[a-f0-9]{38}', p.relative_to(objects).as_posix())
               and p.stat().st_size == 0]
    if not missing:
        return
    with tempfile.TemporaryDirectory() as temp:
        git('clone', '--bare', '--no-local', '--', git('remote', 'get-url', 'origin'), temp)
        git('fsck', '--full', '--no-dangling', cwd=temp)
        for path in missing:
            oid = path.parent.name + path.name
            kind = git('cat-file', '-t', oid, cwd=temp)
            data = subprocess.check_output(['git', 'cat-file', kind, oid], cwd=temp)
            command = ['git', 'hash-object', '-t', kind, '--stdin']
            if subprocess.check_output(command, input=data).decode().strip() != oid:
                raise ValueError('Object mismatch ' + oid)
            if path.stat().st_size:
                continue
            backup = objects.parent / ('sampi-empty-' + Path(temp).name)
            backup.mkdir(exist_ok=True)
            path.rename(backup / oid)
            subprocess.run([*command, '-w'], input=data, check=True)
    git('fsck', '--full', '--no-dangling')


if __name__ == '__main__':
    repair()
