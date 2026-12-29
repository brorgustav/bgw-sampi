"""Run a development update on the Pi independently of the SSH terminal."""
from collections import deque
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parent
STATE = Path.home()/'.local/state/sampi/update'
STATUS = STATE/'status.json'
LOG = STATE/'last.log'
LOCK = STATE/'running.lock'
FOLLOW = 'sampi-update --follow'


def running():
    """A kernel lock goes away even if the worker crashes or the Pi reboots."""
    if not LOCK.exists():
        return False
    with LOCK.open('rb') as fd:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def read_status():
    try:
        return json.loads(STATUS.read_text())
    except FileNotFoundError:
        return {}


def publish(info):
    # A reader reconnecting mid-write always sees a complete result.
    with tempfile.NamedTemporaryFile('w', dir=STATE, delete=False) as tmp:
        tmp.write(json.dumps(info)+'\n')
    Path(tmp.name).replace(STATUS)


def worker(job, args):
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOCK.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 1
        info = dict(job=job, started=time.strftime('%Y-%m-%d %H:%M:%S %Z'), code=None)
        # Replace the previous file so a reader can finish following its own run.
        with tempfile.NamedTemporaryFile('w', dir=STATE, buffering=1, delete=False) as log:
            Path(log.name).replace(LOG)
            publish(info)
            env = dict(os.environ, GIT_TERMINAL_PROMPT='0', SSH_ASKPASS_REQUIRE='never',
                       PIP_NO_INPUT='1', PYTHONUNBUFFERED='1',
                       GIT_HTTP_LOW_SPEED_LIMIT='10', GIT_HTTP_LOW_SPEED_TIME='45')
            env.pop('SAMPI_LIVE_UPDATE', None)
            runtime = env.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
            env.setdefault('DBUS_SESSION_BUS_ADDRESS', 'unix:path='+runtime+'/bus')
            code = 1
            try:
                # The existing shell updater owns all checkout, backup, install,
                # service verification and rollback decisions.
                with subprocess.Popen(['bash', 'sampi-update', 'dev', '--foreground', *args],
                                      cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, errors='replace') as proc:
                    for line in proc.stdout:
                        log.write(re.sub(r'(https?://)[^\s/@]+@', r'\1[redacted]@', line))
                        if line.startswith('sudo:') and ('password' in line or 'terminal' in line):
                            log.write('For interactive setup use sampi-update dev --foreground.\n')
                    code = proc.wait()
            except OSError as exc:
                print('Could not run the updater:', exc, file=log)
            log.flush()
            info['code'] = code if code >= 0 else 128-code
            publish(info)
            return info['code']


def report(info, follow):
    if not info:
        print('No local development update recorded for this user.')
        return 1
    print('Local development update started', info['started'], flush=True)
    with LOG.open(errors='replace') as log:
        if not follow:
            print(''.join(deque(log, maxlen=12)), end='')
        else:
            print('Ctrl+C stops viewing. Reconnect with '+FOLLOW+'.', flush=True)
        while True:
            if follow:
                for line in log:
                    print(line, end='', flush=True)
            active = running()
            status = read_status()
            if status.get('job') != info['job']:
                print('A newer update started. Check sampi-update --status.')
                return 1
            if status['code'] is not None:
                if follow:
                    print(log.read(), end='')
                code = status['code']
                print('Update completed.' if not code else f'Update failed (exit {code}).')
                return code
            if not active:
                print('Update interrupted. Check the log before retrying sampi-update dev.')
                return 1
            if not follow:
                print('Update running. View progress with '+FOLLOW+'.')
                return 0
            time.sleep(.2)


def service(job, args):
    if not shutil.which('systemd-run'):
        raise RuntimeError('No systemd-run. Use sampi-update dev --foreground in a local terminal.')
    uid = os.getuid()
    if uid == 0 and os.environ.get('SUDO_USER'):
        raise RuntimeError('Run sampi-update dev as your normal Pi user, without sudo.')
    linger = subprocess.run(['loginctl', 'show-user', str(uid), '-p', 'Linger', '--value'],
                            capture_output=True, text=True, timeout=5)
    if linger.returncode or linger.stdout.strip() not in ('yes','no'):
        raise RuntimeError('Cannot check login lifetime. Use sampi-update dev --foreground.')
    if linger.stdout.strip() == 'yes':
        runner = ['systemd-run', '--user']
    else:
        # Without lingering, a last logout can stop *all* user services.
        # Only the service manager is privileged. Git/setup run as the caller.
        print('Starting a one-time service as your Pi user. sudo may ask to launch it.', flush=True)
        runner = ['sudo', '/usr/bin/systemd-run', '--uid='+str(uid)]
    return [*runner, '--collect', '--quiet', '--no-ask-password', '--property=Type=exec',
            '--unit=sampi-update-'+str(uid), '--working-directory='+str(ROOT),
            '/usr/bin/python3', '-B', './update_task.py', 'worker', job, *args]


def start(follow, args):
    if running():
        raise RuntimeError('Already updating. View progress with '+FOLLOW+'.')
    job = uuid.uuid4().hex
    cmd = service(job, args)
    if subprocess.run(cmd).returncode:
        raise RuntimeError('Could not start the local update. Check sampi-update --status.')
    deadline = time.monotonic()+8
    while time.monotonic() < deadline:
        info = read_status()
        if info.get('job') == job:
            print('Update started on the Pi. Check with sampi-update --status.', flush=True)
            return report(info, True) if follow else 0
        time.sleep(.08)
    raise RuntimeError('No start confirmation. Check sampi-update --status before retrying.')


def main(mode, *args):
    if mode in ('status','follow') and not args:
        return report(read_status(), mode == 'follow')
    if mode == 'worker' and args and re.fullmatch('[a-f0-9]{32}', args[0]):
        if set(args[1:]) <= {'--reboot','--force'}:
            return worker(args[0], args[1:])
    if mode in ('background','auto') and set(args) <= {'--reboot','--force'}:
        return start(mode == 'auto', args)
    raise ValueError('Run sampi-update --help.')


if __name__ == '__main__':
    try:
        sys.exit(main(*sys.argv[1:]))
    except KeyboardInterrupt:
        print('\nStopped viewing. Check sampi-update --status.')
        sys.exit(130)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
