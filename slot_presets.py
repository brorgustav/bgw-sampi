"""Portable slot instruments. The project mix never enters a slot file."""
from dataclasses import asdict, fields
import json
import wave
import zipfile

import chord_presets
from preset_files import PresetFiles
import samples
from storage import rescale_ranges


FILES = PresetFiles('slot-presets', '.sampislot')
PAD_FIELDS = {f.name for f in fields(samples.Pad)} - {'chord_setup'}
MAX_SETTINGS = 16384


def save(bank, slot, name, *, replace=False, generation=None):
    with bank.lock:
        if generation is not None and bank.load_generation != generation:
            raise ValueError('Project changed. Reopen Slot presets.')
        if not 0 <= slot < bank.slot_count or not bank.lengths[slot]:
            raise ValueError('Choose a recorded slot')
        if bank.target == slot or bank.pending_take[slot] is not None:
            raise ValueError('Finish recording this pad first')
        _, pcm, pad, level = samples.snapshot(bank, slot)
        chords = dict(pad.chord_setup or bank.chords.settings)
        rate = bank.sample_rate
    settings = asdict(pad)
    del settings['chord_setup']
    payload = dict(version=1, pad=settings, level=level, chords=chord_presets.snapshot(chords))
    with FILES.writing(name, replace) as out, zipfile.ZipFile(out, 'w') as archive:
        archive.writestr('settings.json', json.dumps(payload, separators=(',', ':')))
        with archive.open('sample.wav', 'w') as stream, wave.open(stream, 'wb') as wav:
            wav.setparams((1, 2, rate, len(pcm), 'NONE', ''))
            wav.writeframes(pcm.astype('<i2', copy=False))


def read(name, rate, capacity):
    """Validate metadata and decode the entire untrimmed WAV before touching a pad."""
    path = FILES.path(name)
    if not path.is_file() or path.stat().st_size > 48 * capacity + MAX_SETTINGS + 1024:
        raise ValueError('Missing or oversized slot preset')
    try:
        with zipfile.ZipFile(path) as archive:
            if (sorted(archive.namelist()) != ['sample.wav', 'settings.json']
                    or any(i.compress_type != zipfile.ZIP_STORED for i in archive.infolist())
                    or archive.getinfo('settings.json').file_size > MAX_SETTINGS):
                raise ValueError('Invalid slot preset files')
            obj = json.loads(archive.read('settings.json'))
            if (not isinstance(obj, dict) or type(obj.get('version')) is not int or obj['version'] != 1
                    or not isinstance(obj.get('pad'), dict) or obj['pad'].keys() != PAD_FIELDS
                    or type(obj.get('level')) is not int or not 0 <= obj['level'] <= 150):
                raise ValueError('Invalid slot preset settings')
            pad = samples.Pad(**obj['pad'], chord_setup=chord_presets.freeze(obj.get('chords')))
            entry = archive.getinfo('sample.wav')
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
    except (zipfile.BadZipFile, wave.Error, EOFError, TypeError, RecursionError,
            RuntimeError, json.JSONDecodeError) as exc:
        raise ValueError('Damaged slot preset. Pad kept.') from exc


def load(bank, slot, name, *, generation=None, expected_version=None):
    with bank.lock:
        if ((generation is not None and bank.load_generation != generation)
                or (expected_version is not None and bank.version != expected_version)
                or not 0 <= slot < bank.slot_count):
            raise ValueError('Project changed. Reopen Slot presets.')
        if bank.readonly or bank.recording or bank.pending_take[slot] is not None:
            raise ValueError('Use a writable project and finish recording')
        if bank.pads[slot].locked:
            raise ValueError('Unlock in Sample settings')
        version, rate, capacity = bank.version, bank.sample_rate, bank.audio.shape[1]
    prepared = read(name, rate, capacity)
    with bank.lock:
        samples.edit(bank, slot, 'slot_preset', prepared, expected_version=version)
        bank.select_slot(slot)
