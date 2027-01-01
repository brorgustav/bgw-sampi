"""Project archive inventory, shared with the dependency-free backup command."""
import json
import zlib

from pad_layout import BANK_SIZES, MAX_SLOTS

# Dense extended patterns can exceed the 16-bit ZIP member comment length.
# Keep the normal JSON bytes unchanged and limit expansion on untrusted imports.
_COMPRESSED = b'Sampi-z1:'
_LIMIT = 512 * 1024


def json_comment(prefix, values):
    raw = prefix + json.dumps(values, separators=(',', ':')).encode()
    if len(raw) <= 65535:
        return raw
    if len(raw) <= _LIMIT:
        packed = _COMPRESSED + zlib.compress(raw, 1)
        if len(packed) <= 65535:
            return packed
    raise ValueError('Project settings exceed the file limit')


def read_comment(raw, prefix):
    if not raw.startswith(_COMPRESSED):
        return raw
    stream = zlib.decompressobj()
    try:
        data = stream.decompress(raw[len(_COMPRESSED):], _LIMIT+1)
    except zlib.error as exc:
        raise ValueError('Damaged project data') from exc
    if len(data) > _LIMIT or not stream.eof or stream.unused_data or not data.startswith(prefix):
        raise ValueError('Invalid compressed project data')
    return data


def name(i):
    return f'pad-{i+1:02}.wav'


def b_name(i):
    return f'pad-{i+1:02}-b.wav'


def archive_slots(archive):
    """Require one contiguous set of pads and exactly the declared optional B files."""
    members = archive.namelist()
    files = set(members)
    count = sum(name(i) in files for i in range(MAX_SLOTS))
    expected = {name(i) for i in range(count)}
    if count not in BANK_SIZES or not expected <= files or len(files) != len(members):
        raise ValueError(f'Expected a full set of pad files {BANK_SIZES}')
    raw = read_comment(archive.getinfo(name(0)).comment, b'Sampi-v2:')
    if raw.startswith(b'Sampi-v2:'):
        try:
            metadata = json.loads(raw.split(b':', 1)[1])
        except (ValueError, RecursionError) as exc:
            raise ValueError('Invalid project metadata') from exc
        if not isinstance(metadata, dict):
            raise ValueError('Invalid project metadata')
        indices = metadata.get('layer_b', [])
        if (not isinstance(indices, list) or len(indices) > count or
                any(type(i) is not int or not 0 <= i < count for i in indices) or
                len(set(indices)) != len(indices)):
            raise ValueError('Invalid Layer B inventory')
        expected.update(b_name(i) for i in indices)
    if files != expected:
        raise ValueError(f'Expected numbered pads {BANK_SIZES} and their declared Layer B files')
    return count


def archive_sounds(archive, *, include_b=True):
    """Validate the full inventory even when auditioning only numbered pads."""
    files = set(archive.namelist())
    for i in range(archive_slots(archive)):
        yield name(i)
        if include_b and b_name(i) in files:
            yield b_name(i)
