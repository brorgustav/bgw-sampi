"""Portable single pads and two-layer instruments. The project mix stays local."""
from contextlib import contextmanager
from dataclasses import asdict, fields, replace
import json
import wave
import zipfile

import chord_presets
from preset_files import PresetFiles
import samples
from storage import rescale_ranges
from sound_layers import B_OFFSET, pad_number, pack_balance, unpack_balance


FILES = PresetFiles('slot-presets', '.sampislot')
PAD_FIELDS = {f.name for f in fields(samples.Pad)} - {'chord_setup', 'library_file'}
MAX_SETTINGS = 16384
WAVS = ('sample.wav', 'layer-b.wav')


def layer_b(bank, slot):
    i = pad_number(slot)
    if bank.paired(i):
        return i + B_OFFSET
    if bank.chromatic == slot and not bank.slice_count:
        return bank.layer_slot


def _snapshot(bank, slot):
    if not bank.valid_sound(slot) or not bank.lengths[slot]:
        raise ValueError('Choose a recorded slot')
    if bank.target == slot or bank.pending_take[slot] is not None:
        raise ValueError('Finish recording this pad first')
    _, pcm, pad, level = samples.snapshot(bank, slot)
    chords = bank.chords.settings if slot == bank.primary_sound(bank.control_slot) else (
        pad.chord_setup or bank.chords.project_settings)
    return pcm, pad, level, dict(chords)


def _settings(pad, level, chords):
    settings = asdict(pad)
    del settings['chord_setup']
    source = settings.pop('library_file')
    result = dict(pad=settings, level=level, chords=chord_presets.snapshot(chords))
    if source is not None:
        result['library_file'] = source
    return result


def save(bank, slot, name, *, second=None, replace=False, generation=None):
    """Take both snapshots under one lock, then serialize them off the audio path."""
    with bank.lock:
        if generation is not None and bank.load_generation != generation:
            raise ValueError('Project changed. Reopen Slot presets.')
        if second is not None:
            slot = pad_number(slot)
        if second is not None and (second == slot or layer_b(bank, slot) != second):
            raise ValueError('Layers changed. Choose two pads in Key Mode.')
        slots = (slot,) if second is None else (slot, second)
        rows = [_snapshot(bank, i) for i in slots]
        rate = bank.sample_rate
        capacity = bank.audio.shape[1]
        balance, octave = bank.layer_balance, bank.key_octave
        if second is not None and second >= B_OFFSET:
            balance = bank.pad_balances[slot]
            octave = bank.key_octave if bank.chromatic == slot else 0
    if replace and is_pair(name, capacity) != (second is not None):
        raise ValueError('Save a new name to change the number of layers')
    settings = [_settings(*row[1:]) for row in rows]
    payload = (dict(version=1, **settings[0]) if second is None else
               dict(version=2, layers=settings, octave=octave, **pack_balance(balance)))
    with FILES.writing(name, replace) as out, zipfile.ZipFile(out, 'w') as archive:
        archive.writestr('settings.json', json.dumps(payload, separators=(',', ':')))
        for filename, (pcm, *_) in zip(WAVS, rows):
            with archive.open(filename, 'w') as stream, wave.open(stream, 'wb') as wav:
                wav.setparams((1, 2, rate, len(pcm), 'NONE', ''))
                wav.writeframes(pcm.astype('<i2', copy=False))


@contextmanager
def _archive(name, capacity):
    path = FILES.path(name)
    if not path.is_file() or path.stat().st_size > 96 * capacity + MAX_SETTINGS + 1024:
        raise ValueError('Missing or oversized slot preset')
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if ('settings.json' not in names or len(names) not in (2, 3)
                    or any(i.compress_type != zipfile.ZIP_STORED for i in archive.infolist())
                    or archive.getinfo('settings.json').file_size > MAX_SETTINGS):
                raise ValueError('Invalid slot preset files')
            obj = json.loads(archive.read('settings.json'))
            version = obj.get('version') if isinstance(obj, dict) else None
            if type(version) is not int or version not in (1, 2):
                raise ValueError('Invalid slot preset settings')
            wavs = WAVS[:1] if version == 1 else WAVS
            if (sorted(names) != sorted(('settings.json', *wavs))
                    or any(archive.getinfo(f).file_size > 48 * capacity + 44 for f in wavs)):
                raise ValueError('Invalid or oversized slot preset audio')
            if version == 2 and (not isinstance(obj.get('layers'), list) or len(obj['layers']) != 2
                    or type(obj.get('octave')) is not int or obj['octave'] not in (0, 1)):
                raise ValueError('Invalid layer settings')
            if version == 2:
                obj['balance'] = unpack_balance(obj)
            yield archive, obj
    except (zipfile.BadZipFile, wave.Error, EOFError, TypeError, RecursionError,
            RuntimeError, json.JSONDecodeError) as exc:
        raise ValueError('Damaged slot preset. Pad kept.') from exc


def is_pair(name, capacity):
    """The preset browser needs only the header, never the WAV data."""
    with _archive(name, capacity) as (_, obj):
        return obj['version'] == 2


def _decode(archive, filename, obj, rate, capacity):
    if (not isinstance(obj, dict) or not isinstance(obj.get('pad'), dict)
            or obj['pad'].keys() != PAD_FIELDS or type(obj.get('level')) is not int
            or not 0 <= obj['level'] <= 150):
        raise ValueError('Invalid slot preset settings')
    pad = samples.Pad(**obj['pad'], chord_setup=chord_presets.freeze(obj.get('chords')),
                      library_file=obj.get('library_file'))
    entry = archive.getinfo(filename)
    with archive.open(entry) as stream, wave.open(stream, 'rb') as wav:
        hz, n = wav.getframerate(), wav.getnframes()
        if ((wav.getnchannels(), wav.getsampwidth()) != (1, 2) or not n
                or entry.file_size != 44 + 2*n or pad.trim_start >= n
                or max(pad.trim_end, pad.loop_end) > n):
            raise ValueError('Invalid slot audio or playback range')
        pcm = samples.read_pcm(wav, rate, capacity)
        if hz != rate:
            pad = rescale_ranges(pad, rate, hz, len(pcm))
    return pcm, pad, obj['level']


def read(name, rate, capacity):
    """Keep the original single-pad API. Never silently drop a second layer."""
    with _archive(name, capacity) as (archive, obj):
        if obj['version'] != 1:
            raise ValueError('Choose a second pad for this layer preset')
        return _decode(archive, WAVS[0], obj, rate, capacity)


def read_pair(name, rate, capacity):
    with _archive(name, capacity) as (archive, obj):
        if obj['version'] != 2:
            raise ValueError('Choose a two-layer preset')
        rows = [_decode(archive, f, layer, rate, capacity)
                for f, layer in zip(WAVS, obj['layers'], strict=True)]
        return rows, obj['balance'], obj['octave']


def _validate_targets(bank, slots, generation, version):
    pair = len(slots) == 2 and slots[1] == slots[0] + B_OFFSET
    if pair and not bank.pad_ab:
        raise ValueError('Choose two different pads while per-pad A/B is off')
    # A native pair can be the first B in an old project. Only allocate the
    # new rows once both WAVs have decoded and every destination is still safe.
    existing = slots[:1] if pair and not bank.has_b else slots
    if ((generation is not None and bank.load_generation != generation)
            or (version is not None and bank.version != version)
            or any(not bank.valid_sound(i) for i in existing)):
        raise ValueError('Project changed. Reopen Slot presets.')
    if bank.readonly or bank.recording or any(bank.pending_take[i] is not None for i in existing):
        raise ValueError('Use a writable project and finish recording')
    if any(bank.pads[i].locked for i in existing):
        raise ValueError('Unlock in Shortcuts')
    if len(slots) == 2:
        if slots[0] == slots[1] or slots[0] >= B_OFFSET or (
                slots[1] >= B_OFFSET and slots[1] != slots[0] + B_OFFSET):
            raise ValueError('Choose two different pads')
        if not pair and any(bank.secondary_sound(i) is not None for i in slots):
            raise ValueError('Choose pads without B or load A+B here')
        if not pair and bank.max_voices < 2:
            raise ValueError('Set maximum voices to at least 2')
        if bank.record_button.source is not None or bank.key_mode_holds:
            raise ValueError('Finish recording and release Key Mode')


def copy_both(bank, slot):
    """Copy a native pair without changing the single-sound clipboard or focus."""
    with bank.lock:
        if not 0 <= slot < bank.slot_count or not bank.paired(slot):
            raise ValueError('Load A and B on one pad first')
        rows = []
        for i in bank.sounds(slot):
            data, pad, level, _ = _snapshot(bank, i)
            # Locks protect destinations. Copying a protected sound must
            # still leave the new instrument undoable.
            rows.append((data, replace(pad, locked=False), level))
        bank.pair_clipboard = (slot, rows, bank.pad_balances[slot])
        return f'Copied {slot+1:02} A+B'


def pair_request(bank, slot):
    with bank.lock:
        if bank.pair_clipboard is None:
            raise ValueError('Copy both layers first')
        _validate_targets(bank, (slot, slot+B_OFFSET), None, None)
        return bank.pad_ready(slot), (bank.version, bank.pair_clipboard)


def paste_both(bank, slot, request):
    version, clipboard = request
    with bank.lock:
        if clipboard is not bank.pair_clipboard:
            raise ValueError('Clipboard changed. Paste again.')
        targets = slot, slot+B_OFFSET
        _validate_targets(bank, targets, None, version)
        if bank.loop_pass or bank.loop_review:
            raise ValueError('Finish the loop overdub first')
        _, rows, balance = clipboard
        _install_sounds(bank, targets, rows, 'Paste both')
        bank.pad_balances[slot] = balance
        bank.version += 1
        return f'Pasted {slot+1:02} A+B'


def _install_sounds(bank, slots, rows, label):
    """Caller validated both destinations under the same bank lock."""
    if slots[1] >= B_OFFSET:
        bank.ensure_b()
    bank.remember_layers([samples.snapshot(bank, i) for i in slots], label)
    for i, row in zip(slots, rows, strict=True):
        samples.put(bank, i, *row)
    bank.raw = None


def load(bank, slot, name, *, second=None, generation=None, expected_version=None):
    slots = (slot,) if second is None else (slot, second)
    with bank.lock:
        _validate_targets(bank, slots, generation, expected_version)
        generation = bank.load_generation
        version, rate, capacity = bank.version, bank.sample_rate, bank.audio.shape[1]
    if second is None:
        prepared = read(name, rate, capacity)
    else:
        rows, balance, octave = read_pair(name, rate, capacity)
    with bank.lock:
        _validate_targets(bank, slots, generation, version)
        if second is None:
            samples.edit(bank, slot, 'slot_preset', prepared, expected_version=version)
            bank.select_slot(slot)
            return
        # Both recordings are decoded and both targets still valid. Publish
        # together so an audio callback can never observe half the instrument.
        _install_sounds(bank, slots, rows, 'Layer preset')
        if second >= B_OFFSET:
            # Keep ordinary pads playable as pads. Key Mode stays chromatic.
            bank.pad_balances[slot] = balance
            if bank.chromatic is None:
                bank.select_slot(slot)
            else:
                bank.set_key_layers(slot, second)
                bank.key_octave = octave
        else:
            bank.set_key_layers(slot, second)
            bank.layer_balance, bank.key_octave = balance, octave
        bank.version += 1
