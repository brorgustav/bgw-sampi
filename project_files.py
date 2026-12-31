"""Project archive inventory, shared with the dependency-free backup command."""
import json

from pad_layout import BANK_SIZES, MAX_SLOTS


def name(i):
    return f'pad-{i+1:02}.wav'


def b_name(i):
    return f'pad-{i+1:02}-b.wav'


def archive_slots(archive):
    """Keep 16/19 logical slots. Require exactly the declared optional B files."""
    members = archive.namelist()
    files = set(members)
    count = sum(name(i) in files for i in range(MAX_SLOTS))
    expected = {name(i) for i in range(count)}
    if count not in BANK_SIZES or not expected <= files or len(files) != len(members):
        raise ValueError('Expected 16 or 19 pad files')
    raw = archive.getinfo(name(0)).comment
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
        raise ValueError('Expected 16 or 19 pads and their declared Layer B files')
    return count


def archive_sounds(archive, *, include_b=True):
    """Validate the full inventory even when auditioning only numbered pads."""
    files = set(archive.namelist())
    for i in range(archive_slots(archive)):
        yield name(i)
        if include_b and b_name(i) in files:
            yield b_name(i)
