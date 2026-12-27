"""Korg nanoKEY Studio compatibility mode, based on the saved Trixie recipe."""
import contextlib
import os
import pty
import re
import select
import shutil
import subprocess
import time

import audio_settings
from ble_transport import decode as messages
from ble_picker import ADDRESS, ANSI

PORT = 'Sampi nanoKEY Bridge'
UNIT = 'sampi-nanokey.service'
NOTIFICATION = re.compile(r'Notification handle = 0x001b value:\s*([0-9a-f ]+)', re.I)


def packets(fd):
    """Drive the interactive gatttool prompt and frame partial PTY reads."""
    stage = 'prompt'
    deadline = time.monotonic() + 5
    pending = ''
    while True:
        if stage != 'ready' and time.monotonic() > deadline:
            raise RuntimeError(f'Timed out waiting for {stage}')
        if not select.select([fd], [], [], .5)[0]:
            continue
        data = os.read(fd, 4096)
        if not data:
            raise RuntimeError('gatttool exited')
        pending += ANSI.sub('', data.decode(errors='replace')).replace('\r','')
        if stage == 'prompt' and re.search(r'LE\]?>', pending):
            os.write(fd, b'connect\n')
            pending = ''
            stage = 'connection'
            deadline = time.monotonic()+15
        while '\n' in pending:
            line, pending = pending.split('\n',1)
            lower = line.lower()
            if any(word in lower for word in ('error','failed','busy','disconnected','not connected','denied')):
                raise RuntimeError(line[-180:])
            if stage == 'connection' and 'connection successful' in lower:
                os.write(fd, b'char-write-req 0x001c 0100\n')
                stage = 'notifications'
                deadline = time.monotonic()+8
            match = NOTIFICATION.search(line)
            if stage == 'notifications' and ('written successfully' in lower or match):
                print('nanoKEY connected. MIDI notifications enabled.', flush=True)
                stage = 'ready'
                yield None  # Publish the port only after the subscription succeeds.
            if stage == 'ready' and match:
                try:
                    yield bytes.fromhex(match[1])
                except ValueError:
                    continue
        if len(pending)>8192:
            raise RuntimeError('Unexpected gatttool output')


@contextlib.contextmanager
def session(address):
    master, slave = pty.openpty()
    try:
        import bluetooth_adapter
        proc = subprocess.Popen(['gatttool','-i',bluetooth_adapter.hci(),'-b',address,'--interactive'],
                                stdin=slave,stdout=slave,stderr=slave)
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)
    try:
        yield master
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def check(address):
    if not re.fullmatch(ADDRESS,address):
        raise RuntimeError('Select the nanoKEY Studio with G in sampi-ble first.')
    if not shutil.which('gatttool'):
        raise RuntimeError('Missing gatttool. Install the Trixie bluez package.')


def serve():
    import mido
    address = audio_settings.read('nanokey','')
    check(address)
    from bluetooth_power import enabled
    while enabled():
        try:
            with session(address) as fd:
                port = None
                with contextlib.ExitStack() as stack:
                    for packet in packets(fd):
                        if packet is None:
                            port = stack.enter_context(mido.open_output(PORT,virtual=True))
                            continue
                        for event in messages(packet):
                            port.send(mido.Message.from_bytes(event))
        except (RuntimeError,OSError) as exc:
            print(f'{exc}. Retrying in 2 seconds.',flush=True)
        time.sleep(2)


def start(address):
    check(address)
    if input(f'Use nanoKEY Studio bridge for {address}? This disconnects its native link. [y/N] ').strip().lower() not in ('y','yes'):
        return False
    root = os.path.dirname(os.path.abspath(__file__))
    system = ['systemctl','--user']
    subprocess.run(system+['link',os.path.join(root,UNIT)],check=True)
    subprocess.run(system+['daemon-reload'],check=True)
    subprocess.run(system+['stop',UNIT],check=True)
    from ble_picker import ctl
    ctl('disconnect', address, seconds=12, optional=True)
    audio_settings.save('nanokey',address)
    subprocess.run(system+['start',UNIT],check=True)
    print('Bridge started. Waiting for the MIDI port...',flush=True)
    import mido
    for _ in range(20):
        if any(PORT in name for name in mido.get_input_names()):
            print('Ready. Run: sampi --ble "Sampi nanoKEY Bridge"')
            return True
        time.sleep(1)
    print('Still retrying. Check: journalctl --user -u sampi-nanokey -n 20 --no-pager')
    print('Stop retries with: sampi-ble stop-bridge')
    return True


if __name__ == '__main__':
    serve()
