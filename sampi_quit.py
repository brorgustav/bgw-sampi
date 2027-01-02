"""Emergency stop for the current user's Linux Sampi installation."""
import argparse
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
UNITS = ('sampi.service', 'sampi-nanokey.service')
PLAYERS = ('sampler.py', 'terminal_demo.py', 'instrument.py')
SCRIPTS = {*PLAYERS, 'rgb_matrix.py', 'lcd_test.py',
           'ble_midi.py', 'sampi_config.py', 'performance.py', 'doctor.py'}


def identify(argv, cwd):
    if len(argv) < 2 or not Path(argv[0]).name.startswith('python'):
        return None
    args = argv[1:]
    while args and args[0] in ('-u', '-B', '-I', '-O'):
        args = args[1:]
    if not args or Path(args[0]).name not in SCRIPTS:
        return None
    script = (cwd / args[0]).resolve()
    if script.name == 'instrument.py' or (script.name == 'sampler.py' and '--instrument' in args):
        # A concurrent pack or verification owns neither audio nor controllers.
        if any(arg.split('=', 1)[0] in ('--pack', '--check', '--list', '--help', '-h')
               for arg in args[1:]):
            return None
    if script.parent == ROOT:
        return script.name, args[1:]


def processes():
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal() or int(proc.name) == os.getpid():
            continue
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            fd = os.pidfd_open(int(proc.name))
        except OSError:
            continue
        try:
            argv = os.fsdecode((proc / 'cmdline').read_bytes()).rstrip('\0').split('\0')
            match = identify(argv, (proc / 'cwd').readlink())
            if match:
                yield fd, proc.name, *match
                fd = None
        except (OSError, RuntimeError):
            continue
        finally:
            if fd is not None:
                os.close(fd)


def systemctl(*args, timeout=3):
    try:
        return subprocess.run(['systemctl', '--user', *args], capture_output=True,
                              text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def stop_units():
    ok = True
    for unit in UNITS:
        result = systemctl('show', '-p', 'LoadState', '--value', unit)
        if result is None or not result.stdout.strip():
            print('Cannot check user services. Checking local processes.', file=sys.stderr)
            ok = False
            continue
        if result.stdout.strip() == 'not-found':
            continue
        result = systemctl('--no-block', 'stop', unit)
        if result is None or result.returncode:
            print('Could not request stop for', unit, file=sys.stderr)
            ok = False
    return ok


def wait(fds, seconds):
    pending = set(fds)
    end = time.monotonic() + seconds
    while pending:
        ready, _, _ = select.select(list(pending), [], [], max(0, end - time.monotonic()))
        if not ready:
            break
        pending.difference_update(ready)
    return pending


def shutdown(targets, grace=3):
    names = {fd: f'{script} ({pid})' for fd, pid, script, _ in targets}
    pending = set(names)
    for sig, timeout in [(signal.SIGINT, grace), (signal.SIGKILL, 2)]:
        for fd in pending:
            try:
                print('Stopping' if sig == signal.SIGINT else 'Force stopping', names[fd], flush=True)
                signal.pidfd_send_signal(fd, sig)
            except ProcessLookupError:
                pass
        pending = wait(pending, timeout)
    for fd in pending:
        print('Still running:', names[fd], file=sys.stderr)
    return not pending


def replace_session(virtual=False):
    """Stop only playback processes from this Linux installation."""
    if not sys.platform.startswith('linux') or not Path('/proc').is_dir():
        return
    if not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'):
        raise RuntimeError('Automatic cleanup needs Linux pidfd support.')
    # Stop systemd first so it cannot respawn a failed headless process.
    service = 'sampi.service'
    state = systemctl('show', '-p', 'ActiveState', '--value', service)
    if state and state.stdout.strip() in ('active', 'activating', 'reloading', 'deactivating'):
        print('Stopping headless Sampi...', flush=True)
        result = systemctl('stop', service, timeout=15)
        if result is None or result.returncode:
            raise RuntimeError('Could not stop sampi.service. Check systemctl --user status sampi.')
    targets = []
    try:
        for fd, pid, script, flags in processes():
            if script in PLAYERS:
                targets.append((fd, pid, script, flags))
            else:
                os.close(fd)
        if targets and not shutdown(targets, grace=10):
            raise RuntimeError('Previous Sampi session is still running. Try sampi-quit.')
    finally:
        for fd, *_ in targets:
            os.close(fd)
    if virtual:
        # A forced exit can leave the managed null sink behind.
        clear_input()


def recover_interrupted(bank, rate):
    """Keep interrupted edits separate from the user's saved bank."""
    import storage
    import project_settings
    try:
        bank.stop()
        project_settings.observe(bank)
        if bank.version == bank.saved_version:
            return
        path = Path.home() / 'Sampi' / f'Recovered-{time.time_ns()}.zip'
        storage.save(bank, rate, path)
        print(f'Interrupted session saved to {path}', flush=True)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f'Could not recover interrupted session: {exc}', file=sys.stderr)


def clear_lcd():
    from hardware import crowpi_lcd
    display = crowpi_lcd()
    try:
        display.clear()
        display.backlight_enabled = False
    finally:
        display.close(clear=False)


def clear_input():
    from virtual_input import SINK, pactl
    for line in pactl('list', 'short', 'modules').splitlines():
        parts = line.split()
        if (len(parts) >= 4 and parts[0].isdecimal() and parts[1] == 'module-null-sink'
                and f'sink_name={SINK}' in parts
                and 'sink_properties=device.description=Sampi-Input' in parts):
            pactl('unload-module', parts[0])


def requested(targets, saved, option):
    for _, _, script, flags in targets:
        if script == 'sampler.py' and ('--' + option in flags or
                (saved.get(option.replace('-', '_')) and not
                 {'--no-' + option, '--no-defaults'}.intersection(flags))):
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--clear-lcd', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.clear_lcd:
        clear_lcd()
        return 0
    if not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'):
        parser.error('Run on the Raspberry Pi with Linux pidfd support.')
    print('Emergency stop. Unsaved changes may be lost.', flush=True)
    targets = list(processes())
    try:
        units_ok = stop_units()
        if not shutdown(targets):
            return 1
    finally:
        for fd, *_ in targets:
            os.close(fd)
    import preferences
    try:
        saved = preferences.load()
    except (OSError, ValueError):
        saved = {}
    remaining = list(processes())
    if remaining:
        for fd, pid, script, _ in remaining:
            os.close(fd)
            print('Still running:', script, pid, file=sys.stderr)
        return 1
    if requested(targets, saved, 'virtual-input'):
        try:
            clear_input()
        except RuntimeError as error:
            print('Could not verify virtual input cleanup:', error, file=sys.stderr)
            units_ok = False
    lcd = requested(targets, saved, 'lcd') or any(t[2] == 'lcd_test.py' for t in targets)
    if lcd:
        try:
            subprocess.run([sys.executable, __file__, '--clear-lcd'], timeout=3, check=True)
        except (OSError, subprocess.SubprocessError):
            print('Could not clear LCD.', file=sys.stderr)
            return 1
    for unit in UNITS:
        state = systemctl('show', '-p', 'ActiveState', '--value', unit)
        if state and state.stdout.strip() == 'deactivating':
            state = systemctl('stop', unit)
            if state and not state.returncode:
                continue
        if state is None or state.stdout.strip() not in ('inactive', 'failed'):
            print('Could not verify shutdown of', unit, file=sys.stderr)
            units_ok = False
    print('Sampi stopped.' if units_ok else 'Check Sampi user services.')
    return 0 if units_ok else 1


if __name__ == '__main__':
    sys.exit(main())
