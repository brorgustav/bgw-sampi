"""Run the real startup switcher in a temporary home with fake system services."""
import os
from pathlib import Path
import pty
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipIf(os.geteuid() == 0, 'Startup is for a regular login user')
class Startup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / 'bgw-sampi'
        self.root.mkdir()
        shutil.copy(Path(__file__).with_name('enable-startup.sh'), self.root)
        shutil.copy(Path(__file__).with_name('launch_flags.py'), self.root)
        self.env = dict(HOME=str(self.home), SHELL='/bin/bash',
                        PATH=f"{self.home}:{os.environ['PATH']}")
        self.profile = self.home / '.profile'
        self.profile.write_text('export KEEP=1\n')
        self.command('systemctl', """
case "$2" in
    show) if test -f "$HOME/missing"; then echo not-found; exit 4; fi; echo loaded ;;
    disable) rm -f "$HOME/service" ;;
    enable) touch "$HOME/service" ;;
    is-active|is-enabled) test -f "$HOME/service" ;;
esac
""")
        self.command('flock', """
test ! -e "$HOME/locked" || exit 1
if [ "$#" -gt 2 ]; then exec "$3"; fi
""")
        self.command('tty', 'echo "$TEST_TTY"')
        self.command('.local/bin/sampi', 'echo "$KEEP" >> "$HOME/launches"')
        self.command('bgw-sampi/.venv/bin/python', 'exit 1')
        for cmd in ('loginctl', 'install', 'sleep'):
            self.command(cmd, 'exit 0')

    def command(self, name, body):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def switch(self, *args, success=True):
        result = subprocess.run(['bash','enable-startup.sh',*args], cwd=self.root,
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout.strip()

    def login(self, tty='/dev/tty1', ssh=''):
        master, slave = pty.openpty()
        try:
            subprocess.run(['bash', str(self.profile)], stdin=slave, check=True,
                           env=dict(self.env, TEST_TTY=tty, SSH_CONNECTION=ssh))
        finally:
            os.close(slave)
            os.close(master)

    def test_installer_selected_midi_and_custom_options(self):
        self.env['SAMPI_MIDI_ROUTE'] = 'usb'
        self.switch('headless')
        options = self.root / 'sampi.env'
        self.assertEqual(options.read_text().strip(), 'OPTIONS="--bank"')
        options.write_text('OPTIONS="--usb-midi --play-only"')
        self.switch('headless')
        self.assertEqual(options.read_text(), 'OPTIONS="--usb-midi --play-only"')

    def test_headless_uses_saved_sync_and_midi_and_backs_up_only_exact_templates(self):
        options = self.root/'sampi.env'
        self.switch('headless', '--next-boot')
        self.assertEqual(options.read_text(), 'OPTIONS="--bank"\n')
        for n, tail in enumerate(('', ' --midi auto'), 1):
            old = f'OPTIONS="--bank --sync{tail}"\n'
            options.write_text(old)
            self.switch('headless', '--next-boot')
            self.switch('headless', '--next-boot')
            self.assertEqual(options.read_text(), 'OPTIONS="--bank"\n')
            saved = list((self.home/'.config/sampi').glob('backup-startup-*/sampi.env'))
            self.assertEqual(len(saved), n)
            self.assertIn(old, [f.read_text() for f in saved])
        custom = '# intentional\nOPTIONS="--bank --sync --midi auto"\n'
        options.write_text(custom)
        output = self.switch('headless', '--next-boot')
        self.assertIn('--sync, --midi auto', output)
        self.assertEqual(options.read_text(), custom)

    def test_changes_for_next_boot_leave_session_running(self):
        service = self.home/'systemctl'
        service.write_text(service.read_text().replace('case "$2"', 'echo "$@" >> "$HOME/calls"\ncase "$2"'))
        (self.home/'locked').touch()
        for mode in ('headless','tui','console'):
            self.switch(mode,'--next-boot')
            self.assertEqual(self.switch('status'),mode)
        calls = (self.home/'calls').read_text()
        self.assertNotIn('--now',calls)
        self.assertNotIn(' restart ',calls)
        self.assertEqual((self.home/'.profile.before-sampi').read_text(),'export KEEP=1\n')

    def test_modes(self):
        self.switch()
        self.assertEqual(self.switch('status'), 'headless')
        self.switch('tui')
        self.switch('tui')
        self.assertEqual(self.switch('status'), 'tui')
        self.assertFalse((self.home / 'service').exists())
        self.login('/dev/tty2')
        self.login(ssh='remote')
        self.assertFalse((self.home / 'launches').exists())
        self.login()
        (self.home / 'locked').touch()
        self.switch('headless', success=False)
        self.assertEqual(self.switch('status'), 'tui')
        (self.home / 'locked').unlink()
        self.switch('headless')
        self.login()
        self.switch('console')
        self.assertEqual(self.switch('status'), 'console')
        self.login()
        self.assertEqual((self.home / 'launches').read_text(), '1\n')

    def test_missing_unit_and_profile_precedence(self):
        (self.home / 'missing').touch()
        profile = self.home / '.bash_profile'
        profile.write_text('# existing')
        self.switch('tui')
        self.assertTrue(profile.read_text().startswith('# existing\n'))
        self.assertEqual(self.profile.read_text(), 'export KEEP=1\n')
        self.switch('unknown', success=False)
        self.assertEqual(self.switch('status'), 'tui')
        self.switch('console')
        self.assertEqual(self.switch('status'), 'console')
