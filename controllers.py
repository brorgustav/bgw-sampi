"""Saved local controllers and fair polling for both sampler front ends."""
from collections import deque
import os
import time

import calculator
import gamepad
import sequence_controls as sq
import sound_layers as layers


def identity(path):
    return path.lower() if calculator.bluetooth_id(path) else os.path.realpath(path)


def profile(path, isolated=False):
    return dict(path=path, isolated=isolated, enabled=True, independent=False,
                name='', keys={})


def validate(primary, pads):
    seen = {identity(primary)} if primary else set()
    for pad in pads:
        template = profile('')
        if (not isinstance(pad, dict) or set(pad) != set(template)
                or any(type(pad[k]) is not type(v) for k, v in template.items())
                or not calculator.stable_device(pad['path'])
                or not pad['path'].isprintable()
                or len(pad['name']) > 32 or not pad['name'].isprintable()
                or any(k not in calculator.DEFAULTS or v not in calculator.ACTIONS
                       for k, v in pad['keys'].items())):
            raise ValueError('Invalid additional numpad settings')
        key = identity(pad['path'])
        if key in seen:
            raise ValueError('Numpad already configured')
        seen.add(key)


def select_primary(values, path, isolated=True):
    pads = [pad for pad in values['extra_pads']
            if identity(pad['path']) != identity(path)]
    validate(path, pads)
    values.update(keypad_device=path, exclusive_numpad=isolated,
                  calculator=True, extra_pads=pads)


def remember(values, path, enabled, isolated):
    primary = values['keypad_device']
    pads = list(values['extra_pads'])
    for n, pad in enumerate(pads):
        if identity(pad['path']) == identity(path):
            pads[n] = dict(pad, enabled=enabled, isolated=isolated)
            break
    else:
        if not primary or identity(primary) == identity(path):
            values.update(keypad_device=path, exclusive_numpad=isolated,
                          calculator=enabled or bool(pads and values['calculator']))
            return
        pads.append(dict(profile(path, isolated), enabled=enabled))
    validate(primary, pads)
    values.update(extra_pads=pads, calculator=enabled or values['calculator'])


class Hub:
    def __init__(self, controls, device, exclusive, extras, *, desktop=False):
        self.controls = controls
        self.queue = deque()
        self.slots = {}
        self.on_disconnect = None
        self.discovery = getattr(controls.bank, 'hid_discovery', None)
        self.connected = ()
        self.last_gamepad = None
        self.editor_echoes = deque(maxlen=32)
        from local_hid import via_ssh
        self.desktop = desktop
        self.remote = not desktop and via_ssh()
        profiles = ([profile(device, exclusive)] if device else []) + list(extras)
        if self.discovery and not self.discovery.keyboards and not controls.calculator:
            profiles = []  # Gamepad-only discovery must not enable configured keyboards.
        for p in profiles:
            if p['enabled']:
                self.add(calculator.LocalPad(p['path'],p['isolated']),p)
        self.exclusive = any(pad.exclusive for pad, _, _ in self.queue)
        if self.queue or self.discovery:
            controls.bank.pad_hub = self

    @property
    def shared_keys(self):
        return self.controls.keymap

    def remap(self, changes):
        self.controls.bank.clipboard_holds.clear()
        self.controls.bank.library_steps.cancel()
        self.shared_keys.update(changes)
        router = getattr(self.controls, 'keypad_router', None)
        for pad, config, source in self.queue:
            if not config.get('gamepad'):
                old_keys = pad.active_config['keys']
                self.configure_keys(pad, config)
                if router and old_keys != pad.active_config['keys']:
                    router.cancel_holds(source)
                if router and source == router.owner:
                    router.device_keys = pad.active_config['keys']
                    router.repeat = None
                    if (router.device_keys and old_keys != router.device_keys and
                            not set(calculator.NAVIGATE).issubset(router.device_keys.values())):
                        # Allow a second controller to take over immediately
                        # if this keyboard was remapped to play pads only.
                        router.reset(keep_panel=True)

    def keyboard_for(self, source):
        """Only the physical reader that produced a Learn press can identify it."""
        for pad, config, src in self.queue:
            if src == source and pad.keyboard and not config.get('gamepad'):
                return pad.keyboard.with_keys(config['keys'])

    def connected_keyboard(self, identity):
        """Resolve legacy assignments for a saved keyboard without probing devices."""
        for pad, config, _ in self.queue:
            if not config.get('gamepad') and pad.keyboard and pad.keyboard.id == identity:
                return pad.keyboard.with_keys(config['keys'])

    def configure_keys(self, pad, config):
        is_gamepad = config.get('gamepad')
        # Both sets of explicit bindings belong to the device. Only a
        # keyboard with no assignments at all uses the shared layout.
        if pad.keyboard and not is_gamepad:
            profiles = getattr(self.controls.bank, 'keyboard_maps', {})
            override = profiles.get(pad.keyboard.id)
            if override:
                config = dict(config, keys=config['keys'] | override['keys'])
        pad.active_config = config
        pad.device_map = bool(config['keys']) and not is_gamepad
        mapping = config['keys'] if is_gamepad or pad.device_map else self.shared_keys
        if not self.controls.bank.pad_ab:
            mapping = {k:v for k,v in mapping.items() if v not in layers.PAD_ACTIONS}
        allowed = {key for key,action in mapping.items() if action != 'Disabled'}
        if not is_gamepad and (not self.desktop or config['isolated']):
            # SDL already reports real key releases. On the console and
            # headless Pi use evdev, with learned assignments taking priority.
            pad.piano_keys = calculator.piano_shortcuts(self.shared_keys, config['keys'])
            pad.piano_modifiers = {key for key, action in mapping.items()
                                   if action in calculator.CLIPBOARD_ACTIONS or action in layers.ACTIONS}
        if not is_gamepad:
            # Defer Undo only on keyboards that can report all three actions.
            keys = {k: 'Undo' if a == 'Undo latest' else a for k, a in mapping.items()
                    if a in (*calculator.REBOOT_ACTIONS, 'Undo latest')
                    and (not pad.hid or k in pad.hid.keys)}
            pad.reboot_keys = keys if set(keys.values()) == set(calculator.REBOOT_ACTIONS) else {}
        options = self.controls.nav_options
        if not pad.device_map and config['isolated'] and options.get('nav_enabled'):
            allowed.add(options.get('nav_hold', '0'))
        pad.set_allowed(allowed)

    def add(self, pad, config):
        is_gamepad = config.get('gamepad')
        self.configure_keys(pad, config)
        if not pad.hid:
            # Explicit paths can resolve to a different keyboard on reconnect.
            pad.on_open = lambda: self.configure_keys(pad, config)
        pad.isolate_mapped = not is_gamepad and not pad.exclusive and getattr(
            self.controls.bank,'isolate_mapped_keys',False)
        pad.auto_connect = True
        pad.releases = True
        prefix = 'gamepad:' if is_gamepad else 'pad:'
        self.queue.append((pad,config,prefix + config['path']))

    def disconnect(self, source):
        self.controls.bank.disconnect(source)
        if self.on_disconnect:
            self.on_disconnect(source)

    def sync_devices(self):
        devices = self.discovery.devices
        if devices == self.connected:
            return
        for entry in tuple(self.queue):
            pad, _, source = entry
            if pad.hid and pad.hid not in devices:
                self.queue.remove(entry)
                opened = pad.device is not None
                pad.close()
                if opened:
                    self.disconnect(source)
                self.slots.pop(source,None)
        for hid in devices:
            if hid not in self.connected:
                config = profile(hid.path,hid.dedicated)
                settings = getattr(self.controls.bank, 'gamepad_settings', {})
                if hid.gamepad:
                    config.update(gamepad=True, offset=0, keys=gamepad.bindings(settings), name=hid.name)
                self.add(calculator.LocalPad(hid.path, hid.dedicated, hid=hid,
                                             gamepad_settings=settings), config)
        self.connected = devices

    def key_held(self, source, key):
        for pad, _, src in self.queue:
            if source == src:
                return pad.key_held(key)
        # Directly injected events have no evdev reader. Removed devices
        # already clear their timers in disconnect().
        return not self.queue

    def menu_performance(self, config, key):
        c = self.controls
        action = (config['keys'] or c.keymap).get(key, '')
        if c.bank.tempo_holds and c.sequencer_open and calculator.tempo_direction(key, action):
            return True
        if (action in ('Tap tempo', sq.UNDO, sq.CLEAR) or
                (c.bank.tempo_holds and action in sq.TEMPO_ACTIONS)) and c.sequencer_open:
            return True
        if action == 'Key Mode' or (c.bank.pad_ab and action in layers.ACTIONS):
            return c.menu_performance
        if not c.menu_notes:
            return False
        return (action.startswith(('Page pad ', 'Play slot ')) or action == 'Play selected'
                or (action == 'Disabled' and c.bank.pad_layout == 'Piano'
                    and key in calculator.piano_shortcuts(c.keymap, config['keys']))
                or (config.get('gamepad') and action in gamepad.GROUP))

    def menu_direction(self, config, key):
        if self.menu_performance(config, key):
            return True
        action = (config['keys'] or self.controls.keymap).get(key)
        if config['keys'] and action in (*calculator.NAVIGATE, 'Escape'):
            return True
        b = self.controls.bank
        if b.browsing_wavs or getattr(getattr(b, 'panel', None), 'library_open', False):
            from sample_library import slot_for_key
            if action in ('Sample library', 'Copy pad', 'Paste pad', 'Switch page') or slot_for_key(
                    b, key, action, self.controls.keymap, config['keys']) is not None:
                return True
        # Leave ordinary terminal arrows to curses outside numpad mode.
        return action in calculator.NAVIGATE and (
            self.controls.calculator or action != calculator.DEFAULTS.get(key))

    @staticmethod
    def in_use(pad):
        # Learn probes interfaces with no assigned keys (e.g. USB audio
        # buttons). They aren't additional performance controllers.
        return (not pad.hid or not pad.hid.keys.isdisjoint(pad.allowed)
                or pad.piano_down or (pad.piano_enabled and not pad.hid.keys.isdisjoint(pad.piano_keys)))

    def poll(self, *, learn=False, typing=False, batch=None):
        panel = getattr(self.controls.bank, 'panel', None)
        learning_key = getattr(panel, 'learning_key', False)
        if learning_key:
            batch = getattr(panel.tool, 'learn_batch', None)
        if self.discovery:
            self.sync_devices()
        for _ in range(len(self.queue)):
            pad, config, source = self.queue[0]
            self.queue.rotate(-1)
            raw = learn or (learning_key and not config.get('gamepad'))
            # A composite HID can have an interface with only unmapped keys.
            # Read it during Learn and when a local UI must ignore its echoes.
            pad.piano_enabled = bool(pad.piano_keys and not typing and not raw and
                                     (self.controls.piano_active or
                                      (self.controls.bank.pad_layout == 'Piano' and
                                       (self.controls.menu_notes or self.controls.bank.browsing_wavs or
                                        getattr(panel, 'library_open', False)))))
            pad.track_echo = bool(not config.get('gamepad') and not typing and not self.remote and
                                  (self.desktop or not getattr(self.controls, 'headless', False)))
            if (self.discovery and not raw and not pad.pending and not self.in_use(pad)
                    and not (pad.device_map and pad.track_echo)
                    and not pad.key_routes):
                if pad.device is not None:
                    pad.close()
                continue
            opened = pad.device is not None
            key = pad.poll(learn=True, batch=batch) if raw else pad.poll()
            if opened and pad.device is None:
                self.disconnect(source)
            if key is not None:
                config = pad.active_config
                if not raw and pad.device_map and isinstance(key, str) and key not in pad.allowed:
                    continue  # Queued before Apply. Always let releases through.
                # Learn also sees unmapped keys. Consume their local terminal
                # or SDL copy once so e.g. Enter cannot answer Replace.
                if (raw and pad.track_echo and not isinstance(key, calculator.KeyUp)
                        and not pad.grabbed):
                    self.editor_echoes.append((key, time.monotonic() + .2))
                # Route mapped directions and live shortcuts through HID in local menus.
                # Other shared keys are already delivered by curses or SDL.
                if (not raw and self.discovery and not config.get('gamepad')
                        and not pad.grabbed and self.local_editor()
                        and not isinstance(key, calculator.KeyUp)):
                    if typing or not self.menu_direction(config, key):
                        continue
                    # The editor owns U again after Tempo is released, but
                    # curses may still have the local copy of this chord.
                    action = (config['keys'] or self.controls.keymap).get(key)
                    if (self.controls.bank.tempo_holds and self.controls.sequencer_open
                            and (action in ('Undo', 'Undo latest') or calculator.tempo_direction(key, action))
                            and pad.consume_echo((key,))):
                        self.editor_echoes.append((key, time.monotonic() + .2))
                return key, config, source

    def local_editor(self):
        c = self.controls
        return not self.remote and (self.desktop or not getattr(c,'headless',False)) and (
            c.mode or c.monitor or c.menu.open or getattr(c.bank,'dialog_open',False)
            or getattr(getattr(c.bank,'panel',None),'modal',False))

    def terminal_echo(self, keys, *, custom_only=False):
        # The same action can reach us through evdev and the local window.
        # Capabilities alone cannot distinguish e.g. KP Enter from Return.
        if self.remote:
            return False
        while self.editor_echoes and time.monotonic() >= self.editor_echoes[0][1]:
            self.editor_echoes.popleft()
        for event in self.editor_echoes:
            if event[0] in keys:
                self.editor_echoes.remove(event)
                return True
        editor = self.local_editor()
        for pad, config, source in self.queue:
            if pad.device is None or (pad.grabbed and pad.passthrough is None) or config.get('gamepad'):
                continue
            config = pad.active_config
            if pad.device_map:
                # Match an actual local press, never just a key capability.
                possible = [k for k in keys if k is not None and (not pad.hid or k in pad.hid.keys)]
            elif self.discovery and not pad.grabbed and not custom_only:
                possible = [k for k in keys if (k in pad.allowed or (pad.piano_enabled and k in pad.piano_keys)) and
                            (self.menu_direction(config, k) if editor else
                             self.controls.keymap.get(k) != 'Escape')]
            else:
                continue
            if not possible:
                continue
            if pad.consume_echo(possible):
                return True
            if pad.track_echo and not pad.pending:
                # The key may have arrived while curses was waiting in getch.
                # Preserve the evdev event for normal routing on the next poll.
                event = pad.poll()
                if event is not None:
                    pad.pending.appendleft(event)
                elif pad.device is None:
                    self.disconnect(source)
                if pad.consume_echo(possible):
                    return True
        return False

    def gamepad_label(self):
        # The poll queue rotates. Keep the last active controller's group visible.
        fallback = ''
        for pad, config, source in self.queue:
            if config.get('gamepad') and pad.device is not None:
                if source == self.last_gamepad:
                    return gamepad.group_label(config, self.controls.bank.slot_count)
                fallback = gamepad.group_label(config, self.controls.bank.slot_count)
        return fallback

    def status(self):
        if self.discovery:
            connected = [pad for pad,_,_ in self.queue if pad.device is not None and self.in_use(pad)]
            if len(connected) == 1:
                return connected[0].status
            if connected:
                return f'HIDs connected: {len(connected)}'
            for pad,_,_ in self.queue:
                if self.in_use(pad) and pad.status and not pad.status.startswith('Waiting'):
                    return pad.status
            if self.discovery.error:
                return self.discovery.error
            if self.connected and all(p.hid and p.hid.keys.isdisjoint(p.allowed)
                                      for p, _, _ in self.queue):
                return 'HID detected / map keys'
            return 'Searching for HIDs' if self.discovery.keyboards else 'Searching for gamepads'
        if len(self.queue) == 1:
            return self.queue[0][0].status
        count = sum(p.device is not None for p, _, _ in self.queue)
        return f'Pads {count}/{len(self.queue)}'

    def clipboard_actions(self, source):
        # Check outside the audio lock. A lost key-up must never turn a later
        # hit into a paste. LocalPad also recognizes a release queued after it.
        held = self.controls.bank.clipboard_holds
        if not held:
            return ()
        if not self.controls.on_grid:
            held.clear()
            return ()
        actions = []
        for button, action in tuple(held.items()):
            if button[0] != source:
                continue
            if self.key_held(*button):
                actions.append(action)
            else:
                held.pop(button, None)
        return tuple(actions)

    def tempo_action(self, source, action):
        """Only modify an Undo press on the keyboard holding Tap tempo."""
        b = self.controls.bank
        buttons = [button for button in tuple(b.tempo_holds) if button[0] == source]
        if not buttons:
            return action
        # A missed release must never turn a later Undo into Clear. Check the
        # reader outside the audio lock, including queued releases in this packet.
        held = {button for button in buttons if self.key_held(*button)}
        with b.lock:
            for button in buttons:
                if button not in held:
                    b.tempo_holds.pop(button, None)
                elif button in b.tempo_holds:
                    b.tempo_holds[button] = None  # Stay held, but suppress the BPM tap.
            if held.intersection(b.tempo_holds):
                return sq.TEMPO_ACTIONS[action]
        return None

    def dispatch(self, event, *, fine=False, held=0):
        key, config, source = event
        c = self.controls
        if isinstance(key, calculator.KeyUp):
            button = (source, key.key)
            if c.bank.layer_holds:
                c.bank.release_layer(button)
            if c.bank.library_steps.button == button:
                with c.bank.lock:
                    browse = c.bank.library_steps.release(button)
                if browse and c.on_grid:
                    import grid_keys
                    return grid_keys.run(c, 'Sample library')
                return
            c.bank.clipboard_holds.pop(button, None)
            notice = c.bank.key_mode_button(button, False)
            if c.bank.tempo_holds:
                notice = c.bank.tempo_button(button, False) or notice
            if notice:
                c.say(notice)
            c.bank.record_button.release(c.bank, button)
            c.bank.release_gate(button)
            return
        # Resolve one action, never install a device's map on the shared
        # controls. A menu opened by this press may poll another keyboard
        # or apply edits before this dispatch returns.
        mapping = config['keys'] or self.shared_keys
        action = mapping.get(key)
        if isinstance(key, str) and (action is None or (config['keys'] and action == 'Disabled')):
            return
        previous = c.source, c.physical_key, c.private_slot, c.clipboard_actions
        c.physical_key = key
        c.source = source
        c.private_slot = None
        try:
            if c.bank.tempo_holds and action in sq.TEMPO_ACTIONS:
                action = self.tempo_action(source, action)
                if action is None:
                    return
            c.clipboard_actions = self.clipboard_actions(source)
            if config['independent']:
                c.private_slot = min(self.slots.get(source, 0), c.bank.slot_count - 1)
            if config.get('gamepad'):
                self.last_gamepad = source
                if config['offset'] >= c.bank.slot_count:
                    config['offset'] = 0
                if action in (gamepad.NEXT, gamepad.PREVIOUS):
                    return gamepad.change_group(c, config, action)
                if action in gamepad.GROUP:
                    return c.hit_slot(config['offset'] + gamepad.GROUP.index(action))
            if isinstance(key, int):
                c.hit_slot(key - 1)
            else:
                return c.pad(key, action=action, fine=fine, held=held)
        finally:
            if c.bank.chromatic is None:
                self.slots[source] = c.selected
            c.source, c.physical_key, c.private_slot, c.clipboard_actions = previous

    def discard(self):
        for pad, _, source in self.queue:
            opened = pad.device is not None
            pad.discard()
            self.controls.bank.cancel_modifiers(source)
            # A menu may have consumed the release of a held pad.
            with self.controls.bank.lock:
                self.controls.bank.record_button.cancel_chord(source)
                if self.controls.bank.chords.enabled:
                    self.controls.bank.chords.disconnect(self.controls.bank, source)
                for gate in self.controls.bank.gates.copy() + list(self.controls.bank.voices):
                    if gate and gate[0] == source:
                        self.controls.bank.release_gate(gate)
            if opened and pad.device is None:
                self.disconnect(source)

    def close(self):
        for pad, _, source in self.queue:
            pad.close()
            self.controls.bank.disconnect(source)
