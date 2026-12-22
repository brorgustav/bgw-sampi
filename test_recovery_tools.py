import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import sampi_backup


class Recovery(unittest.TestCase):
    def test_backup(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(Path, 'home', return_value=Path(folder)):
            home = Path(folder)
            bank = home/'Sampi'/'aa.zip'
            bank.parent.mkdir()
            bank.write_bytes(b'original')
            config = home/'.config'/'sampi'/'midi.json'
            config.parent.mkdir(parents=True)
            config.write_text('{}')
            archive = home/'bundle.zip'
            sampi_backup.backup(archive)
            bank.write_bytes(b'newer')
            sampi_backup.restore(archive)
            self.assertEqual(bank.read_bytes(), b'original')
            self.assertEqual(config.read_text(), '{}')
            self.assertEqual(next(home.glob('Sampi.before-*/aa.zip')).read_bytes(), b'newer')

    def test_empty_object(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root).decode().strip()
            git('init', '-q', '-b', 'main')
            (root/'file').write_text('data')
            git('add', 'file')
            git('-c', 'user.name=Test', '-c', 'user.email=test@example.org', 'commit', '-qm', 'one')
            oid = git('rev-parse', 'HEAD')
            git('clone', '--no-local', '-q', '.', 'remote')
            git('remote', 'add', 'origin', str(root/'remote'))
            path = root/'.git'/'objects'/oid[:2]/oid[2:]
            path.chmod(0o600)
            path.write_bytes(b'')
            subprocess.run(['python3', str(Path(__file__).with_name('repair_git.py'))], cwd=root, check=True)
            self.assertEqual(git('cat-file', '-t', oid), 'commit')
