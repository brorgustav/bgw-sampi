"""SSH-friendly settings for the current Sampi user."""
import argparse
import curses
import os
from pathlib import Path
import subprocess
import sys

import audio_settings
import audio_status
import hardware_setup as support
from ui_errors import ERRORS, explain
import config_schema as schema
from copy import deepcopy
import calculator
import sound_layers
import pad_layout
import preferences as prefs
from sequence_controls import STEP_HELP
from sampler_menu import menu_key, navigation_key, prompt, screen, ENTER, CANCEL, NAV, navigate, columns


ROOT = Path(__file__).resolve().parent
TOOLS = {
    'Test joystick (close sampler first)': ('joystick.py', '--test'),
    'Calibrate joystick (close sampler first)': ('joystick.py', '--calibrate'),
    'Reset joystick calibration (close sampler first)': ('joystick.py', '--reset'),
    'Test 4x4 buttons (close sampler first)': ('button_matrix.py',),
    'Calibrate 4x4 buttons (close sampler first)': ('button_matrix.py', '--calibrate'),
    'Run benchmark': ('performance.py',),
    'Reverb benchmark': ('performance.py', '--reverb-test'),
    'System diagnostics': ('doctor.py',),
    'Open sampler for pad settings, FX and MIDI Learn': ('sampler.py', '--tui'),
    'List audio and MIDI devices': ('sampler.py', '--list'),
    'Phone or tablet': ('bluetooth_audio.py', 'pair'),
    'Receiver status': ('bluetooth_audio.py', 'status'),
    'Set up receiver': ('bluetooth_audio.py', 'setup'),
    'Bluetooth status': ('ble_midi.py', 'status'),
    'MIDI controller': ('ble_midi.py', 'scan'),
    'Advertise MIDI': ('ble_midi.py', 'advertise'),
    'Measure latency (plays a short pulse)': ('sampler.py', '--latency'),
    'Optimize buffer (saves best result)': ('sampler.py', '--optimize'),
    'Install RGB matrix helper (sudo)': ('bash', 'install-rgb.sh'),
    'Test RGB matrix (close sampler first)': ('rgb_matrix.py',),
    'Test CrowPi2 LCD (close sampler first)': ('lcd_test.py',),
    'Startup mode': ('bash', 'enable-startup.sh'),
}
HINTS = {
    'monitor_default': 'Use headphones to avoid feedback. Live also monitors when idle.',
    'monitor_level': 'Startup listening level only. Does not change recording gain.',
    'monitoring': 'Session only. Use headphones. Live also monitors when idle.',

    'nav_enabled': 'Isolated pads. Hold the Shift key for the menu or use a chord.',
    'nav_hold': 'Use a non-playing key. Hold and press Enter for panic.',
    'nav_double': 'Double tap opens the menu. Single tap waits 280 ms.',
    'nav_timeout': 'Return to pads after inactivity outside dialogs. Zero disables.',
    'alsa_link': 'Use the active playback mixer after restart. Software fallback if unavailable.',
    'alsa_start': 'Apply one shared percentage to the selected output when Sampi starts.',
    'alsa_volume': 'Fixed startup level. With Remember on, used until a last level is saved.',
    'alsa_remember': 'Reuse the hardware level from normal exit across all outputs. Requires Apply.',
    'alsa_mixer': 'Blank detects a playback mixer. Enter a control name only to override.',
    'volume': 'Master playback level. Saving applies volume immediately.',
    'block': 'Smaller buffers reduce delay. Increase if you hear dropouts.',
    'gain': '100% leaves the microphone level unchanged. Reduce if it clips.',
    'normalize': 'Automatically adjust the peak volume of finished takes.',
    'sync': 'Align loops to the first loop or the tapped tempo.',
    'chromatic': 'Choose a starting Key Mode slot from 1 to 37. Use 0 for normal pads.',
    'voices': 'Maximum simultaneous Key Mode notes. Lower to reduce CPU use.',
    'calculator': 'J toggles terminal numpad shortcuts. Auto-connected hardware stays active.',
    'performance': 'Custom uses saved buffer, voices and FPS. Auto chooses economy on Zero.',
    'keypad_device': 'Optional. Choose a specific keypad to override automatic isolation.',
    'keyboard_maps': 'Choose actions and press keys in order, or change one USB or Bluetooth key.',
    'exclusive_numpad': 'Only for a separate pad. Blocks all typing from that device.',
    'audio': 'Choose Auto, system, HDMI, USB, I2S, Pirate Audio or Adafruit Speaker Bonnet.',
    'bluetooth_audio': 'Record paired Bluetooth playback via Sampi-Input. Includes app audio.',
    'virtual_input': 'Use Sampi-Input for apps. Press O in the grid to route.',
    'input': 'Enter selects hardware. D clears the override.',
    'output': 'Enter selects hardware. D clears the override.',
    'auto_rate': 'Try 48 and 44.1 kHz first, then other shared rates from 8 to 192 kHz.',
    'in_channels': 'Auto tries mono first. Stereo devices record the left channel.',
    'out_channels': 'Auto tries stereo first, then mono. Pirate and Adafruit use a stereo bus.',
    'rate': 'Projects convert to this rate in memory when opened.',
    'preroll_ms': 'Keep 0–250 ms before record. Raw recording bypasses this.',
    'trigger_db': 'Arm until input reaches this level. Try -30 dBFS. 0 starts immediately.',
    'trim_db': 'Higher values cut louder edges. 0 disables trimming and silence stop. Raw bypasses both.',
    'silence_ms': 'After the first sound, finish when input stays below Trim for this long. Try 750 ms. 0 disables. Timed takes and resampling ignore it.',
    'raw': 'Skip automatic trim, pre-roll and fades.',
    'device_maps': 'Off uses global notes and CCs on all inputs. On enables profile maps and filters. Disabled ports stay off.',
    'cc_mode': 'Toggle once per press, or follow value (2-127 on, 0-1 off). CC64 stays a pedal.',
    'route': 'Default follows launch mode. BLE alone selects Bluetooth only.',
    'port': 'Choose named mode to use this input.',
    'usb_filter': 'USB mode only. Blank includes all USB keyboards.',
    'ble': 'Blank disables the BLE filter. Can be combined with USB.',
    'auto_controllers': 'Retry trusted MIDI devices, numpads and gamepads every 45 seconds. Explicit routes take priority.',
    'gamepad': 'Auto follows local HIDs. On accepts gamepads even with keyboard discovery off.',
    'gamepad_layout': 'Match the SN30 Pro power-on combination if Auto gets the letters wrong. T tests one press.',
    'gamepad_stick': 'Use the left stick for the same actions as the D-pad. Disable if it drifts.',
    'gamepad_threshold': 'Higher values need more travel. Applies to analog stick and trigger presses.',
    'all_keyboards': 'Follow local USB and Bluetooth HID keys, even after unplugging. SSH uses normal terminal controls.',
    'isolate_mapped_keys': 'Hide mapped keys on shared keyboards. Requires writable /dev/uinput. Other keys pass through.',
    'bluetooth_adapter': 'Auto uses the system default. Pick a radio by address to use it for pairing and reconnects.',
    'bluetooth_enabled': 'Off blocks all Bluetooth radios on this Pi, including keyboards. USB and Wi-Fi stay on.',
    'reconnect': 'Optional Bluetooth address. Clear to disable.',
    'power_mode': 'Read Linux system batteries and INA sensors. No I2C probing. Requires a sensor driver.',
    'battery_low': 'Show LOW at this percentage or below. No automatic shutdown.',
    'footswitch': 'Momentary switch. BCM GPIO number, 0 disables. Check unused pins before enabling.',
    'layer_a_pin': 'Tap for A. Hold with a Key Mode note to tune A. Press A+B together to link edits. Use an unused BCM pin or 0 to disable.',
    'layer_b_pin': 'Tap for B. Hold with a pad to hear B or a Key Mode note to tune B. Press A+B to link edits. Use an unused BCM pin or 0 to disable.',
    'foot_action': 'Record arms a pad. Hold to record pad writes directly to the current pad until release.',
    'encoder_press': 'Click to switch browse/adjust or accept a choice. Hold 0.6 s for menu or Back.',
    'gpio': 'Verified free BCM numbers only. Clear to disable.',
    'rgb': 'Save to check the GPIO 12 RGB helper and its service.',
    'pad_layout': 'Columns x rows or Piano. Piano shows every pad on one page.',
    'pad_slots': 'Auto gives grids 16 pads and Piano 19. More slots expand the keyboard wizard too. Reopen the project to reduce the size. Saved pads stay available.',
    'piano_transposed': 'Off keeps the Piano labels and highlights at their original notes. On shows pad and Korg transposition. Sound and MIDI stay the same.',
    'piano_start': 'First local Piano key. Auto follows the Key Mode root. A3 is three steps below C4. Korg chords follow the upper row. MIDI notes stay unchanged.',
    'rgb_brightness': '0 dark, 20 maximum (same as the standalone RGB test).',
    'rgb_zigzag': 'Enable if alternate rows run backwards.',
    'led_output': 'Choose only a controller LED port. A synth may sound notes. Off disables all pad feedback.',
    'led_base': '-1 follows the first pad note, or starts at CC0. Higher pads use consecutive numbers.',
    'led_message': 'Choose Note velocities or CC values to match your controller. Value 0 switches a light off.',
    'clock_output': 'Send Start, 24 ticks per beat and Stop with the internal sequencer. Blank disables.',
    'bank_program': 'Programs 0-127 select sorted projects or files prefixed 001-128. Save edits first.',
    'bend_range': 'Pitch wheel range for Key Mode and unsynced MIDI pads. 0 disables.',
    'pedal_action': 'Use the mapped Record CC (default 64) to record, sustain notes, or do nothing.',
    'knob_pickup': 'Wait for an absolute MIDI knob to reach the current value before adjusting it.',
    'auto_buffer': 'Raise the buffer on next launch after repeated gaps or late callbacks. Manual --block wins.',
    'dropout_report': 'Save a diagnostic report on input or output loss. Keeps the latest 8. No audio.',
    'audio_report': 'Save audio statistics after 30 minutes or on earlier exit.',
    'terminal_size': 'Fixed columns x rows for Sampi only. Ctrl+L on the main screen toggles fit.',
    'terminal_columns': 'Width in character cells.',
    'terminal_rows': 'Height in terminal lines.',
    'startup_view': 'Startup opens recovery and device checks on the terminal, desktop or standalone display.',
    'first_screen': 'Choose the active and startup page. Order 0 hides a page.',
    'auto_screen': 'Follow recording, playback and edits unless the page is locked.',
    'lock_screen': 'Keep the chosen screen during recording, trim and playback.',
    'screen_theme': 'Shared accent for Studio, desktop and the Pirate color display. Pad colors and warnings stay independent.',
    'screen_font': 'Large makes the Pirate LCD, OLED and desktop easier to read. Compact restores the original size. SSH uses your terminal font.',
    'screen_light': 'Pirate uses software dimming. OLED uses contrast. Sleep turns off the backlight.',
    'double_ms': 'Single taps wait this long for a second tap. Set a double action to Off for faster response.',
    'hold_ms': 'B opens the handheld menu. Inside it, A backs out, B confirms and X/Y move.',
    'lcd_view': 'Matrix shows the pad grid. Text is a two-line home screen. Use Next page to return to the grid.',
    'rgb_mode': 'Shared by RGB LEDs and LCD matrix view, even without the LED board.',
    'lcd_hold_ms': 'Hold button 16 for this long to open the LCD menu.',
    'joystick_threshold': 'Higher requires more travel on either axis. Range 50-95%.',
    'joystick': 'Control strip only. Left/right browse, up/down adjust.',
    'button_matrix': 'Save to check and install SPI support. Reboot if needed. Test with sampi-buttons-test.',
    'pirate_buttons': 'Enable the Pirate LCD under External hardware. Standard uses GPIO 24 for Y, legacy uses GPIO 20.',
    'pirate_audio': 'Save to set up the LCD and SPI0. GPIO 9 replaces SPI readback.',
    'oled': 'Save to set up the SSD1306 driver and I2C.',
    'lcd': 'Save to set up the LCD driver and I2C.',
    'gate_ms': 'New recordings at or above this length use Gate. Zero keeps the current mode.',
    'raw': 'Keep the recording without automatic trimming or fades.',
    'pad_ab': 'Off keeps one sound per pad. Hold Key Mode to pair two pads. On restores saved A/B sounds and edit buttons after restarting Sampi.',
    'confirm_paste': 'Ask before replacing a pad with Paste or using Duplicate. Pad locks always apply.',
    'sample_dir': 'Folder for individual WAVs. Blank uses ~/Sampi/Samples. Created on first save.',
    'mix_dir': 'Full output WAVs. Blank uses ~/Sampi/Performances. Changes apply to the next mix recording.',
    'project': 'Project ZIP path. Blank uses the normal launch path.',
    'play_only': 'Requires a saved project. Microphone stays closed.',
    'autosave': 'Saves completed project edits automatically. Off by default.',
    'sample_autosave': 'Save each finished audio take as a WAV in Recordings. Independent of project autosave.',
    'sample_preview': 'Preview a highlighted WAV for up to two seconds. Each preview stops pads, loops and sequencer playback. Turn off to preview manually.',
}


def next_key(win):
    # The TUI polls controllers on a short timeout. Keep polling without
    # rebuilding the whole settings screen on every idle tick.
    while True:
        key = win.getch()
        if key != -1:
            return key


def settings_key(win):
    """Keep number shortcuts and editing commands in Settings. C and Fn play live."""
    from pad_navigation import PollingWindow, terminal_button
    controls = getattr(win, 'performance', None) if isinstance(win, PollingWindow) else None
    while True:
        key = next_key(win)
        if not controls or not controls.menu_keyboard(terminal_button(key), settings=True):
            return key


def help_page(win, title, text):
    import textwrap
    rows = textwrap.wrap(text, max(10, win.getmaxyx()[1]-4))
    choose(win, title, rows, message='Esc back')


def inactive(key, values):
    if key == 'bluetooth_audio' and not values['bluetooth_enabled']:
        return 'Enable Bluetooth power to receive phone audio.'
    if key == 'silence_ms' and not values['trim_db']:
        return 'Set a negative Trim dBFS threshold first.'
    if key in ('preroll_ms','trim_db','silence_ms') and values['raw']:
        return 'Raw recording bypasses this setting.'
    if key in ('input','gain','trigger_db','silence_ms','in_channels') and values['play_only']:
        return 'Playback only disables the mic.'
    if key == 'rgb_mode' and (values['lcd'] or values['oled'] or values['pirate_audio']):
        return ''
    if key.startswith('rgb_') and not values['rgb']:
        return 'Enable the RGB matrix to use this setting.'
    if key in ('voices','block','tui_fps','lcd_fps','rgb_fps') and values['performance'] != 'custom':
        return 'The performance profile overrides this. Choose Custom to use it.'
    if key in ('nav_hold','nav_double') and not values['nav_enabled']:
        return 'Enable Hold for menu to use this shortcut.'
    if key == 'exclusive_numpad' and not calculator.stable_device(values['keypad_device']):
        return 'Choose a dedicated keypad with a stable ID before isolating it.'
    return ''


def conflicts(v):
    if v['rgb'] and '12' in v['gpio'].replace(' ', '').split(','):
        return 'GPIO 12 is used by the RGB matrix.'
    if v['play_only'] and v['autosave']:
        return 'Playback only conflicts with autosave.'
    if v['lcd'] and {'2','3'}.intersection(v['gpio'].replace(' ', '').split(',')):
        return 'LCD needs pins 2 and 3. Change the GPIO buttons.'
    if (v['virtual_input'] or v['bluetooth_audio']) and v['play_only']:
        return 'Turn off playback only to record app audio.'
    return ''


def review(win, original, values, pending):
    if not pending:
        return 'No pending changes.'
    labels = []
    for key in pending:
        before, after = original.get(key), values[key]
        if key == 'midi_devices':
            labels.extend('MIDI profile  ' + name for name in sorted(set(before or {}) | set(after))
                          if (before or {}).get(name) != after.get(name))
        elif key == 'keyboard_maps':
            from keyboard_maps import Keyboard
            for identity in sorted(before.keys() | after.keys()):
                if before.get(identity) != after.get(identity):
                    board = Keyboard(identity, (after.get(identity) or before[identity])['name'])
                    labels.append('Keyboard  ' + board.label + ' ' + board.name)
        elif key == 'extra_pads':
            old = {p['path']: p for p in before or []}
            new = {p['path']: p for p in after}
            for path in sorted(old.keys() | new.keys()):
                if old.get(path) != new.get(path):
                    state = 'Added' if path not in old else 'Removed' if path not in new else 'Edited'
                    labels.append(state + ' numpad  ' + path)
        else:
            field = schema.FIELDS[key]
            labels.append(f'{field.title}   {display(field.label(before))} -> {display(field.label(after))}')
    choose(win, 'Pending changes', labels, message='Saved -> new   |   Return to the main menu to save.')
    return ''


def find_setting(win, values, original, running, on_change=None, *, tree=None):
    query = ''
    while True:
        query = prompt(win, 'Find a setting', query, hint='Try volume, trim, Bluetooth, MIDI or LCD')
        if not query:
            return None
        matches = []
        words = query.casefold().split()
        for category, pages in schema.leaf_groups(tree or schema.MENU):
            for page in pages:
                name = category + ' > ' + page.title
                if page.action in schema.SESSION_ACTIONS or page.action in ('Audio status', 'System overview', 'Reset USB audio', 'Speaker setup', 'New project', 'Reboot Pi', 'Wi-Fi', 'Restart Sampi', 'Update Sampi'):
                    hint = schema.SESSION_ACTIONS.get(page.action, ('', ''))[1]
                    if page.action == 'System overview':
                        hint = 'Connections and version'
                    if page.action == 'Restart Sampi':
                        hint = 'clean up cleanup reset USB audio headless service'
                    if page.action == 'Wi-Fi':
                        hint = 'wifi wireless NetworkManager saved and new networks'
                    if page.action == 'Update Sampi':
                        hint = 'Check for Sampi updates sampi-update current dev development'
                    if all(word in (name + ' ' + hint).casefold() for word in words):
                        matches.append((category, page, None, 'Go to ' + name))
                for key in page.keys:
                    if key == 'monitoring' and not running:
                        continue
                    field = schema.FIELDS[key]
                    label = field.title
                    text = f'{label} {key} {name} {HINTS.get(key, "")}'.casefold()
                    if all(word in text for word in words):
                        matches.append((category, page, key, label + ' / ' + name))
        # A full label such as Pirate buttons can also match every item
        # under Buttons and GPIO > Pirate mappings. Prefer the setting itself.
        exact = [hit for hit in matches if hit[2] and
                 schema.FIELDS[hit[2]].title.casefold() == ' '.join(words)]
        matches = exact or matches
        if not matches:
            choose(win, 'Search results', ['No matching settings'])
            continue
        # Find the action before its optional shortcut ordering field.
        matches.sort(key=lambda hit: (not all(word in hit[3].casefold() for word in words),
                                      (hit[2] or '').startswith('quick_')))
        pick, message = 0, ''
        while True:
            pick = choose(win, 'Search results', [m[3] for m in matches], pick, message)
            if pick is None:
                break
            category, page, key, _ = matches[pick]
            if key is None:
                # A search result can locate a command, never run it.
                return category, page
            if not schema.visible(key, values):
                message = inactive(key, values) or 'Unavailable with current settings.'
                continue
            message = ''
            result = edit(win, 'SAMPI CONFIG > '+category, values, key, original, running, page, on_change)
            if result:
                return result


def install_starter_sounds(win, values, choose):
    """Install the optional bundled kits without replacing user files."""
    if choose(win, 'Install starter sounds?', ['Cancel', 'Install'],
              message='Adds separate projects and WAVs. Existing files are kept.') != 1:
        return 'Starter sounds not installed.'
    from sampler import startup_bank
    from starter_kit import KITS, install
    import samples
    project = Path(values['project']).expanduser() if values['project'] else startup_bank()
    library = Path(values['sample_dir'] or samples.DEFAULT_LIBRARY).expanduser()
    created = count = 0
    for kit in KITS:
        _, added, wavs = install(project.parent, library, values['rate'], kit)
        created += added
        count += wavs
    return f'Added {created} projects and {count} WAVs. Existing files kept.'


def audio_overview(values, runtime=None):
    """Format the current audio route without opening or probing a stream."""
    if runtime is None:
        import speaker_boot
        board_output = audio_settings.uses_speaker(values['audio'], values['output'])
        issue = speaker_boot.diagnose(values['audio']) if board_output else None
        return [*([issue.message] if issue else []), *audio_status.previous(), 'Next launch',
                f"Input mode: {schema.input_label(values)}",
                f"Input: {values.get('input') or 'Auto'}",
                f"{audio_settings.PRIORITY_LABEL}: {values['audio']}",
                f"Output: {audio_settings.output_label(values)}",
                'Master volume: ' + ('Device if available' if values.get('alsa_link') else 'Software'),
                f"Rate: {'Auto at startup' if values['auto_rate'] else str(values['rate']) + ' Hz'}",
                f"Mic channels: {audio_settings.CHANNEL_NAMES[values['in_channels']]}",
                "Output channels: " + ("Stereo (I2S)" if board_output
                                       else audio_settings.CHANNEL_NAMES[values['out_channels']]),
                f"Monitoring at startup: {values['monitor_default']}",
                'Open this page in Sampi for live status.']
    bank, monitor = runtime.bank, runtime.glitches
    inputs = getattr(bank, 'inputs', None)
    streams = getattr(monitor, 'streams', (None, None))
    stats = getattr(monitor, 'stats', ())
    def latency(index):
        stream = streams[index]
        if index == 0 and getattr(inputs, 'mode', '') in ('Apps', 'Bluetooth'):
            return 'App capture (unavailable)'
        if stream is None:
            return 'Off / unavailable'
        return f'{stream.latency * 1000:.1f} ms'
    rows = [*audio_status.route(bank, monitor),
            f'Input latency: {latency(0)}', f'Output latency: {latency(1)}',
            f"Monitoring: {getattr(inputs, 'monitor_label', 'Off')}"]
    if len(stats) >= 2:
        rows.append(f'Input overflows: {stats[0].counts[0]}')
        rows.append(f'Output underflows: {stats[1].counts[2]}')
    rows.append('Press W on the grid for the full warning report.')
    return rows


def system_overview(values, runtime=None):
    """Describe configured devices, adding live connection state when available."""
    project = (getattr(runtime.bank, 'project', None) if runtime else None) or values.get('project') or 'Last used / default'
    project = str(project)
    rows = [f"Project: {Path(project).name if project != 'Last used / default' else project}",
            f"Input: {schema.input_label(values)} / {values.get('input') or 'Auto'}",
            f"Output: {audio_settings.output_label(values)} / {values['audio']}",
            f"MIDI: {values.get('route', 'default')}",
            f"Local HIDs: {'Auto' if values.get('all_keyboards') else 'Configured only' if values['calculator'] else 'Off'}",
            'Display: ' + (', '.join(name for key, name in
                (('lcd', 'LCD'), ('pirate_audio', 'Pirate'), ('oled', 'OLED'), ('rgb', 'RGB'))
                if values.get(key)) or 'Terminal')]
    if runtime:
        from plug_detect import connections
        rows.extend(connections(runtime.bank, runtime.glitches))
        rows.append('Sync loops: ' + ('On' if runtime.bank.sync else 'Off'))
        rows.extend('Launch override: ' + flag for flag in getattr(runtime.bank, 'launch_flags', ()))
        clock = getattr(runtime.bank, 'clock_out', None)
        if clock:
            rows.append(f'MIDI clock: {clock.target} / {clock.status}')
        lights = getattr(runtime.bank, 'pad_lights', None)
        if lights:
            rows.append(f'Pad lights: {lights.target} / {lights.status}')
        from version import VERSION
        rows.extend((f"Engine: {runtime.bank.sample_rate} Hz", f"Sampi {VERSION}"))
    else:
        import launch_flags
        rows.append('Saved loop sync: ' + ('On' if values['sync'] else 'Off'))
        rows.extend('sampi.env override: ' + flag for flag in launch_flags.service_flags())
        rows.append('Connections: open Sampi for live status')
    return rows


def choose(win, title, labels, index=0, message='', *, keep_on_back=False, checklist=False):
    """Only a setting picker may accept a changed value on Back."""
    initial = index
    footer = '←→ keep  +/- move  Q cancel  Enter/Esc keep' if keep_on_back else None
    if checklist:
        footer = '← back  → OK  +/- move  Space toggle  Enter select'
    while True:
        hint = message(index) if callable(message) else message
        key = menu_key(win, title, labels, index, hint or labels[index], read=next_key, footer=footer)
        if checklist and key == ord(' ') and labels[index].startswith('['):
            return index
        if key in (27, curses.KEY_LEFT):
            return index if keep_on_back and index != initial else None
        if key in CANCEL:
            return None
        if key in ENTER:
            return index
        if key in NAV:
            index = navigate(win, key, index, len(labels))


def adjust_number(win, field, value):
    """Four directions suffice even without number keys or an Enter key."""
    low, high = field.limits
    old = value
    while True:
        screen(win, 'EDIT · ' + field.title, [str(value)], message=f'{low} to {high}',
               footer='←→ keep  +/- adjust  Q cancel  Enter type')
        key = navigation_key(next_key(win), horizontal=False)
        if key in (curses.KEY_LEFT, curses.KEY_RIGHT, 27):
            return value
        if key in CANCEL:
            return old
        if key in ENTER:
            entered = prompt(win, field.title, value, f'{low} to {high}', keep_on_back=True)
            return value if entered is None else int(entered)
        if key in (curses.KEY_UP, curses.KEY_DOWN):
            value = min(high, max(low, value + (1 if key == curses.KEY_UP else -1)))
        elif key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
            value = min(high, max(low, value + (10 if key == curses.KEY_PPAGE else -10)))
        elif key in (curses.KEY_HOME, curses.KEY_END):
            value = low if key == curses.KEY_HOME else high


def device_names(key):
    if key == 'bluetooth_adapter':
        import bluetooth_adapter as bt
        return list(bt.adapters(bt.inventory()))
    if key == 'keypad_device':
        return calculator.devices()
    if key == 'led_output':
        import mido
        from midi_feedback import destinations
        return destinations(mido)
    if key == 'clock_output':
        import mido
        return ['Virtual: Sampi Clock', *[v for v in mido.get_output_names() if not v.startswith('Midi Through')]]
    if key == 'port':
        import mido
        return [v for v in mido.get_input_names() if not v.startswith('Midi Through')]
    audio_settings.prepare_audio()
    import sounddevice as sd
    return [d['name'] for d in sd.query_devices() if d[f'max_{key}_channels']]


def display(value):
    if type(value) is bool:
        return 'On' if value else 'Off'
    return str(value) if value != '' else '(default)'


BASIC = {
    'Sound and devices': ('audio','input','virtual_input','bluetooth_audio','output','volume'),
    'Recording and playback': ('gain','seconds','normalize','trigger_db','trim_db','silence_ms','project','autosave','play_only'),
    'Pi hardware': ('rgb','rgb_mode','rgb_brightness','lcd','button_matrix','gpio'),
    'Performance': ('performance','voices'),
}


def exit_choice(win):
    decision = choose(win, 'Unsaved changes', ['Cancel', 'Save and exit', 'Discard and exit'])
    return {1: 'save_exit', 2: 'discard'}.get(decision)


def shared_shortcut(win, values, code, on_change):
    """G and L work from any physical key group, even for a key in another group."""
    import keyboard_setup
    import keypad_config
    try:
        if code in (ord('g'), ord('G')):
            if ensure_features(win, 'hid'):
                return keypad_config.learn_navigation(win, values, choose, on_change=on_change)
            return ''
        if (values['all_keyboards'] or values['keypad_device']) and not ensure_features(win, 'hid'):
            return ''
        key = keypad_config.capture(win, values, 'Learn shared key')
        if key is not None:
            action = keyboard_setup.choose_shared(win, values, key, choose)
            if action is not None:
                schema.set_value(values, calculator.field(key), action)
                return on_change() if on_change else f'{calculator.key_name(key)} / {action}. Press S to save.'
    except (ValueError, ImportError, OSError) as exc:
        return explain(exc)
    return ''


def calculator_menu(win, values, original, running, focus, on_change=None, *, group=None):
    import keypad_config
    pages = group.children if group else schema.CALCULATOR
    manual = group and group.title == 'Performance keys'
    title = (calculator.MENU_TITLE + ' > ' + group.title if group else
             'MIDI & Controllers > ' + calculator.MENU_TITLE)
    row = next((i for i,p in enumerate(pages) if focus in p.all_keys), 0)
    message = ''
    while True:
        if not focus:
            changes = schema.pending(original, values)
            labels = []
            for page in pages:
                keys = page.all_keys
                if page.title in ('Input options', 'Devices and pairing'):
                    keys += ('extra_pads',)
                labels.append(('* ' if schema.dirty(keys, changes) else '') + page.title)
            code = menu_key(win, title, labels, row,
                   message or schema.HID_HELP.get(
                                   pages[row].action or pages[row].title, 'USB and Bluetooth keyboards, numpads and key mappings.'),
                   footer=('G navigation  L learn  ' if manual else '← back  → open  +/- move  ') +
                           ('Auto-save  Q done' if on_change else
                           'S save  Q exit'), read=next_key)
            message = ''
            if code == 27:
                return
            if manual and code in (ord('g'), ord('G'), ord('l'), ord('L')):
                message = shared_shortcut(win, values, code, on_change)
                continue
            if code in (ord('s'), ord('S')):
                return 'save'
            if code in (ord('q'), ord('Q')):
                return exit_choice(win) if changes else 'exit'
            if code in NAV:
                row = navigate(win, code, row, len(labels))
                continue
            if code not in ENTER:
                continue
        page = pages[row]
        if page.children:
            result = calculator_menu(win, values, original, running, focus, on_change, group=page)
            focus = None
            if result:
                return result
            continue
        if page.action in ('Map keyboard', 'Saved keyboards', 'Check a key'):
            import keyboard_setup
            focus = None
            try:
                saved = page.action == 'Saved keyboards'
                if saved or ensure_features(win, 'hid'):
                    message = keyboard_setup.terminal(win, values, choose, on_change, saved=saved,
                                                      check=page.action == 'Check a key')
            except (ValueError, OSError, ImportError) as exc:
                message = explain(exc)
            continue
        if page.action in ('Learn by action', 'Learn all sample slots'):
            try:
                if (values['all_keyboards'] or values['keypad_device']) and not ensure_features(win, 'hid'):
                    continue
                if page.action == 'Learn all sample slots':
                    message = keypad_config.learn_slots(win, values, choose, on_change)
                else:
                    result = keypad_config.learn_by_action(win, values, choose, on_change)
                    if result:
                        return result
            except (ValueError, OSError, ImportError) as exc:
                message = explain(exc)
            continue
        if page.action == 'Remove duplicates':
            message = keypad_config.remove_duplicates(win, values, choose, on_change)
            continue
        if page.action in ('Save keymap', 'Saved keymaps'):
            try:
                message = keypad_config.keymaps(win, page.action, values, choose, on_change)
            except (ValueError, RuntimeError, OSError) as exc:
                message = explain(exc)
            focus = None
            continue
        if page.action:
            if running:
                message = 'Close Sampi and use sampi-config to pair or manage devices.'
                continue
            try:
                result = controllers_menu(win, values) if ensure_features(win, 'hid') else None
            except (ValueError, RuntimeError, OSError) as exc:
                message = explain(exc)
                result = None
        else:
            result = edit(win, 'Shared' if manual else title, values, focus, original, running, page, on_change)
        focus = None
        if result:
            return result


def edit(win, section, values, focus=None, original=None, running=False, page=None, on_change=None):
    if page and page.title in ('Calculator', calculator.MENU_TITLE):
        return calculator_menu(win, values, original or deepcopy(values), running, focus, on_change)
    import midi_settings

    def change(key, value):
        if key.startswith('midi_') and key[5:] in midi_settings.CC_KEYS:
            schema.FIELDS[key].check(value)
            mapping = {k: values['midi_'+k] for k in midi_settings.DEFAULTS}
            proposal = midi_settings.menu_assign(win, choose, mapping, key[5:], value)
            if proposal is not None:
                values.update({'midi_'+k:v for k,v in proposal.items()})
            else:
                return ''
        else:
            schema.set_value(values, key, value)
        return on_change() if on_change else ''

    fields = prefs.SECTIONS[section] if not page else {k:schema.FIELDS[k] for k in page.keys}
    basic = None if page else BASIC.get(section)
    keys = list(basic) if basic and (not focus or focus in basic) else list(fields)
    row, warning = keys.index(focus) if focus else 0, ''
    if original is None:
        original = deepcopy(values)
    while True:
        if page:
            current = keys[row]
            keys = [k for k in page.visible(values) if running or k != 'monitoring']
            if not keys:
                help_page(win, page.title, 'Enable the relevant display under Hardware or choose Custom under Performance.')
                return
            row = keys.index(current) if current in keys else 0
        key = keys[row]
        bank = getattr(getattr(win, 'performance', None), 'bank', None)
        field = schema.editor_field(key, values, bank)
        changed = schema.pending(original, values)
        automatic = schema.automatic_key_labels(values, keys)
        rows = [columns(win, ('* ' if schema.dirty((k,),changed) else '') +
                        ('Include Bluetooth' if k == 'bluetooth_audio' and page else fields[k].title),
                        schema.input_label(values) if k == 'input_mode' else
                        automatic.get(k) or display(fields[k].label(schema.read(values,k))))
                for k in keys]
        hint = schema.SPLIT_HELP.get(key) or HINTS.get(key, '')
        if key == 'piano_start':
            hint = schema.piano_warning(values, bank) or hint
        if key in schema.CHORD_KEYS:
            hint = schema.bgwxchords.hint(key, values)
        if key in ('audio', 'output'):
            hint = audio_settings.route_hint(key, values)
        elif key.startswith('letter_'):
            hint = 'Grid only. Enter picks an action and swaps its previous letter. Off unbinds.'
        elif key == 'quick_sample_lock':
            hint = 'Menu order only. 0 hides it. Use Shortcuts in Sampi to lock the last pad played.'
        elif key.startswith(('strip_','quick_')):
            hint = '0 hides. Lower numbers appear first. Equal ranks use default order.'
        elif key == 'color_selected':
            hint = 'LCD border and LED corner color. Default uses brightness on LEDs. Off disables LED highlighting.'
        elif key.startswith('color_pad_'):
            hint = 'Idle loaded pad. Default follows the Loaded state color.'
        elif key.startswith('color_'):
            hint = 'RGB pad colors. Enable the RGB matrix to see changes.'
        if field.limits:
            hint = hint or f'Range {field.limits[0]} to {field.limits[1]}. Right adjusts. Enter to type.'
        elif field.choices:
            hint = hint or 'Right or Enter opens the list.'
        elif type(values[key]) is bool:
            hint = hint or 'Enter switches this setting on or off.'
        else:
            hint = hint or 'Enter to edit this setting.'
        if key == 'performance' and values[key] != 'custom':
            import hardware
            from performance import PROFILES
            profile = values[key]
            if profile == 'auto':
                import performance
                profile = performance.recommended(hardware.model())
            frames, voices, fps, _, _ = PROFILES[profile]
            hint = f'{profile.title()} uses {frames} frames, {voices} voices, {fps} FPS. Custom unlocks limits.'
        if key == 'seconds':
            mb = pad_layout.configured_count(values) * values['rate'] * values['seconds'] * 2 / 1048576
            hint = f'Full project uses {mb:.0f} MiB of sample memory.'
        extra = '  B Bluetooth' if 'calculator' in fields and not running else ''
        if key in schema.KEYPAD_BINDINGS:
            extra += '  G navigation  L learn'
            hint = 'L learn key / G learn arrows'
        if 'gamepad' in fields:
            extra = '  T test  L learn' + ('' if running else '  B pair')
            if key == 'gamepad' and not values['bluetooth_enabled']:
                hint = 'USB only. Turn on Bluetooth > Bluetooth power and save before pairing.'
            elif key not in HINTS:
                hint = 'Letters match the SN30 Pro. Group pads follow L1. Play slot is fixed.'
        if key == 'tempo_steps':
            hint = STEP_HELP[values[key]] + ' Hold Tap tempo and press + or - (Up or Down).'
        elif key in prefs.SECTIONS['Sequencer keys']:
            hint = ('Clear the selected pattern. Choose an unused key or Off. Undo restores it.'
                    if key == 'seq_key_clear' else
                    'Inside the step editor only. Occupied keys swap actions. Clear stays separate.')
        if 'grid_0' in fields:
            hint = 'Extra grid keys. Numpad mode keeps its layout. D restores this key.'
        if 'midi_play' in fields:
            extra = '  L learn'
            hint = {
                'midi_seq_play': 'Play or stop. Hold Record and press Play to record pad hits. L learns.',
                'midi_seq_record': 'Record pad hits. Press again to keep playing without recording. L learns.',
                'midi_seq_undo': 'Undo one sequencer edit or overdub per press. L learns.',
            }.get(key, 'L learns from a connected MIDI device. Enter edits the number.')
        if basic:
            extra = '  Tab ' + ('advanced' if len(keys) == len(basic) else 'basic')
        hint = inactive(key, values) or hint
        if running and key == 'input_mode':
            hint = 'Switch inputs live. Entering or leaving playback only restarts Sampi.'
        elif key == 'bluetooth_enabled':
            hint = 'Changing Bluetooth power affects the whole Pi, including keyboards.'
        scope = schema.scope(key, original, values, running, bank)
        hint = f'[{scope}] {hint}'
        title = section + (' > '+page.title if page else extra)
        footer = 'S save settings  Esc back  D default  R revert  H help  Q exit'
        if on_change:
            status = 'Save project to keep' if scope == 'Project' and not bank.autosave else 'Auto-save'
            footer = ('S retry  R revert' if changed else status)+'  Esc back  Q done  D default  H help'
        code = menu_key(win, ('* ' if changed else '') + title, rows, row, warning or conflicts(values) or hint,
               footer='← back  → edit  +/- move  '+extra.strip()+'  '+footer,
               dim={n for n,k in enumerate(keys) if inactive(k, values)}, read=settings_key, browse=False)
        arrow = code == curses.KEY_RIGHT
        code = navigation_key(code)
        warning = ''
        if code == 27:
            return
        if code in (ord('q'),ord('Q')):
            if not changed or not page:
                return 'exit'
            decision = exit_choice(win)
            if decision:
                return decision
            continue
        if code in (ord('h'),ord('H')):
            help_page(win, field.title, hint)
            continue
        if code in (ord('s'), ord('S')):
            return 'save'
        if 'gamepad' in fields and not running and code in (ord('b'), ord('B')):
            from numpad_wizard import wizard
            try:
                warning = wizard(win, values, choose, gamepad=True)
            except (OSError, RuntimeError, ValueError) as exc:
                warning = explain(exc)
            continue
        if 'gamepad' in fields and code in (ord('t'), ord('T'), ord('l'), ord('L')):
            import gamepad
            import keypad_config
            try:
                if not ensure_features(win, 'hid'):
                    continue
                learned = keypad_config.capture(win, values, 'Gamepad input', gamepad_only=True)
                if learned is None:
                    continue
                key = gamepad.KEYS[learned]
                row, field = keys.index(key), fields[key]
                if code in (ord('t'), ord('T')):
                    warning = f'{field.title}  /  {values[key]}'
                    continue
                code = 10
            except (ValueError, OSError, RuntimeError) as exc:
                warning = explain(exc)
                continue
        if key in schema.KEYPAD_BINDINGS and code in (ord('g'), ord('G'), ord('l'), ord('L')):
            warning = shared_shortcut(win, values, code, on_change)
            continue
        if 'midi_play' in fields and code in (ord('l'), ord('L')):
            import midi_learn
            mapping = {k[5:]:values[k] for k in keys}
            try:
                if not ensure_features(win, 'midi'):
                    continue
                result = midi_learn.learn(win, choose, key[5:], mapping, delay=10 if running else -1,
                                          slot_count=pad_layout.configured_count(values))
                if result is not None:
                    values.update({'midi_'+k:v for k,v in result.items()})
                    warning = on_change() if on_change else f'Learned {field.title} {values[key]}. S saves for the next launch.'
            except (ImportError, RuntimeError, OSError, ValueError, EOFError) as error:
                warning = str(error)
            continue
        if code == 9 and basic:
            keys = list(fields) if len(keys) == len(basic) else list(basic)
            row = keys.index(key) if key in keys else 0
            continue
        if code in NAV:
            row = navigate(win, code, row, len(keys))
            continue
        if code in (ord('r'),ord('R')):
            values.clear()
            values.update(deepcopy(original or prefs.defaults()))
            row = 0
            continue
        if not running and 'calculator' in fields and code in (ord('b'), ord('B')):
            from numpad_wizard import wizard
            try:
                warning = wizard(win, values, choose)
            except (ValueError, RuntimeError, OSError) as exc:
                warning = explain(exc)
            continue
        if code in (ord('d'), ord('D')):
            if field.choices and field.default not in field.choices:
                warning = 'Choose a different keyboard channel before resetting the pad channel.'
                continue
            warning = change(key, field.default)
            continue
        if code not in ENTER:
            continue
        old = schema.read(values, key)
        keep_on_back = page is not None or bool(on_change)
        try:
            if key in schema.KEYPAD_BINDINGS:
                import keyboard_setup
                new = keyboard_setup.choose_shared(win, values, schema.KEYPAD_BINDINGS[key], choose)
                if new is None:
                    continue
            elif type(old) is bool and not field.choices:
                new = not old
            elif field.choices:
                prompt_hint = ('Save to install support. Audio output always takes priority.'
                               if key == 'audio' else hint)
                index = choose(win, field.title, list(map(display, field.labels or field.choices)),
                               field.choices.index(old), prompt_hint, keep_on_back=keep_on_back)
                if index is None:
                    continue
                new = field.choices[index]
            elif field.limits and arrow:
                new = adjust_number(win, field, old)
                if new == old:
                    continue
            elif key in ('input', 'output', 'port', 'keypad_device', 'clock_output', 'led_output', 'bluetooth_adapter'):
                feature = support.DEVICE_FEATURES.get(key)
                if feature and not ensure_features(win, feature):
                    continue
                options = [''] + list(dict.fromkeys(device_names(key)))
                labels = list(map(display, options))
                if key in ('clock_output', 'led_output'):
                    labels[0] = 'Off'
                if key == 'bluetooth_adapter':
                    labels[0] = 'Auto'
                if key == 'keypad_device':
                    labels = ['No primary keypad'] + [Path(path).name for path in options[1:]]
                index = options.index(old) if old in options else 0
                message = ''
                if key == 'led_output':
                    from controller_setup import port_id
                    matches = [i for i,name in enumerate(options) if port_id(name) == port_id(old)]
                    index = matches[0] if len(matches) == 1 else 0
                    message = 'LED port only. Synths may play these notes.'
                if key in ('input', 'output'):
                    index = audio_settings.saved_device_index(options, old)
                    if index is None:
                        message = 'Saved device missing or ambiguous. Choose a replacement or Q to cancel.'
                    elif key == 'output':
                        message = audio_settings.route_hint(key, values)
                selected = choose(win, field.title, labels, index or 0, message,
                                  keep_on_back=keep_on_back)
                if selected is None:
                    continue
                new = options[selected]
            else:
                help_text = f'Enter a whole number from {field.limits[0]} to {field.limits[1]}' if field.limits else hint
                text = prompt(win, field.title, old, help_text, keep_on_back=keep_on_back)
                if text is None:
                    continue
                if type(old) is int:
                    try:
                        new = int(text)
                    except ValueError:
                        warning = help_text
                        continue
                else:
                    new = text
            warning = change(key, new)
        except (ValueError, RuntimeError, ImportError, OSError) as exc:
            warning = str(exc)


def bluetooth_devices(win, running=False, bank=None, pending=False):
    """Keep live inspection available without changing the radio during a set."""
    if running:
        from bluetooth_dashboard import show
        show(win, bank)
        return
    if not ensure_features(win, 'bluez'):
        return 'Setup cancelled.'
    import bluetooth_audio
    devices = bluetooth_audio.paired_devices()
    addresses = sorted(devices, key=lambda a: devices[a].casefold())
    labels = []
    for address in addresses:
        try:
            state = bluetooth_audio.query('bluetoothctl', 'info', address)
            connected = 'Connected: yes' in state
            import gamepad
            roles = [label for uuid, label in (('0000110a-', 'Audio'), ('03b80e5a-', 'MIDI'))
                     if uuid in state.lower()]
            if any(uuid in state.lower() for uuid in ('00001812-', '00001124-')):
                roles.append('Gamepad' if gamepad.name_matches(devices[address]) else 'HID')
            role = '/'.join(roles) or 'Device'
            labels.append(f"{role}  {devices[address]}  {'Connected' if connected else 'Offline'}")
        except (OSError, RuntimeError, subprocess.SubprocessError):
            labels.append(devices[address] + '  Unknown')
    tools = schema.TOOL_GROUPS['Bluetooth devices']
    labels.extend(tools)
    selected = 0
    while True:
        hint = '' if devices else 'No paired devices. Back, then Pair device.'
        selected = choose(win, 'Bluetooth devices', labels, selected, hint)
        if selected is None:
            return
        if selected >= len(addresses):
            action = tools[selected-len(addresses)]
            if action == 'Live connections':
                from bluetooth_dashboard import show
                show(win, bank)
            elif action == 'Set up receiver' and pending:
                return 'Save or revert edits before setting up the receiver.'
            else:
                tools_menu(win, action)
            continue
        address = addresses[selected]
        action = 0
        while True:
            action = choose(win, devices[address] + ' ' + address,
                            ['Connect', 'Disconnect', 'Forget', 'Auto-connect audio', 'Disable auto-connect'], action)
            if action is None:
                break
            result = device_action(win, devices, address, action)
            if result is not None:
                return result


def pair_device(win, values, pending):
    tools = schema.TOOL_GROUPS['Pair device']
    selected = 0
    while True:
        selected = choose(win, 'Bluetooth / Pair device', tools, selected,
                          'Advertise MIDI lets a controller connect to Sampi.')
        if selected is None:
            return
        action = tools[selected]
        if action in ('Numpad', 'Gamepad / 8BitDo'):
            from numpad_wizard import wizard
            return wizard(win, values, choose, gamepad=action != 'Numpad')
        if pending:
            return 'Save or revert edits before pairing.'
        tools_menu(win, action)


def device_action(win, devices, address, action):
    import bluetooth_audio
    path = bluetooth_audio.reconnect_path()
    if action == 3:
        state = bluetooth_audio.query('bluetoothctl', 'info', address)
        if '0000110a-' not in state.lower() or 'Trusted: yes' not in state:
            return 'Choose a trusted phone or tablet with Audio Source support.'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(address)
        return 'Auto-connect enabled for ' + devices[address]
    if action == 4:
        path.unlink(missing_ok=True)
        return 'Audio auto-connect disabled.'
    if action == 2 and choose(win, 'Forget ' + devices[address] + '?',
                              ['Cancel', 'Forget device']) != 1:
        return None
    operation = ('connect', 'disconnect', 'remove')[action]
    if operation == 'connect':
        state = bluetooth_audio.query('bluetoothctl', 'info', address)
        if 'Trusted: no' in state:
            if choose(win, 'Allow reconnection?', ['Cancel', 'Trust and connect']) != 1:
                return
            bluetooth_audio.query('bluetoothctl', 'trust', address)
    if operation == 'connect' and '0000110a-' in state.lower():
        bluetooth_audio.request_audio_profile(address)
    else:
        bluetooth_audio.query('bluetoothctl', operation, address)
    if action in (1, 2) and path.exists() and path.read_text().strip() == address:
        path.unlink(missing_ok=True)
    return devices[address] + ' — ' + ('Connected', 'Disconnected', 'Forgotten')[action]


def tools_menu(win, label=None):
    if label is None:
        names = list(TOOLS)
        selected = choose(win, 'Tools / startup', names, message='Runs with saved settings')
        if selected is None:
            return
        label = names[selected]
    args = TOOLS[label]
    if args == ('joystick.py', '--reset') and prompt(win, 'Type yes to erase joystick calibration') != 'yes':
        return
    if label == 'Phone or tablet':
        name = prompt(win, 'Receiver name (blank keeps current name)')
        if name is None:
            return
        if name.strip():
            args += (name.strip(),)
    if label == 'Set up receiver' and prompt(win, 'Disconnect phones. May restart WirePlumber. Type yes') != 'yes':
        return
    if label == 'Startup mode':
        modes = ['tui', 'headless', 'console']
        labels = ['Terminal UI on local tty1 login', 'Headless MIDI host at boot',
                  'Normal console (no Sampi)']
        current = subprocess.run((*args, 'status'), cwd=ROOT, capture_output=True,
                                 text=True).stdout.strip()
        index = modes.index(current) if current in modes else 2
        while True:
            index = choose(win, 'Startup mode | current: ' + current, labels, index,
                           'TUI needs console autologin for unattended boot')
            if index is None:
                return
            if prompt(win, 'Unsaved recordings may be lost. Type yes to continue') == 'yes':
                args = (*args, modes[index])
                break
    features = support.TOOL_FEATURES.get(TOOLS[label])
    if features:
        plan = ensure_features(win, *features)
        if not plan:
            return
        if label == 'Install RGB matrix helper (sudo)' and plan.features:
            choose(win, 'RGB matrix', ['OK'], message='RGB helper installed and active.')
            return
        if label == 'Set up receiver' and 'receiver' in plan.services:
            choose(win, 'Phone audio', ['OK'], message='Receiver set up. Reconnect your phone.')
            return
    run_tool(win, args)


def usb_reset(win, session):
    """Ask once, before leaving the sampler. Never reset a card under open streams."""
    import usb_audio_reset as usb
    from runtime_config import busy
    if session and busy(session.runtime.bank):
        raise ValueError('Finish recording and release the pedal before a reset.')
    while True:
        devices = usb.cards()
        rows = [c.label for c in devices] + ['Refresh']
        hint = 'Reset only. To change speakers, use Audio > Output.' if devices else usb.NO_CARDS
        pick = choose(win, 'Audio > Reset USB audio', rows, message=hint)
        if pick is None:
            return
        if pick < len(devices):
            break
    card = devices[pick]
    if not ensure_features(win, 'usb'):
        return
    usb.verify(card, running=bool(session))
    usb.reset_command()
    label = 'Reset device'
    if session:
        bank = session.runtime.bank
        dirty = not bank.readonly and bank.version != bank.saved_version
        label = 'Save project, reset and restart' if dirty else 'Reset and restart Sampi'
    title = f'Reset card {card.number} on {card.port}?'
    hint = f'Disconnects all functions of {card.name} ({card.address}).'
    if choose(win, title, ['Cancel', label], message=hint) != 1:
        return
    if session:
        usb.verify(card, running=True)
        return session.request_restart(dirty, usb_card=card)
    curses.def_prog_mode()
    curses.endwin()
    try:
        usb.confirmed(card)
        input('Press Enter to return to Audio.')
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        curses.reset_prog_mode()
        win.clear()


def run_tool(win, args):
    if args[0].endswith('.py'):
        args = (sys.executable, *args)
    curses.def_prog_mode()
    curses.endwin()
    try:
        try:
            result = subprocess.run(args, cwd=ROOT)
            if result.returncode:
                print(f'Command exited with status {result.returncode}.')
        except (OSError, KeyboardInterrupt) as exc:
            print(exc)
        input('Press Enter to return to settings.')
    finally:
        curses.reset_prog_mode()
        win.clear()


def edit_pad(win, values, index):
    pads = list(values['extra_pads'])
    pad = dict(pads[index])
    pads[index] = pad
    values['extra_pads'] = pads
    keys = list(calculator.DEFAULTS)
    row = 0
    while True:
        labels = ['Name  ' + (pad['name'] or pad['path']),
                  'Enabled  ' + str(pad['enabled']),
                  'Isolate  ' + str(pad['isolated']),
                  'Independent selection  ' + str(pad['independent']),
                  'Remove controller']
        for k in keys:
            action = (pad['keys'].get(k, 'Unassigned') if pad['keys'] else
                      'Shared (' + values[calculator.field(k)] + ')')
            labels.append(k + '  ' + action)
        row = choose(win, pad['path'], labels, row, 'Enter edits | Esc back | S on main screen saves')
        if row is None:
            return
        if row == 0:
            name = prompt(win, 'Controller name (32 characters)', pad['name'])
            if name is not None and name.isprintable():
                pad['name'] = name[:32]
        elif row == 1:
            pad['enabled'] = not pad['enabled']
        elif row == 2:
            choice = choose(win, 'Isolate this whole device?',
                            ['Shared with other apps', 'Only Sampi receives its keys'],
                            int(pad['isolated']), 'Other keyboards keep working.')
            if choice is not None:
                pad['isolated'] = bool(choice)
        elif row == 3:
            pad['independent'] = not pad['independent']
        elif row == 4:
            if choose(win, 'Forget this mapping?', ['Keep', 'Remove']) == 1:
                pads.pop(index)
                return
        else:
            key = keys[row - 5]
            actions = sound_layers.available_actions(calculator.ACTIONS, values, pad['keys'].get(key))
            options = ['Unassigned' if pad['keys'] else 'Use shared map', *actions]
            choice = choose(win, 'Map ' + key, options,
                            options.index(pad['keys'].get(key, options[0])),
                            'Only assigned keys work. Remove all assignments to restore the shared map.')
            if choice is not None:
                pad['keys'] = pad['keys'].copy()
                if choice:
                    pad['keys'][key] = options[choice]
                else:
                    pad['keys'].pop(key, None)


def controllers_menu(win, values):
    import controllers
    from numpad_wizard import wizard
    message = ''
    import controller_discovery
    if not values['all_keyboards'] and controller_discovery.offer(win, values, choose):
        return 'Numpad selected. Save to apply.'
    row = 0
    while True:
        paths = calculator.devices()
        primary = values['keypad_device']
        pads = values['extra_pads']
        labels = ['Add USB or paired keypad', 'Pair Bluetooth keypad']
        for pad in pads:
            state = 'connected' if pad['path'] in paths else 'offline'
            labels.append((state if pad['enabled'] else 'disabled') + '  ' +
                          (pad['name'] or pad['path']))
        labels.append('Test or map a local key')
        row = choose(win, calculator.MENU_TITLE + ' / Devices and pairing', labels, min(row,len(labels)-1), message=message or 'Esc back | S on main screen saves')
        message = ''
        if row is None:
            return
        if row == len(labels)-1:
            import controller_setup
            try:
                message = controller_setup.learn_pad(win, values, choose)
            except (OSError, ValueError, ImportError, RuntimeError) as error:
                message = explain(error)
        elif row == 0:
            used = {controllers.identity(p['path']) for p in pads}
            if primary:
                used.add(controllers.identity(primary))
            available = [p for p in paths if calculator.stable_device(p)
                         and controllers.identity(p) not in used]
            if not available:
                message = 'No unused stable keypad found. Plug in or pair a numpad.'
                continue
            pick = choose(win, 'Add and enable calculator mode', available)
            if pick is not None:
                selected = available[pick]
                isolated = False
                if calculator.dedicated(selected):
                    mode = choose(win, 'Dedicated numpad', ['Use and isolate', 'Use shared'],
                                  message='Isolation stops this keypad typing into other apps.')
                    if mode is None:
                        continue
                    isolated = mode == 0
                controllers.remember(values, selected, True, isolated)
                message = 'Added keypad. Save to apply.'
        elif row == 1:
            message = wizard(win, values, choose)
        else:
            edit_pad(win, values, row - 2)


class SetupError(ValueError):
    """The user declined setup or it could not finish."""


def install_support(win, plan, *, save=False):
    """Review one plan, with Cancel as the safe default and no automatic reboot."""
    if not plan.needed:
        return True
    labels = ['Keep editing' if save else 'Cancel',
              'Install and save' if save else 'Install support', 'Review details']
    while True:
        pick = choose(win, 'Hardware setup', labels, message=plan.summary())
        if pick != 2:
            break
        choose(win, 'Hardware setup / Changes', plan.details(), message='Enter or Back returns to setup.')
    if pick != 1:
        return False
    curses.def_prog_mode()
    curses.endwin()
    try:
        support.execute(plan)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        raise SetupError('Hardware setup stopped. ' + (str(exc) or 'Cancelled.')) from exc
    finally:
        curses.reset_prog_mode()
        win.clear()
    return True


def ensure_features(win, *features):
    """Prepare a tool without enabling the device in saved settings."""
    if not support.on_pi():
        return support.Plan(frozenset())
    if 'bluez' in support.expand(features):
        import bluetooth_power
        bluetooth_power.require_enabled()
    if 'spi' in features and prefs.load()['pirate_audio']:
        raise SetupError('Disable the Pirate LCD and save before testing CrowPi2 SPI controls.')
    try:
        plan = support.inspect(features)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise SetupError(explain(exc)) from exc
    if not install_support(win, plan):
        return None
    if plan.reboot:
        raise SetupError('Support installed. Reboot the Pi before running this tool.')
    return plan


def prepare_save(win, values, original):
    if problem := conflicts(values):
        raise ValueError(problem)
    prefs.validate(values)
    on = values['bluetooth_enabled']
    if on != original.get('bluetooth_enabled', True):
        warning = ('Unblocks Bluetooth for the whole Pi.' if on else
                   'Disconnects ALL Bluetooth devices including keyboards. Use USB or SSH.')
        if choose(win, 'Bluetooth power', ['Keep editing', 'Turn Bluetooth on' if on else 'Turn Bluetooth off'],
                  message=warning) != 1:
            return None
    try:
        plan = support.plan_changes(values, original)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise SetupError(explain(exc)) from exc
    return plan if install_support(win, plan, save=True) else None


def save_with_hardware(win, values, original, *, prepared=False):
    """Only save after validation, setup and any live input change succeeded."""
    if not prepared and prepare_save(win, values, original) is None:
        return False
    on = values['bluetooth_enabled']
    if on == original.get('bluetooth_enabled', True):
        prefs.save(values, original)
        return True
    import bluetooth_power
    curses.def_prog_mode()
    curses.endwin()
    try:
        bluetooth_power.set_radio(on, interactive=True)
        try:
            prefs.save(values, original)
        except (ValueError, OSError):
            bluetooth_power.set_radio(not on, interactive=True)
            raise
    finally:
        curses.reset_prog_mode()
        win.clear()
    return True


def panel_action(win, panel, action):
    """Use the same small-screen tool and confirmation rules from the TUI."""
    from panel_controls import keyboard_footer, keyboard_menu
    from sampler_menu import screen
    if panel.modal:
        raise ValueError('Close the open display menu first.')
    panel.enter()
    try:
        panel.open_action(action)
        previous = None
        while panel.tool or panel.confirm or panel.pairing:
            panel.poll()
            if not (panel.tool or panel.confirm or panel.pairing):
                break  # Controller closed the tool during the poll.
            current = panel.detail, win.getmaxyx()
            if current != previous:
                title, items, row, hint = keyboard_menu(panel.detail)
                screen(win, title, list(items), row, hint, footer=keyboard_footer(panel))
                previous = current
            key = navigation_key(win.getch())  # PollingWindow services audio and controllers.
            if key in CANCEL or key == curses.KEY_LEFT:
                panel.navigate('A')
            elif key in ENTER or key == curses.KEY_RIGHT:
                panel.navigate('B')
            elif key in (curses.KEY_UP, curses.KEY_DOWN):
                panel.navigate('X' if key == curses.KEY_UP else 'Y')
        return ''.join(panel.display).strip() if panel.until else ''
    finally:
        if panel.modal:
            panel.midi_menu(False)


def menu(win, running=False, setup=False, runtime=None, category=None, *, entry_key=None):
    """The standalone editor and the sampler use the same tree and draft."""
    win.keypad(True)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    if hasattr(curses, 'set_escdelay'):
        curses.set_escdelay(25)
    try:
        saved = prefs.read_all()
        prefs.validate(saved)
    except ValueError as exc:
        if prompt(win, f'{exc}. Type reset to prepare defaults') != 'reset':
            return
        saved = {}
    original = runtime.snapshot(saved) if runtime and saved else deepcopy(saved)
    resetting = False

    reboot = bool(runtime and getattr(runtime.bank, 'hardware_reboot', False))
    already_notified = reboot

    def preflight(draft, previous):
        nonlocal reboot
        plan = prepare_save(win, draft, previous)
        if plan is None:
            raise SetupError('Setup cancelled.' if session else 'Setup cancelled. Changes are still pending.')
        if plan.reboot:
            reboot = True
            if runtime:
                runtime.bank.hardware_reboot = True

    def write(draft, previous):
        if resetting and previous:
            prefs.backup()
        return save_with_hardware(win, draft, previous, prepared=True)

    def commit():
        nonlocal resetting
        try:
            result = session.commit(values)
            resetting = False
            return 'Saved. Reboot Pi before use.' if reboot else result
        except SetupError as error:
            values.clear()
            values.update(deepcopy(original))
            resetting = False
            return 'Not saved. ' + explain(error)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, ImportError) as error:
            # Never repeat a cancelled hardware operation on an unrelated edit.
            values['bluetooth_enabled'] = original['bluetooth_enabled']
            return 'Not saved. ' + explain(error)

    session = None
    if running and runtime and saved:
        from runtime_config import AutoSave, defer_restart
        session = AutoSave(runtime, saved, original, write, preflight)
    on_change = commit if session else None
    values = deepcopy(original or prefs.defaults())
    values.setdefault('monitoring', 'Off')
    if saved:
        original.setdefault('monitoring', 'Off')
    if not running:
        import interface
        interface.palette(values['theme'], values['screen_theme'])
    import setup_ui
    message = setup_ui.guided(win, values, choose) if setup else ''
    panel = getattr(runtime.bank, 'panel', None) if session else None
    tree = schema.menu_for(panel)
    branches = dict(schema.branches(tree))
    positions = {None: list(tree).index(category) if category else 0}

    def locate(path, target):
        # Direct entries, search and Overview use the same path as browsing.
        positions[path] = branches[path].index(target)
        while ' > ' in path:
            path, _, child = path.rpartition(' > ')
            positions[path] = next(i for i, p in enumerate(branches[path]) if p.title == child)
        positions[None] = list(tree).index(path)

    if entry_key:
        # A shortcut owns just this page. Back should return to its caller,
        # while failed writes and deferred restarts use the normal exit flow.
        category, target = schema.path_for(entry_key)
        locate(category, target)
    while True:
        pending = schema.pending(original, values)
        pages = branches.get(category)
        names = [page.title for page in pages] if pages else list(tree)
        row = positions.get(category, 0)
        rows = []
        for n, label in enumerate(names):
            items = [pages[n]] if pages else tree[label]
            keys = {k for page in items for k in page.all_keys}
            if any(page.action == 'Controllers' for page in items):
                keys.add('midi_devices')
            if 'calculator' in keys:
                keys.add('extra_pads')
            mark = '* ' if schema.dirty(keys, pending) else ''
            number = str(n+1) if n < 9 else '0' if n == 9 and not pages else ''
            shortcut = f'{number}. ' if number else '   '
            kind = (' •' if pages and pages[n].action and pages[n].action not in schema.TOOL_GROUPS
                    and pages[n].action != 'Update Sampi' else ' >')
            if pages and pages[n].keys == ('bluetooth_enabled',):
                label += '  On' if values['bluetooth_enabled'] else '  Off'
            elif pages and pages[n] is schema.SPEAKER:
                label += '  ' + audio_settings.speaker_label(values)
            rows.append(f'{mark}{shortcut}{label}{kind}')
        title = ('* ' if pending else '')+'SAMPI CONFIG'+(' > '+category if category else '')
        hint = ('Enter runs ' if pages and pages[row].action else 'Enter opens ') + names[row]
        if not pages:
            hint = schema.CATEGORY_HELP.get(names[row], ', '.join(p.title for p in tree[names[row]]))
        if pages and pages[row].children:
            hint = ', '.join(child.title for child in pages[row].children)
        elif pages and pages[row].action in schema.SESSION_ACTIONS:
            hint = schema.SESSION_ACTIONS[pages[row].action][1]
        elif pages and pages[row].action == 'Check hardware support':
            hint = 'Check saved hardware. Review missing support before installing.'
        elif pages and pages[row].action == 'Update Sampi':
            hint = 'Check or update the current branch or development.'
        elif pages and pages[row].action == 'Restart Sampi':
            hint = ('Clean up and restart. Optional USB audio reset.' if session else
                    'Restart the headless service. Optional USB audio reset.')
        elif pages and pages[row] is schema.SPEAKER:
            hint = audio_settings.route_hint('audio', values)
        elif pages and pages[row].action == 'Speaker setup':
            hint = 'Check the Pirate or Adafruit driver. Review changes before installing.'
        elif pages and pages[row].action == 'Reset USB audio':
            hint = ('Choose a card. Reset stops playback and restarts Sampi.' if running
                    else 'Select one idle USB card. Saved devices stay unchanged.')
        elif pages and pages[row].action == 'Bluetooth devices':
            hint = ('Live connections. Use sampi-config outside Sampi to manage devices.' if running
                    else 'View status, reconnect, disconnect or forget a device.')
        elif pages and pages[row].action == 'Pair device':
            hint = ('For a phone, use O then B from the grid. Other devices use sampi-config.' if running
                    else 'Pair a phone, MIDI controller, numpad or gamepad.')
        elif pages and pages[row].keys == ('bluetooth_enabled',):
            hint = 'Affects the whole Pi, including Bluetooth keyboards.'
        elif running and pages and pages[row].action and pages[row].action not in (
                'Review changes', 'Audio diagnostics', 'Controllers', 'Configuration profiles',
                'Reset settings to defaults', 'System overview', 'Audio status', 'Open sampler for pad settings, FX and MIDI Learn'):
            hint = 'Close Sampi and use sampi-config for this tool.'
        footer = 'S save settings  Q exit  / find  H help  R revert  Tab review'
        if session:
            footer = ('S retry  R revert' if pending else 'Auto-save')+'  Q done  / find  H help'
            if session.restart and not reboot:
                hint = ('Saved. Restart on exit or later. ' if session.offer_restart
                        else 'Saved. Restart under System. ') + hint
        if reboot:
            hint = 'Reboot Pi to use new hardware. ' + hint
        if pending:
            hint = 'Unsaved changes. ' + hint
        if entry_key:
            if message:
                help_page(win, 'Settings', message)
            code = 10
        else:
            code = menu_key(win, title, rows, row, message or hint,
                   footer='← back  → OK  +/- move  ' + ('' if pages else '0 Advanced  ') + footer,
                   read=settings_key)
        message = ''
        if code in NAV:
            positions[category] = navigate(win, code, row, len(names))
            continue
        if code in (27, curses.KEY_LEFT) and category:
            category = category.rpartition(' > ')[0] or None
            continue
        if code in (ord('h'), ord('H')):
            items = pages[row].children if pages else tree[names[row]]
            text = ', '.join(p.title for p in items) if items else ', '.join(schema.FIELDS[k].title for k in pages[row].keys)
            if pages and pages[row].action in schema.SESSION_ACTIONS:
                text = schema.SESSION_ACTIONS[pages[row].action][1]
            help_page(win, names[row], text or 'Enter opens the tool. System actions are separate from settings.')
            continue
        if code in (ord('r'), ord('R')):
            values = deepcopy(original or prefs.defaults())
            values.setdefault('monitoring', 'Off')
            resetting = False
            message = 'Unsaved edits reverted.' if pending else 'No unsaved edits.'
            continue
        page = None
        focus = entry_key if entry_key and schema.visible(entry_key, values) else None
        if code == ord('/'):
            action = find_setting(win, values, original, running, on_change, tree=tree)
            if isinstance(action, tuple):
                category, target = action
                locate(category, target)
                continue
        elif code in ENTER or ord('1') <= code <= ord('9') or (not pages and code == ord('0')):
            if code not in ENTER:
                row = (code - ord('1')) % 10
                if row >= len(names):
                    continue
                positions[category] = row
            if not pages:
                category = names[row]
                continue
            group, page = category, pages[row]
            if page.children:
                category = group + ' > ' + page.title
                continue
        elif code in CANCEL:
            action = 'exit'
        elif code in (ord('s'), ord('S')):
            action = 'save'
        elif code == 9:
            action = 'Review changes'
        else:
            continue
        if page:
            if page.action == 'Speaker setup' and values['audio'] not in audio_settings.SPEAKER_PROFILES:
                group, page = schema.path_for('audio')
                focus = 'audio'
            if page is schema.SPEAKER:
                field = schema.FIELDS['audio']
                pick = choose(win, page.title, list(field.labels), field.choices.index(values['audio']),
                              'Save to install support. Audio output takes priority.', keep_on_back=True)
                if pick is not None and field.choices[pick] != values['audio']:
                    schema.set_value(values, 'audio', field.choices[pick])
                    message = commit() if session else 'Press S to save.'
                if not entry_key:
                    continue
                action = 'exit'
            elif page.keys:
                action = edit(win, 'SAMPI CONFIG > '+group, values, focus, original, running, page, on_change)
                if entry_key and not action:
                    action = 'exit'
            else:
                action = page.action
        if action == 'Controllers':
            import controller_setup
            try:
                if ensure_features(win, 'midi'):
                    message = controller_setup.midi_menu(win, values, choose, on_change)
            except (OSError, ValueError, ImportError, RuntimeError) as error:
                message = explain(error)
            continue
        if not action:
            continue
        pending = schema.pending(original, values)
        if action == 'Chord presets':
            from preset_menu import ChordPresets, terminal
            try:
                if session:
                    session.check_action(action, pending)
                message = terminal(win, ChordPresets(runtime.bank if runtime else None, values, original))
            except (OSError, ValueError, RuntimeError) as exc:
                message = explain(exc)
            continue
        if action in schema.SESSION_ACTIONS:
            try:
                session.check_action(action, pending)
                if action == 'new_bank':
                    from sampler_menu import new_bank
                    if new_bank(win, runtime.controls, runtime.bank.sample_rate):
                        defer_restart(runtime.bank)
                        return
                    continue
                if action in ('pair_phone', 'bt_input') and not ensure_features(win, 'receiver'):
                    continue
                message = panel_action(win, panel, action)
                if action in ('previous_bank', 'next_bank'):
                    return
                if action == 'bt_input':
                    session.refresh_input(values)
                if panel.restart_request:
                    request = panel.take_restart()
                    if request:
                        return session.request_restart(False) if session.restart else request
            except ERRORS + (subprocess.SubprocessError, ImportError) as error:
                message = explain(error)
            continue
        if action == 'Audio status':
            choose(win, 'Audio > Status', audio_overview(values, runtime),
                   message='Read-only status. Esc returns to Audio.')
            continue
        if action == 'System overview':
            title = 'Connections' if panel else 'Overview'
            pick = choose(win, 'System > ' + title, system_overview(values, runtime),
                          message='Select a setting to open its category. Live status is read only.')
            targets = (('Storage', 'Project and autosave'), ('Audio', 'Input'),
                       ('Audio', 'Output'), ('MIDI & Controllers', 'MIDI input'),
                       ('MIDI & Controllers', calculator.MENU_TITLE))
            if pick is not None and pick < len(targets):
                category, title = targets[pick]
                locate(category, next(p for p in branches[category] if p.title == title))
            elif pick == len(targets):
                matrix_only = values['rgb'] and not any(values[k] for k in ('lcd','pirate_audio','oled'))
                category, target = schema.path_for('rgb' if matrix_only else 'lcd')
                locate(category, target)
            continue
        if action == 'Review changes':
            message = review(win, original, values, pending)
            continue
        if action == 'Reset settings to defaults':
            hint = 'Reset and save preferences? Type reset' if session else 'Reset preferences only? Type reset then S to save'
            if prompt(win, hint) == 'reset':
                values = dict(prefs.defaults(), monitoring=original.get('monitoring', 'Off'))
                resetting = True
                if session:
                    message = commit()
            continue
        if action == 'exit' and pending:
            action = exit_choice(win)
            if not action:
                continue
        if session and action in ('save','save_exit','exit','discard'):
            if action == 'discard':
                values = deepcopy(original)
                resetting = False
            elif pending:
                message = commit()
                if message.startswith('Not saved.') or schema.pending(original, values):
                    continue
            if reboot:
                if not already_notified:
                    choose(win, 'Reboot required', ['OK'], message='Reboot the Pi before using the new hardware.')
            elif session.offer_restart:
                bank = runtime.bank
                dirty = not bank.readonly and bank.version != bank.saved_version
                label = 'Save project and restart' if dirty else 'Restart now'
                if choose(win, 'Restart Sampi?', ['Later', label],
                          message='Settings saved. Restart stops playback.') == 1:
                    try:
                        return session.request_restart(dirty)
                    except (ValueError, RuntimeError, OSError) as exc:
                        message = explain(exc)
                        continue
                defer_restart(bank)
            return
        if action in ('exit', 'discard'):
            if reboot:
                choose(win, 'Reboot required', ['OK'], message='Reboot the Pi to use the new hardware.')
            return
        try:
            if action in ('save','save_exit'):
                if not pending:
                    message = 'No changes.'
                    continue
                from runtime_config import persist

                def confirm(dirty):
                    label = 'Save project and settings, then restart' if dirty else 'Save settings and restart'
                    return choose(win, 'Save and restart Sampi?', ['Keep editing', label],
                                  message='Stops playback. Uses startup monitoring.') == 1

                request = persist(runtime, saved, original, values, pending, confirm, write, preflight)
                resetting = False
                if request:
                    return request
                if action == 'save_exit' or running:
                    if reboot:
                        choose(win, 'Reboot required', ['OK'], message='Reboot the Pi to use the new hardware.')
                    return
                saved = prefs.read_all()
                interface.palette(saved['theme'], saved['screen_theme'])
                original = dict(deepcopy(saved), monitoring='Off')
                values = deepcopy(original)
                message = 'Saved. Reboot the Pi to use the new hardware.' if reboot else 'Settings saved.'
            elif action in ('Check hardware support', 'Speaker setup'):
                if pending:
                    message = 'Save or revert changes first.'
                elif not support.on_pi():
                    message = 'Run this check on the Raspberry Pi.'
                else:
                    current = prefs.read_all()
                    prefs.validate(current)
                    plan = (support.inspect(support.speaker_features(current)) if action == 'Speaker setup'
                            else support.plan_changes(current))
                    if not install_support(win, plan):
                        message = 'Hardware setup cancelled.'
                    else:
                        reboot = reboot or plan.reboot
                        if runtime and reboot:
                            runtime.bank.hardware_reboot = True
                        message = plan.ready_message if not plan.needed else (
                            'Reboot the Pi to use the new hardware.' if reboot else 'Hardware support installed.')
            elif action == 'Configuration profiles':
                profile = {k:values[k] for k in prefs.FIELDS}
                message = setup_ui.profiles(win, profile, choose, auto=bool(session))
                if any(values[k] != v for k,v in profile.items()):
                    values.update(profile)
                    if session:
                        message = commit() or 'Settings already match.'
            elif action == 'Power readings':
                import power_monitor
                reading = power_monitor.measure(values['power_mode'], values['battery_low'])
                choose(win, 'Hardware / Power', list(reading.lines))
            elif action in ('Bluetooth devices', 'Pair device'):
                if not original.get('bluetooth_enabled', True):
                    message = 'Enable Bluetooth power and save first.'
                elif action == 'Bluetooth devices':
                    message = bluetooth_devices(win, running, getattr(runtime, 'bank', None), pending) or ''
                elif running:
                    message = 'From the grid use O then B for a phone. Pair other devices in sampi-config.'
                else:
                    message = pair_device(win, values, pending) or ''
            elif action == 'Reset USB audio':
                if pending or (running and not session):
                    message = 'Save or revert edits before resetting USB audio.'
                    continue
                request = usb_reset(win, session)
                if request:
                    return request
            elif action == 'Restart Sampi':
                from restart_menu import RestartMenu
                from system_tools import Terminal
                if pending or (running and not session):
                    message = 'Save or revert settings before restarting.'
                    continue
                if reboot:
                    message = 'Reboot the Pi to use the new hardware.'
                    continue
                form = Terminal(win, choose)
                restart = RestartMenu(form, session)
                form.run(lambda _: restart.open())
                if restart.request:
                    return restart.request
            elif action == 'Update Sampi':
                from system_tools import Terminal
                from update_menu import Updates
                if pending or (running and not session):
                    message = 'Save or revert edits before updating.'
                    continue
                form = Terminal(win, choose)
                updates = Updates(form, session, lambda cmd: run_tool(win, cmd))
                form.run(lambda _: updates.open())
                if updates.restart:
                    return updates.restart
                if not session:
                    saved = prefs.read_all()
                    original = dict(deepcopy(saved), monitoring='Off')
                    values = deepcopy(original)
            elif action == 'Wi-Fi':
                from system_tools import Terminal
                from wifi_menu import open_wifi
                Terminal(win, choose).run(open_wifi)
            elif action == 'Reboot Pi':
                import pi_power
                if pending or (running and not runtime):
                    message = 'Save or revert your settings before rebooting.'
                    continue
                label = 'Save project and reboot Pi' if runtime else 'Reboot Pi'
                if choose(win, 'Reboot Raspberry Pi?', ['Cancel', label],
                          message='Closes all apps and disconnects SSH.') == 1:
                    bank = pi_power.Save.capture(runtime.bank).write() if runtime else None
                    pi_power.request('reboot', bank)
                    message = 'Rebooting Raspberry Pi.'
            elif action == 'Audio diagnostics':
                if runtime:
                    choose(win, 'Performance > Audio diagnostics', runtime.glitches.lines())
                else:
                    message = 'Open V > Performance in Sampi for live stream counters.'
            elif running and action == 'Open sampler for pad settings, FX and MIDI Learn':
                message = 'Return to the grid. E edits pads, Y edits FX and M opens MIDI Learn.'
            elif running:
                message = 'Close Sampi and use sampi-config for this tool.'
            elif action == 'New project':
                import storage
                from sampler import startup_bank
                current = Path(values['project']).expanduser() if values['project'] else startup_bank()
                title = prompt(win, 'New project name', '', 'Enter creates the ZIP. S saves it as your startup project.')
                if title:
                    path = storage.new_bank_path(current, title)
                    storage.create_empty(path, values['rate'])
                    values['project'] = str(path)
                    message = f'Created {path.name}. Save settings to use it at launch.'
            elif action == 'Install starter sounds':
                message = install_starter_sounds(win, values, choose)
            elif action == 'Audio setup':
                message = setup_ui.guided(win, values, choose)
            elif pending:
                message = 'Save or revert edits before running system tools.'
            elif action in TOOLS or action in schema.TOOL_GROUPS:
                if action in schema.TOOL_GROUPS:
                    tools = schema.TOOL_GROUPS[action]
                    pick = 0
                    while True:
                        pick = choose(win, action, list(tools), pick, 'Runs with saved settings')
                        if pick is None:
                            break
                        tools_menu(win, tools[pick])
                else:
                    tools_menu(win, action)
                saved = prefs.read_all()
                original = dict(deepcopy(saved), monitoring='Off')
                values = deepcopy(original)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, ImportError) as error:
            message = explain(error)


def main():
    parser = argparse.ArgumentParser(prog='sampi-config', description=__doc__)
    parser.add_argument('--web', action='store_true', help='serve local preferences on loopback port 8765')
    parser.add_argument('--setup', action='store_true', help='start with the audio setup wizard')
    parser.add_argument('--show', action='store_true', help='print current settings without opening devices')
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument('--check-hardware', action='store_true', help='show missing support for saved devices')
    checks.add_argument('--install-hardware', action='store_true', help='review and install missing support for saved devices')
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error('Run sampi-config as the sampler user without sudo.')
    if args.check_hardware or args.install_hardware:
        if not support.on_pi():
            parser.error('Run this check on the Raspberry Pi.')
        try:
            values = prefs.read_all()
            prefs.validate(values)
            plan = support.plan_changes(values)
            if not plan.needed:
                print(plan.ready_message)
                return
            print(plan.summary())
            for line in plan.details():
                print(' -', line)
            if args.install_hardware:
                if input('Install this support? [y/N] ').strip().lower() not in ('y', 'yes'):
                    print('Cancelled.')
                    return
                support.execute(plan)
                print('Hardware support installed.' + (' Reboot the Pi before use.' if plan.reboot else ''))
        except (KeyboardInterrupt, EOFError):
            raise SystemExit('Hardware setup cancelled.')
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
            parser.error(explain(error))
        return
    if args.web:
        import config_web
        return config_web.run()
    if args.show:
        try:
            values = prefs.read_all()
            prefs.validate(values)
        except ValueError as error:
            parser.error(str(error))
        for section, fields in prefs.SECTIONS.items():
            print(section)
            for key, field in fields.items():
                print(f'  {field.title:24} {display(field.label(values[key]))}')
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error('Use an interactive terminal or --show')
    try:
        curses.wrapper(menu, False, args.setup)
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
