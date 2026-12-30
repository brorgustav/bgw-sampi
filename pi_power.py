"""Guard explicit Raspberry Pi power requests. No power actions run on workers."""
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess

import hardware
import session_restore
import storage
import project_settings


def busy(bank):
    if (bank.recording or bank.record_button.source is not None or bank.seq.overdub
            or bank.loop_pass is not None or bank.loop_review is not None):
        return 'Finish recording'
    if any(bank.pending_take):
        return 'Finishing take'
    mix = getattr(bank, 'mix_writer', None)
    if mix and (mix.active or getattr(mix, 'worker', None)):
        return 'Finish mix WAV'
    if bank.library_writer and bank.library_writer.busy:
        return 'Writing WAV'


def require_pi():
    if not hardware.model().startswith('Raspberry Pi'):
        raise ValueError('Pi only')


@dataclass(frozen=True)
class Save:
    """Capture the requested bank now. Never save a later selection by mistake."""
    bank: object
    project: object
    version: int

    @classmethod
    def capture(cls, bank):
        with bank.lock:
            project_settings.observe(bank)
            if reason := busy(bank):
                raise ValueError(reason)
            return cls(bank, bank.project, bank.version)

    def verify(self, *, saved=True):
        b = self.bank
        with b.lock:
            project_settings.observe(b)
            if reason := busy(b):
                raise ValueError(reason)
            if b.project != self.project or b.version != self.version:
                raise ValueError('Project changed')
            if not self.project:
                raise ValueError('No project path')
            if b.version != b.saved_version:
                if b.readonly:
                    raise ValueError('Read-only project')
                if saved:
                    raise ValueError('Project not saved')

    def write(self):
        require_pi()
        self.verify(saved=False)
        path = Path(self.project).absolute()
        if self.bank.saved_version != self.version or not path.is_file():
            storage.save_current(self.bank, self.bank.sample_rate, self.project)
        self.verify()
        if not path.is_file():
            raise ValueError('Project not saved')
        session_restore.save_session(self.bank, path)
        return self


def check_other_session(action='Reboot Pi'):
    """An external sampi-config cannot save a running sampler's bank."""
    import sampi_quit
    active = False
    for fd, _, script, _ in sampi_quit.processes():
        os.close(fd)
        if script == 'sampler.py':
            active = True
    if active:
        raise ValueError(f'Use System > {action} in the running sampler or close Sampi first.')


def request(action, saved=None):
    if action not in ('reboot', 'poweroff'):
        raise ValueError('Unknown power action')
    require_pi()
    if saved is not None:
        saved.verify()
    elif action == 'reboot':
        check_other_session()
    try:
        subprocess.run(['systemctl', '--no-ask-password', '--no-block', action],
                       stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=4)
    except (OSError, subprocess.SubprocessError) as exc:
        label = 'Reboot' if action == 'reboot' else 'Power off'
        raise ValueError(f'{label} failed. Check systemctl permissions.') from exc
