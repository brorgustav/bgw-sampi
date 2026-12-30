"""Short paths into the existing Sample actions."""
from functools import partial

from panel_forms import Form, Item

GROUPS = {
    'Layers': ('slot', 'preview', 'Layer A', 'Layer B', 'Edit A+B', 'keys', 'chord_settings'),
    'Waveform': ('wave_editor', 'trim_start', 'trim_end', 'slices'),
    'Playback': ('mode', 'pitch', 'fine', 'level', 'pan', 'velocity', 'loop',
                 'key_voice', 'glide', 'key_loop', 'transpose', 'cents'),
    'Envelope': ('attack', 'release'),
    'Files and presets': ('arm_record', 'record_pad', 'library', 'slot_presets',
                          'usb_files', 'copy', 'paste', 'sample_tools', 'sample_lock'),
    'Other': ('mute_groups', 'edit_history'),
}


def sections(keys):
    """Keep every available action, including future additions."""
    remaining = set(keys) - {'sample_groups'}
    result = []
    for name, candidates in GROUPS.items():
        items = tuple(k for k in candidates if k in remaining)
        remaining.difference_update(items)
        if items:
            result.append((name, items))
    if remaining:
        result.append(('More', tuple(k for k in keys if k in remaining)))
    return tuple(result)


class SampleMenu(Form):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.push('Sample actions', self.root)

    def root(self):
        for name, keys in sections(self.panel.pad_items()):
            yield Item(name, partial(self.push, name, partial(self.rows, keys)))

    def rows(self, keys):
        for key in keys:
            yield Item(self.panel.title(key), partial(self.open_action, key))

    def open_action(self, key):
        p = self.panel
        available = p.pad_items()
        if key not in available:
            self.message('Sample changed', 'Choose the action again')
            return
        p.tool = None
        p.groups['Pad'] = available
        p.row = available.index(key)
        p.press(3)
        if p.tool is not None:
            p.parents.append(self)
        elif p.edit:
            p.sample_return = self
