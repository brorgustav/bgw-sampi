"""Exercise the real updater with local Git and a fake installer and service."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class Update(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.origin = self.root / 'origin'
        self.pi = self.root / 'pi'
        self.env = dict(HOME=str(self.root), PATH=f"{self.root}:{os.environ['PATH']}",
                        GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='Test',
                        GIT_COMMITTER_NAME='Test', GIT_AUTHOR_EMAIL='test@example.org',
                        GIT_COMMITTER_EMAIL='test@example.org')
        service = self.root / 'systemctl'
        service.write_text("""#!/bin/sh
echo "$*" >> "$HOME/service"
if [ "$2" = show ]; then echo 123; fi
test -e "$HOME/active"
""")
        service.chmod(0o755)
        sleep = self.root / 'sleep'
        sleep.write_text('#!/bin/sh\nexit 0\n')
        sleep.chmod(0o755)
        sudo = self.root / 'sudo'
        sudo.write_text('#!/bin/sh\necho "$*" >> "$HOME/sudo-log"\n')
        sudo.chmod(0o755)
        self.origin.mkdir()
        self.git('init', '-b', 'main', origin=True)
        shutil.copy(Path(__file__).with_name('sampi-update'), self.origin)
        (self.origin / 'setup-pi.sh').write_text(
            'git branch --show-current >> "$HOME/installed"\ntest ! -e "$HOME/fail"\n')
        (self.origin / '.gitignore').write_text('sampi.env\n')
        self.commit('base')
        self.git('branch', 'development', origin=True)
        self.git('clone', '--single-branch', str(self.origin), str(self.pi), origin=True)

    def git(self, *args, origin=False):
        result = subprocess.run(['git', *args], cwd=self.origin if origin else self.pi,
                                env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def commit(self, label, origin=True):
        folder = self.origin if origin else self.pi
        (folder / 'version').write_text(label)
        self.git('add', '.', origin=origin)
        self.git('commit', '-m', label, origin=origin)

    def update(self, *args, success=True, reply='y\n'):
        result = subprocess.run(['bash', 'sampi-update', *args], cwd=self.pi,
                                env=self.env, text=True, capture_output=True, input=reply)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_update_disables_pagers_in_child_processes(self):
        self.env.update(GIT_PAGER='blocked-pager', SYSTEMD_PAGER='blocked-pager',
                        PAGER='blocked-pager')
        (self.origin / 'setup-pi.sh').write_text(
            'printf "%s\\n" "$GIT_PAGER:$SYSTEMD_PAGER:$PAGER" > "$HOME/pagers"\n')
        self.commit('pager check')
        self.update()
        self.assertEqual((self.root / 'pagers').read_text().strip(), 'cat:cat:cat')
        self.assertEqual(self.env['GIT_PAGER'], 'blocked-pager')

    def test_recover_previous_build(self):
        old = self.git('rev-parse', 'HEAD')
        self.commit('later')
        self.update()
        self.update('--rollback')
        self.assertEqual(self.git('rev-parse', 'HEAD'), old)

    def test_confirmation_before_changes(self):
        old = self.git('rev-parse', 'HEAD')
        self.commit('later')
        self.assertNotIn('Install Sampi', self.update('--check', reply=''))
        for reply in ('', '\n', 'n\n', 'maybe\n'):
            result = self.update('--reboot', reply=reply, success=False)
            self.assertIn('Install Sampi main', result)
            self.assertIn('Update cancelled', result)
            self.assertEqual(self.git('rev-parse', 'HEAD'), old)
            self.assertFalse((self.root/'installed').exists())
            self.assertFalse((self.root/'sudo-log').exists())
        self.update(reply='Yes\n')
        self.assertNotIn('Install Sampi', self.update(reply=''))

    def test_force_cancel_without_service(self):
        (self.pi/'version').write_text('my edits')
        self.update('stable', '--force', success=False, reply='\n')
        self.assertEqual((self.pi/'version').read_text(), 'my edits')
        self.assertEqual(self.git('branch','--show-current'), 'main')
        self.assertFalse(self.git('stash','list'))

    def test_reboot_only_after_install(self):
        log = self.root / 'sudo-log'
        self.update('--reboot')
        self.commit('update')
        self.update('--check', '--reboot')
        (self.root / 'fail').touch()
        self.update('--reboot', success=False)
        self.assertFalse(log.exists())
        (self.root / 'fail').unlink()
        self.update('--reboot')
        self.assertEqual(log.read_text().splitlines(), ['reboot'])
        self.commit('next')
        self.update(reply='yes\n')
        self.assertEqual(log.read_text().splitlines(), ['reboot'])

    def test_force_restore(self):
        self.git('switch', 'development', origin=True)
        self.commit('remote')
        (self.pi / 'version').write_text('staged')
        self.git('add', 'version')
        (self.pi / 'version').write_text('edit')
        (self.pi / 'notes').write_text('private')
        (self.pi / 'sampi.env').write_text('keep')
        self.assertIn('back up', self.update('dev', '--force', '--check'))
        self.assertFalse(self.git('stash', 'list'))
        self.assertEqual((self.pi / 'version').read_text(), 'edit')
        result = self.update('--force', 'dev')
        self.assertIn(self.git('rev-parse', 'refs/stash'), result)
        self.assertEqual((self.pi / 'version').read_text(), 'remote')
        self.assertFalse((self.pi / 'notes').exists())
        self.assertEqual((self.pi / 'sampi.env').read_text(), 'keep')
        self.git('switch', 'main')
        self.git('stash', 'apply', '--index')
        self.assertEqual(self.git('show', ':version'), 'staged')
        self.assertEqual((self.pi / 'version').read_text(), 'edit')
        self.assertEqual((self.pi / 'notes').read_text(), 'private')

    def test_force_same_revision_and_cancel(self):
        (self.pi / 'version').write_text('edit')
        (self.root / 'active').touch()
        self.update('--force', reply='n\n', success=False)
        self.assertFalse(self.git('stash', 'list'))
        self.assertEqual((self.pi / 'version').read_text(), 'edit')
        self.update('--force', reply='y\n')
        self.assertEqual((self.pi / 'version').read_text(), 'base')
        self.assertIn('backup main', self.git('stash', 'list'))
        self.assertEqual((self.root / 'installed').read_text().strip(), 'main')

    def test_roundtrip(self):
        # Exercise fetch and immediate integrity checks even on a tiny repo.
        self.git('config', 'gc.autoPackLimit', '1')
        old = self.git('rev-parse', 'HEAD')
        self.git('switch', 'development', origin=True)
        self.commit('first')
        self.assertIn('first', self.update('dev', '--check'))
        self.assertEqual(self.git('branch', '--show-current'), 'main')
        self.assertFalse((self.root / 'service').exists())
        self.assertFalse((self.root / 'installed').exists())
        self.assertNotIn('Install Sampi', self.update('dev', reply=''))
        self.assertEqual(self.git('branch', '--show-current'), 'development')
        self.assertEqual(self.git('rev-parse', self.git('branch', '--list', 'sampi-backup-*')), old)
        self.commit('second')
        self.assertIn('second', self.update('--check'))
        self.assertEqual((self.pi / 'version').read_text(), 'first')
        self.update(reply='')
        self.assertEqual((self.pi / 'version').read_text(), 'second')
        self.update('stable')
        self.assertEqual(self.git('rev-parse', 'HEAD'), old)
        self.assertIn('up to date', self.update())
        self.assertEqual((self.root / 'installed').read_text().splitlines(),
                         ['development', 'development', 'main'])

    def test_same_commit_switch_and_retry(self):
        failure = self.root / 'fail'
        failure.touch()
        self.update('dev', success=False)
        self.assertEqual(self.git('branch', '--show-current'), 'development')
        self.assertIn('retried', self.update('--check'))
        failure.unlink()
        self.update()
        self.assertIn('up to date', self.update())

    def test_protected(self):
        self.update('dev', 'stable', success=False)
        self.update('bad', success=False)
        self.git('switch', '-c', 'backup')
        self.update('dev', success=False)
        self.git('switch', 'main')
        (self.pi / 'untracked').touch()
        self.assertIn('Local changes', self.update('dev', success=False))
        (self.pi / 'untracked').unlink()
        self.git('switch', '-c', 'development')
        self.commit('local', origin=False)
        self.git('switch', 'main')
        self.assertIn('differs', self.update('dev', success=False))
        self.assertEqual(self.git('branch', '--show-current'), 'main')

    def test_ignored_settings_protected(self):
        self.git('switch', 'development', origin=True)
        (self.origin / 'sampi.env').write_text('remote')
        self.git('add', '-f', 'sampi.env', origin=True)
        self.commit('conflict')
        (self.pi / 'sampi.env').write_text('local')
        self.update('dev', success=False)
        self.assertEqual((self.pi / 'sampi.env').read_text(), 'local')

    def test_cancel_restart(self):
        (self.root / 'active').touch()
        self.commit('later')
        self.update('stable', success=False, reply='n\n')
        self.assertEqual(self.git('branch', '--show-current'), 'main')
        self.assertFalse((self.root / 'installed').exists())

    def test_service_restart_after_success_only(self):
        self.git('remote', 'set-branches', 'origin', '*')
        (self.root / 'active').touch()
        failure = self.root / 'fail'
        failure.touch()
        self.update('dev', success=False, reply='y\n')
        log = self.root / 'service'
        self.assertNotIn('restart', log.read_text())
        failure.unlink()
        self.update(reply='y\n')
        self.assertEqual(log.read_text().count('restart'), 1)
        self.assertEqual(self.git('rev-parse', '--abbrev-ref', '@{u}'), 'origin/development')

    def test_bad_installer_restores_source(self):
        old = self.git('rev-parse','HEAD')
        (self.origin/'setup-pi.sh').write_text('exit 1\n')
        self.commit('broken installer')
        self.update(success=False)
        self.assertEqual(self.git('rev-parse','HEAD'),old)
        self.assertEqual((self.root/'installed').read_text().strip(),'main')

    def test_failed_service_restores_previous_revision(self):
        old = self.git('rev-parse','HEAD')
        self.commit('broken')
        (self.root/'systemctl').write_text('''#!/bin/sh
echo "$*" >> "$HOME/service"
if [ "$2" = restart ] && grep -q broken version; then exit 1; fi
exit 0
''')
        self.update(success=False)
        self.assertEqual(self.git('rev-parse','HEAD'),old)
        self.assertEqual((self.root/'service').read_text().count('restart'),2)

    def menu_update(self, target=(), *, check=False):
        from unittest.mock import patch
        from bank import Bank
        from update_menu import Job
        b = Bank(128, 16)
        b.project = self.root/'sounds.zip'
        b.version += 1
        with patch('hardware.model',return_value='Raspberry Pi Zero 2 W'), \
                patch('update_menu.ROOT',self.pi), patch('audio_settings.ROOT',self.root/'config'), \
                patch.dict(os.environ,self.env,clear=True):
            return Job(b,target,check)()

    def test_live_update_stays_on_current_branch_saves_bank_and_defers_service(self):
        (self.root/'active').touch()
        self.commit('later')
        changed, report = self.menu_update(check=True)
        self.assertFalse(changed)
        self.assertIn('Target main',report)
        self.assertFalse((self.root/'sounds.zip').exists())
        self.assertFalse((self.root/'installed').exists())
        changed, report = self.menu_update()
        self.assertTrue(changed)
        self.assertIn('main',report)
        self.assertTrue((self.root/'sounds.zip').is_file())
        self.assertEqual(self.git('branch','--show-current'),'main')
        self.assertFalse((self.root/'service').exists())
        self.assertFalse((self.root/'sudo-log').exists())
        self.assertIn('Up to date',self.menu_update()[1])

    def test_live_dev_check_is_read_only_and_install_switches_branch(self):
        # A TUI running over SSH must stay with this worker. A detached
        # CLI update would bypass the deferred restart and report too early.
        self.env['SSH_CONNECTION'] = '127.0.0.1 1111 127.0.0.1 22'
        self.git('switch','development',origin=True)
        self.commit('dev work')
        self.assertIn('Target development',self.menu_update(('dev',),check=True)[1])
        self.assertEqual(self.git('branch','--show-current'),'main')
        changed, report = self.menu_update(('dev',))
        self.assertTrue(changed)
        self.assertIn('development',report)
        self.assertEqual(self.git('branch','--show-current'),'development')
        self.assertEqual((self.root/'installed').read_text().strip(),'development')
        self.assertFalse((self.root/'sudo-log').exists())

    def test_project_changed_before_worker_starts_never_runs_git(self):
        from unittest.mock import patch
        from bank import Bank
        from update_menu import Job
        b = Bank(128, 16)
        b.project = self.root/'sounds.zip'
        job = Job(b, (), False)
        b.version += 1
        with patch('hardware.model', return_value='Raspberry Pi Zero 2 W'), \
                patch('update_menu.subprocess.Popen') as run:
            with self.assertRaisesRegex(ValueError, 'Project changed'):
                job()
        run.assert_not_called()
        self.assertFalse(b.project.exists())

    def test_menu_ignores_untrusted_output_and_rejects_other_arguments(self):
        from update_menu import command
        for action in (('--force',), ('dev', '--reboot'), ('--rollback',)):
            with self.assertRaises(ValueError):
                command(action, False)
        (self.pi/'sampi-update').write_text('echo "secret commit title and remote" >&2\nexit 1\n')
        with self.assertRaisesRegex(RuntimeError, 'sampi-update --check') as error:
            self.menu_update(check=True)
        self.assertNotIn('secret', str(error.exception))

    def test_live_update_dirty_checkout_and_bad_install(self):
        old = self.git('rev-parse','HEAD')
        edit = self.pi/'version'
        edit.write_text('local edit')
        with self.assertRaisesRegex(RuntimeError,'Local changes'):
            self.menu_update()
        self.assertEqual(edit.read_text(),'local edit')
        self.assertEqual(self.git('stash','list'),'')
        edit.write_text('base')
        (self.origin/'setup-pi.sh').write_text('echo "sudo: requires terminal" >&2\nexit 1\n')
        self.commit('sudo needed')
        with self.assertRaisesRegex(RuntimeError,'sampi-update'):
            self.menu_update()
        self.assertEqual(self.git('rev-parse','HEAD'),old)
        self.assertFalse((self.root/'service').exists())

    def test_menu_confirmation_never_authorizes_force_or_reboot(self):
        self.env['SAMPI_LIVE_UPDATE'] = 'confirmed'
        self.commit('update')
        for option in ('--force','--reboot'):
            out = self.update(option,success=False,reply='')
            self.assertIn('Update cancelled',out)
        self.assertFalse((self.root/'installed').exists())

    def test_updater_can_replace_itself(self):
        self.git('switch', 'development', origin=True)
        (self.origin / 'sampi-update').write_text('#!/bin/bash\nexit 42\n')
        self.commit('replace updater')
        self.update('dev')
        self.assertEqual((self.root / 'installed').read_text().strip(), 'development')
