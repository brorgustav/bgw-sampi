"""Control-loop state for the small screens. Drawing and GPIO live elsewhere."""
import time
from pathlib import Path
from ui_errors import ERRORS
from dataclasses import replace
import audio_settings
import grid_keys
import lcd_menu
import live_menu
import panel_controls
import quick_settings
import sequence_controls as sq
from panel_tools import Tools, TOOLS


# Keep occasional live actions with the corresponding saved settings.
LIVE_GROUPS = {
    'Audio': (*lcd_menu.GROUPS['Sound'], 'audio_status'),
    'Storage': ('save_bank', 'previous_bank', 'next_bank'),
    'Interface': ('style', 'page', 'page_lock', 'auto_screen', 'screen_light',
                  'rgb_mode', 'rgb_brightness', 'sleep'),
    'MIDI & Controllers': ('last_note', 'first_note', 'cc_mode'),
    'Bluetooth': ('devices', 'bt_status', 'pair_phone', 'bt_input', 'bt_live'),
    'System': ('connections', 'audio_status', 'version', 'stop_all', 'power', 'recovery', 'shutdown'),
}


# Keep room for the position counter on the 16-column character display.
# Larger screens and short rows continue to use the full titles.
SHORT_TITLES = {
    'mute_groups': 'Groups', 'audio_status': 'Audio info', 'auto_screen': 'Follow', 'bt_input': 'BT input',
    'bt_live': 'BT status', 'connections': 'Devices', 'devices': 'BT devices',
    'gate_ms': 'Gate ms', 'input': 'Source', 'library': 'Library',
    'monitor': 'Monitor', 'power': 'Power', 'previous_bank': 'Prev bank',
    'record_pad': 'Take', 'recovery': 'Recovery', 'save_defaults': 'Save prefs',
    'shutdown': 'Shut down', 'slices': 'Slice pads', 'startup_checks': 'Checks',
    'style': 'Pad style', 'usb_files': 'USB files', 'volume': 'Master vol',
    'wave_editor': 'Wave edit',
}


class Panel(lcd_menu.Menu):
    live_groups = LIVE_GROUPS
    groups = {
        'Quick': quick_settings.DEFAULT,
        'Pad': ('slot', 'preview', 'wave_editor', 'copy', 'paste', 'library', 'usb_files',
                'slices', *lcd_menu.GROUPS['Sample'], 'mute_groups', 'loop', 'keys'),
        'Record': ('arm_record', 'record_pad', 'input', 'input_gain', 'monitor',
                   *lcd_menu.GROUPS['Recording'], 'save_defaults'),
        'Banks': ('browse',),
        'Sequencer': ('steps',),
        'Effects': lcd_menu.GROUPS['Effects'],
        'Settings': (),
    }
    titles = dict(lcd_menu.LABELS, recovery='Startup & recovery', volume='Master volume', startup_checks='Startup checks',
                  shutdown='Shut down Pi', connections='Connections', **TOOLS, wave_editor='Wave editor', record_pad='Take on pad',
                  arm_record='Arm a pad', save_bank='Save bank', save_defaults='Save rec prefs',
                  page_lock='Page lock', screen_light='Brightness', auto_screen='Follow activity',
                  bt_input='Use BT input', pair_phone='Pair phone', bt_status='BT route')
    editor_items = ('Start','End','Loop start','Loop end','Zoom','Fine','Snap','Preview','Hear join','Undo trim','Clear loop','Done')

    def __init__(self, bank, gain, project, options, monitor):
        self.missing_sample = False
        self.missing_options = False
        self.missing_index = 0
        self.missing_started = 0.0
        self.back_selected = False
        self.tool = None
        self.live_parent = None
        self.controls = None
        self.restart_request = None
        self.options = dict(options)
        self.groups = {key: type(self).groups[key] for key in live_menu.ROOT}
        self.groups['Quick'] = quick_settings.order(options)
        self.pages = panel_controls.pages(options)
        self.base = options['first_screen']
        self.locked = options['lock_screen']
        self.page = self.base
        self.monitor = monitor
        self.activity = time.monotonic()
        self.temporary = None
        self.expires = 0
        self.editor = None
        self.confirm = None
        self.closing_pair = None
        self.pairing = None
        self.light = self.options["screen_light"]
        self.forced_sleep = False
        self.sleeping = False
        self.detail = ()
        self.levels = (0,0)
        self.last = None
        self.disarms = bank.record_button.disarms
        self.refresh_pending = True
        self.revision = 0
        self.editor_source = None
        self.trim_snap = self.fine = False
        self.zoom = 1
        from clip_editor import JoinPreview
        self.join = JoinPreview()
        self.wave_index = 0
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

    def turn(self, direction):
        self.base = self.pages[(self.pages.index(self.base)+direction) % len(self.pages)]
        self.temporary = None
        self.page = self.base

    def follow(self, page, now):
        if self.options['auto_screen'] and not self.locked and page in self.pages:
            self.temporary = page
            self.expires = now+self.options['page_delay']

    def update_page(self, now):
        b = self.b
        key = grid_keys.strip_key(b)
        state = (b.trigger_count, b.target, b.seq.running, key, self.gain.level,
                 b.control_slot, b.bounds(b.control_slot), getattr(b,'midi_activity',0),
                 b.record_button.source, b.input_gain, b.levels[b.control_slot], b.take_id)
        old, self.last = self.last, state
        if old is not None and state != old:
            if not self.sleeping:
                self.refresh_pending = True
            if state[:7] != old[:7] or state[8:] != old[8:] or self.options['wake_midi']:
                self.touch()
            if old[1] is not None and b.target is None and old[11] == b.take_id and b.lengths[old[1]]:
                self.follow('Waveform', now)
            elif old[0] != state[0] or old[5] != state[5]:
                self.follow('Pads', now)
            elif old[6] != state[6] or (old[3] != key and key.startswith('trim_')):
                self.follow('Waveform', now)
            elif old[2] != state[2] and state[2]:
                self.follow('Sequence', now)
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

    def repeat_allowed(self):
        if self.pairing or self.confirm or (self.tool and self.tool.kind=='confirm'):
            return False
        if self.editor is not None:
            return self.wave_index < 5
        if not self.open:
            return grid_keys.strip_key(self.b) not in ('menu','input_source','normalize','velocity','mute','solo','loop','free_loop')
        return True

    def set_quick(self, values):
        items = quick_settings.order(values)
        if self.open and self.inside and self.category == 'Quick':
            self.row = items.index(self.key) if self.key in items else 0
            self.back_selected = self.edit = False
        self.groups['Quick'] = items
        self.options.update({key:v for key,v in values.items() if key.startswith('quick_')})

    def open_quick(self):
        self.midi_menu(True)
        if self.tool:
            return
        self.group = tuple(self.groups).index('Quick')
        self.inside = True
        self.poll()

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
        self.notice('Bank changed. Save first.')

    def checks(self):
        status = getattr(self.b, 'hardware_status', None)
        return status.checks if status and status.checks else ['No checks']

    def enter(self):
        self.back_selected = False
        self.until = 0
        super().enter()

    def open_live(self, category):
        """Keep the saved-settings cursor while a live page is active."""
        if self.live_parent:
            raise ValueError('Return to Settings before opening live controls.')
        self.live_parent, self.tool = self.tool, None
        self.live_cursor = (self.group, self.row, self.inside)
        self.group = live_menu.ROOT.index('Settings')
        self.live_title = category + ' / Live'
        self.groups['Settings'] = self.live_groups[category]
        self.inside, self.row, self.back_selected = True, 0, False

    def leave_live(self):
        self.tool, self.live_parent = self.live_parent, None
        self.groups['Settings'] = ()
        self.group, self.row, self.inside = self.live_cursor
        self.edit = self.back_selected = False

    def midi_menu(self, opened):
        """Jump directly to the top menu or performance view, never confirm."""
        self.touch()
        if self.pairing:
            self.pairing.stop()
            self.closing_pair = self.pairing
            self.pairing = None
        if self.tool:
            if self.tool.kind == 'working':
                return
            if getattr(self.tool, 'changes', ()) or getattr(self.tool, 'restart_pending', False):
                self.tool.ask_exit()
                return
            self.tool.close()
            self.tool = None
        if self.live_parent:
            self.leave_live()
            self.tool.close()
            self.tool = None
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
        else:
            self.home()

    def move(self, dx, dy):
        self.touch()
        if dx == dy == 0:
            self.midi_menu(not self.modal)
        elif self.modal:
            self.navigate('A' if dx < 0 else 'B' if dx else 'X' if dy < 0 else 'Y')
        else:
            super().move(dx,dy)

    def release(self, action):
        if action == 'Play':
            self.b.release_gate(('hat', 'play'))
        elif action == 'Record':
            self.b.record_button.release(self.b,'hat')

    def action(self, action):
        self.touch()
        b = self.b
        i = b.control_slot
        self.until = 0
        try:
            if action in panel_controls.TAPS.values():
                from pirate_buttons import MOVES
                self.move(*MOVES[next(k for k,v in panel_controls.TAPS.items() if v == action)])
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
                b.select_slot((i+(1 if action == 'Next pad' else -1))%16)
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
                self.adjust('loop', -1 if b.looping[i] else 1)
            elif action == 'Monitor':
                if not getattr(b,'inputs',None):
                    raise ValueError('Input disabled')
                b.inputs.toggle_monitor()
            elif action in sq.ACTIONS:
                self.notice(sq.perform(b, action))
            elif action == 'Copy':
                import samples
                samples.copy_slot(b,i)
                self.notice(f'Copied pad {i+1:02}')
            elif action == 'Shutdown':
                self.confirm = ('shutdown', i, b.version)
            elif action == 'Paste':
                if b.clipboard is None:
                    raise ValueError('Copy a pad first')
                self.confirm = ('paste', i, b.version)
            elif action == 'Wave editor':
                if b.recording:
                    raise ValueError('Finish recording')
                if not b.lengths[i]:
                    self.missing_sample = True
                    self.missing_started = time.monotonic()
                    self.missing_options = False
                    return
                self.editor = i
                self.editor_source = b.audio.clips[i]
                self.wave_index, self.zoom = 0,1
        except (ValueError,RuntimeError,OSError) as exc:
            self.notice(exc)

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
            if self.b.clipboard is None:
                raise ValueError('Copy a pad first')
            self.confirm = ('paste', self.b.control_slot, self.b.version)
        elif action == 2:
            self.tool = Tools(self.b, 'usb_files')
        self.missing_sample = self.missing_options = False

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
                elif session.screen[0] == 'Trust for reconnect?' and key in ('B','Y'):
                    session.trust = key == 'B'
                    session.answer.set()
                elif not session.is_alive():
                    self.pairing = None
            elif self.confirm:
                op,i,version = self.confirm
                if key not in ('A','B'):
                    return
                self.confirm = None
                if key == 'B':
                    import samples
                    if op == 'shutdown':
                        import subprocess
                        b = self.b
                        with b.lock:
                            if (b.recording or b.record_button.source or any(b.pending_take)
                                    or b.version != b.saved_version or version != b.version
                                    or getattr(getattr(b, 'mix_writer', None), 'active', False)):
                                raise ValueError('Finish & save first')
                        try:
                            subprocess.run(['systemctl', '--no-ask-password', '--no-block', 'poweroff'],
                                           check=True, timeout=4)
                        except subprocess.SubprocessError as exc:
                            raise ValueError('Shutdown failed') from exc
                    elif op == 'paste':
                        samples.edit(self.b,i,'paste',None,expected_version=version)
                        self.notice(f'Pasted pad {i+1:02}')
                    else:
                        with self.b.lock:
                            if self.b.version != version or self.b.recording or self.b.record_button.source:
                                raise ValueError('Recorder changed')
                            self.b.record_button.press(self.b,'hat-latch',False)
                            if self.b.record_button.source == 'hat-latch':
                                self.b.trigger(i)
                                self.open = False
                            else:
                                raise ValueError('Input disabled')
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
            self.base = self.page = self.pages[raw*len(self.pages)//128]
            self.temporary = None
        elif key == 'screen_light':
            self.options[key] = 5 + round(raw*95/127)
        elif key in ('keys','sync','sequence','click','overdub','page_lock','auto_screen','cc_mode'):
            self.adjust(key, 1 if raw >= CC_PRESS_MIN else -1)
        elif key in lcd_menu.GROUPS['Effects']:
            low,high,_ = lcd_menu.LIMITS.get(key,(0,100,1))
            value = low + round(raw*(high-low)/127)
            if value != getattr(b.bus.fx,key):
                b.set_effects(replace(b.bus.fx, **{key:value}))
        elif key == 'gate_ms':
            b.gate_ms = round(raw*60000/127)
        elif key == 'rgb_mode':
            from rgb_matrix import MODES
            with b.lock:
                lcd_menu.live.apply(b, key, raw*len(MODES)//128)
        elif key in lcd_menu.live.CONTROLS or key in ('pitch','fine','mode','loop','volume'):
            grid_keys.set_strip_value(self, raw, 'master' if key == 'volume' else key)

    def wave_press(self,key,raw=None):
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
            if b.recording or not b.lengths[i] or b.audio.clips[i] is not self.editor_source:
                self.editor = None
                return
            if b.pending_take[i] is not None:
                raise ValueError('Wait for sample processing')
            if key == 'B':
                self.wave_index = (self.wave_index+1)%len(self.editor_items)
                return
            d = 1 if key == 'X' else -1
            n = b.lengths[i]
            if raw is not None and op in ('Zoom','Fine','Snap'):
                if op == 'Zoom':
                    self.zoom = 1 << (raw*11//128)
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
                self.zoom = min(1024, max(1, self.zoom*2 if d>0 else self.zoom//2))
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
                    b._anchor_repeat(i)
                    b.pads[i] = replace(b.pads[i],loop_start=a if edge else x,loop_end=x if edge else z)
                    a,z = b.loop_bounds(i)
                    # Synced pads use a separate clock. Moving their one-shot
                    # cursor off the end would mix a second copy into the loop.
                    if b.looping[i] and b.starts[i] is None and not a <= b.positions[i] < z:
                        b.positions[i] = a
                    b.cue_cut(i, a, z, edge)
                    b.version += 1
                else:
                    b.trim(i,('trim_start','trim_end')[edge],x, preview=True)

    def adjust(self,k,d):
        if k == 'startup_checks':
            self.check_index = (getattr(self, 'check_index', 0)+d) % len(self.checks())
            return
        if k == 'audio_status':
            self.audio_status_index = (getattr(self, 'audio_status_index', 0)+d) % len(self.audio_details())
            return
        if k == 'connections':
            self.connection_index = (getattr(self,'connection_index',0)+d)%4
            return
        b = self.b
        if k == 'page':
            self.turn(d)
        elif k == 'page_lock':
            self.locked = d>0
        elif k == 'screen_light':
            self.options[k] = min(100,max(5,self.options[k]+5*d))
        elif k == 'auto_screen':
            self.options[k] = d>0
            self.temporary = None
        elif k == 'cc_mode':
            b.cc_mode = 'value' if d>0 else 'toggle'
        elif k == 'overdub':
            with b.lock:
                if b.readonly:
                    raise ValueError('Read-only bank')
                sq.perform(b, sq.RECORD, d > 0)
        else:
            super().adjust(k,d)

    def audio_details(self):
        """Short descriptions suitable for the character LCD."""
        b, monitor = self.b, self.monitor
        inputs = getattr(b, 'inputs', None)
        mode = getattr(inputs, 'mode', 'Off')
        level = getattr(inputs, 'monitor_label', 'Off')
        stats = getattr(monitor, 'stats', ())
        in_loss = stats[0].counts[0] if len(stats) > 0 else 0
        out_gaps = stats[1].counts[2] if len(stats) > 1 else 0
        streams = getattr(monitor, 'streams', (None, None))
        def latency(index):
            stream = streams[index]
            return f'{stream.latency*1000:.1f} ms' if stream is not None else 'Off'
        return (f'{b.sample_rate} Hz', f'Buffer {monitor.block} fr',
                f'Input {mode}', f'Monitor {level}',
                f'In lost {in_loss}', f'Out gaps {out_gaps}',
                'In ' + str(monitor.names[0]), 'Out ' + str(monitor.names[1]),
                'In latency ' + latency(0), 'Out latency ' + latency(1),
                'Mic ' + audio_settings.stream_channels(streams[0]),
                'Out ' + audio_settings.stream_channels(streams[1]))

    def value(self,k):
        b = self.b
        if k == 'monitor':
            router = getattr(b, 'inputs', None)
            return router.monitor_mode if router else 'Disabled'
        if k == 'startup_checks':
            return self.checks()[getattr(self, 'check_index', 0) % len(self.checks())]
        if k in TOOLS or k in ('shutdown','recovery'):
            return 'Select'
        if k == 'page':
            return self.base
        if k in ('page_lock','auto_screen','overdub'):
            return 'On' if {'page_lock':self.locked,'auto_screen':self.options['auto_screen'],
                            'overdub':b.seq.overdub}[k] else 'Off'
        if k == 'screen_light':
            return str(self.options[k])+'%'
        if k == 'cc_mode':
            return b.cc_mode
        if k == 'last_note':
            return str(b.last_midi_note[2] if b.last_midi_note else 'No notes')
        if k == 'first_note':
            return str(b.first_play_note(b.last_note_channel))
        if k == 'bt_status':
            virtual = getattr(getattr(b,'inputs',None),'virtual',None)
            return getattr(virtual,'bt_status','No BT input')
        if k == 'version':
            from version import VERSION
            return str(VERSION)
        if k == 'connections':
            from plug_detect import connections
            return connections(b,self.monitor)[getattr(self,'connection_index',0)]
        if k == 'audio_status':
            details = self.audio_details()
            return details[getattr(self, 'audio_status_index', 0) % len(details)]
        if k in ('save_bank','save_defaults'):
            return 'Confirm?' if self.edit else 'Select'
        if k in ('preview','copy','paste','wave_editor','arm_record','record_pad','previous_bank',
                 'next_bank','pair_phone','bt_input','sleep','stop_all'):
            return 'Select'
        return super().value(k)

    def pad_items(self):
        if self.b.lengths[self.b.control_slot]:
            return type(self).groups['Pad']
        paste = ('paste',) if self.b.clipboard else ()
        return ('arm_record', 'record_pad', 'library', 'usb_files', *paste, 'mute_groups', 'slot')

    def press(self,pad):
        b = self.b
        if self.missing_sample:
            if pad in range(4):
                self.missing_action('AXYB'[pad])
            return
        if self.tool:
            if pad in range(4):
                result = self.tool.key('AXYB'[pad])
                if result is not None:
                    self.tool.close()
                    self.tool = getattr(self.tool,'parent',None)
                    if result:
                        self.notice(result)
            return
        if pad == 7:
            # Matrix shortcut to bank files, including Save bank.
            self.midi_menu(True)
            self.group = live_menu.ROOT.index('Banks')
            pad = 3
        if self.live_parent and not self.edit and (pad == 0 or (pad == 3 and self.back_selected)):
            return self.leave_live()
        if not self.edit and pad in range(4):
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
            if self.category == 'Pad':
                self.groups['Pad'] = self.pad_items()
            if self.category == 'Settings':
                from panel_settings import Settings
                self.tool = Settings(self)
                return
            if self.category in ('Banks', 'Sequencer'):
                self.tool = Tools(b, self.groups[self.category][0])
                return
        if pad != 3 or not self.inside:
            return super().press(pad)
        key = self.key
        if key in ('slices','trim_start','trim_end') and not b.lengths[b.control_slot]:
            self.missing_sample = True
            self.missing_started = time.monotonic()
            self.missing_options = False
        elif key in ('startup_checks','recovery'):
            from startup_recovery import Startup
            self.tool = Startup(self)
        elif key in TOOLS:
            self.tool = Tools(b,key)
        elif key == 'preview':
            b.preview(b.control_slot)
        elif key in ('copy','paste','wave_editor','stop_all'):
            self.action({'copy':'Copy','paste':'Paste','wave_editor':'Wave editor','stop_all':'Stop'}[key])
        elif key in ('arm_record','record_pad'):
            if b.record_button.source == 'hat-latch' and not b.recording:
                b.record_button.disarm()
                self.open = False
            elif key == 'record_pad' and not b.recording:
                self.confirm = ('record',b.control_slot,b.version)
            else:
                self.notice(b.record_button.press(b,'hat-latch',False))
                self.open = False
        elif key in ('previous_bank','next_bank'):
            import storage
            if not b.project:
                raise ValueError('Save a bank first')
            storage.adjacent(b,b.sample_rate,1 if key=='next_bank' else -1)
            self.notice(Path(b.project).stem)
        elif key == 'shutdown':
            self.action('Shutdown')
        elif key == 'pair_phone':
            from bluetooth_audio import PairSession
            if self.closing_pair and self.closing_pair.is_alive():
                raise ValueError('Pairing still closing')
            self.pairing = PairSession()
            self.pairing.start()
        elif key == 'bt_input':
            if not getattr(b,'inputs',None):
                raise ValueError('Input disabled')
            b.inputs.switch('Bluetooth')
            self.notice('Bluetooth input')
        elif key == 'sleep':
            if b.recording:
                raise ValueError('Recording active')
            self.midi_menu(False)
            self.forced_sleep = True
        elif key not in ('version','last_note','first_note','bt_status','audio_status'):
            super().press(pad)

    def title(self,key):
        if key == 'arm_record' and self.b.record_button.source:
            return 'Finish take' if self.b.recording else 'Cancel arm'
        if key == 'monitor':
            return 'Monitor mode'
        if key == 'devices':
            return 'Bluetooth devices'
        if key == 'input':
            return 'Input source'
        if key in lcd_menu.live.CONTROLS:
            return lcd_menu.live.CONTROLS[key].label
        return self.titles.get(key,key.replace('_',' ').title())

    def quick_label(self, key):
        label = self.title(key)
        if key in ('volume', 'tempo', 'input', 'monitor'):
            return f'{label}  {self.value(key)}'
        return label

    def poll(self):
        # Publish only after the control loop has applied the input and rebuilt
        # the menu. A single event covers a burst of MIDI or button changes.
        before = self.page, self.light, self.detail
        self._update()
        if self.refresh_pending or before != (self.page, self.light, self.detail):
            self.refresh_pending = False
            self.revision += 1
            for name in ('lcd_wake', 'rgb_wake'):
                wake = getattr(self.b, name, None)
                if wake is not None:
                    wake.set()

    def _update(self):
        now = time.monotonic()
        self.update_page(now)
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
        if self.open and self.inside and self.category == 'Pad' and not (self.edit or self.tool):
            items = self.pad_items()
            if items != self.groups['Pad']:
                # A MIDI hit or a library load can change the selected pad.
                self.row = items.index(self.key) if self.key in items else 0
                self.groups['Pad'] = items
        try:
            super().poll()
        except ERRORS as exc:
            self.notice(exc)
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
        elif self.tool and now >= self.until:
            self.detail = self.tool.screen()
            title,items,index,hint = self.detail
            count = f'{index+1}/{len(items)} ' if len(items) > 1 else ''
            self.display = (self.tool.character(self.detail, now) if hasattr(self.tool, 'character')
                            else ((count+title)[:16],items[index][:16]))
        elif self.pairing:
            lines = self.pairing.screen
            if lines[0] == 'Trust for reconnect?':
                lines = ('Trust device?',lines[1],lines[2], 'B Yes    Y No')
            self.detail = ('Bluetooth',tuple(lines),0,'A Back')
            self.display = (lines[0][:16],(lines[1] if len(lines)>1 else 'A Back')[:16])
        elif self.confirm:
            text = 'Power off Pi?' if self.confirm[0] == 'shutdown' else self.confirm[0].title()+' pad %02d?' % (self.confirm[1]+1)
            self.display = (text,'A Back  B Yes')
            self.detail = ('Confirm', (text,), 0, self.display[1])
        elif now < self.until:
            self.detail = ('Sampi',self.display,0,'')
        elif self.editor is not None:
            b,i = self.b,self.editor
            op = self.editor_items[self.wave_index]
            if b.recording or not b.lengths[i] or b.audio.clips[i] is not self.editor_source:
                self.editor = None
                return
            a,z = b.bounds(i)
            lo,hi = b.loop_bounds(i)
            value = {'Start':a,'End':z,'Loop start':lo,'Loop end':hi,'Zoom':str(self.zoom)+'x',
                     'Fine':self.fine,'Snap':self.trim_snap,
                     'Hear join':'X play  Y stop'}.get(op,'X apply')
            self.display = (f'{i+1:02} {op}',str(value))
            self.detail = ()
        elif self.open:
            if self.inside:
                rows = tuple(self.title(k) for k in self.groups[self.category])
                with self.b.lock:
                    value = str(self.value(self.key))
                name = self.live_title if self.live_parent else live_menu.labels(self.b)[self.group]
                label = rows[self.row]
                if self.category == 'Quick':
                    rows = tuple(self.quick_label(k) for k in self.groups['Quick'])
                    name = 'Quick / Live'
                info = ('Edit  ' if self.edit else '')+value
                hint = info
                if self.category == 'Quick' and self.key in ('volume', 'tempo', 'input', 'monitor'):
                    if self.edit:
                        hint = 'X/Y adjust  B apply' if self.key == 'input' else 'X/Y adjust  B done'
                    else:
                        hint = 'B change source' if self.key == 'input' else 'B adjust'
                self.detail = (name,rows,self.row,hint)
                count = f'{self.row+1}/{len(rows)+1} '
                if len(count + label) > 16:
                    label = SHORT_TITLES.get(self.key, label)
                self.display = ((count + label)[:16], info[:16])
            else:
                labels = live_menu.labels(self.b)
                self.detail = ('Sampi menu',labels,self.group,live_menu.hint(self.b, self.category))
                self.display = (f'{self.group+1}/{len(labels)+1} {labels[self.group]}'[:16], 'A Back  B Open')
            title, items, index, hint = self.detail
            if self.back_selected:
                index, hint = len(items), 'B Return'
                self.display = (f'{len(items)+1}/{len(items)+1} Back', hint)
            self.detail = (title, items + ('Back',), index, hint)
        else:
            self.detail = ()
        if self.monitor.reconnecting and not self.modal and 'output' in self.monitor.reconnecting:
            self.detail = ('Audio offline',(str(self.monitor.reconnecting),),0,'Retrying')
            self.display = ('Audio offline','Retrying')

    def close(self):
        if self.live_parent:
            self.live_parent.close()
        if self.closing_pair:
            self.closing_pair.join()
        if self.tool:
            self.tool.close()
        if self.pairing:
            self.pairing.stop()
            self.pairing.join()
