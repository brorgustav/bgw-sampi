"""Small, per-user resume hints independent of the bank format."""
import json
from pathlib import Path
import audio_settings as settings


def save_session(bank, path):
    settings.save('last-bank', path)
    if hasattr(bank, 'strip_index'):
        remember(bank, path)


def remember(bank, path):
    from grid_keys import control_items
    state = dict(bank=str(path), slot=bank.control_slot,
                 strip=control_items(bank)[bank.strip_index],
                 page=getattr(getattr(bank, 'panel', None), 'base', None))
    settings.save('last-session', json.dumps(state))


def restore(bank, path, panel):
    from grid_keys import control_items, strip_position
    try:
        state = json.loads(settings.read('last-session', '{}'))
    except (ValueError, OSError):
        return
    if not isinstance(state, dict) or state.get('bank') != str(Path(path).absolute()):
        return
    slot = state.get('slot')
    if type(slot) is int and 0 <= slot < len(bank.lengths):
        bank.select_slot(slot)
    items = control_items(bank)
    bank.strip_index = strip_position(items, state.get('strip'), bank.strip_index)
    if panel and state.get('page') in panel.pages:
        panel.base = panel.page = state['page']


def remember_audio(audio, sides):
    for side in sides:
        if side in audio.identities:
            name = audio.identities[side][0]
            key = 'working-' + side
            try:
                if settings.read(key, '') != name:
                    settings.save(key, name)
            except OSError as error:
                print(f'Could not remember {side}: {error}')
