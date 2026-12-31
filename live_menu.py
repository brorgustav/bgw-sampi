"""One performance menu for terminal, LCD, MIDI and local controls."""

# Stable action IDs are separate from the labels. The saved quick_* ranks
# supply the contents of Shortcuts, including any old project-file shortcut.
ROOT = ('Pad', 'Record', 'Sequencer', 'Projects', 'Settings')
HINTS = {
    'Record': 'Capture a pad or the mix',
    'Sequencer': 'Steps, patterns, tempo',
    'Projects': 'Open, save, mix and FX',
    'Settings': 'Shortcuts and devices',
}

# Rows which expand in place. Leaf actions use the existing panel handlers.
PAGES = {
    'Record': ('arm_record', 'Input & monitor', 'Take options', 'Capture mix'),
    'Input & monitor': ('input', 'input_gain', 'monitor', 'audio_status'),
    'Take options': ('record_pad', 'record_empty', 'Take controls', 'record_settings', 'save_defaults'),
    'Take controls': ('gate_ms', 'normalize', 'trigger_db', 'preroll_ms', 'trim_db'),
    'Capture mix': ('resample', 'mix_wave'),
    'Sequencer': ('play_stop', 'record_steps', 'steps', 'Tempo & click'),
    'Tempo & click': ('tempo', 'click', 'sync'),
    'Projects': ('open_project', 'Save / Save as', 'new_bank', 'Mixer & FX', 'Import / export'),
    'Save / Save as': ('save_bank', 'copy_project', 'project_templates'),
    'Mixer & FX': ('volume', 'chord_settings', 'Space & delay', 'Tone & dynamics'),
    'Space & delay': ('reverb', 'delay', 'delay_ms', 'feedback'),
    'Tone & dynamics': ('lowpass', 'highpass', 'compressor', 'limiter', 'crusher', 'saturation'),
    'Import / export': ('import_usb', 'export_project', 'usb_files', 'library'),
    'Settings': ('Shortcuts', 'audio_config', 'controllers', 'connectivity', 'all_settings'),
}
LABELS = {
    'arm_record': 'Arm pad', 'record_empty': 'Next empty pad', 'record_settings': 'Record defaults',
    'resample': 'Mix to empty pad', 'play_stop': 'Play / stop', 'record_steps': 'Record steps',
    'steps': 'Steps & patterns', 'open_project': 'Open project', 'copy_project': 'Save a copy',
    'project_templates': 'Templates', 'import_usb': 'Import USB WAVs', 'export_project': 'Export ZIP',
    'audio_config': 'Audio', 'controllers': 'Controllers', 'connectivity': 'Connections',
    'all_settings': 'All settings', 'library': 'Sample library', 'slot_presets': 'Pad presets',
    'usb_files': 'USB files', 'sample_lock': 'Lock pad', 'copy': 'Copy pad', 'paste': 'Paste pad',
    'paste_audio': 'Paste sound only', 'keys': 'Key Mode', 'layer_balance': 'Layer balance', 'slot': 'Selected pad',
}
HELP = {
    'arm_record': 'Press a pad to record',
    'Input & monitor': 'Source, gain and monitor',
    'Take options': 'Trigger and defaults',
    'Capture mix': 'To an empty pad or WAV',
    'play_stop': 'Start or stop playback',
    'record_steps': 'Overdub pad hits',
    'steps': 'Steps, patterns and song',
    'Tempo & click': 'BPM, metronome and sync',
    'open_project': 'Browse saved projects',
    'Save / Save as': 'Save, copy or template',
    'new_bank': 'Start an empty project',
    'Mixer & FX': 'Volume, chords and FX',
    'Import / export': 'USB files and ZIP copies',
    'Shortcuts': 'Your saved shortcuts',
    'audio_config': 'Input, output, monitor',
    'controllers': 'USB HID, MIDI, gamepad',
    'connectivity': 'Bluetooth and Wi-Fi',
    'all_settings': 'Full Sampi configuration',
}


def hint(bank, category):
    if category != 'Pad':
        return HINTS[category]
    if not bank.pad_ready(bank.control_slot):
        if bank.control_slot in bank.parked_b and bank.parked_b[bank.control_slot].frames:
            return 'B saved. Enable Per-pad A/B to hear it.'
        return 'Record, load or paste'
    if bank.pad_ab:
        if bank.layers_linked:
            return f'Edit A+B. Record to {bank.edit_layer}.'
        if not bank.lengths[bank.edit_slot]:
            return f'Layer {bank.edit_layer} empty. Record or load.'
    return bank.pads[bank.setting_slot()].name or 'Trim, playback, Key Mode'


def labels(bank):
    pad = 'Edit' if bank.pad_ready(bank.control_slot) else 'Empty'
    title = f'{pad} pad {bank.control_slot+1:02}'
    if bank.pad_ab:
        title += ' ' + bank.layer_label
    return (title, 'Record', 'Sequencer', 'Project', 'Settings')
