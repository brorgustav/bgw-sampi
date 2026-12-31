"""MIDI clock transmitter and asynchronous Program Change bank selection."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import threading
import time

from controller_setup import port_id
import storage
from ui_errors import ERRORS, explain

VIRTUAL = 'Virtual: Sampi Clock'


def open_clock(mido, target):
    if target == VIRTUAL:
        return mido.open_output('Sampi Clock', virtual=True)
    names = [name for name in mido.get_output_names() if port_id(name) == port_id(target)]
    if len(names) != 1:
        raise OSError('Clock destination missing or ambiguous')
    return mido.open_output(names[0])


class Clock:
    """One writer for the port. No MIDI sends or sleeps on the audio thread."""
    def __init__(self, bank, target):
        self.bank = bank
        self.target = target
        self.status = 'Opening'
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.run, name='Sampi clock', daemon=True)
        self.next_tick = None
        self.transport = None

    def tick(self, now, send):
        seq = self.bank.seq
        if not seq.running or seq.external:
            if self.transport is not None:
                send('stop')
                self.transport = self.next_tick = None
            return .01
        if self.transport != (seq, seq.generation):
            if self.transport is not None:
                send('stop')
            send('start')
            self.transport = seq, seq.generation
            self.next_tick = now
        interval = 60 / (24*(self.bank.tempo or 120))
        if now >= self.next_tick:
            send('clock')
            # Keep the original phase and skip missed ticks after a stall.
            self.next_tick += (1 + int((now-self.next_tick)/interval))*interval
        return min(.01, max(0., self.next_tick-now))

    def run(self):
        try:
            import mido
        except ImportError:
            self.status = 'MIDI unavailable'
            return
        messages = {name: mido.Message(name) for name in ('start','stop','clock')}
        while not self.done.is_set():
            try:
                with open_clock(mido, self.target) as port:
                    self.status = 'Ready'
                    self.transport = None
                    def send(name):
                        port.send(messages[name])
                    while not self.done.is_set():
                        delay = self.tick(time.monotonic(), send)
                        self.status = 'Sending' if self.transport else 'Ready'
                        self.done.wait(delay)
                    if self.transport:
                        send('stop')
            except (OSError, ValueError, RuntimeError, ImportError) as error:
                self.status = 'Retrying: ' + str(error)[:70]
                self.done.wait(2)

    def start(self):
        self.thread.start()
        return self

    def close(self):
        self.done.set()
        self.thread.join(2)


def resolve_bank(folder, mode, program):
    files = sorted((p for p in folder.glob('*.zip') if p.is_file() and not p.is_symlink()
                    and not p.name.startswith('.')), key=lambda p:(p.name.casefold(), p.name))
    if mode == 'Alphabetical':
        if 0 <= program < len(files):
            return files[program]
    elif mode == 'Numbered':
        matches = [p for p in files if re.match(f'{program+1:03d}(?![0-9])', p.stem)]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ValueError(f'Duplicate project number {program+1:03d}')
    raise ValueError(f'No project for program {program}')


def prepare(request, mode, rate, capacity, block, pad_ab=False):
    program, _, current = request
    path = resolve_bank(Path(current).parent, mode, program)
    if path == current:
        return path, None
    return path, storage.prepare_bank(path, rate, capacity, block, pad_ab=pad_ab)


class Programs:
    """Consume only the latest request. Never publish over edits or an armed take."""
    def __init__(self, bank):
        self.bank = bank
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi projects')
        self.job = None

    def close(self):
        self.worker.shutdown(wait=True, cancel_futures=True)

    def check(self, request):
        b = self.bank
        _, version, current = request
        if not current:
            raise ValueError('Open a project first')
        if b.recording or b.record_button.source is not None or any(b.pending_take):
            raise ValueError('Finish recording first')
        if b.version != version or current != b.project:
            raise ValueError('Project changed. Retry program.')
        if b.version != b.saved_version:
            raise ValueError('Save project before Program Change')
        panel = getattr(b, 'panel', None)
        controls = getattr(panel, 'controls', None)
        if (getattr(panel, 'modal', False) or b.midi_editor or b.dialog_open or
                (controls and (controls.mode or controls.menu.open or controls.monitor))):
            raise ValueError('Close menu before Program Change')

    def poll(self):
        b = self.bank
        if not self.job and b.program_request is None:
            return
        try:
            if self.job:
                if not self.job.done():
                    return
                job, self.job = self.job, None
                if b.program_request is not None:
                    return
                path, prepared = job.result()
                if not b.storage_lock.acquire(False):
                    raise ValueError('Storage busy. Retry program.')
                try:
                    with b.lock:
                        if b.program_request is not None:
                            return
                        self.check(self.request)
                        if prepared is not None:
                            storage.install_bank(b, b.sample_rate, path, prepared, self.request[1])
                finally:
                    b.storage_lock.release()
                self.notice('Project ' + path.stem)
                return
            with b.lock:
                request, b.program_request = b.program_request, None
                self.check(request)
            self.request = request
            self.job = self.worker.submit(prepare, request, b.bank_program, b.sample_rate,
                                          b.audio.shape[1], len(b.mix), b.pad_ab)
        except ERRORS + (MemoryError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
            self.notice(explain(error))

    def notice(self, text):
        b = self.bank
        b.live_notice = text
        b.last_adjustment = (time.monotonic(), text)
        panel = getattr(b, 'panel', None)
        if panel and not panel.modal:
            panel.notice(text)
