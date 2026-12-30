"""System > Update Sampi. Keep Git, setup and recovery in sampi-update."""
import os
from pathlib import Path
import re
import subprocess

from panel_forms import Item
import pi_power
from runtime_config import Restart, ready_to_restart

ROOT = Path(__file__).resolve().parent
OPTIONS = (
    ('Check current', (), True),
    ('Check dev', ('dev',), True),
    ('Update current', (), False),
    ('Update dev', ('dev',), False),
)


def command(target, check):
    if target not in ((), ('dev',)):
        raise ValueError('Choose current or dev.')
    return ('bash', 'sampi-update', *target, *(('--check',) if check else ()))


class Job:
    """Only non-interactive tools run on the sampler's setup worker."""
    def __init__(self, bank, target, check):
        self.argv = command(target, check)
        self.check = check
        self.save = None if check else pi_power.Save.capture(bank)
        self.progress = 'Checking Git' if check else 'Saving project'

    def __call__(self):
        if self.save:
            self.save.write().verify()
        self.progress = 'Fetching'
        # No shell, pager, hidden password prompt or interactive SSH challenge.
        env = dict(os.environ, GIT_TERMINAL_PROMPT='0', SSH_ASKPASS_REQUIRE='never',
                   PIP_NO_INPUT='1', GIT_HTTP_LOW_SPEED_LIMIT='10', GIT_HTTP_LOW_SPEED_TIME='45',
                   PYTHONUNBUFFERED='1')
        env.pop('SAMPI_LIVE_UPDATE', None)
        env.setdefault('GIT_SSH_COMMAND', 'ssh -o BatchMode=yes -o ConnectTimeout=15 '
                       '-o ServerAliveInterval=15 -o ServerAliveCountMax=2')
        if self.save:
            # The live UI already confirmed this specific action. Running the
            # service restart here would kill the updater in its own cgroup.
            env['SAMPI_LIVE_UPDATE'] = 'confirmed'
        error = ''
        installed = target = ''
        updated = current = False
        with subprocess.Popen(self.argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              start_new_session=True, text=True, errors='replace') as proc:
            for raw in proc.stdout:
                # Do not echo arbitrary remote URLs, credentials or commit titles.
                line = raw.strip()
                match = re.fullmatch(r'Installed: ((?:development|main) [a-f0-9]+)  Target: '
                                     r'((?:development|main) [a-f0-9]+)', line)
                if match:
                    installed, target = match.groups()
                    self.progress = 'Checking files'
                elif line.startswith('Sampi is up to date on '):
                    current = True
                elif line.startswith('Sampi updated to '):
                    updated = True
                elif line.startswith(('Previous source saved', 'Previous setup did not finish')):
                    self.progress = 'Installing'
                elif line.startswith(('Restoring the previous', 'Restore ')):
                    self.progress = 'Restoring'
                elif line.startswith('Local changes'):
                    error = 'Local changes. Save or commit them before updating.'
                elif line.startswith('Local ') and 'differs from origin' in line:
                    error = 'Local branch has different commits. Check Git in a terminal.'
                elif line.startswith('No Git checkout'):
                    error = 'Install from Git to update Sampi.'
                elif line.startswith('Another update'):
                    error = 'Another update is running. Check sampi-update --status.'
                elif line.startswith('Start on main or development'):
                    error = 'Choose a main or development checkout first.'
                elif line.startswith('sudo:'):
                    error = 'Setup needs permission. Run in a terminal: '+' '.join(self.argv[1:])
                elif line.startswith('Setup failed') and not error:
                    error = 'Setup failed. Check the installation in a terminal.'
                elif line.startswith('Previous source restored'):
                    error = 'Setup failed. Previous setup also failed. Run sampi-update in a terminal.'
            if proc.wait():
                raise RuntimeError(error or 'Update failed. Check the connection and run '+
                                   ' '.join(self.argv[1:])+' in a terminal.')
        if not installed or not target:
            raise RuntimeError('No version reported. Run sampi-update --check in a terminal.')
        if current:
            return False, 'Up to date on '+installed
        if self.check:
            return False, f'Installed {installed}. Target {target}. Setup needed.'
        if not updated:
            raise RuntimeError('No update confirmation. Check sampi-update --check.')
        return True, target


class Updates:
    def __init__(self, form, session, terminal_run=None):
        self.form, self.session, self.terminal_run = form, session, terminal_run
        self.restart = None

    def open(self):
        def rows():
            if self.session and getattr(self.session.runtime.bank, 'update_pending', False):
                yield Item('Restart Sampi', self.ask_restart, 'Load installed update')
            for label, target, check in OPTIONS:
                args = command(target, check)
                hint = ' '.join(args[1:])
                yield Item(label, lambda t=target,c=check: self.select(t,c), hint)
        self.base = len(self.form.stack)
        self.form.push('Update Sampi', rows)

    def select(self, target, check):
        if check:
            if not self.session:
                return self.terminal_run(command(target, True))
            self.start(target, True)
            return
        self.form.confirm('Install dev?' if target else 'Update current?',
                          'Save & update' if self.session else 'Run updater',
                          lambda: self.start(target, False),
                          'Switch to development' if target else 'Stay on this branch')

    def start(self, target, check):
        if not self.session:
            # The external editor cannot save a project owned by a live sampler.
            if Path('/proc').is_dir():
                pi_power.check_other_session('Update Sampi')
            return self.terminal_run(command(target, check))
        job = Job(self.session.runtime.bank, target, check)
        self.form.worker('Checking' if check else 'Updating Sampi', job, self.report)

    def report(self, result):
        changed, message = result
        if not changed:
            self.form.message('Update check', message)
            return
        self.session.runtime.bank.update_pending = True
        self.form.page.index = 0
        self.form.refresh()
        self.ask_restart(message)

    def ask_restart(self, target=''):
        self.form.confirm('Sampi updated', 'Restart Sampi', self.restart_app,
                          (target+'  ' if target else '')+'Stops playback')

    def restart_app(self):
        b = self.session.runtime.bank
        if getattr(b, 'hardware_reboot', False):
            raise ValueError('Reboot the Pi to use the new hardware.')
        if pi_power.busy(b) or not ready_to_restart(b):
            raise ValueError('Finish recording and save the project before restarting Sampi.')
        self.restart = self.session.request_restart(False) or Restart(frozenset(), b.project)
        if hasattr(self.form, 'panel'):
            self.form.panel.restart_request = self.restart
            return 'Restarting'
        while len(self.form.stack) > self.base:
            self.form.pop()
