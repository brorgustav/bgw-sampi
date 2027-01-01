"""Guided setup. Probe devices with temporary streams before staging any settings."""
import curses
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import time
import numpy as np
import calculator
import audio_settings
import hardware
import preferences
from pirate_speaker import output_stream
from sampler_menu import screen, prompt, CANCEL, ENTER, navigation_key

AUDIO = ('audio','input','output','auto_rate','rate','block','in_channels','out_channels',
         'virtual_input','mixed_input','bluetooth_audio','performance','play_only')
LAST = 'tested-audio.json'


def formats(sd, mic, speaker, rate, *, auto_rate=False, in_channels=0, out_channels=0):
    devices = {'output': (speaker, out_channels), 'input': (mic, in_channels)}
    return audio_settings.choose_format(sd, devices, rate, auto_rate=auto_rate,
                                        allow_alternatives=True)


def device(win, choose, devices, direction, current, *, board=None):
    names = {i:d['name'] for i,d in enumerate(devices) if d['max_'+direction+'_channels']}
    if not names:
        raise ValueError(f'No {direction} detected. Check USB power and reconnect.')
    labels = [f'{i}  {name}' for i,name in names.items()]
    title = '1/3  Microphone' if direction == 'input' else '2/3  Speakers or headphones'
    index = audio_settings.saved_device_index(list(names.values()), current)
    hint = 'Saved device offline. Select a replacement or Esc to keep settings.' if (
        current and index is None) else 'Enter selects. Esc cancels setup.'
    if board:
        labels.insert(0, 'Default  ' + audio_settings.PROFILE_NAMES[board])
        index = 0 if index is None else index + 1
    choice = choose(win, title, labels, index or 0, hint)
    if choice is None:
        return None
    if board:
        if choice == 0:
            return ''  # Test the enabled board without pinning its ALSA name.
        choice -= 1
    selected = list(names)[choice]
    if list(names.values()).count(names[selected]) > 1:
        raise ValueError('Two devices share this name. Disconnect one or select a unique port.')
    return selected


def test_streams(win, sd, mic, speaker, fmt, block):
    rate = fmt['rate']
    level = 5
    status = f"{rate} Hz   {fmt['in_channels']} in / {fmt['out_channels']} out   {block} frames"
    row, editing = 0, False
    peak, samples = 0, None

    def capture(data, frames, timing, flags):
        nonlocal peak
        mono = np.frombuffer(data, 'i2')[::fmt['in_channels']]
        if len(mono):
            peak = max(int(mono.max()), -int(mono.min()))
        recording = samples
        if recording is not None:
            recording.append(mono.copy())

    args = dict(samplerate=rate, dtype='int16', blocksize=block, latency='low')
    with output_stream(sd, device=speaker, channels=fmt['out_channels'], **args) as output, \
         sd.RawInputStream(device=mic, channels=fmt['in_channels'], callback=capture, **args) as stream:
        win.timeout(80)
        try:
            while True:
                bars = min(24, round(24*peak/32768))
                meter = 'Input [' + '#'*bars + '.'*(24-bars) + ']' + (' CLIP' if peak >= 32767 else '')
                screen(win, '3/3  Test audio', ['Use devices', 'T Play tone', 'R Record and replay 2s',
                       f'Test level {level}%', 'Back'], row, message=meter + '  ' + status,
                       footer=('EDIT  +/- adjust  → done' if editing else '← back  → OK  +/- move  No audio is saved'))
                key = navigation_key(win.getch())
                if editing and (key in CANCEL or key in ENTER):
                    editing = False
                    continue
                if key in (curses.KEY_UP, curses.KEY_DOWN):
                    if editing:
                        level = min(30,max(1,level+(1 if key == curses.KEY_UP else -1)))
                    else:
                        row = (row+(1 if key == curses.KEY_DOWN else -1)) % 5
                    continue
                if key in ENTER:
                    if row == 3:
                        editing = True
                        continue
                    key = (10, ord('t'), ord('r'), None, 27)[row]
                if key in CANCEL:
                    return False
                if key in (10,13,curses.KEY_ENTER):
                    if not stream.active or not output.active:
                        raise ValueError('Audio stopped. Check the devices and retry.')
                    return True
                if key in (ord('t'),ord('T'),ord('r'),ord('R')):
                    if key in (ord('r'),ord('R')):
                        screen(win, 'Recording two seconds', ['Speak now'], footer='Playback follows')
                        samples = []
                        time.sleep(2)
                        take, samples = samples, None
                        if not take:
                            raise ValueError('No microphone data. Check the input and try again.')
                        wave = np.concatenate(take)[:2*rate]
                    else:
                        t = np.arange(rate//2)/rate
                        wave = 15000*np.sin(2*np.pi*440*t)*np.minimum(1, np.minimum(t, .5-t)*100)
                    pcm = np.repeat((wave*(level/100)).astype('i2'), fmt['out_channels'])
                    output.write(pcm.tobytes())
                    status = 'Select Use devices to keep this setup.'
        finally:
            win.timeout(-1)


def wizard(win, values, choose, *, remember=True):
    audio_settings.prepare_audio()
    import sounddevice as sd
    try:
        return probe(win, values, choose, sd, remember=remember)
    except sd.PortAudioError as error:
        raise ValueError(f'Cannot open audio. Try system audio or a different device. {error}') from error


def probe(win, values, choose, sd, *, remember=True):
    devices = sd.query_devices()
    mic = device(win, choose, devices, 'input', values['input'])
    if mic is None:
        return ''
    board = values['audio'] if values['audio'] in audio_settings.SPEAKER_PROFILES else None
    speaker = device(win, choose, devices, 'output', values['output'], board=board)
    if speaker is None:
        return ''
    board_output = speaker == ''
    if board_output:
        speaker = hardware.speaker_output(devices, board)
    else:
        speaker = audio_settings.output_device(sd, speaker)
    fmt = formats(sd, mic, speaker, values['rate'], auto_rate=values['auto_rate'],
                  in_channels=values['in_channels'],
                  out_channels=2 if board_output else values['out_channels'])
    if not values['auto_rate'] and fmt['rate'] != values['rate'] and choose(win, 'Project rate will change',
            ['Keep existing rate and cancel', f"Use {fmt['rate']} Hz"],
            message='Projects will convert in memory when opened.') != 1:
        return ''
    block = 512 if 'Zero' in hardware.model() else 256
    if not test_streams(win, sd, mic, speaker, fmt, block):
        return 'Cancelled. Settings unchanged.'
    # Store channel preferences, not this device's temporary negotiation result.
    candidate = dict(values, rate=fmt['rate'], input=devices[mic]['name'],
                     output='' if board_output else devices[speaker]['name'],
                     block=block, performance='custom', virtual_input=False, mixed_input=False, bluetooth_audio=False, play_only=False)
    preferences.validate(candidate)
    if remember:
        audio_settings.save(LAST, json.dumps({k:candidate[k] for k in AUDIO}))
    values.update(candidate)
    return 'Mic and output tested. S saves the new settings.'


def first_run(win, values, choose):
    """Stage a small set of common choices. Each step may be skipped."""
    draft = deepcopy(values)
    audio = choose(win, '1 / 4  Audio', ['Test microphone and speakers', 'Keep current audio',
                                         'Microphone', 'Bluetooth audio', 'Application audio', 'Playback only'],
                   message='Connect your devices. You can skip any step.')
    if audio is None:
        return 'Setup cancelled. Settings unchanged.'
    if audio >= 2:
        from config_schema import set_value
        set_value(draft, 'input_mode', ('Microphone', 'Bluetooth + apps', 'Application', 'Disabled')[audio-2])
    if audio == 0:
        result = wizard(win, draft, choose, remember=False)
        if not result or 'cancel' in result.casefold():
            return 'Setup cancelled. Settings unchanged.'
    while True:
        pad = choose(win, '2 / 4  Controller',
                     ['Keep current setup', 'Auto-connect local HIDs', 'Disable local HIDs',
                      'Choose dedicated numpad', 'Choose MIDI input', 'Pair Bluetooth MIDI'],
                     message='Pairing changes Bluetooth immediately. Settings are staged.')
        if pad is None:
            return 'Setup cancelled. Settings unchanged.'
        if pad in (1, 2):
            draft['all_keyboards'] = draft['calculator'] = pad == 1
        elif pad == 3:
            from sampi_config import ensure_features
            if not ensure_features(win, 'hid'):
                continue
            devices = calculator.devices()
            if not devices:
                raise ValueError('No keypad found. Connect it first or keep the current setup.')
            selected = choose(win, 'Choose numpad', devices,
                              message='Choose a dedicated device. Esc cancels setup.')
            if selected is None:
                return 'Setup cancelled. Settings unchanged.'
            path = devices[selected]
            draft['calculator'], draft['keypad_device'] = True, path
            draft['exclusive_numpad'] = False
            if calculator.stable_device(path):
                isolate = choose(win, 'Isolate numpad?', ['Shared input', 'Isolate numpad'],
                                 message='Isolation prevents this device typing in other applications.')
                if isolate is None:
                    return 'Setup cancelled. Settings unchanged.'
                draft['exclusive_numpad'] = isolate == 1
        elif pad == 4:
            route = choose(win, 'MIDI input', ['All MIDI inputs', 'First available', 'Choose a connected port'],
                           message='USB and paired Bluetooth MIDI ports are supported.')
            if route in (None, 3):
                continue
            if route == 2:
                from sampi_config import ensure_features
                if not ensure_features(win, 'midi'):
                    continue
                import mido
                ports = [name for name in mido.get_input_names() if not name.startswith('Midi Through')]
                if not ports:
                    choose(win, 'MIDI input', ['No MIDI input found'], message='Connect a controller and retry.')
                    continue
                selected = choose(win, 'Choose MIDI port', ports)
                if selected is None:
                    continue
                draft['route'], draft['port'] = 'named', ports[selected]
            else:
                draft['route'] = ('all', 'auto')[route]
            continue
        elif pad == 5:
            if choose(win, 'Pair Bluetooth MIDI?', ['Cancel', 'Scan and pair'],
                      message='Pairing persists even if setup is cancelled.') == 1:
                from sampi_config import tools_menu
                tools_menu(win, 'MIDI controller')
            continue
        break
    display = choose(win, '3 / 4  Display', ['Keep current display', 'Terminal', 'CrowPi LCD',
                                              'Pirate Audio screen', 'I2C OLED'],
                     message='Connect the display. Save to check drivers and buses.')
    if display is None:
        return 'Setup cancelled. Settings unchanged.'
    if display:
        draft.update(lcd=display == 2, pirate_audio=display == 3, oled=display == 4)
    from config_schema import input_mode
    summary = ['Input: ' + input_mode(draft),
               'Output: ' + audio_settings.output_label(draft),
               'MIDI: ' + draft['route'],
               'Local HIDs: ' + ('Auto' if draft['all_keyboards'] else
                                 'Configured only' if draft['calculator'] else 'Off'),
               'Display: ' + ('CrowPi LCD' if draft['lcd'] else 'Pirate' if draft['pirate_audio']
                              else 'OLED' if draft['oled'] else 'Terminal')]
    options = summary + ['Preview starter sounds', 'Apply choices', 'Cancel']
    row = len(summary)+1
    while True:
        row = choose(win, '4 / 4  Review', options, row,
                     message='Review choices. Select Apply to stage them or Cancel to discard.')
        if row is None or row == len(summary) + 2:
            return 'Setup cancelled. Settings unchanged.'
        if row == len(summary):
            sounds = ['Pocket Orchestra - hits', 'Tape Cuts - gated breaks',
                      'Slow Glass - textures', 'Install now']
            selected = 3
            while True:
                selected = choose(win, 'Starter sounds', sounds, selected,
                                  message='Writes files now. Files persist if setup is cancelled.')
                if selected is None or selected == 4:
                    break
                if selected == 3:
                    from sampi_config import install_starter_sounds
                    message = install_starter_sounds(win, draft, lambda *a, **k: 1)
                    choose(win, 'Starter sounds', [message], message='Enter returns to setup.')
                    break
            row = len(summary)+1
            continue
        if row == len(summary)+1:
            break
    preferences.validate(draft)
    values.update(draft)
    return 'Setup staged. Press S to save. Storage offers starter sounds.'


def guided(win, values, choose):
    while True:
        action = choose(win, 'Audio setup / close other samplers first',
                        ['Select and test microphone and output', 'Restore last tested devices',
                         'Detect hardware and recommend a performance profile', 'Getting started', 'Guided first setup'],
                        message='Choose a task. Audio tests use the mic. Esc returns without changing settings.')
        if action is None:
            return ''
        try:
            if action == 0:
                return wizard(win, values, choose)
            if action == 1:
                data = json.loads(audio_settings.read(LAST,'{}'))
                if isinstance(data, dict):
                    data.setdefault('bluetooth_audio', False)
                    data.setdefault('mixed_input', False)
                    data.setdefault('auto_rate', False)
                if not isinstance(data, dict) or set(data) != set(AUDIO):
                    return 'No previous audio test. Run the wizard first.'
                preferences.validate({**values, **data})
                values.update(data)
                return 'Last tested settings staged. Press S to save.'
            if action == 4:
                return first_run(win, values, choose)
            if action == 3:
                choose(win, 'Getting started', [
                    '1. Test audio input and output',
                    '2. Connect MIDI or set up a numpad',
                    '3. Choose a display in Hardware',
                    '4. Save settings, then run sampi',
                    '5. Play a pad, R records, H opens help'],
                    message='Each step is optional. Reopen this guide from Audio setup.')
                continue
            model = hardware.model()
            import performance
            recommended = performance.recommended(model)
            hints = [model, f'{len(calculator.devices())} keypad interfaces',
                     'I2C bus available' if Path('/dev/i2c-1').exists() else 'I2C bus unavailable']
            if choose(win, 'Detected hardware', ['Keep current profile', 'Use '+recommended],
                      message=' / '.join(hints)) == 1:
                values['performance'] = recommended
                return 'Profile staged. Press S to save.'
        except (RuntimeError, ValueError, OSError, ImportError, SystemExit) as exc:
            if choose(win, 'Setup could not finish', ['Retry'],
                      message=str(exc) + ' Check the device or try another option.') != 0:
                return 'Setup did not finish. Previous Sampi settings kept.'


def profiles(win, values, choose, *, auto=False):
    action = 0
    while True:
        action = choose(win, 'Configuration profiles', ['Export current settings', 'Import settings'],
                        action, 'Includes device names and paths. Keep the file private.')
        if action is None:
            return ''
        text = '~/Sampi/settings.json'
        while True:
            text = prompt(win, 'Profile JSON file', text)
            if not text:
                break
            result = profile_file(win, values, choose, action, text, auto=auto)
            if result is not None:
                return result


def profile_file(win, values, choose, action, text, *, auto=False):
    path = Path(text).expanduser()
    if path.suffix.lower() != '.json':
        return 'Use a .json filename.'
    if action == 0:
        preferences.validate(values)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x', encoding='utf8') as out:
            path.chmod(0o600)
            json.dump(values, out, indent=2)
        return 'Settings exported. No project audio was included.'
    if not path.is_file() or path.stat().st_size > 1024*1024:
        return 'Choose a settings file under 1 MiB.'
    data = json.loads(path.read_text(encoding='utf8'))
    # Profiles exported before grid shortcuts retain their existing key behavior.
    shortcuts = preferences.SECTIONS['Grid shortcuts']
    if isinstance(data, dict):
        data.setdefault('sample_dir', '')
        data.setdefault('sample_preview', preferences.FIELDS['sample_preview'].default)
        data.setdefault('gate_ms', preferences.FIELDS['gate_ms'].default)
        preferences.bgwxchords.upgrade_timing(data)
        for key in ('chord_sync', 'chord_humanize_timing', *preferences.bgwxchords.BUTTON_OPTIONS):
            data.setdefault(key, preferences.FIELDS[key].default)
        preferences.upgrade_pad_actions(data)
        preferences.upgrade_gamepad(data)
        # Older profiles exported a second binding for each menu key.
        for button in calculator.DEFAULTS:
            data.pop('nav_' + calculator.field(button), None)
        data.pop('joystick_target', None)  # Legacy routing is now always the strip.
        for key in ('joystick_threshold', 'lcd_hold_ms', 'audio_report', 'monitor_default', 'monitor_level'):
            data.setdefault(key, preferences.FIELDS[key].default)
        data.setdefault('pad_layout', '3x3')
        data.setdefault('piano_transposed', False)
        for section in ('Pad state colors', 'Loaded pad colors', 'Settings strip', 'Gamepad'):
            for key, field in preferences.SECTIONS[section].items():
                data.setdefault(key, field.default)
        data.setdefault('joystick', False)
        data.setdefault('button_matrix', False)
        data.setdefault('mixed_input', False)
        for key, field in preferences.FIELDS.items():
            if key.startswith('keypad_hid_') or key in ('all_keyboards', 'isolate_mapped_keys'):
                data.setdefault(key, field.default)
    if isinstance(data, dict) and set(data) == set(preferences.FIELDS) - set(shortcuts):
        data.update({key: field.default for key, field in shortcuts.items()})
    if not isinstance(data, dict) or set(data) != set(preferences.FIELDS):
        return 'Profile fields do not match this build.'
    preferences.validate(data)
    title = 'Import and save these settings?' if auto else 'Stage settings from this trusted file?'
    hint = ('Use trusted files only. Replaces keypad isolation and project paths.' if auto else
            'Check keypad isolation and project paths before saving.')
    if choose(win, title, ['Cancel','Import'], message=hint) == 1:
        if auto and data == values:
            return 'Settings already match.'
        values.update(data)
        return 'Imported.' if auto else 'Imported. Review changes before saving.'
    return None
