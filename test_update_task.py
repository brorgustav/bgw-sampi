"""Exercise disconnects with the actual updater and a disposable service runner."""
from pathlib import Path
import os
import shutil
import signal
import subprocess
import time
from unittest import TestCase
from unittest.mock import patch

import test_update as repo
import update_task as task


class LocalTask(TestCase):
    def setUp(self):
        fixture = self.checkout = repo.Update()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root, self.pi = fixture.root, fixture.pi
        self.env = fixture.env | {'SSH_CONNECTION':'remote 123 host 22'}
        self.state = self.root/'.local/state/sampi/update'
        self.done = self.root/'done'
        shutil.copy(Path(__file__).with_name('update_task.py'), fixture.origin)
        fixture.commit('local tasks')
        fixture.git('branch','-f','development','HEAD',origin=True)
        fixture.update()
        (self.root/'installed').unlink()
        fixture.git('switch','development',origin=True)
        (fixture.origin/'setup-pi.sh').write_text("""
echo 'Checking packages'
echo 'https://guest:hide-this-value@example.invalid/repo'
if test -e "$HOME/wait"; then
    touch "$HOME/setup-started"
    for i in {1..100}; do test -e "$HOME/continue" && break; /bin/sleep .05; done
fi
touch "$HOME/done"
""")
        fixture.commit('one more build')
        self.script('loginctl','echo yes')
        # Never pass a request to the machine's systemd or sudo. The runner
        # forks a separate session, just as a transient service would.
        self.script('systemd-run',r'''exec python3 - "$@" <<'PY'
import os,subprocess,sys
from pathlib import Path
args = sys.argv[1:]
home = Path(os.environ['HOME'])
with (home/'service-args').open('a') as f:
    print(*args,file=f)
assert '--user' in args and '--collect' in args
assert not set(args) & {'--wait','--scope','--pipe','--pty'}
cwd = next(a.split('=',1)[1] for a in args if a.startswith('--working-directory='))
worker = args[args.index('./update_task.py'):]
with (home/'worker.log').open('a') as log:
    subprocess.Popen([sys.executable,'-B', *worker], cwd=cwd,
                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
PY''')
        self.addCleanup(self.release)

    def script(self, name, text):
        p = self.root/name
        p.write_text('#!/bin/sh\n'+text+'\n')
        p.chmod(0o755)

    def release(self):
        (self.root/'continue').touch()
        until = time.monotonic()+6
        with patch.object(task, 'LOCK', self.state/'running.lock'):
            while task.running() and time.monotonic()<until:
                time.sleep(.04)

    def run_update(self, *args, success=True):
        result = subprocess.run(['bash','sampi-update',*args],cwd=self.pi,env=self.env,
                                stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=16)
        self.assertEqual(result.returncode == 0, success, result.stdout+result.stderr)
        return result.stdout+result.stderr

    def wait_for_setup(self):
        until = time.monotonic()+8
        while not (self.root/'setup-started').exists() and time.monotonic()<until:
            time.sleep(.05)
        if not (self.root/'setup-started').exists():
            self.fail((self.root/'worker.log').read_text() if (self.root/'worker.log').exists()
                      else 'Worker did not start')

    def test_disconnect_then_reconnect(self):
        (self.root/'wait').touch()
        with subprocess.Popen(['bash','sampi-update','dev'], cwd=self.pi, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, start_new_session=True) as ssh:
            self.wait_for_setup()
            # Disconnect the viewer and everything still in its process group.
            os.killpg(ssh.pid, signal.SIGHUP)
            ssh.communicate(timeout=3)
            self.assertEqual(ssh.returncode, -signal.SIGHUP)
        self.assertIn('Update running', self.run_update('--status'))
        self.assertIn('Already updating', self.run_update('dev',success=False))
        self.assertFalse(self.done.exists())
        (self.root/'continue').touch()
        result = self.run_update('--follow')
        self.assertTrue(self.done.exists())
        self.assertEqual(self.checkout.git('branch','--show-current'),'development')
        self.assertIn('Update completed.', result)
        self.assertIn('Sampi updated to development', result)
        self.assertNotIn('hide-this-value', result)
        self.assertEqual(len((self.root/'service-args').read_text().splitlines()),1)
        self.assertFalse((self.root/'sudo-log').exists())
        for path in ('last.log','status.json'):
            self.assertEqual((self.state/path).stat().st_mode & 0o077,0)

    def test_explicit_background_and_immediate_follow(self):
        self.env.pop('SSH_CONNECTION')
        (self.root/'wait').touch()
        self.assertIn('Update started',self.run_update('development','--background'))
        self.wait_for_setup()
        self.assertFalse(self.done.exists())
        (self.root/'continue').touch()
        self.assertIn('Update completed',self.run_update('dev','--follow'))
        self.assertIn('Update completed',self.run_update('--status'))

    def test_failure_retains_exit_and_edits(self):
        (self.pi/'version').write_text('my local edits')
        self.assertIn('Local changes found', self.run_update('dev',success=False))
        self.assertIn('Update failed (exit 1)',self.run_update('--status',success=False))
        self.assertEqual((self.pi/'version').read_text(),'my local edits')
        self.assertFalse(self.done.exists())

    def test_foreground_check_and_invalid_options_do_not_start_jobs(self):
        for args in (('--background',), ('dev','--background','--check'),
                     ('dev','--force','--follow'), ('dev','--status','--background')):
            self.assertIn('Usage:',self.run_update(*args,success=False))
        self.assertIn('No local',self.run_update('--status',success=False))
        self.assertIn('Target: development',self.run_update('dev','--check'))
        self.assertFalse(self.done.exists())
        self.assertIn('Sampi updated',self.run_update('dev','--foreground'))
        self.assertTrue(self.done.exists())
        self.assertFalse((self.root/'service-args').exists())

    def test_explicit_force_keeps_backup_and_reboot_is_opt_in(self):
        (self.pi/'version').write_text('my local edit')
        self.assertIn('Local backup',self.run_update('dev','--force','--reboot'))
        self.assertIn('sampi-update backup',self.checkout.git('stash','list'))
        self.assertEqual((self.root/'sudo-log').read_text().strip(),'reboot')
        self.assertEqual(self.checkout.git('branch','--show-current'),'development')

    def test_refused_submission_does_not_run_in_ssh_shell(self):
        self.script('systemd-run','exit 1')
        self.assertIn('Could not start',self.run_update('dev',success=False))
        self.assertFalse(self.done.exists())
        self.assertEqual(self.checkout.git('branch','--show-current'),'main')

    def test_no_lingering_submits_only_as_the_requesting_user(self):
        with patch('update_task.os.getuid',return_value=1003), \
                patch('update_task.shutil.which',return_value='/usr/bin/systemd-run'), \
                patch('update_task.subprocess.run') as cmd:
            cmd.return_value = subprocess.CompletedProcess([],0,'no\n')
            args = task.service('abc',('--force',))
            self.assertEqual(args[:3],['sudo','/usr/bin/systemd-run','--uid=1003'])
            self.assertNotIn('--user',args)
            self.assertNotIn('--reboot',args)
            self.assertIn('--force',args)
            cmd.return_value = subprocess.CompletedProcess([],1,'')
            with self.assertRaises(RuntimeError):
                task.service('abc',())

    def test_interruption_is_not_reported_as_running(self):
        self.state.mkdir(parents=True)
        (self.state/'last.log').write_text('installing\n')
        (self.state/'running.lock').touch()
        (self.state/'status.json').write_text('{"job":"dead","started":"yesterday","code":null}')
        self.assertIn('interrupted',self.run_update('--follow',success=False))
