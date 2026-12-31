"""Portable bank format with one mono PCM WAV per sample slot."""
import struct
import json
from dataclasses import asdict, dataclass, replace
from samples import Pad, read_pcm
from sequencer import Sequencer
from pad_layout import STANDARD_SLOTS, MAX_SLOTS, PIANO
from project_files import name, b_name, archive_slots, archive_sounds
from sound_layers import B_OFFSET, pack_balance, unpack_balance
import sequence_notes
import project_settings
from effects import FX, Bus
import threading
import time
import sys
import os
from durable import publish, publish_new, remove_created
from pathlib import Path
import tempfile
import shutil
from datetime import datetime
import wave
import zipfile

import numpy as np


def _has_settings(bank, i):
    return bank.lengths[i] or bank.levels[i] != 100 or bank.pads[i] != bank.default_pad


def _save_b(bank, i):
    return bank.has_b and (_has_settings(bank, i+B_OFFSET) or bank.pad_balances[i] != 50)


@dataclass(frozen=True)
class ParkedB:
    """Keep inactive WAVs at their original rate, outside the playable sample rows."""
    frames: int
    wav: bytes
    comment: bytes


def _combined_lengths(lengths, layers, parked):
    # Project references may point to a B-only pad in either playback mode.
    combined = list(lengths)
    for i, row in layers.items():
        combined[i] = combined[i] or row[0]
    for i, sound in parked.items():
        combined[i] = combined[i] or sound.frames
    return combined


def _saved_slots(bank, sequence):
    """Merely trying Piano must not turn a legacy bank into a 19-file bank."""
    n = STANDARD_SLOTS
    if bank.slot_count == n or bank.file_slots == MAX_SLOTS:
        return bank.slot_count
    if (any(_has_settings(bank, i) or _save_b(bank, i) for i in range(n, MAX_SLOTS))
            or any(slot >= n for group in project_settings.mix(bank) for slot in group)
            or any(event[2] >= n for event in sequence['events'])
            or any(slot >= n for group in sequence.get('mute_groups', ()) if group
                   for slots in group for slot in slots)):
        return MAX_SLOTS
    return n


def history(path):
    path = Path(path)
    folder = path.parent / '.sampi-history' / path.name
    if folder.is_symlink() or folder.parent.is_symlink():
        raise ValueError('Project history cannot be a shortcut')
    return sorted((entry for entry in folder.glob('save-????????-??????-??????.zip')
                   if entry.is_file() and not entry.is_symlink()), reverse=True)


def backup(path):
    if not path.is_file():
        return None, []
    if path.is_symlink():
        raise ValueError('Choose a project file instead of a shortcut')
    older = history(path)
    folder = path.parent / '.sampi-history' / path.name
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / datetime.now().strftime('save-%Y%m%d-%H%M%S-%f.zip')
    # Existing banks are always replaced, so a link safely retains old contents.
    publish_new(path, dest)
    return dest, older[4:]


def restore_copy(bank, rate, source):
    current = Path(bank.project)
    if source not in history(current) or source.is_symlink():
        raise ValueError('Choose a saved project version')
    with tempfile.NamedTemporaryFile(dir=current.parent, prefix=current.stem+'-restored-',
                                     suffix='.zip', delete=False) as out:
        dest = Path(out.name)
    try:
        shutil.copyfile(source, dest)
        switch(bank, rate, dest)
    except Exception:
        dest.unlink(missing_ok=True)
        raise


def adjacent(bank, rate, direction):
    current = Path(bank.project)
    paths = sorted({current} | {p for p in current.parent.glob('*.zip')
                               if p.is_file() and not p.is_symlink()}, key=lambda p:p.name.casefold())
    if len(paths) < 2:
        raise ValueError('No other projects in this folder')
    switch(bank, rate, paths[(paths.index(current)+direction) % len(paths)])


def save(bank, rate, path, *, include_project=True):
    # Serialize manual and automatic saves without blocking playback on disk I/O.
    with bank.storage_lock:
        return _save(bank, rate, Path(path), include_project=include_project)


def save_current(bank, rate, expected):
    """Reject queued saves if a program or the bank menu switched files first."""
    with bank.storage_lock:
        if bank.readonly or not expected or bank.project != expected:
            raise ValueError('Project changed before saving. Check the current project and retry.')
        return _save(bank, rate, Path(expected))


_WAV_CHUNK = 65536  # mono frames, at most 128 KiB per PCM copy


def _write_wav(archive, filename, audio, i, rate, size, extra=b''):
    pcm = audio[i, :size]
    if len(pcm) != size:
        raise ValueError('Project changed during save. Try again')
    if not 1 <= rate <= 384000:
        raise ValueError('Invalid project sample rate')
    entry = zipfile.ZipInfo(filename, datetime.now().timetuple()[:6])
    entry.extra = extra
    # The ZIP member is write-only. Its mono PCM16 header is fully known,
    # including for an empty pad. No full-size BytesIO or seek on write error.
    n = 2 * size
    with archive.open(entry, 'w') as stream:
        stream.write(struct.pack('<4sI8sIHHIIHH4sI', b'RIFF', n + 36, b'WAVEfmt ',
                                 16, 1, 1, rate, rate * 2, 2, 16, b'data', n))
        for start in range(0, size, _WAV_CHUNK):
            # Keep each chunk stable between the ZIP checksum and disk write.
            # The version check in _save rejects an edit during the transfer.
            stream.write(pcm[start:start + _WAV_CHUNK].astype('<i2', copy=False).tobytes())
    return entry


def _save(bank, rate, path, *, mark_saved=True, include_project=True, checkpoint=False):
    with bank.lock:
        project_settings.observe(bank)
        if bank.recording:
            raise ValueError('Finish recording before saving')
        if any(bank.pending_take):
            raise ValueError("Finishing recording, retry shortly")
        version = bank.version
        if checkpoint:
            # Rows.publish installs a new clip on every audio replacement.
            # Retain references, never copy PCM under the audio lock.
            clips, take = tuple(bank.audio.clips), bank.take_id
        sequence = bank.seq.snapshot(bank.tempo)
        count = _saved_slots(bank, sequence)
        settings = project_settings.snapshot(bank) if include_project else None
        lengths = bank.lengths[:count]
        levels = bytes(bank.levels[:count])
        pads, fx = bank.pads[:count], bank.bus.fx
        layers = {i: (bank.lengths[i+B_OFFSET], bank.pads[i+B_OFFSET], bank.levels[i+B_OFFSET],
                      bank.pad_balances[i]) for i in range(count) if bank.has_b}
        occupied = {i for i in layers if _save_b(bank, i)}
        parked = bank.parked_b
    # Encode after releasing the audio lock. A deleted B can still have
    # pitch history on its lane, so retain that empty member if necessary.
    pitch_fields = sequence_notes.layer_fields(sequence)
    layers = {i: row for i, row in layers.items() if i in occupied or i in pitch_fields}
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with zipfile.ZipFile(temp, 'w') as archive:
            archive.comment = b'Sampi-levels-1:' + levels
            pages = sequence_notes.separate_pages(sequence)
            for i, size in enumerate(lengths):
                # Any edit invalidates this snapshot before publication.
                _write_wav(archive, name(i), bank.audio, i, rate, size, pages[i] if i < len(pages) else b'')
            for i, sound in parked.items():
                # The sequence can change in either mode, so rebuild its pitch
                # field. Keep the original B audio and pad settings byte-for-byte.
                entry = zipfile.ZipInfo(b_name(i), datetime.now().timetuple()[:6])
                entry.comment = sound.comment
                entry.extra = pitch_fields.get(i, b'')
                data = memoryview(sound.wav)
                with archive.open(entry, 'w') as stream:
                    for start in range(0, len(data), 2*_WAV_CHUNK):
                        stream.write(data[start:start+2*_WAV_CHUNK])
            for i, (size, pad, level, balance) in layers.items():
                entry = _write_wav(archive, b_name(i), bank.audio, i+B_OFFSET, rate, size,
                                   pitch_fields.get(i, b''))
                details = asdict(pad)
                details['chord_setup'] = dict(pad.chord_setup) or None
                entry.comment = b'Sampi-B-1:' + json.dumps(
                    dict(pad=details, level=level, **pack_balance(balance)), separators=(',', ':')).encode()
                if len(entry.comment) > 65535:
                    raise ValueError('Layer B settings exceed the file limit')
            notes = sequence.pop('notes', ())
            if notes:
                sequence['recorded_steps'] = len(notes)
                sequence_notes.write_comments(archive, name, notes, count)
            archive.getinfo(name(1)).comment = b'Sampi-seq-1:' + json.dumps(
                sequence, separators=(',', ':')).encode()
            pad_data = [asdict(pad) for pad in pads]
            library_files = [p.pop('library_file') for p in pad_data]
            slot_chords = [dict(p.pop('chord_setup')) or None for p in pad_data]
            key_settings = [[p.pop('key_voice'), p.pop('glide'), p.pop('key_loop')] for p in pad_data]
            roots = [[p.pop('root_note'), p.pop('root_cents')] for p in pad_data]
            free_loops = [p.pop('free_loop') for p in pad_data]
            loops = [[p.pop('loop_start'), p.pop('loop_end')] for p in pad_data]
            tuning = [[p.pop('transpose'), p.pop('cents')] for p in pad_data]
            slot_pitch = [[p.pop('pitch'), p.pop('fine')] for p in pad_data]
            performance = [[p.pop('choke'), p.pop('crossfade')] for p in pad_data]
            variation = [[p.pop('locked'), p.pop('random_pitch'), p.pop('random_velocity')]
                         for p in pad_data]
            master = asdict(fx)
            color = {key: master.pop(key) for key in ('crusher', 'saturation')}
            metadata = dict(key_settings=key_settings, performance=performance, slot_pitch=slot_pitch, pads=pad_data, free_loops=free_loops,
                            fx=master, loop_ranges=loops, tuning=tuning, variation=variation, color=color)
            if any(note >= 0 for note, _ in roots):
                metadata['sample_roots'] = roots
            if any(slot_chords):
                metadata['slot_chords'] = slot_chords
            if any(ref is not None for ref in library_files):
                metadata['library_files'] = library_files
            if layers or parked:
                metadata['layer_b'] = sorted((*layers, *parked))
            if settings is not None:
                metadata['project'] = project_settings.validate(settings, _combined_lengths(lengths, layers, parked))
            comment = b'Sampi-v2:' + json.dumps(metadata, separators=(',', ':')).encode()
            if len(comment) > 65535:
                raise ValueError('Project settings exceed the file limit')
            archive.getinfo(name(0)).comment = comment
        with bank.lock:
            project_settings.observe(bank)
            changed = bank.version != version
            if changed and checkpoint:
                # The serialized metadata is a private snapshot. A newer knob
                # edit stays dirty, but must not starve a long-running save.
                current = bank.audio.clips
                changed = (take != bank.take_id or len(current) != len(clips)
                           or any(a is not b for a, b in zip(clips, current)))
            if changed or bank.recording or any(bank.pending_take):
                raise ValueError('Project changed during save. Try again')
        previous, expired = backup(path)
        try:
            publish(temp, path)
        except OSError:
            if previous is not None:
                previous.unlink(missing_ok=True)
                for folder in (previous.parent, previous.parent.parent):
                    try:
                        folder.rmdir()
                    except OSError:
                        break  # Other saves still use this directory.
            raise
        for old in expired:
            try:
                old.unlink(missing_ok=True)
            except OSError as error:
                print(f'Could not prune project history: {error}', file=sys.stderr)
        if mark_saved:
            with bank.lock:
                # Edits during replacement remain dirty for the next save.
                bank.saved_version = version
                bank.save_error = ''
                if not hasattr(bank, 'project_signature'):
                    project_settings.baseline(bank)
        return version
    finally:
        temp.unlink(missing_ok=True)


def load(bank, rate, path):
    with bank.storage_lock:
        return _load(bank, rate, path)


def rescale_ranges(pad, rate, source_rate, size):
    def bounds(start, end):
        # Zero end follows the clip. Keep short ranges at least one frame long.
        first = min(size - 1, round(start * rate / source_rate))
        last = min(size, max(first + 1, round(end * rate / source_rate))) if end else 0
        return first, last
    trim = bounds(pad.trim_start, pad.trim_end)
    loop = bounds(pad.loop_start, pad.loop_end)
    return replace(pad, trim_start=trim[0], trim_end=trim[1],
                   loop_start=loop[0], loop_end=loop[1])


def _load(bank, rate, path, switching=False, discard_version=None):
    with bank.lock:
        project_settings.observe(bank)
        version = bank.version
        if discard_version is not None and version != discard_version:
            raise ValueError('Project changed since confirmation. Review changes again.')
        if switching and version != bank.saved_version and version != discard_version:
            raise ValueError('Save your project with K before switching')
        if bank.recording or any(bank.pending_take):
            raise ValueError('Finish recording before loading')
    prepared = prepare_bank(path, rate, bank.audio.shape[1], len(bank.mix), pad_ab=bank.pad_ab)
    install_bank(bank, rate, path, prepared, version, switching)


def prepare_bank(path, rate, capacity, block, *, pad_ab=False):
    """Read and validate a complete replacement without holding the audio lock."""
    from recording import Rows
    lengths = []
    project = None
    with zipfile.ZipFile(path) as archive:
        slots = archive_slots(archive)
        audio = Rows(capacity, slots)
        levels = [100]*slots
        if archive.comment.startswith(b'Sampi-levels-1:'):
            levels = list(archive.comment.split(b':',1)[1])
            if len(levels) != slots or max(levels) > 150:
                raise ValueError('Invalid pad levels')
        data = archive.getinfo(name(1)).comment
        sequence = json.loads(data.split(b':', 1)[1]) if data.startswith(b'Sampi-seq-1:') else None
        notes = sequence_notes.read_comments(archive, name, slots)
        if isinstance(sequence, dict) and 'recorded_steps' in sequence:
            count = sequence['recorded_steps']
            if type(count) is not int or count < 1 or count != len(notes):
                raise ValueError('Missing recorded notes')
        if notes:
            if not isinstance(sequence, dict):
                raise ValueError('Missing sequencer steps')
            sequence['notes'] = notes
        sequence_notes.read_pages(archive, name, sequence, slots)
        seq, tempo = Sequencer.load(sequence, slots)
        sequence_notes.read_layer_fields(archive, b_name, sequence, seq.notes, slots)
        metadata = archive.getinfo(name(0)).comment
        pads, fx = [Pad() for _ in range(slots)], FX()
        if metadata.startswith(b'Sampi-v2:'):
            try:
                obj = json.loads(metadata[len(b'Sampi-v2:'):])
                if not isinstance(obj, dict):
                    raise ValueError('Invalid project metadata')
                if 'project' in obj:
                    if not isinstance(obj['project'], dict):
                        raise ValueError('Invalid project settings')
                    project = obj['project']
                loops = obj.get('loop_ranges', [[0, 0]]*slots)
                tuning = obj.get('tuning', [[0, 0]]*slots)
                slot_pitch = obj.get('slot_pitch', [[0, 0]]*slots)
                if len(slot_pitch) != slots or len(loops) != slots or len(obj['pads']) != slots or len(tuning) != slots:
                    raise ValueError(f'Expected {slots} loop ranges')
                performance = obj.get('performance', [[0, 0]]*slots)
                if len(performance) != slots:
                    raise ValueError(f'Expected {slots} performance settings')
                pads = [Pad(**item, choke=g, crossfade=w, loop_start=a, loop_end=b, transpose=t, cents=c, pitch=p, fine=f)
                        for item, (a, b), (t, c), (p, f), (g, w) in zip(obj['pads'], loops, tuning, slot_pitch, performance)]
                variation = obj.get('variation', [[False, 0, 0]]*slots)
                if len(variation) != slots:
                    raise ValueError(f'Expected {slots} variation settings')
                free_loops = obj.get('free_loops', [False]*slots)
                if not isinstance(free_loops, list) or len(free_loops) != slots:
                    raise ValueError(f'Expected {slots} loop timing options')
                pads = [replace(pad, locked=locked, random_pitch=pitch, random_velocity=velocity, free_loop=free)
                        for pad, (locked, pitch, velocity), free in zip(pads, variation, free_loops)]
                keys = obj.get('key_settings', [['poly', 0, False]]*slots)
                if (not isinstance(keys, list) or len(keys) != slots
                        or any(not isinstance(item, list) or len(item) != 3 for item in keys)):
                    raise ValueError(f'Expected {slots} Key Mode settings')
                pads = [replace(pad, key_voice=voice, glide=glide, key_loop=loop)
                        for pad, (voice, glide, loop) in zip(pads, keys)]
                roots = obj.get('sample_roots', [[-1, 0]]*slots)
                if (not isinstance(roots, list) or len(roots) != slots or
                        any(not isinstance(r, list) or len(r) != 2 for r in roots)):
                    raise ValueError('Invalid sample roots')
                pads = [replace(pad, root_note=n, root_cents=c) for pad, (n, c) in zip(pads, roots)]
                if 'library_files' in obj:
                    references = obj['library_files']
                    if not isinstance(references, list) or len(references) != slots:
                        raise ValueError('Invalid sample library references')
                    pads = [replace(pad, library_file=ref) for pad, ref in zip(pads, references)]
                if 'slot_chords' in obj:
                    import chord_presets
                    setups = obj['slot_chords']
                    if not isinstance(setups, list) or len(setups) != slots:
                        raise ValueError('Invalid slot chords')
                    pads = [replace(pad, chord_setup=chord_presets.freeze(setup)) if setup is not None else pad
                            for pad, setup in zip(pads, setups)]
                fx = FX(**obj['fx'], **obj.get('color', {}))
                if len(pads) != slots:
                    raise ValueError(f'Expected {slots} pad settings')
            except (TypeError, KeyError, ValueError, RecursionError) as exc:
                raise ValueError('Invalid sample or effect settings') from exc
        layers, parked = {}, {}
        files = set(archive.namelist())
        for i in range(slots):
            size, pads[i] = _read_wav(archive, archive.getinfo(name(i)), audio, i, pads[i], rate)
            lengths.append(size)
            if b_name(i) in files:
                entry = archive.getinfo(b_name(i))
                pad, level, balance = _read_b_settings(entry.comment)
                if not pad_ab:
                    # Check the header and size limit before reading the whole member.
                    with archive.open(entry) as stream, wave.open(stream, 'rb') as wav:
                        _wav_size(wav, entry, pad, rate, capacity)
                        parked[i] = ParkedB(wav.getnframes(), archive.read(entry), entry.comment)
                    continue
                audio.extend(B_OFFSET + slots)
                size, pad = _read_wav(archive, entry, audio, i+B_OFFSET, pad, rate)
                layers[i] = (size, pad, level, balance)
    if project is not None:
        project = project_settings.validate(project, _combined_lengths(lengths, layers, parked))
    return audio, lengths, levels, pads, Bus(fx, rate, block), seq, tempo, project, layers, parked


def _read_b_settings(comment):
    import chord_presets
    try:
        if not comment.startswith(b'Sampi-B-1:'):
            raise ValueError('Unknown Layer B format')
        data = json.loads(comment.split(b':', 1)[1])
        values, level, balance = data['pad'], data['level'], unpack_balance(data)
        if type(level) is not int or not 0 <= level <= 150:
            raise ValueError('Invalid layer mix')
        chords = values.pop('chord_setup')
        pad = Pad(**values, chord_setup=chord_presets.freeze(chords) if chords is not None else ())
        return pad, level, balance
    except (TypeError, KeyError, AttributeError, ValueError, RecursionError) as exc:
        raise ValueError('Invalid Layer B settings') from exc


def _wav_size(wav, entry, pad, rate, capacity):
    hz, n = wav.getframerate(), wav.getnframes()
    if (wav.getnchannels(), wav.getsampwidth()) != (1, 2) or entry.file_size != 44+2*n:
        raise ValueError('Expected mono 16-bit Sampi WAV')
    if pad.loop_end > n or pad.trim_end > n or pad.trim_start >= max(1, n):
        raise ValueError('Playback range outside clip')
    if hz <= 0 or hz > 384000:
        raise ValueError('Invalid project sample rate')
    size = max(1, round(n * rate / hz)) if n else 0
    if size > capacity:
        raise ValueError(f'{entry.filename} exceeds recording capacity')
    return size


def _read_wav(archive, entry, audio, i, pad, rate):
    with archive.open(entry) as stream, wave.open(stream, 'rb') as wav:
        size = _wav_size(wav, entry, pad, rate, audio.shape[1])
        hz, n = wav.getframerate(), wav.getnframes()
        if n and hz != rate:
            audio[i, :size] = read_pcm(wav, rate, audio.shape[1])
            pad = rescale_ranges(pad, rate, hz, size)
        elif n:
            audio[i, :n] = np.frombuffer(wav.readframes(n), dtype='<i2').reshape(n)
    return size, pad


def install_bank(bank, rate, path, prepared, version, switching=True):
    """Caller owns storage_lock. Recheck the edit version at publication."""
    audio, lengths, levels, pads, bus, seq, tempo, project, layers, parked = prepared
    if (layers and not bank.pad_ab) or (parked and bank.pad_ab):
        raise ValueError('Per-pad A/B changed during load. Reopen the project.')
    with bank.lock:
        project_settings.observe(bank)
        if version != bank.version or bank.recording or any(bank.pending_take):
            raise ValueError('Project changed during load')
        if not hasattr(bank, 'project_defaults'):
            project_settings.initialize(bank)
        bank.stop(replacement_bus=bus)
        bank.undo_stack.clear()
        bank.redo_stack.clear()
        bank.previous = bank.raw = None
        bank.interrupted = bank.capture_notice = None
        bank.blocked_record = None
        bank.available = 0
        bank.file_slots = len(lengths)
        bank.pending_take = [None]*bank.file_slots
        for history in bank.trim_history:
            history.clear()
        bank.wave_cache = {}
        bank.trim_flash = bank.trim_lock = None
        bank.seq, bank.tempo = seq, tempo
        bank.taps.clear()
        bank.audio = audio
        bank.variation = [1.0]*bank.file_slots
        bank.sample_rate = rate
        bank.pads = pads
        bank.last_played_slot = None
        bank.save_error = ''
        if switching:
            bank.project = Path(path)
        bank.levels = levels
        bank.lengths = lengths
        bank.positions = lengths.copy()
        bank.reset_layers()
        bank.parked_b = parked
        bank.resize_slots(MAX_SLOTS if bank.pad_layout == PIANO else bank.file_slots,
                          include_b=bool(layers))
        for i, (size, pad, level, balance) in layers.items():
            j = i + B_OFFSET
            bank.lengths[j] = bank.positions[j] = size
            bank.pads[j], bank.levels[j], bank.pad_balances[i] = pad, level, balance
        bank.has_project_settings = project is not None
        project_settings.install(bank, project)
        bank.version += 1
        bank.saved_version = bank.version
        if switching:
            # Reloading the same file counts. Save As and startup restore do not.
            bank.load_generation += 1


class Autosave:
    """Save completed edits away from the real-time audio callbacks."""
    IDLE = 1.0
    MAX_WAIT = 10.0

    def __init__(self, bank, rate, path):
        self.bank, self.rate, self.path = bank, rate, path
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.take = bank.take_id
        self.dirty_since = None
        self.observed = None
        self.retry_after = 0.

    def poll(self, now):
        """Coalesce continuous gestures. Completed takes bypass the quiet period."""
        b = self.bank
        project_settings.observe(b)
        if b.saved_version == b.version:
            self.take = b.take_id
            self.dirty_since = None
            self.retry_after = 0.
            return
        if b.recording or any(b.pending_take) or now < self.retry_after:
            return
        if self.dirty_since is None:
            self.dirty_since = self.changed_at = now
        if self.observed != b.version:
            self.observed, self.changed_at = b.version, now
        if (b.take_id == self.take and now - self.changed_at < self.IDLE
                and now - self.dirty_since < self.MAX_WAIT):
            return
        take, saved = b.take_id, b.saved_version
        self.flush(checkpoint=True)
        if saved != b.saved_version:
            self.dirty_since = None
            self.take = take
        else:
            self.retry_after = now + 2.

    def flush(self, *, checkpoint=False):
        b = self.bank
        project_settings.observe(b)
        if not b.recording and not any(b.pending_take) and b.saved_version != b.version:
            try:
                with b.storage_lock:
                    if b.saved_version != b.version:
                        _save(b, self.rate, Path(b.project or self.path), checkpoint=checkpoint)
                b.save_error = ''
            except (OSError, ValueError, zipfile.BadZipFile) as exc:
                if isinstance(exc, ValueError) and (b.recording or 'changed' in str(exc)):
                    return
                if b.save_error != str(exc):
                    print(f'Autosave failed: {exc}', file=sys.stderr)
                b.save_error = str(exc)

    def watch(self):
        while not self.stop.wait(.5):
            self.poll(time.monotonic())

    def __enter__(self):
        self.bank.autosave = True
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.bank.autosave = False
        self.stop.set()
        self.thread.join()
        self.bank.stop()
        self.flush()
        if self.bank.save_error and not exc[0]:
            raise OSError(self.bank.save_error)


def templates(project):
    """Reusable banks live outside the normal bank and MIDI program lists."""
    folder = Path(project).parent / 'Templates'
    if folder.is_symlink():
        raise ValueError('Templates cannot be a shortcut')
    return sorted((p for p in folder.glob('*.zip') if p.is_file() and not p.is_symlink()),
                  key=lambda p: p.name.casefold())


def bank_stem(title):
    stem = title.strip()
    if stem.lower().endswith('.zip'):
        stem = stem[:-4].strip()
    if not stem or stem.startswith('.') or '/' in stem or chr(92) in stem or not stem.isprintable():
        raise ValueError('Enter a filename without folders')
    return stem


def new_bank_path(project, title=None):
    """Suggest a free sibling name, also reserving the active unsaved path."""
    if not project:
        raise ValueError('Choose a project folder in Storage first')
    project = Path(project)
    if title is None:
        taken = {p.name.casefold() for p in project.parent.iterdir()} if project.parent.exists() else set()
        taken.add(project.name.casefold())
        number = 1
        while any(f'{label} {number:02}.zip' in taken for label in ('bank', 'project')):
            number += 1
        return project.with_name(f'Project {number:02}.zip')
    path = project.with_name(bank_stem(title) + '.zip')
    if path.name.casefold() == project.name.casefold() or path.exists() or path.is_symlink():
        raise ValueError('Name already taken. Choose another name.')
    return path


def create_empty(path, rate, defaults=None):
    """Publish all 16 empty pads atomically, never replacing an existing file."""
    from bank import Bank
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        empty = Path(temp) / 'empty.zip'
        blank = Bank(1, 1, rate)
        if defaults is not None:
            blank.project_defaults = defaults
            project_settings.install(blank, defaults)
        # Offline creation defers the defaults to the first actual launch.
        _save(blank, rate, empty, include_project=defaults is not None)
        return publish_new(empty, path)


def copy_bank(bank, rate, expected, *, template=False, source=None, title=None):
    """Save a snapshot or instantiate a template without switching or marking saved."""
    with bank.storage_lock:
        if not expected or bank.project != expected or bank.readonly:
            raise ValueError('Choose a writable project and retry')
        project = Path(expected)
        folder = project.parent
        automatic = title is None
        if source is not None:
            if template or source not in templates(project):
                raise ValueError('Choose a saved template')
            default = 'New ' + source.stem
        elif template:
            folder = folder / 'Templates'
            if folder.is_symlink():
                raise ValueError('Templates cannot be a shortcut')
            default = project.stem
        else:
            default = 'Copy of ' + project.stem
        stem = bank_stem(default if automatic else title)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            draft = Path(temp) / 'bank.zip'
            if source is None:
                _save(bank, rate, draft, mark_saved=False)
            else:
                shutil.copyfile(source, draft)
                with zipfile.ZipFile(draft) as archive:
                    archive_slots(archive)
                with draft.open('rb') as f:
                    os.fsync(f.fileno())
            # Preserve the same no-overwrite guarantee as Save As.
            n = 1
            while True:
                dest = folder / (stem + (f' {n}' if n > 1 else '') + '.zip')
                try:
                    # An unsaved bank may not have a file on disk yet.
                    if dest == project:
                        raise FileExistsError
                    publish_new(draft, dest)
                    return dest
                except FileExistsError:
                    if not automatic:
                        raise ValueError('Name already taken. Choose another name.') from None
                    n += 1


def save_as(bank, rate, path):
    """Save to a new name without overwriting an existing bank."""
    path = Path(path)
    with bank.storage_lock:
        if bank.readonly:
            raise ValueError('Read-only project')
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            draft = Path(temp) / 'bank.zip'
            version = _save(bank, rate, draft, mark_saved=False)
            publish_new(draft, path)
        with bank.lock:
            bank.project = path
            bank.saved_version = version
            bank.save_error = ''
        return version


def switch(bank, rate, path, create=False, discard_version=None, *, expected=None):
    """Switch only from a clean bank. The autosaver shares this lock."""
    path = Path(path)
    with bank.storage_lock:
        if bank.readonly:
            raise ValueError('Read-only project')
        if expected is not None and bank.project != expected:
            raise ValueError('Project changed. Check the current project and retry.')
        if create:
            with bank.lock:
                project_settings.observe(bank)
                if bank.recording or any(bank.pending_take):
                    raise ValueError('Finish recording before switching projects')
                if discard_version is not None and bank.version != discard_version:
                    raise ValueError('Project changed since confirmation. Review changes again.')
                if bank.version != bank.saved_version and bank.version != discard_version:
                    raise ValueError('Finish recording and save with K first')
            identity = create_empty(path, rate, getattr(bank, 'project_defaults', None))
            try:
                _load(bank, rate, path, switching=True, discard_version=discard_version)
            except BaseException:
                remove_created(path, identity)
                raise
        else:
            _load(bank, rate, path, switching=True, discard_version=discard_version)


def trash_bank(bank, path):
    """Move a sibling bank out of the picker without overwriting older deletions."""
    path = Path(path)
    with bank.storage_lock:
        current = Path(bank.project)
        if bank.readonly:
            raise ValueError('Read-only project')
        if (path.parent != current.parent or path.suffix != '.zip'
                or path.is_symlink() or not path.is_file()):
            raise ValueError('Select a project file in the current folder')
        if path == current or (current.exists() and path.samefile(current)):
            raise ValueError('Open another project before deleting this one')
        with zipfile.ZipFile(path) as archive:
            archive_slots(archive)
        trash = current.parent / '.trash'
        if trash.is_symlink():
            raise ValueError('Trash folder cannot be a shortcut')
        trash.mkdir(exist_ok=True)
        folder = Path(tempfile.mkdtemp(dir=trash, prefix='bank-'))
        try:
            return path.rename(folder / path.name)
        except OSError:
            folder.rmdir()
            raise
