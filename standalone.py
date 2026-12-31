"""Control-loop state for the small screens. Drawing and GPIO live elsewhere."""
import time
from pathlib import Path
from ui_errors import ERRORS
from dataclasses import replace
import audio_status
import grid_keys
import lcd_menu
import live_menu
import key_strip
import panel_controls
import controller_hints
import quick_settings
import sample_menu
import sequence_controls as sq
import sound_layers as layers
import waveform
import bgwxchords
from panel_tools import Tools, TOOLS


# Keep room for the position counter on the 16-column character display.
# Larger screens and short rows continue to use the full titles.
SHORT_TITLES = {
    'mute_groups': 'Groups', 'audio_status': 'Audio info', 'record_settings': 'Rec settings',
    'bt_live': 'BT status', 'connections': 'Devices', 'devices': 'BT devices',
    'gate_ms': 'Gate ms', 'input': 'Source', 'library': 'Library',
    'monitor': 'Monitor', 'power': 'Power', 'previous_bank': 'Prev project',
    'record_pad': 'Take', 'recovery': 'Recovery', 'save_defaults': 'Save prefs',
    'shutdown': 'Shut down', 'slices': 'Slice pads', 'startup_checks': 'Checks',
    'style': 'Pad style', 'usb_files': 'USB files', 'volume': 'Master vol',
    'wave_editor': 'Wave edit', 'mix_wave': 'Mix WAV',
}

PAGE_ACTIONS = frozenset((*TOOLS, 'wave_editor', 'pair_pads', 'slot_presets', 'sample_tools',
                          'record_settings', 'chord_settings', 'audio_status', 'connections',
                          'audio_config', 'controllers', 'connectivity', 'all_settings', 'copy_project',
                          'startup_checks', 'pair_phone'))
# Only evaluate live values for the visible part of a long submenu.
VALUE_ROWS = frozenset((*lcd_menu.GROUPS['Sample'], *grid_keys.KEY_CONTROLS, *layers.MENU,
                        *lcd_menu.GROUPS['Effects'], *lcd_menu.GROUPS['Recording'],
                        'slot','loop','keys','layer_balance','tempo','click','sync','sample_lock','chord_settings','monitor','input','input_gain','volume'))
ACTION_HINTS = {
    'preview': 'B Play sample', 'copy': 'B Copy pad', 'paste': 'B Paste to pad',
    'copy_both': 'B Copy A+B', 'paste_both': 'B Replace A+B',
    'arm_record': 'B Arm recording', 'record_pad': 'B Choose take',
    'save_defaults': 'B Save preferences', 'stop_all': 'B Stop sounds',
    'save_bank': 'B Save project', 'pair_phone': 'B Pair device',
}


class Panel(lcd_menu.Menu):
    groups = {
        'Pad': ('slot', 'preview', 'wave_editor', *layers.MENU, 'copy', 'paste', 'paste_audio', 'copy_both', 'paste_both',
                'library', 'slot_presets', 'usb_files', 'record_pad',
                'sample_tools', 'slices', *lcd_menu.GROUPS['Sample'], *grid_keys.KEY_CONTROLS,
                'mute_groups', 'edit_history', 'sample_lock', 'loop', 'chord_settings', 'keys'),
        **{key: live_menu.PAGES[key] for key in live_menu.ROOT if key != 'Pad'},
    }
    titles = dict(lcd_menu.LABELS, **{k:k for k in layers.MENU}, recovery='Startup & recovery', volume='Master volume', startup_checks='Startup checks',
                  shutdown='Shut down Pi', connections='Connections', sample_tools='Sample tools', **TOOLS, wave_editor='Wave editor', record_pad='Take on pad',
                  sample_lock=quick_settings.LABELS['sample_lock'],
                  copy_both='Copy both', paste_both='Paste both', pair_pads='Layer two pads',
                  arm_record='Arm a pad', save_bank='Save project', save_defaults='Save rec prefs',
                  slot_presets='Slot presets', page='Screen page', page_lock='Page lock', screen_light='Brightness',
                  record_settings='Recording settings', chord_settings='Chords', pair_phone='Pair phone')
    editor_items = ('Start','End','Loop start','Loop end','Zoom','Fine','Snap','Preview','Hear join','Undo trim','Clear loop','Done')

    def __init__(self, bank, gain, project, options, monitor):
        self.missing_sample = False
        self.missing_options = False
        self.missing_index = 0
        self.missing_started = 0.0
        self.back_selected = False
        self.tool = None
        self.parents = []
        self.menu_path = ()
        self.branches = {}
        self.controls = None
        self.hat_hint = self.shortcut = None
        self.restart_request = None
        self.options = dict(options)
        self.groups = {key: type(self).groups[key] for key in live_menu.ROOT}
        self.pad_actions = tuple(k for k in self.groups['Pad'] if bank.pad_ab or k not in layers.PAD_ACTIONS)
        if not bank.pad_ab:
            self.pad_actions += ('pair_pads',)
        self.groups['Pad'] = self.pad_actions
        self.shortcuts = quick_settings.order(options)
        self.available = self.groups['Pad']
        self.pages = panel_controls.pages(options)
        self.base = options['first_screen']
        self.locked = options['lock_screen']
        self.page = self.base
        self.monitor = monitor
        self.activity = time.monotonic()
        self.temporary = None
        self.expires = 0
        self.strip_until = 0
        self.strip_focus = None
        self.strip_reset = None
        self.editor = None
        self.confirm = None
        self.closing_pair = None
        self.pairing = None
        self.trust_phone = False
        self.light = self.options["screen_light"]
        self.forced_sleep = False
        self.sleeping = False
        self.detail = ()
        self.offline_menu = False
        self.levels = (0,0)
        self.last = None
        self.disarms = bank.record_button.disarms
        self.refresh_pending = True
        self.revision = 0
        self.load_generation = bank.load_generation
        self.editor_source = None
        self.trim_snap = self.fine = False
        self.zoom = 1
        from clip_editor import JoinPreview
        self.join = JoinPreview()
        self.wave_index = self.wave_focus = 0
        super().__init__(bank, gain, project)

    @property
    def at_root(self):
        return self.open and not (self.inside or self.tool or self.confirm or self.pairing or
                                  self.missing_sample or self.editor is not None)

    @property
    def modal(self):
        return self.missing_sample or self.open or self.editor is not None or self.confirm is not None or self.pairing is not None

    def touch(self):
        self.activity = time.monotonic()
        self.forced_sleep = self.sleeping = False
        self.refresh_pending = True

    def show_strip(self):
        if not self.modal:
            self.touch()
            self.b.seq.browsed_at = None
            self.until = 0
            self.strip_reset = None
            # A new strip gesture takes priority over an earlier layer
            # selection or transpose received in this same control tick.
            self.layer_notice = self.b.layer_notice
            self.transpose_notice = self.b.transpose_notice
            self.strip_focus = (self.b.trigger_count, self.b.edit_slot)
            self.strip_until = self.activity + 1.5

    def select_page(self, page):
        # A manual screen selection must be able to leave the two-line view.
        # This is a session override. Only Settings writes the preference.
        self.b.lcd_view = 'matrix'
        self.strip_until = self.until = 0
        self.temporary = None
        self.base = self.page = page
        self.touch()

    def turn(self, direction):
        if getattr(self.b, 'lcd_view', 'matrix') == 'text':
            self.select_page('Pads' if 'Pads' in self.pages else self.options['first_screen'])
        else:
            self.select_page(self.pages[(self.pages.index(self.base)+direction) % len(self.pages)])

    def follow(self, page, now):
        if self.base == 'Dashboard' and page != 'Recording':
            return  # Do not hide the dashboard on the first note.
        if self.options['auto_screen'] and not self.locked and page in self.pages:
            self.temporary = page
            self.expires = now+self.options['page_delay']

    def update_page(self, now):
        b = self.b
        key = grid_keys.strip_key(b)
        state = (b.trigger_count, b.target, b.seq.running, key, self.gain.level,
                 b.edit_slot, b.bounds(b.edit_slot), getattr(b,'midi_activity',0),
                 b.record_button.source, b.input_gain, b.levels[b.edit_slot], b.take_id, b.seq.overdub,
                 b.key_note, b.layer_slot, b.grid_slot, bool(b.key_mode_holds), b.layer_label)
        old, self.last = self.last, state
        if (old and now < self.strip_until and (old[5] != b.edit_slot or old[-1] != b.layer_label)
                and layers.pad_number(old[5]) == b.control_slot):
            # Compare A and B on the same strip without a modal popup covering
            # the waveform. The next adjustment must use the new side.
            self.show_strip()
        # A note must not flash the grid between held edits. A tap still
        # returns to the grid, and playing alone never prolongs a volume edit.
        if self.strip_until and self.strip_focus != (state[0], state[5]) and not b.recording:
            keep_chord = (b.chord_strip and self.strip_focus and self.strip_focus[1] == state[5]
                          and b.chromatic is not None and not b.slice_count)
            router = getattr(self.controls, 'keypad_router', None)
            repeat = getattr(router, 'strip_repeat', None)
            if now < self.strip_until and (key in ('attack', 'release') or keep_chord):
                self.strip_focus = (state[0], state[5])
                self.strip_until = now + 1.5
            elif now < self.strip_until and (key == 'master' or (
                    repeat and not repeat[2] and repeat[1] == grid_keys.navigation_target(b))):
                self.strip_focus = (state[0], state[5])
            else:
                self.strip_until = 0
            self.refresh_pending = True
        if old is not None and state != old:
            if not self.sleeping:
                self.refresh_pending = True
            if state[:7] != old[:7] or state[8:] != old[8:] or self.options['wake_midi']:
                self.touch()
            if b.seq.overdub and not old[12]:
                self.strip_until = 0
                self.follow('Sequence', now)
            elif (old[1] is not None and b.target is None and old[11] == b.take_id
                  and b.valid_sound(old[1]) and b.lengths[old[1]]):
                self.follow('Waveform', now)
            elif old[0] != state[0] or old[5] != state[5]:
                self.follow('Pads', now)
            elif old[2] != state[2] and state[2]:
                self.follow('Sequence', now)
            elif now >= self.strip_until:
                # The strip already shows the waveform and value. Do not
                # queue a second full-screen detour through Mixer or Waveform.
                if old[6] != state[6] or (old[3] != key and key.startswith('trim_')):
                    self.follow('Waveform', now)
                elif old[4] != state[4] or old[9:11] != state[9:11] or (
                        old[3] != key and key in ('master','level','input_gain','monitor','pan')):
                    self.follow('Mixer', now)
        armed = b.record_button.source is not None and not b.record_button.used
        if b.recording or armed:
            self.follow('Recording', now)
        if self.disarms != b.record_button.disarms:
            self.disarms = b.record_button.disarms
            if not (armed or b.recording):
                self.temporary = None
                self.strip_until = self.until = 0
                if not self.locked and 'Pads' in self.pages:
                    self.base = 'Pads'
                self.refresh_pending = True
        if self.editor is not None:
            self.page = 'Waveform'
        elif not self.locked and self.temporary and now < self.expires:
            self.page = self.temporary
        else:
            self.page = self.base
        if b.recording or armed or self.pairing:
            self.activity = now
            self.forced_sleep = False
        elif not self.options['sleep_play'] and (b.seq.running or b.active_voices or any(b.looping)):
            self.activity = now
        idle = now-self.activity
        self.sleeping = self.forced_sleep or bool(self.options['screen_sleep'] and idle >= self.options['screen_sleep'])
        light = self.options['screen_light']
        if self.options['screen_dim'] and idle >= self.options['screen_dim']:
            light = max(5, light//4)
        self.light = 0 if self.sleeping else light

    @property
    def learning_key(self):
        return bool(self.open and self.tool and self.tool.kind == 'learn_key')

    @property
    def allow_performance(self):
        return (not (self.confirm or self.pairing or self.missing_sample)
                and getattr(self.tool, 'kind', '') not in ('learn_key', 'confirm', 'text', 'working'))

    @property
    def editing_fade(self):
        return (self.open and self.inside and self.edit and not self.back_selected
                and not (self.tool or self.confirm or self.pairing or self.missing_sample)
                and self.key in ('attack', 'release'))

    def repeat_allowed(self):
        if panel_controls.confirming(self) or self.learning_key:
            return False
        if self.editor is not None:
            return self.wave_index < 5
        if not self.open:
            key = grid_keys.strip_key(self.b)
            return not self.b.arrow_modifier and key not in grid_keys.SINGLE_PRESS
        return True

    def apply_display(self, changes):
        """Apply accepted settings without resetting a temporary page on unrelated edits."""
        self.options.update(changes)
        self.pages = panel_controls.pages(self.options)
        if 'first_screen' in changes or self.base not in self.pages:
            self.base = self.options['first_screen']
            self.temporary = None
        if 'lock_screen' in changes:
            self.locked = self.options['lock_screen']
        if self.locked or not self.options['auto_screen'] or self.temporary not in self.pages:
            self.temporary = None
        self.touch()

    @property
    def section(self):
        return self.menu_path[-1] if self.menu_path else None

    def set_quick(self, values):
        items = quick_settings.order(values)
        if self.open and self.inside and self.section == 'Shortcuts':
            self.row = items.index(self.key) if self.key in items else 0
            self.back_selected = self.edit = False
            self.groups['Settings'] = items
        self.shortcuts = items
        self.options.update({key:v for key,v in values.items() if key.startswith('quick_')})

    def open_quick(self):
        self.midi_menu(True)
        if self.tool:
            return
        self.group = live_menu.ROOT.index('Settings')
        self.inside = True
        self.section_rows(('Shortcuts',))
        self.poll()

    @property
    def library_open(self):
        return bool(self.tool and self.tool.kind in ('library', 'file', 'filters') and
                    getattr(self.tool, 'library', None))

    def open_library(self):
        if self.library_open:
            self.midi_menu(False)
            return
        if self.modal:
            return
        tool = Tools(self.b, 'library')
        if tool.files and not tool.index:
            tool.index = 1
        tool.direct = True
        self.midi_menu(True)
        self.tool = tool
        self.poll()

    def finish_tool(self, tool, result):
        # A copied WAV goes back to the pads so Paste can be the next edit.
        if getattr(tool, 'direct', False) or getattr(tool, 'copied', False):
            self.midi_menu(False)
        else:
            self.close_tool()
        if result:
            if self.controls and getattr(tool, 'copied', False):
                self.controls.say(result)
            self.notice(result)

    def open_startup(self):
        from startup_recovery import Startup
        self.enter()
        self.tool = Startup(self, opening=True)
        self.poll()

    def take_restart(self):
        if self.restart_request is None:
            return
        from runtime_config import ready_to_restart
        request, self.restart_request = self.restart_request, None
        if ready_to_restart(self.b):
            return request
        self.notice('Project changed. Save first.')

    def checks(self):
        status = getattr(self.b, 'hardware_status', None)
        return status.checks if status and status.checks else ['No checks']

    def enter(self):
        self.menu_path = ()
        self.branches = {}
        self.available = self.pad_actions
        self.groups = dict(type(self).groups, Pad=self.pad_actions)
        self.back_selected = False
        self.strip_until = self.until = 0
        super().enter()

    def open_tool(self, tool):
        if self.tool is not None:
            self.parents.append(self.tool)
        self.tool = tool

    def pair_pads(self):
        from functools import partial
        from panel_forms import Form, Item
        picker = sample_menu.LayerPicker(self.b)
        form = Form()

        def select(index):
            result = picker.apply(index)
            form.direct = (self.b.chromatic, self.b.layer_slot) == (picker.first, picker.slots[index])
            return result

        form.push(picker.title, lambda: [Item(label, partial(select, i), 'B Layer pads')
                                         for i, label in enumerate(picker.labels)], kind='fields')
        self.open_tool(form)

    def close_tool(self):
        self.tool.close()
        self.tool = self.parents.pop() if self.parents else None

    def midi_menu(self, opened):
        """Jump directly to the top menu or performance view, never confirm."""
        self.touch()
        if self.pairing:
            self.pairing.stop()
            self.closing_pair = self.pairing
            self.pairing = None
        while self.tool is not None:
            if self.tool.kind == 'working' or (hasattr(self.tool, 'can_close') and not self.tool.can_close()):
                return
            self.close_tool()
        self.missing_sample = False
        self.join.stop(self.b)
        self.confirm = self.editor = None
        self.open = self.inside = self.edit = False
        self.until = 0
        self.detail = ()
        while not self.events.empty():
            self.events.get_nowait()
        if opened:
            self.enter()
            if self.offline_menu:
                self.group = tuple(self.groups).index('Settings')
        else:
            self.home()

    def move(self, dx, dy, *, held=0):
        self.touch()
        if dx == dy == 0:
            self.midi_menu(not self.modal)
        elif self.modal:
            self.navigate('A' if dx < 0 else 'B' if dx else 'X' if dy < 0 else 'Y')
        elif self.b.modifier_arrow(dx, dy):
            self.poll()
        else:
            super().move(dx, dy, held=held)

    def release(self, action):
        if action == 'Play':
            self.b.release_gate(('hat', 'play'))
        elif action == 'Record':
            self.b.record_button.release(self.b,'hat')
        elif action == sq.PLAY:
            self.b.record_button.release(self.b,'hat-sequence')

    def action(self, action, *, released=False, held=0, layer_button=None):
        if not self.b.pad_ab and action in layers.PAD_ACTIONS:
            return
        self.touch()
        b = self.b
        i = b.control_slot
        self.until = 0
        try:
            if action in layers.MENU:
                message = b.select_layer('A+B' if action == layers.LINK else action[-1], button=layer_button)
                if self.editor is not None and b.layer_label == action[-1]:
                    self.follow_wave_layer()
                elif not (self.open and b.layer_notice is b.layer_focus_notice):
                    self.notice(message)
            elif action in ('Undo latest', 'Redo latest'):
                self.notice(b.latest_edit(action == 'Redo latest'))
            elif action in panel_controls.TAPS.values():
                from pirate_buttons import MOVES
                self.move(*MOVES[next(k for k,v in panel_controls.TAPS.items() if v == action)], held=held)
            elif action == 'Menu':
                if self.modal:
                    self.navigate('A')
                else:
                    self.enter()
            elif action in ('Next page','Previous page'):
                self.turn(1 if action == 'Next page' else -1)
            elif action == 'Page lock':
                if self.page in self.pages:
                    self.base = self.page
                self.locked = not self.locked
            elif action in ('Previous pad','Next pad'):
                b.select_slot((i+(1 if action == 'Next pad' else -1))%b.slot_count)
            elif action == 'Play':
                b.trigger(i, key=('hat','play'))
            elif action == 'Record':
                if b.record_button.source == 'hat-latch':
                    if b.recording:
                        self.notice(b.record_button.press(b,'hat-latch',False))
                    else:
                        b.record_button.disarm()
                    return
                message = b.record_button.press(b,'hat')
                if b.record_button.source != 'hat' and message:
                    self.notice(message)
            elif action == 'Stop':
                b.stop()
            elif action == 'Loop':
                if not b.control_loop():
                    raise ValueError('Loop unavailable')
            elif action == 'Monitor':
                if not getattr(b,'inputs',None):
                    raise ValueError('Input disabled')
                b.inputs.toggle_monitor()
            elif action == sq.PLAY and released:
                with b.lock:
                    self.notice(sq.perform(b, action, not b.seq.running))
            elif action in sq.ACTIONS:
                self.notice(sq.perform(b, action, button='hat-sequence'))
            elif action in bgwxchords.TAPS:
                self.notice(b.chords.tap(b, action))
            elif action == 'Record mix to WAV':
                from performance_wave import toggle
                toggle(b, self.controls)
            elif action == 'Sample library':
                self.open_library()
            elif action == 'Paste' and self.library_open:
                message = self.tool.paste_sound()
                self.sync_bank()
                if self.controls:
                    self.controls.say(message)
                self.notice(message)
            elif action == 'Copy' and self.library_open:
                self.finish_tool(self.tool, self.tool.copy_sound())
            elif action == 'Copy':
                import samples
                samples.copy_slot(b, b.edit_slot)
                self.notice(f'Copied pad {layers.label(b.edit_slot)}')
            elif action == 'Shutdown':
                self.confirm = ('shutdown', i, b.version)
            elif action == 'Paste':
                self.paste(b.edit_slot)
            elif action == 'Copy both':
                import slot_presets
                self.notice(slot_presets.copy_both(b, i))
            elif action == 'Paste both':
                import slot_presets
                occupied, request = slot_presets.pair_request(b, i)
                if b.confirm_paste and occupied:
                    self.confirm = ('paste_both', i, request)
                else:
                    self.finish_paste(i, request, kind='paste_both')
            elif action == 'Wave editor':
                i = b.edit_slot
                if b.recording:
                    raise ValueError('Finish recording')
                if not b.lengths[i]:
                    self.missing_sample = True
                    self.missing_started = time.monotonic()
                    self.missing_options = False
                    return
                self.editor = i
                self.editor_source = b.audio.clips[i]
                self.wave_index, self.wave_focus, self.zoom = 0, 0, 1
        except ERRORS as exc:
            self.notice(exc)

    def paste(self, i, kind='paste'):
        if self.b.clipboard is None:
            raise ValueError('Copy a pad first')
        if self.b.confirm_paste:
            self.confirm = (kind, i, self.b.version)
        else:
            self.finish_paste(i, self.b.version, kind=kind)

    def finish_paste(self, i, version, cancel=False, kind='paste'):
        import samples
        message = 'Paste cancelled'
        if not cancel:
            try:
                if kind == 'paste_both':
                    import slot_presets
                    message = slot_presets.paste_both(self.b, i, version)
                else:
                    samples.edit(self.b, i, kind, None, expected_version=version)
                    message = f'Pasted pad {layers.label(i)}'
            except ERRORS as exc:
                message = str(exc)
        if self.controls:
            self.controls.say(message)
        self.notice(message)

    def missing_action(self, key):
        if not self.missing_options:
            if key in ('A', 'B'):
                self.missing_sample = False
            elif key == 'X':
                self.tool = Tools(self.b, 'library')
                self.missing_sample = False
            elif key == 'Y':
                self.missing_options = True
                self.missing_index = 0
            return
        if key == 'A':
            self.missing_options = False
            return
        if key in ('X', 'Y'):
            self.missing_index = (self.missing_index + (1 if key == 'Y' else -1)) % 4
            return
        if key != 'B':
            return
        action = self.missing_index
        if action == 0:
            if self.b.record_button.source is not None:
                raise ValueError('Finish current recording first')
            message = self.b.record_button.press(self.b, 'hat-latch', False)
            if self.b.record_button.source is None:
                raise ValueError(message or 'Recording unavailable')
            self.open = False
        elif action == 1:
            self.paste(self.b.edit_slot)
        elif action == 2:
            self.tool = Tools(self.b, 'usb_files')
        self.missing_sample = self.missing_options = False

    @property
    def confirm(self):
        return self._confirm

    @confirm.setter
    def confirm(self, value):
        self._confirm = value
        # A held Right that opened this menu cannot also approve the action.
        self.confirm_yes = False

    def navigate(self, key):
        self.touch()
        self.until = 0
        try:
            if self.missing_sample:
                self.missing_action(key)
                return
            if self.pairing:
                session = self.pairing
                if key == 'A':
                    session.stop()
                    if not session.is_alive():
                        self.pairing = None
                elif (session.screen[0] == 'Trust for reconnect?' and not session.cancel.is_set()
                      and not session.answer.is_set()):
                    if key in ('X', 'Y'):
                        self.trust_phone = not self.trust_phone
                    elif key == 'B':
                        session.trust = self.trust_phone
                        self.trust_phone = False
                        session.answer.set()
                elif not session.is_alive():
                    self.pairing = None
            elif self.confirm:
                op,i,version = self.confirm
                if self.open:
                    if key in ('X', 'Y'):
                        self.confirm_yes = not self.confirm_yes
                        return
                    if key == 'B' and not self.confirm_yes:
                        key = 'A'
                if key not in ('A','B'):
                    return
                self.confirm = None
                if op in ('paste', 'paste_audio', 'paste_both'):
                    self.finish_paste(i, version, cancel=key != 'B', kind=op)
                    return
                if key == 'B':
                    if op == 'save_defaults':
                        self.save('save_defaults')
                    elif op == 'shutdown':
                        import pi_power
                        b = self.b
                        with b.lock:
                            if pi_power.busy(b) or b.version != b.saved_version or version != b.version:
                                raise ValueError('Finish & save first')
                        pi_power.request('poweroff')
                    elif op == 'save_bank':
                        import storage
                        b = self.b
                        if b.version != version or b.recording:
                            raise ValueError('Project changed. Save again.')
                        saved = storage.save_current(b, b.sample_rate, self.save_target)
                        if self.controls:
                            self.controls.saved = saved
                        self.notice('Project saved')
                    else:
                        with self.b.lock:
                            if (self.b.version != version or self.b.recording or self.b.record_button.source
                                    or i != self.b.sound_slot(layers.pad_number(i))):
                                raise ValueError('Recorder changed')
                            message = self.b.record_button.press(self.b,'hat-latch',False)
                            if self.b.record_button.source == 'hat-latch':
                                self.b.trigger(layers.pad_number(i))
                                self.open = False
                            else:
                                raise ValueError(message or 'Input disabled')
            elif self.editor is not None:
                self.wave_press(key)
            elif self.open:
                self.press({'A':0,'B':3,'X':2 if self.edit else 1,'Y':1 if self.edit else 2}[key])
        except ERRORS + (ImportError,) as exc:
            self.notice(exc)

    def menu_knob(self, raw):
        """Follow the visible panel. Never synthesize a confirm press."""
        self.touch()
        if self.missing_sample or self.pairing or self.confirm:
            return
        self.until = 0
        self.back_selected = False
        try:
            if self.tool:
                self.tool.knob(raw)
            elif self.editor is not None:
                if self.editor_items[self.wave_index] in ('Start','End','Loop start','Loop end','Zoom','Fine','Snap'):
                    self.wave_press(None, raw)
            elif not self.inside:
                self.group = raw*len(self.groups)//128
            elif not self.edit:
                self.row = raw*len(self.groups[self.category])//128
            else:
                self.edit_knob(self.key, raw)
        except ERRORS as exc:
            self.notice(exc)

    def edit_knob(self, key, raw):
        from midi_settings import CC_PRESS_MIN
        import performance_cc
        b = self.b
        if key == 'input':
            import input_modes
            self.input_choice = input_modes.knob(b.inputs.modes, raw)
        elif key == 'monitor':
            with b.lock:
                performance_cc.apply(b, 'monitor_mode', None, raw)
        elif key == 'page':
            self.select_page(self.pages[raw*len(self.pages)//128])
        elif key == 'screen_light':
            self.options[key] = 5 + round(raw*95/127)
        elif key == key_strip.BALANCE:
            with b.lock:
                key_strip.adjust(b, key, raw=raw)
        elif key in ('keys','sync','sequence','click','overdub','page_lock'):
            self.adjust(key, 1 if raw >= CC_PRESS_MIN else -1)
        elif key in lcd_menu.GROUPS['Effects']:
            low,high,_ = lcd_menu.LIMITS.get(key,(0,100,1))
            value = low + round(raw*(high-low)/127)
            if value != getattr(b.bus.fx,key):
                b.set_effects(replace(b.bus.fx, **{key:value}))
        elif key == 'gate_ms':
            b.gate_ms = round(raw*60000/127)
        elif key == 'loop_launch':
            from loop_launch import MODES
            b.set_loop_launch(b.control_slot, MODES[raw*len(MODES)//128])
        elif key == 'rgb_mode':
            from rgb_matrix import MODES
            with b.lock:
                lcd_menu.live.apply(b, key, raw*len(MODES)//128)
        elif key in lcd_menu.live.CONTROLS or key in grid_keys.KEY_CONTROLS or key in ('pitch','fine','mode','loop','volume'):
            grid_keys.set_strip_value(self, raw, 'master' if key == 'volume' else key)

    def follow_wave_layer(self):
        """Switch the wave editor on a layer press, even before the next poll."""
        b, i = self.b, self.editor
        with b.lock:
            if i is None or not b.valid_sound(i) or b.audio.clips[i] is not self.editor_source:
                self.editor = None
                return False
            target = b.sound_slot(layers.pad_number(i))
            if target != i:
                self.join.stop(b)
                if not b.lengths[target]:
                    self.editor = None
                    self.notice(f'Layer {b.edit_layer} empty')
                    return False
                self.editor, self.editor_source = target, b.audio.clips[target]
                self.zoom = 1
            return True

    def wave_press(self,key,raw=None):
        if not self.follow_wave_layer():
            return
        b,i = self.b,self.editor
        if key == 'A':
            self.join.stop(b)
            self.editor = None
            return
        op = self.editor_items[self.wave_index]
        if op == 'Hear join' and key != 'B':
            if raw is None:
                if key == 'X':
                    self.join.play(b, i, self.editor_source)
                else:
                    self.join.stop(b)
            return
        if op in ('Done', 'Preview') and key != 'B':
            self.join.stop(b)
        with b.lock:
            if b.recording or not b.valid_sound(i) or not b.lengths[i] or b.audio.clips[i] is not self.editor_source:
                self.editor = None
                return
            if b.pending_take[i] is not None:
                raise ValueError('Wait for sample processing')
            if key == 'B':
                self.wave_index = (self.wave_index+1)%len(self.editor_items)
                return
            d = 1 if key == 'X' else -1
            n = b.lengths[i]
            maximum = waveform.zoom_limit(n, waveform.PANEL_COLUMNS)
            if raw is not None and op in ('Zoom','Fine','Snap'):
                if op == 'Zoom':
                    self.zoom = 1 << (raw*maximum.bit_length()//128)
                else:
                    from midi_settings import CC_PRESS_MIN
                    if op == 'Fine':
                        self.fine = raw >= CC_PRESS_MIN
                    else:
                        self.trim_snap = raw >= CC_PRESS_MIN
                return
            if op == 'Done':
                self.editor = None
            elif op == 'Zoom':
                self.zoom = min(maximum, max(1, self.zoom*2 if d>0 else self.zoom//2))
            elif op == 'Fine':
                self.fine = d>0
            elif op == 'Snap':
                self.trim_snap = d>0
            elif op == 'Preview':
                b.preview(i) if d>0 else b.stop()
            elif b.readonly or b.pads[i].locked:
                raise ValueError('Pad locked')
            elif op == 'Undo trim':
                b.undo_trim(i)
            elif op == 'Clear loop':
                b.pin_loop(i,clear=True)
            else:
                self.wave_focus = self.wave_index
                loop = op.startswith('Loop')
                edge = int(op.lower().endswith('end'))
                a,z = b.loop_bounds(i) if loop else b.bounds(i)
                low,high = (a+1,n) if edge else (0,z-1)
                old = (a,z)[edge]
                step = lcd_menu.live.trim_step(n, zoom=self.zoom, fine=self.fine)
                if raw is not None:
                    x = low + round(raw*(high-low)/127)
                    if x == old:
                        return
                    d = 1 if x > old else -1
                else:
                    x = min(high,max(low,old+d*step))
                if self.trim_snap and not self.fine and low < x < high:
                    from clip_editor import snap
                    x = snap(b.audio.clips[i][:n], x, old+1 if d>0 else low, old-1 if d<0 else high)
                if x == old:
                    return
                if loop:
                    b.remember_pad(i, 'loop_end' if edge else 'loop_start')
                    b._anchor_repeat(i)
                    b.pads[i] = replace(b.pads[i],loop_start=a if edge else x,loop_end=x if edge else z)
                    a,z = b.loop_bounds(i)
                    # Synced pads use a separate clock. Moving their one-shot
                    # cursor off the end would mix a second copy into the loop.
                    if b.looping[i] and b.starts[i] is None and not a <= b.positions[i] < z:
                        b.positions[i] = a
                    b.cue_cut(i, a, z, short_edge=edge)
                    b.version += 1
                else:
                    b.trim(i,('trim_start','trim_end')[edge],x, preview=True)

    def adjust(self,k,d):
        b = self.b
        if k == 'page':
            self.turn(d)
        elif k == 'page_lock':
            self.locked = d>0
        elif k == 'screen_light':
            self.options[k] = min(100,max(5,self.options[k]+5*d))
        elif k == key_strip.BALANCE:
            with b.lock:
                key_strip.adjust(b, k, d)
        elif k == 'overdub':
            with b.lock:
                if b.readonly:
                    raise ValueError('Read-only project')
                sq.perform(b, sq.RECORD, d > 0)
        else:
            super().adjust(k,d)

    def audio_details(self):
        """Short descriptions suitable for the character LCD."""
        b, monitor = self.b, self.monitor
        inputs = getattr(b, 'inputs', None)
        level = getattr(inputs, 'monitor_label', 'Off')
        stats = getattr(monitor, 'stats', ())
        in_loss = stats[0].counts[0] if len(stats) > 0 else 0
        out_gaps = stats[1].counts[2] if len(stats) > 1 else 0
        streams = getattr(monitor, 'streams', (None, None))
        def latency(index):
            stream = streams[index]
            return f'{stream.latency*1000:.1f} ms' if stream is not None else 'Off'
        rows = audio_status.route(b, monitor, compact=True)
        rows.insert(3, f'Monitor {level}')
        app_only = getattr(inputs, 'mode', '') in ('Apps', 'Bluetooth')
        return (*rows, 'In latency ' + ('App' if app_only else latency(0)),
                'Out latency ' + latency(1), f'In lost {in_loss}', f'Out gaps {out_gaps}')

    def value(self,k):
        b = self.b
        if k in self.branches or k in ('audio_config', 'controllers', 'connectivity', 'all_settings',
                                       'play_stop', 'record_steps', 'record_empty', 'resample', 'copy_project'):
            return 'Select'
        if k == key_strip.BALANCE:
            return key_strip.display(b, k)
        if k == layers.LINK:
            return '* Linked' if b.layers_linked else 'Link settings'
        if k in layers.ACTIONS:
            return ('* ' if b.layer_label == k[-1] else '') + b.layer_title(k[-1])
        if k == 'sample_lock':
            return quick_settings.lock_value(b, b.edit_slot)
        if k == 'monitor':
            router = getattr(b, 'inputs', None)
            return router.monitor_mode if router else 'Disabled'
        if k in TOOLS or k in ('shutdown','startup_checks','connections','record_settings','sample_tools','slot_presets','pair_pads'):
            return 'Select'
        if k == 'page':
            return self.base
        if k in ('page_lock', 'overdub'):
            return 'On' if (self.locked if k == 'page_lock' else b.seq.overdub) else 'Off'
        if k == 'screen_light':
            return str(self.options[k])+'%'
        if k == 'audio_status':
            return f'{b.sample_rate} Hz'
        if k == 'chord_settings':
            return b.chords.preset if b.chords.enabled else 'Off'
        if k == 'mix_wave':
            writer = getattr(b, 'mix_writer', None)
            return 'B Stop and save' if writer and writer.active else 'B Record output'
        if k == 'save_defaults':
            return 'Select'
        if k in ('preview','copy','paste','paste_audio','copy_both','paste_both','wave_editor','arm_record','record_pad','save_bank',
                 'pair_phone','sleep','stop_all'):
            return 'Select'
        return super().value(k)

    def record_blocked(self, slot):
        self.notice(f'Sample #{layers.label(slot, padded=False)} LOCK'.ljust(16) + 'Record blocked')

    def pad_items(self):
        b = self.b
        loaded = b.lengths[b.edit_slot]
        slot = b.setting_slot()
        if loaded:
            items = self.pad_actions
        else:
            # Even with linked edits, files and recording target one side.
            controls = (*lcd_menu.GROUPS['Sample'], *grid_keys.KEY_CONTROLS, 'loop') if b.lengths[slot] else ()
            items = ('record_pad', 'library', 'slot_presets', 'usb_files',
                     *(layers.MENU if b.pad_ab else ()), *controls, 'mute_groups', 'edit_history', 'slot')
            if b.clipboard:
                items += ('paste',)
            if b.pad_ab and b.pair_clipboard:
                items += ('paste_both',)
            if b.pads[b.edit_slot].locked:
                items += ('sample_lock',)
        if b.mix_partner is not None and b.lengths[slot]:
            items += ('layer_balance',)
        if not (b.looping[slot] or b.pads[slot].mode == 'loop' or b.control_slot in b.seq.launches):
            items = tuple(k for k in items if k != 'loop_launch')
        return items

    def menu_envelope(self):
        """Share the exact edited side and milliseconds with both renderers."""
        if (self.section != 'Envelope' or self.tool or self.back_selected
                or not self.inside or self.key not in ('attack', 'release')):
            return ()
        with self.b.lock:
            slot = self.b.setting_slot()
            if not self.b.pad_ab:
                return (('', getattr(self.b.pads[slot], self.key)),)
            return tuple(('B' if i >= layers.B_OFFSET else 'A', getattr(self.b.pads[i], self.key))
                         for i in self.b.linked_pair(slot) or (slot,))

    def section_rows(self, path=(), *, focus=None):
        """Rebuild the current branch by ID, even when a new pad hides a row."""
        category = self.category
        if category == 'Pad':
            self.available = self.pad_items()
            pages = sample_menu.layout(self.available)
            if focus:
                moved = sample_menu.path_to(pages, focus)
                if moved is not None:
                    path = moved
        else:
            pages = dict(live_menu.PAGES, Shortcuts=self.shortcuts)
        items = pages[category]
        self.menu_path = ()
        for key in path:
            if key not in items or key not in pages:
                break
            self.menu_path += (key,)
            items = pages[key]
        self.branches = {key: pages[key] for key in items if key in pages}
        self.groups[category] = items
        self.row = items.index(focus) if focus in items else 0
        self.back_selected = False

    def refresh_sample(self):
        if (self.open and self.inside and self.category == 'Pad' and not
                (self.edit or self.tool or self.editor is not None or self.confirm)
                and self.pad_items() != self.available):
            previous = self.key
            back = self.back_selected
            self.section_rows(self.menu_path, focus=previous)
            self.back_selected = back
            return previous != self.key and not back
        return False

    def press(self,pad):
        b = self.b
        if self.missing_sample or self.confirm or self.pairing or self.editor is not None:
            if pad in range(4):
                self.navigate('AXYB'[pad])
            return
        if self.tool:
            if pad in range(4):
                tool = self.tool
                result = tool.key('AXYB'[pad])
                if self.sync_bank():
                    return  # Release the keypad's menu ownership on this press.
                if result is not None and self.tool is tool:
                    self.finish_tool(tool, result)
            return
        if pad == 7:
            # Matrix shortcut to bank files, including Save bank.
            self.midi_menu(True)
            self.group = live_menu.ROOT.index('Projects')
            self.open_action('browse')
            return
        if self.edit and self.key == 'save_defaults' and pad in (1, 2):
            return
        if self.refresh_sample() and pad == 3:
            self.notice('Sample changed'.ljust(16) + 'Select again')
            return
        if not self.edit and pad in range(4):
            if self.inside and self.section and (pad == 0 or (pad == 3 and self.back_selected)):
                self.section_rows(self.menu_path[:-1], focus=self.section)
                return
            size = len(self.groups[self.category]) if self.inside else len(self.groups)
            index = self.row if self.inside else self.group
            if self.back_selected:
                self.back_selected = False
                if pad in (0, 3):
                    return super().press(0)
                index = size-1 if pad == 1 else 0
                if self.inside:
                    self.row = index
                else:
                    self.group = index
                return
            if (pad == 1 and index == 0) or (pad == 2 and index == size-1):
                self.back_selected = True
                return
        if pad == 3 and not self.inside:
            self.section_rows()
        if pad != 3 or not self.inside:
            return super().press(pad)
        key = self.key
        if key in self.branches:
            self.section_rows(self.menu_path + (key,))
        elif key in ('audio_config', 'controllers', 'connectivity', 'all_settings'):
            from panel_settings import Settings
            self.open_tool(Settings(self, category=live_menu.LABELS[key]))
        elif key in ('play_stop', 'record_steps'):
            if key == 'record_steps' and b.readonly:
                raise ValueError('Read-only project')
            sq.perform(b, sq.PLAY if key == 'play_stop' else sq.RECORD)
        elif key in ('record_empty', 'resample'):
            owner = 'resample' if key == 'resample' else 'terminal'
            if b.recording and b.owner == owner:
                b.release(owner)
            else:
                b.record_empty(owner, b.edit_slot)
            self.midi_menu(False)
        elif key in layers.MENU:
            self.action(key)
        elif ((key == 'slices' and not b.lengths[b.edit_slot])
              or (key in ('trim_start','trim_end') and not b.lengths[b.setting_slot()])):
            self.missing_sample = True
            self.missing_started = time.monotonic()
            self.missing_options = False
        elif key == 'sample_lock':
            b.toggle_sample_lock(b.edit_slot)
        elif key == 'save_defaults':
            self.confirm = ('save_defaults', b.control_slot, b.version)
        elif key == 'copy_project':
            from panel_forms import Form, Item
            project = b.project
            if not project or b.readonly:
                raise ValueError('Choose a writable project first')
            form = Form()
            def save(title=None):
                if b.project != project:
                    raise ValueError('Project changed')
                tool = Tools(b, 'copy_project')
                tool.copy_bank(title=title)
                self.tool = tool
            form.push('Save a copy', lambda: [
                Item('Automatic name', save, 'Keep current project open'),
                Item('Choose name', lambda: form.text('Name', '', save, on_back=False),
                     'Save a new ZIP in the project folder')])
            self.open_tool(form)
        elif key == 'pair_pads':
            self.pair_pads()
        elif key == 'slot_presets':
            from preset_menu import SlotPresets
            self.open_tool(SlotPresets(b, b.edit_slot))
        elif key == 'sample_tools':
            from sample_tools import SampleTools
            self.open_tool(SampleTools(b, b.edit_slot))
        elif key == 'mix_wave':
            self.midi_menu(False)
            self.action('Record mix to WAV')
        elif key in ('record_settings', 'chord_settings'):
            from panel_settings import Settings
            entry = 'chord_enabled' if key == 'chord_settings' else 'seconds'
            self.tool = Settings(self, entry_key=entry)
        elif key in TOOLS or key in ('startup_checks','save_bank','shutdown','pair_phone',
                                      'sleep','stop_all','audio_status','connections'):
            self.open_action(key)
        elif key == 'preview':
            b.preview(b.edit_slot)
        elif key == 'paste_audio':
            self.paste(b.edit_slot, key)
        elif key in ('copy_both', 'paste_both'):
            self.action(self.titles[key])
        elif key in ('copy','paste','wave_editor'):
            self.action({'copy':'Copy','paste':'Paste','wave_editor':'Wave editor'}[key])
        elif key in ('arm_record','record_pad'):
            if b.record_button.source == 'hat-latch' and not b.recording:
                b.record_button.disarm()
                self.open = False
            elif key == 'record_pad' and not b.recording:
                slot = b.edit_slot
                if b.readonly or b.input_offline:
                    b.no_record_input()
                elif b.pads[slot].locked:
                    self.record_blocked(slot)
                else:
                    self.confirm = ('record',slot,b.version)
            else:
                self.notice(b.record_button.press(b,'hat-latch',False))
                self.open = False
        else:
            super().press(pad)

    def open_action(self, key):
        """Run a shortcut or settings action without changing the menu cursor."""
        b = self.b
        if key in ('startup_checks', 'recovery'):
            from startup_recovery import Startup
            self.open_tool(Startup(self, from_settings=key == 'recovery'))
        elif key in TOOLS:
            self.open_tool(Tools(b, key))
        elif key in ('audio_status', 'connections', 'midi_status'):
            from panel_settings import Status
            self.open_tool(Status(self, key))
        elif key == 'stop_all':
            self.action('Stop')
            self.notice('Stopped')
        elif key == 'save_bank':
            if not (b.project or self.project) or b.readonly or b.recording:
                raise ValueError('No writable project or recording in progress')
            self.save_target = b.project or self.project
            self.confirm = ('save_bank', b.control_slot, b.version)
        elif key in ('previous_bank','next_bank'):
            import storage
            if not b.project:
                raise ValueError('Save a project first')
            storage.adjacent(b,b.sample_rate,1 if key=='next_bank' else -1)
            # Storage only allows a switch once settings have been saved.
            # Keep any pending launch edits available via System > Restart.
            from runtime_config import defer_restart
            defer_restart(b)
            if self.controls:
                self.controls.saved = b.saved_version
                self.controls.say('Opened ' + Path(b.project).name)
        elif key == 'shutdown':
            self.action('Shutdown')
        elif key == 'pair_phone':
            from bluetooth_audio import PairSession
            if self.closing_pair and self.closing_pair.is_alive():
                raise ValueError('Pairing still closing')
            self.trust_phone = False
            self.pairing = PairSession()
            self.pairing.start()
        elif key == 'bt_input':
            if not getattr(b,'inputs',None):
                raise ValueError('Input disabled')
            b.inputs.switch('Bluetooth')
            if self.controls:
                self.controls.virtual = b.inputs.virtual
            self.notice('Bluetooth input')
        elif key == 'sleep':
            if b.recording:
                raise ValueError('Recording active')
            self.midi_menu(False)
            if not self.modal:
                self.forced_sleep = True
        else:
            raise ValueError('Unknown sampler action')

    def title(self,key):
        if key in self.branches:
            return key
        if key == 'play_stop':
            return 'Stop playback' if self.b.seq.running else 'Play / stop'
        if key == 'record_steps' and self.b.seq.overdub:
            return 'Stop overdub'
        if key in ('record_empty', 'resample') and self.b.recording:
            if self.b.owner == ('resample' if key == 'resample' else 'terminal'):
                return 'Finish take'
        if key == 'record_pad' and self.category == 'Pad':
            return 'Record here'
        if key == 'mix_wave':
            writer = getattr(self.b, 'mix_writer', None)
            return 'Stop mix WAV' if writer and writer.active else 'Record mix to WAV'
        if key == 'arm_record' and self.b.record_button.source:
            return 'Finish take' if self.b.recording else 'Cancel arm'
        if key == 'monitor':
            return 'Monitor mode'
        if key == 'devices':
            return 'Bluetooth devices'
        if key == 'input':
            return 'Input source'
        if key in live_menu.LABELS:
            return live_menu.LABELS[key]
        if key in lcd_menu.live.CONTROLS:
            return lcd_menu.live.CONTROLS[key].label
        return self.titles.get(key,key.replace('_',' ').title())

    def quick_label(self, key):
        label = self.title(key)
        if key in ('volume', 'tempo', 'input', 'monitor', 'sample_lock'):
            return f'{label}  {self.value(key)}'
        return label

    @property
    def menu_links(self):
        """Return row indices so similar captions cannot mark unrelated actions."""
        if self.confirm or self.pairing or self.missing_sample or self.editor is not None:
            return ()
        if self.tool:
            return getattr(self.tool, 'menu_links', ())
        if self.at_root:
            return tuple(range(len(self.groups)))
        if self.open and self.inside:
            return tuple(i for i, key in enumerate(self.groups[self.category])
                         if key in self.branches or key in PAGE_ACTIONS)
        return ()

    def value_rows(self, rows, selected):
        labels = list(rows)
        keys = self.groups[self.category]
        start = min(max(0,self.row-3),max(0,len(keys)-5))
        with self.b.lock:
            for j in range(start,min(len(keys),start+6)):
                key = keys[j]
                if key in VALUE_ROWS:
                    value = selected if j == self.row else self.value(key)
                    labels[j] += '  ' + str(value)
        return tuple(labels)

    def sync_bank(self):
        if self.load_generation == self.b.load_generation:
            return False
        self.load_generation = self.b.load_generation
        self.last = self.temporary = None  # New trim bounds are not a wave edit.
        self.strip_until = 0
        if not self.locked and 'Pads' in self.pages:
            self.base = 'Pads'
        self.page = self.base
        self.midi_menu(False)
        return True

    def poll(self):
        # Publish only after the control loop has applied the input and rebuilt
        # the menu. A single event covers a burst of MIDI or button changes.
        before = self.page, self.light, self.detail, self.shortcut
        # MIDI and GPIO can play between UI polls. Close the browser here,
        # never from their callbacks or the WAV reader.
        if self.library_open and self.tool.library.interrupted:
            self.midi_menu(False)
        steps = self.b.library_steps
        if steps.button or steps.pending or steps.job:
            if self.modal or self.b.dialog_open or (self.controls and not self.controls.on_grid):
                steps.cancel()
            if steps.pending or steps.job:
                steps.poll(self.b)
        self.sync_bank()  # Also catch terminal and MIDI Program Change loads.
        self._update()
        self.shortcut = (controller_hints.current(self.b, self.controls)
                         if not self.modal and not self.detail and self.light else None)
        if self.refresh_pending or before != (self.page, self.light, self.detail, self.shortcut):
            self.refresh_pending = False
            self.revision += 1
            for name in ('lcd_wake', 'rgb_wake'):
                wake = getattr(self.b, name, None)
                if wake is not None:
                    wake.set()

    def _update(self):
        self.offline_menu = False
        now = time.monotonic()
        if self.editor is not None:
            self.follow_wave_layer()
        self.update_page(now)
        moved = self.b.seq.browsed_at
        if moved != getattr(self, 'step_moved', None):
            self.step_moved = moved
            if moved is not None:
                self.touch()
                self.strip_until = self.until = 0
                if self.tool and self.tool.kind == 'steps':
                    self.tool.field = None
                    self.tool.focus_cursor()
        if power := self.b.power_notice:
            self.display = power.title, power.detail
            self.detail = (power.title, (power.detail,), 0, '')
            return
        blocked = self.b.blocked_record
        if blocked is not getattr(self, 'blocked_record', None):
            self.blocked_record = blocked
            if blocked and not self.modal and now - blocked[0] < 2:
                self.touch()
                self.record_blocked(blocked[1])
        # The recorder already names its destination. Changing to B just before
        # arming must not cover the meter, even if both events arrive in one poll.
        taking = self.page == 'Recording' and (self.b.recording or self.b.record_button.source is not None)
        if taking and self.until == getattr(self, 'layer_focus_until', None):
            self.until = 0
        event = self.b.layer_notice
        if event is not getattr(self, 'layer_notice', None):
            self.layer_notice = event
            redundant = taking and event is self.b.layer_focus_notice
            if event and not redundant and not self.modal and now - event[0] < 2:
                self.touch()
                self.strip_until = 0
                self.notice(event[1])
                if event is self.b.layer_focus_notice:
                    self.layer_focus_until = self.until
            elif not event:
                self.until = 0
        event = self.b.tempo_notice
        if event and event is not getattr(self, 'tempo_notice', None):
            self.tempo_notice = event
            if not self.modal and now - event[0] < 2:
                self.touch()
                self.notice('Tap tempo'.ljust(16) + event[1])
        event = self.b.transpose_notice
        if event is not getattr(self, 'transpose_notice', None):
            self.transpose_notice = event
            if not event and self.until == getattr(self, 'transpose_until', None):
                self.until = 0
            if event and not self.modal and now - event[0] < 2:
                self.touch()
                self.notice(event[1].ljust(16) + event[2])
                self.transpose_until = self.until
        event = self.b.library_notice
        if (event and event is not getattr(self, 'library_notice', None)
                and not self.b.recording and not self.modal):
            self.library_notice = event
            self.notice(event[1].ljust(16) + event[2][:16])
        event = self.b.capture_notice
        if event is not getattr(self, 'capture_notice', None) and not self.modal:
            self.capture_notice = event
            if event:
                self.notice(event[0].ljust(16) + event[1])
        self.refresh_sample()
        try:
            super().poll()
        except ERRORS as exc:
            self.notice(exc)
        error = self.b.record_error
        if error is not getattr(self, 'record_error', None):
            self.record_error = error
            if error and now - error[0] < 2:
                self.touch()
                self.strip_until = 0
                self.notice(error[1].ljust(16) + error[2])
                self.error_until = self.until
            elif self.until == getattr(self, 'error_until', None):
                self.until = 0
                if not self.open:
                    self.home()
        if error and self.until == getattr(self, 'error_until', None) and now < self.until:
            self.display = error[1:]
            self.detail = (error[1], (error[2],), 0, '')
            return
        if self.missing_sample:
            if now < self.until:
                self.detail = ('Sampi', self.display, 0, '')
                return
            self.display = ('ERROR 404', 'SAMPLE NOT FOUND')
            if self.missing_options:
                items = ('Record', 'Paste', 'Import USB', 'Back')
                self.detail = ('Empty pad', items, self.missing_index, 'X/Y Move B Open A Back')
                self.display = ('Empty pad', items[self.missing_index])
            else:
                self.detail = (self.display[0], (self.display[1],), 0, 'X Library Y Options')
                if now - self.missing_started >= 2.5:
                    self.display = ('ERROR 404', 'X Lib Y Options')
        elif self.tool and not (self.confirm or self.pairing) and now >= self.until:
            self.detail = self.tool.screen()
            title,items,index,hint = self.detail
            count = f'{index+1}/{len(items)} ' if len(items) > 1 else ''
            self.display = (self.tool.character(self.detail, now) if hasattr(self.tool, 'character')
                            else ((count+title)[:16],items[index][:16]))
        elif self.pairing:
            lines = self.pairing.screen
            if lines[0] == 'Trust for reconnect?':
                choices = ('Skip trust', 'Trust device')
                index = int(self.trust_phone)
                self.detail = ('Trust device?', choices, index, lines[1] + ' ' + lines[2])
                self.display = (('Trust? ' + lines[1])[:16], choices[index][:10] + ' ' + lines[2][-5:])
            else:
                self.detail = ('Bluetooth',tuple(lines),0,'A Back')
                self.display = (lines[0][:16],(lines[1] if len(lines)>1 else 'A Back')[:16])
        elif self.confirm:
            op, slot, _ = self.confirm
            text = {'shutdown': 'Power off Pi?', 'save_bank': 'Save project?', 'save_defaults': 'Save rec prefs?'}.get(
                op, f'{op.title()} pad {layers.label(slot)}?')
            if op == 'paste_both':
                text = f'Paste {slot+1:02} A+B?'
            if self.open:
                yes = {'shutdown':'Power off', 'record':'Record here', 'save_bank':'Save project',
                       'save_defaults':'Save preferences'}.get(op, 'Paste')
                self.display = (text[:16], ('> ' + (yes if self.confirm_yes else 'Cancel'))[:16])
                target = 'Both layers' if op == 'paste_both' else ''
                if op in ('paste', 'paste_audio', 'record') and self.b.has_b:
                    target = 'Layer B' if slot >= layers.B_OFFSET else 'Layer A'
                self.detail = (text, ('Cancel', yes), int(self.confirm_yes), target or 'A Back  B Choose')
            else:
                self.display = (text,'A Back  B Yes')
                self.detail = ('Confirm', (text,), 0, self.display[1])
        elif (now < self.until and self.until == getattr(self, 'layer_focus_until', None)
              and not self.modal and self.page == 'Pads' and self.b.lcd_view != 'text'):
            # Keep the character message, but leave the interactive grid in view.
            self.detail = ()
        elif taking and not self.modal:
            # A short status message must not replace the live recording meters.
            self.detail = ()
        elif now < self.until:
            self.detail = ('Sampi',self.display,0,'')
        elif self.editor is not None:
            b,i = self.b,self.editor
            op = self.editor_items[self.wave_index]
            if b.recording or not b.valid_sound(i) or not b.lengths[i] or b.audio.clips[i] is not self.editor_source:
                self.editor = None
                return
            a,z = b.bounds(i)
            lo,hi = b.loop_bounds(i)
            value = {'Start':a,'End':z,'Loop start':lo,'Loop end':hi,'Zoom':str(self.zoom)+'x',
                     'Fine':self.fine,'Snap':self.trim_snap,
                     'Hear join':'X play  Y stop'}.get(op,'X apply')
            self.display = (f'{layers.label(i)} {op}',str(value))
            self.detail = ()
        elif self.open:
            if self.inside:
                rows = tuple(self.title(k) for k in self.groups[self.category])
                with self.b.lock:
                    value = str(self.value(self.key))
                name = self.section or live_menu.labels(self.b)[self.group]
                if self.category == 'Pad':
                    name = sample_menu.heading(self.b, self.section, self.key)
                label = rows[self.row]
                if self.section == 'Shortcuts':
                    rows = tuple(self.quick_label(k) for k in self.shortcuts)
                else:
                    rows = self.value_rows(rows, value)
                info = ('Edit  ' if self.edit else '')+value
                hint = info
                if self.key in VALUE_ROWS:
                    hint = 'X/Y adjust  B done' if self.edit else 'A Back  B adjust'
                    if self.key in layers.MENU:
                        hint = 'B Link edits' if self.key == layers.LINK else 'B Edit this layer'
                    elif self.key == 'chord_settings':
                        hint = 'A Back  B Open'
                    elif self.key == 'input' and self.edit:
                        hint = 'X/Y adjust  B apply'
                elif value == 'Select':
                    hint = ACTION_HINTS.get(self.key, 'A Back  B Open')
                    if self.key in ('arm_record','record_pad') and self.b.record_button.source:
                        hint = 'B Finish take' if self.b.recording else 'B Cancel arm'
                if self.key == 'sample_lock':
                    verb = 'Unlock' if self.b.pads[self.b.edit_slot].locked else 'Lock'
                    hint = f'B {verb} sample #{layers.label(self.b.edit_slot, padded=False)}'
                    info += f'  B {verb}'
                if self.section == 'Shortcuts' and self.key in ('volume', 'tempo', 'input', 'monitor'):
                    if self.edit:
                        hint = 'X/Y adjust  B apply' if self.key == 'input' else 'X/Y adjust  B done'
                    else:
                        hint = 'B change source' if self.key == 'input' else 'B adjust'
                if self.category == 'Pad' and not self.section:
                    hint = sample_menu.description(self.b, self.key)
                elif not self.section and self.key in live_menu.HELP:
                    if not (self.key == 'arm_record' and self.b.record_button.source):
                        hint = live_menu.HELP[self.key]
                elif self.category == 'Pad' and self.key == 'wave_editor':
                    hint = f'B Edit waveform {self.b.edit_layer}' if self.b.pad_ab else 'B Edit waveform'
                self.detail = (name,rows,self.row,hint)
                count = f'{self.row+1}/{len(rows)+1} '
                if len(count + label) > 16:
                    label = SHORT_TITLES.get(self.key, label)
                self.display = ((count + label)[:16], info[:16])
            else:
                labels = live_menu.labels(self.b)
                self.detail = ('Sampi menu',labels,self.group,live_menu.hint(self.b, self.category))
                count, name = f'{self.group+1}/{len(labels)+1}', labels[self.group]
                self.display = ((count+' '+name, 'A Back  B Open') if len(count+' '+name) <= 16
                                else (count+' A Back B OK', name[:16]))
            title, items, index, hint = self.detail
            if self.back_selected:
                index, hint = len(items), 'B Return'
                self.display = (f'{len(items)+1}/{len(items)+1} Back', hint)
            self.detail = (title, items + ('Back',), index, hint)
        else:
            self.detail = ()
        # Reconnection is background work. Only cover an idle home screen.
        # Keep a visible route to Settings even when Page has been remapped.
        if ('output' in self.monitor.reconnecting and not self.modal and not self.detail
                and now >= self.strip_until and not self.b.record_button.source
                and not self.b.recording and not getattr(self.b, 'keypad_menu', None)):
            issue = getattr(self.monitor, 'speaker_issue', None)
            self.offline_menu = bool(getattr(self.controls, 'headless', False))
            if self.offline_menu:
                rows = (issue.title, issue.hint) if issue else ('Retrying ' + self.monitor.reconnecting,)
                hint = 'Right opens menu'
            else:
                rows = (issue.title if issue else self.monitor.reconnecting,)
                hint = issue.hint if issue else 'Retrying'
            self.detail = ('Audio offline', rows, 0, hint)
            self.display = (issue.title if issue else 'Audio offline', hint)

    def close(self):
        self.b.library_steps.close()
        if self.closing_pair:
            self.closing_pair.join()
        if self.tool is not None:
            self.tool.close()
        for parent in reversed(self.parents):
            parent.close()
        self.parents.clear()
        if self.pairing:
            self.pairing.stop()
            self.pairing.join()
