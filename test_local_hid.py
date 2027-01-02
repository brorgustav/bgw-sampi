"""Exercise real key dispatch with disposable Linux HID device descriptions."""
from dataclasses import replace
from importlib.util import find_spec
from unittest import skipUnless
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, MagicMock, patch
import curses
import os
import time

import audio_settings
from bank import Bank
import calculator
from controllers import Hub
import local_hid
import pad_layout
from pad_navigation import Router
import preferences
import sampler
import terminal_ui
from test_standalone import fixture
from test_ui_simplicity import Screen


class InputNodes(TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(tmp) / 'class' / 'input'
        self.root.mkdir(parents=True)
        self.enterContext(patch.object(local_hid, 'INPUT_CLASS', str(self.root)))

    def test_direct_class_links_skip_virtual_keyboards_and_keep_bluetooth(self):
        for event, path in (
                ('event1', '../../devices/platform/usb1/input/input1/event1'),
                ('event2', '../../devices/virtual/input/input2/event2'),
                ('event3', '../../devices/virtual/misc/uhid/bluetooth/input/input3/event3'),
                ('event12', '/sys/devices/platform/usb2/input/input12/event12'),
                ('mouse0', '../../devices/platform/usb1/input/input1/mouse0')):
            (self.root / event).symlink_to(path)
        with patch('local_hid.os.path.realpath', side_effect=AssertionError('walked device parents')):
            self.assertCountEqual(local_hid.nodes(), ['/dev/input/event1', '/dev/input/event3',
                                                       '/dev/input/event12'])

    def test_indirect_link_and_unplug_during_enumeration(self):
        virtual = self.root / 'virtual' / 'input' / 'input1'
        virtual.mkdir(parents=True)
        (self.root / 'alias').symlink_to(virtual)
        (self.root / 'event1').symlink_to('alias')
        (self.root / 'event2').symlink_to('../../devices/platform/usb2/input/input2/event2')
        (self.root / 'event3').mkdir()
        readlink = os.readlink

        def read(path, *args, **kwargs):
            if path == str(self.root / 'event2'):
                raise FileNotFoundError(path)
            return readlink(path, *args, **kwargs)

        with patch('local_hid.os.readlink', side_effect=read):
            self.assertEqual(list(local_hid.nodes()), ['/dev/input/event3'])


class PhysicalInputs(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.start(patch.object(audio_settings,'ROOT',self.root))
        self.start(patch.object(audio_settings,'safe_mode',False))
        self.start(patch.dict(os.environ,SSH_CONNECTION='',SSH_CLIENT='',SSH_TTY=''))
        self.nodes = {}
        self.aliases = {}
        self.serial = 0
        self.codes = NS(EV_KEY=1, EV_REL=2, EV_ABS=3, EV_SW=5,
                        REL_HWHEEL=6, REL_HWHEEL_HI_RES=12, ABS_VOLUME=32,
                        **{name:i for i,name in enumerate(calculator.KEYS.values(),1)})
        self.evdev = NS(ecodes=self.codes,InputDevice=Mock(side_effect=self.device),UInput=Mock())
        self.start(patch.dict('sys.modules',evdev=self.evdev))
        self.start(patch.object(local_hid,'nodes',lambda: tuple(self.nodes)))
        self.start(patch.object(local_hid,'os', NS(
            environ=os.environ, stat=lambda p:self.device(p).fd, fstat=lambda fd:fd,
            path=NS(realpath=lambda p:self.aliases.get(p,p)))))
        self.scan = local_hid.Discovery()
        self.bank = Bank(128,16)
        self.bank.lengths[:] = [32]*16
        self.bank.hid_discovery = self.scan

    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def device(self,path):
        try:
            return self.nodes[self.aliases.get(path,path)]
        except KeyError:
            raise FileNotFoundError(path)

    def attach(self,n,keys=None,*,bus=3,model=(0,0),uniq=''):
        self.serial += 1
        if keys is None:
            keys = [*'0123456789','Enter','+','-']
        codes = [getattr(self.codes,calculator.KEYS[key]) for key in keys]
        event = '/dev/input/event'+str(n)
        d = NS(info=NS(bustype=bus,vendor=model[0],product=model[1]),uniq=uniq,
               fd=NS(st_dev=1,st_ino=self.serial,st_rdev=n,st_ctime_ns=self.serial),
               capabilities=lambda:{1:codes},grab=Mock(),ungrab=Mock(),close=Mock(),
               read=Mock(return_value=[]))
        self.nodes[event] = d
        return d

    def send(self,d,*events):
        packet = [NS(type=1,code=getattr(self.codes,calculator.KEYS[k]),value=v)
                  for k,v in events]
        def read():
            nonlocal packet
            result, packet = packet, []
            return result
        d.read.side_effect = read

    def router(self,primary='',**overrides):
        c = terminal_ui.Controls(self.bank,NS(level=80),bool(primary),calculator.DEFAULTS | overrides)
        h = Hub(c,primary,bool(primary),[])
        self.addCleanup(h.close)
        return Router(h,{},headless=True)

    def test_steady_discovery_skips_key_map_and_detects_reused_event_number(self):
        with patch.object(calculator, 'key_codes', wraps=calculator.key_codes) as codes:
            self.scan.scan()
            codes.assert_not_called()
            self.attach(2)
            self.attach(3)
            self.scan.scan()
            old_devices = self.scan.devices
            self.assertEqual(codes.call_count, 1)
            self.scan.scan()
            self.assertEqual(codes.call_count, 1)
            self.assertEqual(self.evdev.InputDevice.call_count, 2)
            self.attach(2, ['Key A'])
            self.scan.scan()
            self.assertEqual(codes.call_count, 2)
            self.assertEqual(self.evdev.InputDevice.call_count, 3)
            self.assertNotEqual(self.scan.devices, old_devices)
            self.assertEqual(len(self.scan.devices), 2)

    def power_hold(self, *, stagger=False):
        self.start(patch('hardware.model', return_value='Raspberry Pi Zero 2 W'))
        self.power = self.start(patch('pi_power.subprocess.run'))
        self.bank.project = self.root/'kit.zip'
        self.bank.select_slot(4)
        self.bank.version += 1
        keys = ['Key A', 'Key D', 'Key W', 'Key S']
        d = self.attach(2, keys)
        self.scan.scan()
        r = self.router(**dict(zip(keys, calculator.NAVIGATE)))
        self.assertIsNone(r.hub.poll())
        codes = [getattr(self.codes, calculator.KEYS[k]) for k in keys]
        d.active_keys = Mock(return_value=codes)
        if not stagger:
            self.send(d, *((k, 1) for k in keys))
        for i,k in enumerate(keys):
            if stagger:
                d.active_keys.return_value = codes[:i+1]
                self.send(d, (k, 1))
            r.handle(r.hub.poll(), 100)
        self.assertEqual(self.bank.power_notice.seconds, 3)
        return r, d

    def reboot_pad(self, undo='Undo', *, bus=3, extra=None):
        self.start(patch('hardware.model', return_value='Raspberry Pi Zero 2 W'))
        self.power = self.start(patch('pi_power.subprocess.run'))
        self.bank.project = self.root/'kit.zip'
        self.bank.version += 1
        self.bank.select_slot(4)
        self.bank.restore = Mock()
        self.bank.latest_edit = Mock()
        self.bindings = {'Left Ctrl':'Copy pad', 'Left shift':'Paste pad', 'Key U':undo}
        keys = self.bindings | (extra or {})
        d = self.attach(2, [*keys,'1'], bus=bus)
        self.scan.scan()
        r = self.router(**keys)
        self.assertIsNone(r.hub.poll())
        d.active_keys = Mock(return_value=[])
        return r, d

    def packet(self, r, d, now, *events):
        codes = d.active_keys.return_value
        for key, value in events:
            code = getattr(self.codes, calculator.KEYS[key])
            if value == 1:
                codes.append(code)
            elif value == 0:
                codes.remove(code)
        self.send(d, *events)
        for _,value in events:
            if value != 2:
                r.handle(r.hub.poll(), now)

    def test_fast_tempo_shortcuts_do_not_defer_sample_undo_or_reboot(self):
        r, d = self.reboot_pad(extra={'Tab':'Tap tempo','Key Z':'Sequencer undo'})
        b = self.bank
        for i in range(3):
            b.seq.toggle_hit(b, i, 0)
        # A whole chord, including releases, may arrive in the same evdev read.
        self.packet(r, d, 100, ('Tab',1), ('Key Z',1), ('Tab',0), ('Key Z',0))
        self.assertFalse(any(b.seq.bars[0]))
        self.packet(r, d, 101, ('Tab',1), ('Key U',1), ('Key U',2), ('Key U',0), ('Tab',0))
        self.assertEqual(sum(map(bool, b.seq.bars[0])), 3)
        self.packet(r, d, 102, ('Tab',1), ('Key U',1), ('Tab',0), ('Key U',0))
        self.assertEqual(sum(map(bool, b.seq.bars[0])), 2)
        self.assertFalse(b.tempo_holds or b.taps or r.power.active)
        b.restore.assert_not_called()
        self.power.assert_not_called()
        self.packet(r, d, 103, ('Key U',1), ('Key U',0))
        b.restore.assert_called_once()

    def test_lost_tempo_release_cannot_clear_a_pattern(self):
        r, d = self.reboot_pad(extra={'Tab':'Tap tempo','Key Z':'Sequencer undo'})
        b = self.bank
        for i in range(3):
            b.seq.toggle_hit(b, i, 0)
        self.packet(r, d, 100, ('Tab',1))
        d.active_keys.return_value.clear()  # No KeyUp packet.
        self.packet(r, d, 101, ('Key Z',1), ('Key Z',0))
        self.assertTrue(any(b.seq.bars[0]))
        self.assertFalse(b.tempo_holds)

    def test_tempo_undo_consumes_local_editor_echo_after_key_up(self):
        d = self.attach(2, ['+', 'Key U', 'Key Z', '1'])
        self.scan.scan()
        c = terminal_ui.Controls(self.bank, NS(level=80), True,
                                 calculator.DEFAULTS | {'Key U':'Undo', 'Key Z':'Sequencer undo'})
        h = Hub(c, '', False, [])
        self.addCleanup(h.close)
        r = Router(h, {})
        self.assertIsNone(h.poll())
        c.press(';')
        self.bank.seq.toggle_hit(self.bank, 0, 0)
        self.bank.seq.toggle_hit(self.bank, 1, 0)
        d.active_keys = Mock(return_value=[])
        for key in ('Key Z', 'Key U'):
            self.packet(r, d, 100, ('+',1), (key,1), (key,0), ('+',0))
            self.assertTrue(h.terminal_echo(('+',)))
            self.assertTrue(h.terminal_echo((key,)))
            self.assertFalse(h.terminal_echo((key,)))
        self.assertEqual(sum(map(bool, self.bank.seq.bars[0])), 2)
        self.assertEqual(c.mode, 'seq')
        # With the modifier released the editor owns the ordinary U key.
        self.packet(r, d, 101, ('Key U',1), ('Key U',0))
        self.assertFalse(h.terminal_echo(('Key U',)))

    def test_copy_paste_undo_save_then_reboot_once(self):
        import controller_hints
        import json
        r, d = self.reboot_pad(bus=5)
        b = self.bank
        self.packet(r, d, 100, ('Left Ctrl',1), ('Left shift',1))
        self.assertIn('Add Undo', controller_hints.current(b).short[1])
        self.assertIsNone(b.power_notice)
        self.packet(r, d, 101, ('Key U',1))
        self.assertEqual(b.power_notice.title, 'Save & reboot')
        self.assertFalse(b.clipboard_holds)
        r.handle(None, 103.99)
        self.assertEqual(b.power_notice.seconds, 1)
        self.assertIsNone(r.power.job)
        r.handle(None, 104)
        self.assertEqual(b.power_notice.title, 'Saving project')
        r.power.job.result(timeout=3)
        self.power.assert_not_called()
        self.assertTrue(b.project.is_file())
        self.assertEqual(json.loads((self.root/'last-session').read_text())['slot'],4)
        r.handle(None, 104.4)
        r.handle(None, 108)
        self.power.assert_called_once()
        self.assertEqual(self.power.call_args.args[0][-1], 'reboot')
        self.assertEqual(b.power_notice.detail, 'Rebooting Pi')
        b.restore.assert_not_called()
        self.assertIsNone(b.clipboard)

    def test_each_press_order_cancels_without_undo_and_ordinary_taps_still_work(self):
        from itertools import permutations
        r, d = self.reboot_pad('Undo latest')
        for n, keys in enumerate(permutations(self.bindings)):
            with self.subTest(order=keys):
                now = 100 + 10*n
                for i,k in enumerate(keys):
                    self.packet(r, d, now + i*.2, (k,1))
                self.assertEqual(self.bank.power_notice.seconds,3)
                self.packet(r, d, now+3.3, *((k,0) for k in keys))
                self.assertEqual(self.bank.power_notice.detail, 'Pi stays on')
                r.handle(None, now+6)
                self.assertFalse(self.bank.clipboard_holds)
                self.assertIsNone(self.bank.power_notice)
                self.assertIsNone(r.power.job)
                self.bank.latest_edit.assert_not_called()
        self.packet(r, d, 200, ('Key U',1), ('Key U',0))
        self.bank.latest_edit.assert_called_once_with(False)
        self.power.assert_not_called()

    def test_reboot_short_taps_disconnect_and_busy_bank(self):
        r, d = self.reboot_pad()
        downs = [(k,1) for k in reversed(self.bindings)]
        self.packet(r, d, 100, *downs, *((k,0) for k in self.bindings))
        self.assertIsNone(self.bank.power_notice)
        self.packet(r, d, 102, *downs)
        src = r.power.source
        self.assertIsNotNone(src)
        r.disconnect(src)
        self.assertEqual(self.bank.power_notice.title, 'HID disconnected')
        self.packet(r, d, 103, *((k,0) for k in self.bindings))
        self.packet(r, d, 104, *downs)
        self.bank.record(1)
        r.handle(None, 108)
        self.assertEqual(self.bank.power_notice.title, 'Finish recording')
        self.assertIsNone(r.power.job)
        self.bank.restore.assert_not_called()
        self.power.assert_not_called()

    def test_reboot_respects_live_remap_and_detects_a_missing_release(self):
        r, d = self.reboot_pad()
        r.hub.remap({'Key U':'Disabled', '1':'Undo'})
        self.packet(r,d,100, ('Left Ctrl',1), ('Left shift',1), ('1',1))
        self.assertEqual(self.bank.power_notice.seconds,3)
        d.active_keys.return_value.pop()
        r.handle(None, 103)
        self.assertEqual(self.bank.power_notice.detail, 'Pi stays on')
        self.assertFalse(self.bank.voices or self.bank.clipboard_holds)
        self.bank.restore.assert_not_called()
        self.power.assert_not_called()

    def test_reboot_save_or_request_failure_stays_on(self):
        r, d = self.reboot_pad()
        self.packet(r,d,100, *((k,1) for k in self.bindings))
        with patch('storage.save_current', side_effect=OSError('full')):
            r.handle(None,103)
            self.assertIsInstance(r.power.job.exception(timeout=3), OSError)
            r.handle(None,104)
        self.assertEqual(self.bank.power_notice.title, 'Save failed')
        self.power.assert_not_called()
        self.packet(r,d,105, *((k,0) for k in self.bindings))
        self.packet(r,d,106, *((k,1) for k in self.bindings))
        self.power.side_effect = PermissionError()
        r.handle(None,109)
        r.power.job.result(timeout=3)
        r.handle(None,110)
        self.assertEqual(self.bank.power_notice.title, 'Reboot failed')
        self.assertFalse(r.power.requested)
        self.assertEqual(self.power.call_args.args[0][-1], 'reboot')

    def test_reboot_undo_tap_only_on_same_grid_and_same_bank(self):
        r, d = self.reboot_pad()
        self.packet(r,d,100, ('Key U',1))
        self.bank.restore.assert_not_called()
        self.packet(r,d,101, ('Key U',0))
        self.bank.restore.assert_called_once_with(raw=False)
        self.packet(r,d,102, ('Key U',1))
        self.bank.version += 1
        self.packet(r,d,103, ('Key U',0))
        self.packet(r,d,104, ('Key U',1))
        r.handle(None,105,nested=True)
        self.packet(r,d,106, ('Key U',0))
        self.packet(r,d,107, ('Key U',1))
        r.disconnect(r.hub.queue[0][2])
        self.packet(r,d,108, ('Key U',0))
        self.assertEqual(self.bank.restore.call_count,1)
        self.power.assert_not_called()

    def test_reboot_requires_one_physical_keyboard_with_mapped_pad_undo(self):
        keys = {'Key A':'Copy pad','Key D':'Paste pad','Key U':'Undo'}
        a, b = self.attach(1, ('Key A','Key D')), self.attach(2, ('Key U',))
        self.scan.scan()
        r = self.router(**keys)
        self.assertIsNone(r.hub.poll())
        self.bank.restore = Mock()
        a.active_keys = Mock(return_value=[])
        b.active_keys = Mock(return_value=[])
        self.packet(r,a,100, ('Key A',1), ('Key D',1))
        self.packet(r,b,100, ('Key U',1))
        self.bank.restore.assert_called_once_with(raw=False)
        self.assertIsNone(r.power.source)
        self.assertIsNone(self.bank.power_notice)

    def test_four_directions_save_session_then_power_off_once(self):
        import json
        import storage
        r, _ = self.power_hold()
        b = self.bank
        r.handle(None, 101)
        self.assertEqual(b.power_notice.seconds, 2)
        r.handle(None, 102.99)
        self.assertEqual(b.power_notice.seconds, 1)
        self.power.assert_not_called()
        r.handle(None, 103)
        self.assertEqual(b.power_notice.title, 'Saving project')
        r.power.job.result(timeout=3)
        self.power.assert_not_called()
        r.handle(None, 103.4)
        r.handle(None, 104)
        self.power.assert_called_once()
        self.assertEqual(self.power.call_args.args[0][-1], 'poweroff')
        self.assertEqual(b.power_notice.detail, 'Shutting down')
        self.assertEqual(json.loads((self.root/'last-session').read_text())['slot'],4)
        self.assertEqual((self.root/'last-bank').read_text().strip(), str(b.project))
        restored = Bank(128,16)
        storage.load(restored, b.sample_rate, b.project)
        self.assertEqual(restored.lengths, b.lengths)

    def test_four_directions_early_release_cancels_even_without_key_up(self):
        r, d = self.power_hold(stagger=True)
        d.active_keys.return_value = d.active_keys.return_value[:-1]
        r.handle(None, 102.95)
        self.assertEqual(self.bank.power_notice.detail, 'Pi stays on')
        r.handle(None, 106)
        self.assertIsNone(self.bank.power_notice)
        self.assertIsNone(r.power.job)
        self.power.assert_not_called()

    def test_four_directions_release_or_disconnect_cancels(self):
        r, d = self.power_hold()
        self.send(d, ('Key W', 0))
        r.handle(r.hub.poll(), 100.01)
        self.assertIsNone(r.power.source)
        self.send(d, ('Key W', 1))
        r.handle(r.hub.poll(), 101)
        self.assertIsNotNone(r.power.source)
        r.disconnect(r.power.source)
        self.assertEqual(self.bank.power_notice.title, 'HID disconnected')
        r.handle(None, 105)
        self.power.assert_not_called()

    def test_four_directions_need_one_physical_keyboard(self):
        keys = ('Left','Right','Up','Down')
        a, b = self.attach(1, keys[:2]), self.attach(2, keys[2:])
        self.scan.scan()
        r = self.router()
        self.send(a, ('Left',1), ('Right',1))
        self.send(b, ('Up',1), ('Down',1))
        for i in range(4):
            self.assertFalse(r.power.poll(r.hub.poll(), 100))
        self.assertIsNone(r.power.source)
        self.assertIsNone(self.bank.power_notice)

    def test_four_directions_wait_for_recording(self):
        r, _ = self.power_hold()
        self.bank.mix_writer = NS(active=True)
        r.handle(None, 103.1)
        self.assertIsNone(r.power.job)
        self.assertEqual(self.bank.power_notice.title, 'Finish mix WAV')
        self.power.assert_not_called()

    def test_four_directions_save_failure_leaves_pi_on(self):
        r, _ = self.power_hold()
        with patch('storage.save_current', side_effect=OSError('full')):
            r.handle(None, 103)
            self.assertIsInstance(r.power.job.exception(timeout=3), OSError)
            r.handle(None, 104)
        self.assertEqual(self.bank.power_notice.title, 'Save failed')
        self.power.assert_not_called()

    def test_four_directions_bank_change_refuses_shutdown(self):
        r, _ = self.power_hold()
        r.handle(None, 103)
        r.power.job.result(timeout=3)
        self.bank.version += 1
        r.handle(None, 104)
        self.assertEqual(self.bank.power_notice.title, 'Project changed')
        self.power.assert_not_called()

    def test_four_directions_permission_error_returns_to_grid(self):
        r, _ = self.power_hold()
        self.power.side_effect = PermissionError()
        r.handle(None, 103)
        r.power.job.result(timeout=3)
        r.handle(None, 104)
        self.assertEqual(self.bank.power_notice.title, 'Power off failed')
        self.assertFalse(r.power.requested)
        r.handle(None, 108)
        self.assertIsNone(self.bank.power_notice)

    def test_standalone_learn_notices_controller_connected_while_waiting(self):
        import keypad_config
        win = MagicMock()
        win.getdelay.return_value = -1
        clock = NS(monotonic=Mock(return_value=10))
        def wait_for_key():
            if self.nodes:
                self.fail('Late controller was not polled')
            d = self.attach(7, ['Button SOUTH'])
            self.send(d, ('Button SOUTH', 1))
            clock.monotonic.return_value += 1.1
            return -1
        win.getch.side_effect = wait_for_key
        with patch.object(keypad_config, 'time', clock), patch.object(keypad_config, 'screen'):
            key = keypad_config.capture(win, preferences.defaults(), 'Learn key')
        self.assertEqual(key, 'Button SOUTH')
        win.timeout.assert_called_with(-1)
        pad = self.nodes['/dev/input/event7']
        pad.grab.assert_not_called()
        self.assertEqual(pad.close.call_count, 2)  # Discovery probe and Learn reader.

    def test_test_or_map_works_without_a_primary_and_preserves_saved_profiles(self):
        import controller_setup
        import keypad_config
        win = MagicMock()
        values = preferences.defaults()
        pad = self.attach(2, ['Button SOUTH'])
        for path in ('', '/dev/input/by-id/usb-Old-event-kbd'):
            values['keypad_device'] = path
            self.send(pad, ('Button SOUTH',1))
            def choices(win, title, rows, *args, **kwargs):
                return rows.index('Play slot 9') if title.startswith('Key ') else 0
            with patch.object(keypad_config, 'screen'):
                message = controller_setup.learn_pad(win, values, choices)
            self.assertIn('Mapping changed', message)
            self.assertEqual(values[calculator.field('Button SOUTH')], 'Play slot 9')
            self.assertEqual(values['keypad_device'], path)
            pad.grab.assert_not_called()

    def test_automatic_input_cli_and_saved_overrides(self):
        path = '/dev/input/by-id/usb-Pad-event-kbd'
        def parse(*opts):
            parsed = []
            apply = preferences.apply
            def until_preferences(args):
                apply(args)
                parsed.append(args)
                raise KeyboardInterrupt
            with patch('sys.argv', ['sampler.py', *opts]), patch.object(
                    preferences, 'apply', side_effect=until_preferences), self.assertRaises(KeyboardInterrupt):
                sampler.main()
            return parsed[0]
        self.assertTrue(parse('--headless', '--no-midi').all_keyboards)
        self.assertFalse(parse('--tui', '--no-auto-hid').all_keyboards)
        self.assertFalse(parse('--tui', '--no-auto-hid').use_gamepad)
        self.assertFalse(parse('--tui', '--no-gamepad').use_gamepad)
        self.assertTrue(parse('--tui').use_gamepad)
        self.assertTrue(parse('--headless', '--no-midi', '--no-auto-hid', '--gamepad').use_gamepad)
        self.assertFalse(parse('--tui', '--no-calculator').all_keyboards)
        self.assertFalse(parse('--line').all_keyboards)
        self.assertFalse(parse('--numpad', path).all_keyboards)
        self.assertTrue(parse('--numpad', path, '--auto-hid').all_keyboards)
        audio_settings.save('defaults.json', '{"all_keyboards":false}')
        self.assertFalse(parse('--headless').all_keyboards)
        self.assertTrue(parse('--headless', '--auto-hid').all_keyboards)
        self.assertFalse(preferences.load()['all_keyboards'])

    def gamepad(self, number=1, **options):
        for name, value in dict(ABS_X=0, ABS_Y=1, ABS_Z=2, ABS_RZ=5, ABS_HAT0X=16, ABS_HAT0Y=17).items():
            setattr(self.codes, name, value)
        keys = ['Button ' + key for key in ('SOUTH','EAST','NORTH','WEST','TL','TR',
                                             'SELECT','START','DPAD_UP','DPAD_DOWN','DPAD_LEFT','DPAD_RIGHT')]
        device = self.attach(number, keys, **options)
        device.name = '8BitDo gamepad'
        axes = [(code, NS(min=0, max=255)) for code in (0, 1, 2, 5)]
        axes += [(code, NS(min=-1, max=1)) for code in (16, 17)]
        capabilities = {**device.capabilities(), self.codes.EV_ABS: axes}
        device.capabilities = lambda: capabilities
        self.scan.scan()
        return device

    def axis(self, device, code, *values):
        batch = [NS(type=3, code=code, value=value) for value in values]
        device.read.side_effect = [batch] + [[]]*30

    def press(self, router, pad, button):
        key = 'Button ' + button
        self.send(pad, (key,1), (key,0))
        for _ in range(2):
            event = router.hub.poll()
            self.assertIsNotNone(event)
            router.handle(event, time.monotonic())

    def test_sn30_pro_bluetooth_layouts_match_face_letters_and_menu(self):
        for model, codes in (((0x2dc8, 0x6101), ('EAST','SOUTH','WEST','NORTH')),
                             ((0x045e, 0x02e0), ('SOUTH','EAST','NORTH','WEST'))):
            with self.subTest(model=model):
                pad = self.gamepad(bus=5, model=model)
                pad.name = '8BitDo SN30 Pro'
                r = self.router()
                for slot, code in enumerate(codes):
                    self.press(r, pad, code)
                    self.assertEqual(self.bank.control_slot, slot)
                self.send(pad, ('Button '+codes[0],1), ('Button '+codes[0],0),
                          ('Button '+codes[1],1))
                r.headless = False
                self.assertEqual(r.handle(r.hub.poll(), 1, nested=True), 10)
                self.assertIsNone(r.handle(r.hub.poll(), 2, nested=True))
                self.assertEqual(r.handle(r.hub.poll(), 3, nested=True), 27)
                r.hub.close()

    def test_test_and_learn_only_read_the_selected_bluetooth_gamepad(self):
        import keypad_config
        keyboard = self.attach(3)
        other = self.gamepad(1, bus=5)
        target = self.gamepad(2, bus=5, model=(0x2dc8,0x6101))
        self.send(usb := self.gamepad(4), ('Button WEST', 1))
        self.send(keyboard, ('1', 1))
        self.send(other, ('Button NORTH',1))
        self.send(target, ('Button EAST',1))
        bt = 'bt:AA:BB:CC:DD:EE:FF'
        with patch.object(keypad_config, 'screen'), patch.object(
                calculator, 'bluetooth_nodes', return_value=[(bt, '/dev/input/event2')]):
            key = keypad_config.capture(MagicMock(), preferences.defaults(), 'Test',
                                        gamepad_only=True, bluetooth_id=bt.lower())
        self.assertEqual(key, 'Button SOUTH')  # D-input, physical B
        for ignored in (usb, keyboard, other):
            ignored.read.assert_not_called()
        target.grab.assert_not_called()
        self.assertEqual(self.bank.trigger_count, 0)

    def test_gamepad_groups_on_two_devices_stay_independent(self):
        one, two = self.gamepad(1, bus=5), self.gamepad(2)
        r = self.router()
        self.press(r, one, 'TL')
        self.assertEqual(r.hub.gamepad_label(), 'Pads 5-8')
        self.press(r, two, 'NORTH')
        self.assertEqual(self.bank.control_slot, 3)
        self.assertEqual(r.hub.gamepad_label(), 'Pads 1-4')
        self.press(r, one, 'SOUTH')
        self.assertEqual(self.bank.control_slot, 4)
        self.assertEqual(r.hub.gamepad_label(), 'Pads 5-8')

    def test_gamepad_event_loss_releases_gate_and_cancels_repeat(self):
        pad = self.gamepad()
        r = self.router()
        self.bank.pads[0] = replace(self.bank.pads[0], mode='gate')
        self.send(pad, ('Button SOUTH',1), ('Button DPAD_RIGHT',1))
        r.handle(r.hub.poll(), 0)
        r.handle(r.hub.poll(), .1)
        self.assertTrue(self.bank.gates[0])
        self.assertTrue(r.strip_repeat)
        pad.read.side_effect = [[NS(type=0, code=3, value=0)]]
        self.assertIsNone(r.hub.poll())
        self.assertIsNone(self.bank.gates[0])
        self.assertIsNone(r.strip_repeat)

    def test_gamepad_monitor_lists_only_controllers_and_closes_every_reader(self):
        import gamepad_monitor
        keyboard = self.attach(2)
        pad = self.gamepad(bus=5, model=(0x2dc8, 0x6101))
        pad.name = '8BitDo SN30 Pro'
        with patch('builtins.print') as output:
            gamepad_monitor.monitor(preferences.defaults(), once=True)
        self.assertIn('SN30 Pro B + Start', str(output.call_args_list))
        self.assertNotIn('event2', str(output.call_args_list))
        keyboard.read.assert_not_called()
        self.send(pad, ('Button TL', 1), ('Button TL', 0), ('Button EAST', 1), ('Button EAST', 0))
        with patch('builtins.print') as output, patch('gamepad_monitor.time.sleep',
                side_effect=[None, None, None, KeyboardInterrupt]), self.assertRaises(KeyboardInterrupt):
            gamepad_monitor.monitor(preferences.defaults())
        self.assertIn('Play slot 5', str(output.call_args_list))
        self.assertIn('Bottom face (B)', str(output.call_args_list))
        self.assertEqual(self.bank.trigger_count, 0)
        self.assertEqual(pad.close.call_count, 5)
        pad.grab.assert_not_called()

    def test_gamepad_groups_play_every_pad_and_do_not_steal_keyboard_keys(self):
        self.bank.isolate_mapped_keys = True
        pad = self.gamepad(bus=5, uniq='AA:BB:CC:DD:EE:FF')
        r = self.router()
        for group in range(4):
            for i, button in enumerate(('SOUTH','EAST','WEST','NORTH')):
                self.press(r, pad, button)
                self.assertEqual(self.bank.control_slot, 4*group+i)
            self.press(r, pad, 'TL')
            self.assertEqual(self.bank.control_slot, 4*group+3)
        self.assertEqual(self.bank.trigger_count, 16)
        self.assertEqual(r.hub.gamepad_label(), 'Pads 1-4')
        self.assertIn('Bluetooth gamepad', r.hub.status())
        self.evdev.UInput.assert_not_called()
        pad.grab.assert_not_called()
        self.assertFalse(r.hub.terminal_echo(['Button SOUTH']))

    def test_gamepad_gate_release_survives_group_change_and_reconnect(self):
        pad = self.gamepad(bus=5)
        r = self.router()
        b = self.bank
        b.pads[0] = replace(b.pads[0], mode='gate')
        self.send(pad, ('Button SOUTH',1), ('Button SOUTH',2), ('Button TL',1),
                  ('Button TL',0), ('Button SOUTH',0))
        r.handle(r.hub.poll(), 0)
        self.assertTrue(b.gates[0])
        for i in range(3):
            r.handle(r.hub.poll(), .1+i/10)
        self.assertIsNone(b.gates[0])
        self.assertEqual(b.trigger_count, 1)
        self.assertEqual(r.hub.gamepad_label(), 'Pads 5-8')
        b.pads[4] = replace(b.pads[4], mode='gate')
        self.send(pad, ('Button SOUTH',1))
        r.handle(r.hub.poll(), 1)
        self.assertTrue(b.gates[4])
        new_pad = self.gamepad(bus=5)
        self.assertIsNone(r.hub.poll())
        self.assertFalse(any(b.gates))
        self.press(r, new_pad, 'SOUTH')
        self.assertEqual(b.control_slot, 0)
        self.assertEqual(b.trigger_count, 3)

    def test_gamepad_record_gate_disconnect_and_transport_chord(self):
        pad = self.gamepad(bus=5)
        r = self.router()
        b = self.bank
        self.press(r, pad, 'TR')
        self.assertIsNotNone(b.record_button.source)
        self.assertFalse(b.recording)
        self.send(pad, ('Button WEST', 1), ('Button WEST', 0))
        r.handle(r.hub.poll(), 1)
        self.assertEqual(b.target, 2)
        r.handle(r.hub.poll(), 2)
        self.assertFalse(b.recording)
        self.send(pad, ('Button TR', 1))
        r.handle(r.hub.poll(), 3)
        self.axis(pad, self.codes.ABS_RZ, 245, 0)
        r.handle(r.hub.poll(), 4)
        self.assertTrue(b.seq.overdub)
        self.assertIsNone(b.record_button.source)
        r.handle(r.hub.poll(), 5)
        self.nodes.clear()
        self.scan.scan()
        self.assertIsNone(r.hub.poll())
        self.assertIsNone(b.record_button.pending)

    def test_gamepad_axes_navigate_and_reset_released_holds(self):
        pad = self.gamepad(bus=5)
        r = self.router()
        self.axis(pad, self.codes.ABS_X, 127, 150, 210, 218, 172, 129)
        first = r.hub.poll()
        self.assertEqual(first[0], 'Button DPAD_RIGHT')
        r.handle(first, 0)
        self.assertIsNotNone(r.strip_repeat)
        r.handle(r.hub.poll(), .1)
        self.assertIsNone(r.strip_repeat)
        self.assertIsNone(r.hub.poll())
        self.axis(pad, self.codes.ABS_HAT0Y, -1, 1, 0)
        self.assertEqual([r.hub.poll()[0] for _ in range(4)],
                         ['Button DPAD_UP', calculator.KeyUp('Button DPAD_UP'),
                          'Button DPAD_DOWN', calculator.KeyUp('Button DPAD_DOWN')])
        self.assertIsNone(r.hub.poll())

    def test_gamepad_key_mode_transpose_and_multiple_button_holds(self):
        pad = self.gamepad()
        r = self.router()
        b = self.bank
        self.axis(pad, self.codes.ABS_Z, 255)
        r.handle(r.hub.poll(), 0)
        self.press(r, pad, 'DPAD_UP')
        self.assertEqual(b.pads[0].transpose, 12)
        self.press(r, pad, 'DPAD_LEFT')
        self.axis(pad, self.codes.ABS_Z, 0)
        r.handle(r.hub.poll(), 1)
        self.assertEqual(b.pads[0].transpose, 11)
        self.assertEqual(b.strip_index, 0)
        self.assertIsNone(b.chromatic)
        self.axis(pad, self.codes.ABS_Z, 255, 0)
        r.handle(r.hub.poll(), 2)
        r.handle(r.hub.poll(), 3)
        self.assertEqual(b.chromatic, 0)
        self.send(pad, ('Button SOUTH',1), ('Button WEST',1))
        r.handle(r.hub.poll(), 4)
        r.handle(r.hub.poll(), 5)
        self.assertEqual(len(b.voices), 2)
        self.assertTrue(all(voice[3].key_down for voice in b.voices.values()))
        self.assertEqual({key[1] for key in b.voices}, {'Button SOUTH', 'Button WEST'})
        self.nodes.clear()
        self.scan.scan()
        self.assertIsNone(r.hub.poll())
        self.assertFalse(b.voices)

    def test_gamepad_works_in_terminal_menus_and_nested_dialogs(self):
        pad = self.gamepad(bus=5)
        c = terminal_ui.Controls(self.bank, NS(level=80))
        c.win = Screen()
        hub = Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {})
        self.press(router, pad, 'START')
        self.assertTrue(c.menu.open)
        self.press(router, pad, 'DPAD_DOWN')
        self.assertEqual(c.menu.group_row, 1)
        self.press(router, pad, 'EAST')
        self.assertFalse(c.menu.open)
        self.send(pad, ('Button SOUTH',1), ('Button SOUTH',0), ('Button EAST',1))
        self.assertEqual(router.handle(hub.poll(), 1, nested=True), 10)
        self.assertIsNone(router.handle(hub.poll(), 2, nested=True))
        self.assertEqual(router.handle(hub.poll(), 3, nested=True), 27)
        self.assertEqual(self.bank.trigger_count, 0)

    def test_gamepad_headless_menu_and_disconnect(self):
        pad = self.gamepad(bus=5)
        panel = fixture()
        self.addCleanup(panel.close)
        self.bank = panel.b
        self.bank.hid_discovery = self.scan
        router = self.router()
        panel.controls = router.c
        self.press(router, pad, 'START')
        self.assertTrue(panel.modal)
        self.press(router, pad, 'SOUTH')
        self.assertTrue(panel.inside)
        self.press(router, pad, 'EAST')
        self.assertFalse(panel.inside)
        self.nodes.clear()
        self.scan.scan()
        self.assertIsNone(router.hub.poll())
        self.assertFalse(panel.modal)
        self.assertFalse(router.owner)
        self.assertEqual(self.bank.trigger_count, 0)

    def test_gamepad_does_not_consume_or_echo_unrelated_shared_controllers(self):
        keyboard = self.attach(2, ['Key A', 'Row 1'])
        self.attach(3, ['Button SIDE', 'Button EXTRA'])
        pad = self.gamepad(bus=5)
        self.bank.gamepad_settings = dict(gamepad_south='Play slot 15', gamepad_east='Disabled')
        r = self.router()
        self.press(r, pad, 'SOUTH')
        self.assertEqual(self.bank.control_slot, 14)
        self.send(pad, ('Button EAST',1))
        self.assertIsNone(r.hub.poll())
        self.assertEqual(self.bank.trigger_count, 1)
        self.send(keyboard, ('Row 1',1))
        r.handle(r.hub.poll(),1)
        # Row 1 still follows the selected page, independently of the gamepad group.
        self.assertEqual(self.bank.control_slot, pad_layout.grid(self.bank).slots(14)[0])
        self.assertEqual(self.bank.trigger_count, 2)
        self.assertEqual(r.hub.gamepad_label(), 'Pads 1-4')
        self.assertFalse(keyboard.grab.called)
        self.scan.keyboards = False
        self.scan.scan()
        self.assertEqual(len(self.scan.devices), 1)
        self.assertTrue(self.scan.devices[0].gamepad)
        self.scan.bluetooth = False
        self.scan.scan()
        self.assertFalse(self.scan.devices)
        self.scan.bluetooth = True
        self.scan.gamepads = False
        self.scan.scan()
        self.assertFalse(self.scan.devices)

    def test_hotplug_during_gate_with_missing_saved_primary(self):
        path = '/dev/input/by-id/usb-Old-event-kbd'
        self.scan.reserved = (path,)
        router = self.router(path)
        h = router.hub
        self.bank.pads[1] = replace(self.bank.pads[1],mode='gate')
        self.scan.scan()
        self.assertIsNone(h.poll())
        self.assertIn('Searching',h.status())
        # Like the 8BitDo Retro 18, one mouse interface plus a full key report.
        pointer = self.attach(0,['Button EXTRA','Button SIDE'])
        keys = [*'0123456789','Key A','Key Z','Space','Enter','Row 2']
        pad = self.attach(1,keys,model=(0x2dc8,0x5204))
        reports = {**pad.capabilities(), self.codes.EV_REL: [6,12], self.codes.EV_ABS: [(32,None)]}
        pad.capabilities = lambda: reports
        self.scan.scan()
        count = self.evdev.InputDevice.call_count
        self.scan.scan()
        self.assertEqual(self.evdev.InputDevice.call_count,count)
        self.send(pad,('2',1),('2',2))
        router.handle(h.poll(),0)
        self.assertEqual(self.bank.trigger_count,1)
        self.assertIsNotNone(self.bank.gates[1])
        pad.grab.assert_called_once()
        pointer.grab.assert_not_called()
        pointer.read.assert_not_called()
        del self.nodes['/dev/input/event1']
        self.scan.scan()
        self.assertIsNone(h.poll())
        self.assertIsNone(self.bank.gates[1])
        pad.ungrab.assert_called_once()
        again = self.attach(7,keys,model=(0x2dc8,0x5204))
        self.scan.scan()
        self.send(again,('2',1),('2',0))
        router.handle(h.poll(),1)
        router.handle(h.poll(),1.1)
        self.assertEqual(self.bank.trigger_count,2)
        self.assertIsNone(self.bank.gates[1])
        self.assertFalse(any(self.root.iterdir()))

    def test_combined_pointer_or_joystick_keeps_all_motion_controls(self):
        self.bank.isolate_mapped_keys = True
        pad = self.attach(2)
        keys = pad.capabilities()
        router = self.router()
        for kind in (self.codes.EV_REL, self.codes.EV_ABS, self.codes.EV_SW):
            with self.subTest(kind=kind):
                pad.capabilities = lambda: {**keys, kind: [0]}
                self.scan.cache.clear()
                self.scan.scan()
                self.assertFalse(self.scan.devices[0].dedicated)
                self.send(pad, ('2',1), ('2',0))
                router.handle(router.hub.poll(), 0)
                router.handle(router.hub.poll(), 1)
                self.assertEqual(self.bank.control_slot, 1)
                pad.grab.assert_not_called()
                self.evdev.UInput.assert_not_called()
                # Even the Retro 18 exception must reject X/Y and switch reports.
                pad.info.vendor, pad.info.product = 0x2dc8, 0x5204
                self.assertFalse(calculator.dedicated_device(pad, self.codes, pad.capabilities()))
                pad.info.vendor = pad.info.product = 0

    def test_reused_event_number_cannot_grab_replacement_keyboard(self):
        self.attach(4)
        self.scan.scan()
        full = self.attach(4,[*'0123456789','Key A','Row 7'])
        router = self.router()
        self.assertIsNone(router.hub.poll())
        full.grab.assert_not_called()
        self.scan.scan()
        self.send(full,('Row 7',1))
        router.handle(router.hub.poll(),1)
        self.assertEqual(self.bank.control_slot,6)
        full.grab.assert_not_called()

    def test_saved_aliases_bluetooth_and_virtual_filter(self):
        path = '/dev/input/by-id/usb-primary-event-kbd'
        address = 'AA:BB:CC:DD:EE:FF'
        self.aliases[path] = '/dev/input/event1'
        self.attach(1)
        self.attach(2,bus=5,uniq=address)
        self.attach(3,bus=6)
        self.attach(4,bus=5,uniq='00:01:02:03:04:05')
        self.attach(5,[])
        scan = local_hid.Discovery((path,'bt:'+address))
        scan.scan()
        self.assertEqual([d.path for d in scan.devices],['/dev/input/event4'])
        scan = local_hid.Discovery((path,),bluetooth=False)
        scan.scan()
        self.assertFalse(scan.devices)

    def test_local_key_mode_chord_uses_real_releases_and_ignores_os_repeat(self):
        self.bank.positions[0] = self.bank.lengths[0] = 8
        keyboard = self.attach(1, ['Key C', 'Row 1', 'Up', 'Down'])
        self.scan.scan()
        r = self.router(**{'Key C':'Key Mode'})
        self.send(keyboard, ('Key C',1), ('Down',1), ('Down',2), ('Down',0), ('Key C',0))
        for n in range(4):
            r.handle(r.hub.poll(), n/10)
        self.assertEqual(self.bank.pads[0].transpose, -12)
        self.assertEqual(self.bank.levels[0], 100)
        self.assertIsNone(self.bank.chromatic)
        self.assertFalse(self.bank.key_mode_holds)

    def learning_panel(self, *, desktop=False):
        from panel_settings import Settings
        panel = fixture()
        self.addCleanup(panel.close)
        panel.b.project = self.root / 'bank.zip'
        panel.b.saved_version = panel.b.version
        panel.b.hid_discovery = self.scan
        c = panel.controls = terminal_ui.Controls(panel.b, panel.gain)
        hub = Hub(c, '', False, [], desktop=desktop)
        self.addCleanup(hub.close)
        panel.enter()
        panel.tool = Settings(panel)
        return panel, Router(hub, {}, headless=True)

    def test_key_mode_and_chords_stay_playable_on_the_navigating_keyboard(self):
        from test_bgwxchords import pitches
        kb = self.attach(1, ['Down', 'Row 9', 'Key A', 'Key Z', 'Key S'])
        self.scan.scan()
        panel, router = self.learning_panel()
        b = panel.b
        b.pad_layout = 'Piano'
        b.pads[0] = replace(b.pads[0], mode='gate', release=0)
        b.piano_start = 60
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Keys', chord_shape='Major'))
        router.hub.remap({'Row 9':'Key Mode', 'Key A':'Play slot 2'})

        def press(*keys):
            self.send(kb, *keys)
            for _ in keys:
                router.handle(router.hub.poll(), time.monotonic())
        press(('Down',1), ('Down',0))
        self.assertTrue(router.owner)
        screen = panel.tool.screen()
        press(('Row 9',1), ('Row 9',0))
        self.assertEqual(b.chromatic, 0)
        press(('Key A',1))
        self.assertEqual(pitches(b), [61,65,68])
        press(('Key A',0), ('Key Z',1))
        self.assertEqual(pitches(b), [60,64,67])
        press(('Key Z',0))
        self.assertFalse(pitches(b))
        self.assertEqual(panel.tool.screen(), screen)
        press(('Row 9',1), ('Row 9',0))
        self.assertIsNone(b.chromatic)
        self.assertEqual(panel.tool.screen(), screen)

    def test_panel_learn_takes_first_new_press_after_release_without_playing(self):
        keyboard = self.attach(1, ['Right', 'Key Z', 'Key A', 'Row 1'])
        self.scan.scan()
        panel, router = self.learning_panel()
        hub = router.hub
        panel.tool.start_learn('Navigate Left')
        self.send(keyboard, ('Right', 0), ('Key Z', 1), ('Key Z', 2), ('Row 1', 1), ('Row 1', 0))
        for _ in range(5):
            router.handle(hub.poll(), time.monotonic())
        self.assertEqual(preferences.load()[calculator.field('Key Z')], 'Navigate Left')
        self.assertEqual(preferences.load()[calculator.field('Row 1')], 'Page pad 1')
        self.assertFalse(panel.learning_key)
        self.assertEqual(panel.b.trigger_count, 0)
        self.assertFalse(router.repeat)
        keyboard.grab.assert_not_called()

    def test_keyboard_wizard_live_only_on_pressed_device_and_reconnect(self):
        import keyboard_maps
        keys = ['Row 1', 'Left Ctrl', 'Right']
        first = self.attach(2, keys, uniq='Keyboard 1')
        second = self.attach(3, keys, uniq='Keyboard 2')
        self.scan.scan()
        panel, router = self.learning_panel()
        hub, tool = router.hub, panel.tool

        def select(*names):
            for name in names:
                tool.page.index = [i.label for i in tool.page.items].index(name)
                tool.key('B')

        def hit(dev, key):
            self.send(dev, (key,1), (key,2), (key,0))
            for _ in range(3):
                router.handle(hub.poll(), time.monotonic())

        select('MIDI & Controllers', 'USB HID', 'Map keyboard', 'Map one key')
        hit(first, 'Row 1')
        select('Play slots', 'Play slot 4', 'Map next key')
        hit(second, 'Right')
        self.assertTrue(panel.learning_key)
        hit(first, 'Left Ctrl')
        select('Play slots', 'Play slot 3')
        self.assertFalse(panel.b.trigger_count)
        self.assertEqual(preferences.load()['keyboard_maps'], {})
        select('Apply 2 changes')
        self.assertEqual(preferences.load()['keyboard_maps'][keyboard_maps.identify(first).id]['keys'],
                         {'Row 1':'Play slot 4', 'Left Ctrl':'Play slot 3'})
        self.assertFalse(tool.restart_pending)
        self.assertFalse(tool.changes)
        self.assertEqual(hub.shared_keys['Row 1'], 'Page pad 1')
        panel.midi_menu(False)
        hit(first, 'Row 1')
        self.assertEqual(panel.b.control_slot, 3)
        hit(second, 'Row 1')
        self.assertEqual(panel.b.control_slot, 0)
        hit(first, 'Left Ctrl')
        self.assertEqual(panel.b.control_slot, 2)
        del self.nodes['/dev/input/event2']
        replacement = self.attach(2, keys, uniq='Different keyboard')
        moved = self.attach(8, keys, uniq='Keyboard 1')
        self.scan.scan()
        hit(replacement, 'Row 1')
        self.assertEqual(panel.b.control_slot, 0)
        hit(moved, 'Row 1')
        self.assertEqual(panel.b.control_slot, 3)
        first.grab.assert_not_called()
        second.grab.assert_not_called()

    def test_sparse_usb_and_bluetooth_maps_exclude_every_shared_key(self):
        import keyboard_maps
        # Cover the full keyboard vocabulary without presenting a gamepad
        # (East and South together with a D-pad) to the discovery code.
        keys = set(calculator.KEYS)
        usb = self.attach(1, keys - {'Button SOUTH'}, uniq='USB keys')
        bt = self.attach(2, keys - {'Button EAST'}, bus=5, uniq='12:34:56:78:9A:BC')
        other = self.attach(3, ['Key Q', 'Row 1'], uniq='Shared keys')
        b = self.bank
        b.pad_layout = 'Piano'
        b.keyboard_maps = {keyboard_maps.identify(d).id: dict(
            name='Custom', keys={'Key Q': f'Play slot {slot}'}) for d, slot in ((usb, 4), (bt, 8))}
        self.scan.scan()
        router = self.router()
        hub = router.hub
        self.assertIsNone(hub.poll())
        hub.remap(dict.fromkeys(keys, 'Play slot 15'))
        for pad, _, _ in tuple(hub.queue):
            if pad.device is other:
                continue
            self.assertEqual(pad.allowed, {'Key Q'})
            self.assertFalse(pad.piano_keys)
            self.assertFalse(pad.reboot_keys)
            for name in pad.hid.keys - {'Key Q'}:
                self.send(pad.device, (name, 1), (name, 0))
                self.assertIsNone(hub.poll(), name)
        for d, slot in ((usb, 4), (bt, 8), (other, 15)):
            self.send(d, ('Key Q', 1), ('Key Q', 0))
            for _ in range(2):
                router.handle(hub.poll(), time.monotonic())
            self.assertEqual(b.control_slot, slot - 1)
        self.assertEqual(b.trigger_count, 3)

    def test_device_bindings_replace_shared_grid_piano_and_shortcuts_until_cleared(self):
        import keyboard_maps
        keys = ['Row 1', 'F3', 'Enter', 'Key Z', 'Key T', 'Key A', 'Key S', 'Down']
        first = self.attach(2, keys, uniq='custom')
        other = self.attach(3, keys, uniq='shared')
        board = keyboard_maps.identify(first)
        b = self.bank
        b.pad_layout = 'Piano'
        b.keyboard_maps = {board.id: dict(name='Custom', keys={'Key A':'Play slot 4',
                                                              'Key S':'Disabled'})}
        self.scan.scan()
        router = self.router(**{'Key T':'Play slot 9'})
        hub = router.hub
        self.assertIsNone(hub.poll())
        reader = next(pad for pad, _, _ in hub.queue if pad.keyboard == board)
        self.assertEqual(reader.allowed, {'Key A'})
        self.assertFalse(reader.piano_keys)
        def tap(device, key):
            self.send(device, (key,1), (key,0))
            for _ in range(2):
                router.handle(hub.poll(), time.monotonic())
        tap(first, 'Key A')
        self.assertEqual((b.control_slot, b.trigger_count), (3,1))
        for key in keys:
            if key != 'Key A':
                tap(first, key)
        self.assertEqual((b.control_slot, b.trigger_count), (3,1))
        self.assertIsNone(b.record_button.source)
        tap(other, 'Row 1')
        self.assertEqual(b.control_slot, 0)
        tap(other, 'Key T')
        self.assertEqual(b.control_slot, 8)
        hub.remap({'Key T':'Play slot 7', 'Key A':'Play slot 1'})
        tap(first, 'Key T')
        self.assertEqual(b.control_slot, 8)
        tap(first, 'Key A')
        self.assertEqual(b.control_slot, 3)
        self.send(first, ('Key T',1), ('Key T',0))
        self.assertEqual(hub.poll(learn=True)[0], 'Key T')
        b.keyboard_maps = {}
        hub.remap({})
        self.assertIn('Key S', reader.piano_keys)
        tap(first, 'Key S')
        self.assertEqual(b.control_slot, 1)
        tap(first, 'Key T')
        self.assertEqual(b.control_slot, 6)
        self.assertIs(reader.device, first)

    def test_profile_suppresses_regular_local_keys_in_tui_and_desktop_but_not_ssh(self):
        import keyboard_maps
        d = self.attach(4, ['Row 1', 'Key Z', 'Down', 'Key J', 'Equals', 'Key E'], uniq='dedicated')
        self.bank.pad_layout = 'Piano'
        self.bank.keyboard_maps = {keyboard_maps.identify(d).id: dict(
            name='Custom', keys={'Key J':'Navigate Down'})}
        self.scan.scan()
        for desktop, isolate in ((False, False), (False, True), (True, False)):
            with self.subTest(desktop=desktop, isolate=isolate):
                self.bank.isolate_mapped_keys = isolate
                c = terminal_ui.Controls(self.bank, NS(level=80))
                c.win = Screen()
                h = Hub(c, '', False, [], desktop=desktop)
                self.addCleanup(h.close)
                router = Router(h, {})
                self.assertIsNone(h.poll())
                c.open_strip_menu()
                self.send(d, ('Down',1), ('Down',2), ('Down',0))
                self.assertIsNone(h.poll())
                self.assertTrue(h.terminal_echo(('Down',)))
                self.assertTrue(h.terminal_echo(('Down',)))
                self.assertFalse(h.terminal_echo(('Down',)))
                self.send(d, ('Key J',1), ('Key J',0))
                router.handle(h.poll(), 0)
                router.handle(h.poll(), .1)
                self.assertEqual(c.menu.group_row, 1)
                self.assertEqual(router.menu_labels(), {'Down':'Key J'})
                self.assertEqual(h.terminal_echo(('Key J',)), not isolate)
                c.menu.open = False
                self.send(d, ('Key Z',1), ('Key Z',0))
                self.assertTrue(h.terminal_echo(('Key Z',)))  # arrived during getch
                self.assertIsNone(h.poll())
                self.send(d, ('Row 1',1), ('Row 1',0))
                self.assertIsNone(h.poll())
                self.assertTrue(h.terminal_echo(('Row 1','1')))
                for physical, typed in (('Equals','+'), ('Row 1','!'), ('Key E',chr(5))):
                    self.send(d, (physical,1), (physical,0))
                    self.assertIsNone(h.poll())
                    self.assertTrue(h.terminal_echo(terminal_ui.echo_keys(typed)))
                self.assertEqual(self.bank.trigger_count, 0)
                h.close()
        with patch.dict(os.environ, SSH_TTY='ssh'):
            h = Hub(terminal_ui.Controls(self.bank, NS(level=80)), '', False, [])
            self.addCleanup(h.close)
            self.send(d, ('Row 1',1), ('Row 1',0))
            self.assertIsNone(h.poll())
            self.assertFalse(h.terminal_echo(('Row 1','1')))

    def test_custom_map_ignores_shift_and_unmapped_keys_after_bluetooth_reconnect(self):
        import keyboard_maps
        mac = 'AB:CD:EF:00:11:22'
        d = self.attach(2, bus=5, uniq=mac)
        b = self.bank
        b.keyboard_maps = {keyboard_maps.identify(d).id: dict(name='Pad', keys={'2':'Play slot 6'})}
        self.scan.scan()
        router = self.router()
        router.options.update(nav_enabled=True, nav_hold='0')
        for event in (2, 8):
            if event == 8:
                del self.nodes['/dev/input/event2']
                d = self.attach(event, bus=5, uniq=mac.lower())
                self.scan.scan()
            self.send(d, ('0',1), ('1',1), ('Enter',1))
            self.assertIsNone(router.hub.poll())
            self.assertEqual(router.hub.queue[0][0].allowed, {'2'})
            self.send(d, ('2',1), ('2',0))
            router.handle(router.hub.poll(), 0)
            router.handle(router.hub.poll(), .1)
            self.assertEqual(b.control_slot, 5)
        self.assertEqual(b.trigger_count, 2)

    def test_applying_first_device_map_cancels_the_old_navigation_hold(self):
        import keyboard_maps
        keyboard = self.attach(1, ['Down', 'Key Q'], uniq='Keys')
        self.scan.scan()
        r = self.router()
        self.send(keyboard, ('Down',1))
        r.handle(r.hub.poll(), 0)
        self.assertIsNotNone(r.strip_repeat)
        level = self.bank.levels[0]
        self.bank.keyboard_maps = {keyboard_maps.identify(keyboard).id:
                                   dict(name='Keys', keys={'Key Q':'Play slot 4'})}
        r.hub.remap({})
        r.tick(1)
        self.assertEqual(self.bank.levels[0], level)
        self.assertIsNone(r.strip_repeat)
        self.send(keyboard, ('Down',0), ('Down',1), ('Down',0))
        self.assertEqual(r.hub.poll()[0], calculator.KeyUp('Down'))
        self.assertIsNone(r.hub.poll())

    def test_key_held_across_first_mapping_releases_without_restoring_shared_plays(self):
        import keyboard_maps
        b = self.bank
        b.pads[0] = replace(b.pads[0], mode='gate', release=0)
        keyboard = self.attach(1, ['Row 1','Key B'], uniq='Keys')
        self.scan.scan()
        h = self.router().hub
        self.send(keyboard, ('Row 1',1))
        h.dispatch(h.poll())
        self.assertIsNotNone(b.gates[0])
        b.keyboard_maps = {keyboard_maps.identify(keyboard).id: dict(name='Custom',
                                                                     keys={'Key B':'Play slot 2'})}
        h.remap({})
        self.send(keyboard, ('Row 1',0), ('Row 1',1), ('Row 1',0))
        h.dispatch(h.poll())
        self.assertIsNone(b.gates[0])
        self.assertIsNone(h.poll())
        self.assertEqual(b.trigger_count, 1)

    def test_keyboard_setup_physical_only_over_ssh_and_bluetooth_reconnect(self):
        import keyboard_maps
        import keypad_config
        win = MagicMock()
        win.getdelay.return_value = -1
        win.getch.side_effect = [ord('a'), 27, -1]
        with patch.object(keypad_config, 'screen'), patch.dict(os.environ, SSH_TTY='ssh'):
            self.assertIsNone(keypad_config.capture(win, preferences.defaults(), 'Key', identify=True))
            device = self.attach(2, ['Key A'], bus=5, uniq='AA:BB:CC:DD:EE:FF')
            self.send(device, ('Key A', 1))
            key, board = keypad_config.capture(win, preferences.defaults(), 'Key', identify=True)
        self.assertEqual((key, board), ('Key A', keyboard_maps.identify(device)))
        self.bank.keyboard_maps = {board.id: dict(name='Keys', keys={key:'Play slot 2'})}
        self.scan.scan()
        r = self.router()
        for n in (2, 9):
            if n == 9:
                del self.nodes['/dev/input/event2']
                device = self.attach(9, ['Key A'], bus=5, uniq=device.uniq.lower())
                self.scan.scan()
            self.send(device, ('Key A', 1))
            event = r.hub.poll()
            self.assertEqual(event[1]['keys']['Key A'], 'Play slot 2')
            r.handle(event, time.monotonic())
            self.assertEqual(self.bank.control_slot, 1)

    def test_keyboard_setup_preserves_legacy_overrides_and_primary_isolation(self):
        from controllers import profile
        import keyboard_maps
        path = '/dev/input/by-id/usb-Pad-event-kbd'
        device = self.attach(2, ['Key A','1'], uniq='pad-1')
        self.aliases[path] = '/dev/input/event2'
        self.scan.reserved = (path,)
        self.scan.scan()
        c = terminal_ui.Controls(self.bank, NS(level=80), True)
        legacy = dict(profile(path, True), keys={'Key A':'Loop', '1':'Play slot 2'})
        self.bank.keyboard_maps = {keyboard_maps.identify(device).id: dict(
            name='Custom', keys={'Key A':'Play slot 4'})}
        h = Hub(c, '', False, [legacy])
        self.addCleanup(h.close)
        self.send(device, ('Key A',1))
        event = h.poll()
        self.assertEqual(event[1]['keys'], {'Key A':'Play slot 4', '1':'Play slot 2'})
        board = keyboard_maps.identify(device)
        self.assertEqual(h.connected_keyboard(board.id), board.with_keys(legacy['keys']))
        self.assertIsNone(h.connected_keyboard('unknown'))
        self.assertEqual(legacy['keys']['Key A'], 'Loop')
        self.bank.keyboard_maps = {}
        h.remap({})
        self.send(device, ('Key A',1))
        self.assertEqual(h.poll()[1]['keys']['Key A'], 'Loop')
        device.grab.assert_called_once_with()

    def test_wizard_owner_can_reconnect_mid_row_without_losing_or_switching_maps(self):
        names = ['Escape', 'Right', 'Row 1']
        first = self.attach(2, names, uniq='Player')
        self.scan.scan()
        panel, router = self.learning_panel()
        tool = panel.tool
        tool.edit('keyboard_maps')
        tool.key('B')
        tool.key('B')

        def tap(board, key):
            self.send(board, (key, 1), (key, 0))
            for _ in range(2):
                router.handle(router.hub.poll(), time.monotonic())

        router.owner = 'pad:/dev/input/event2'
        tap(first, 'Escape')
        self.assertEqual(tool.learn_action.sequence.index, 1)
        del self.nodes['/dev/input/event2']
        self.scan.scan()
        router.hub.poll()
        self.assertIsNone(router.owner)
        self.assertTrue(panel.learning_key)
        replacement = self.attach(2, names, uniq='Other')
        moved = self.attach(8, names, uniq='Player')
        self.scan.scan()
        tap(replacement, 'Right')
        self.assertEqual(tool.learn_action.sequence.index, 1)
        tap(moved, 'Row 1')
        self.assertEqual(tool.learn_action.sequence.keys[:2], ['Escape', 'Row 1'])
        self.assertFalse(panel.b.trigger_count)
        self.assertFalse(preferences.load()['keyboard_maps'])

    def test_check_key_consumes_presses_repeats_and_releases_without_dispatch(self):
        keys = ['Enter', 'Escape', 'Right', 'Row 1', '1']
        keyboard = self.attach(1, keys, uniq='Check')
        self.scan.scan()
        panel, router = self.learning_panel()
        tool = panel.tool
        before = preferences.load()
        tool.keyboard(check=True)
        for i, key in enumerate(keys):
            if i:
                tool.page.index = 1  # Check another key
                tool.key('B')
            self.assertTrue(panel.learning_key)
            self.send(keyboard, (key,1), (key,2), (key,0))
            for _ in range(3):
                event = router.hub.poll()
                if event:
                    router.handle(event, time.monotonic())
            self.assertFalse(panel.learning_key)
            self.assertEqual(tool.page.title, 'Shared keymap')
            name = 'KP ' + key if key in ('Enter', '1') else key
            self.assertEqual(tool.page.items[0].label, name + '  ' + calculator.DEFAULTS[key])
            self.assertFalse(panel.b.recording)
            self.assertFalse(panel.b.trigger_count)
            self.assertFalse(tool.changes)
        self.assertEqual(preferences.load(), before)

    def test_remapping_the_navigator_offers_menu_keys_and_allows_another_controller(self):
        import keyboard_maps
        primary = self.attach(2, ['Left', 'Right', 'Down', 'Key Q'], uniq='Navigator')
        other = self.attach(4, ['Left', 'Right', 'Down'], uniq='Backup')
        self.scan.scan()
        panel, router = self.learning_panel()
        tool = panel.tool
        hub = router.hub
        def tap(device, key):
            self.send(device, (key, 1), (key, 0))
            for _ in range(2):
                router.handle(hub.poll(), time.monotonic())
                panel.poll()

        tool.edit('keyboard_maps')
        tap(primary, 'Right')  # Quick setup
        tap(primary, 'Right')  # Start
        self.assertTrue(panel.learning_key)
        tap(primary, 'Key Q')
        tool.back()
        tool.page.index = next(i for i, row in enumerate(tool.page.items) if row.label == 'Review now')
        tap(primary, 'Right')
        tap(primary, 'Right')
        self.assertEqual(tool.page.title, 'Menu keys missing')
        self.assertFalse(preferences.load()['keyboard_maps'])
        tap(primary, 'Right')
        self.assertEqual(tool.page.title, 'Add menu keys')
        self.assertNotIn('More actions', tool.screen()[1])
        tap(primary, 'Left')
        tap(primary, 'Right')
        tap(primary, 'Down')
        tap(primary, 'Right')  # Apply anyway
        saved = preferences.load()['keyboard_maps'][keyboard_maps.identify(primary).id]['keys']
        self.assertEqual(saved, {'Key Q':'Play slot 1'})
        self.assertIsNone(router.owner)
        self.assertTrue(panel.modal)
        tap(primary, 'Down')
        self.assertIsNone(router.owner)
        tap(other, 'Down')
        self.assertEqual(router.owner, 'pad:/dev/input/event4')

    def test_device_setup_accepts_whole_row_in_one_packet_without_playing(self):
        keys = ['Escape'] + ['Key '+ch for ch in 'ABCDEFGHIJKLMNO']
        keyboard = self.attach(1, [*keys, 'Enter'], uniq='Row')
        self.scan.scan()
        panel, router = self.learning_panel()
        tool = panel.tool
        tool.edit('keyboard_maps')
        tool.key('B')
        tool.key('B')
        self.assertTrue(panel.learning_key)
        packet = [(key, value) for key in (*keys, 'Enter') for value in (1, 2, 0)]
        self.send(keyboard, *packet)
        for _ in packet:
            event = router.hub.poll()
            if event:
                self.assertNotEqual(event[0], 'Enter')
                router.handle(event, time.monotonic())
        self.assertFalse(panel.learning_key)
        self.assertEqual(tool.page.items[tool.page.index].label, 'Apply 16 changes')
        self.assertFalse(panel.b.trigger_count)
        self.assertFalse(panel.b.recording)
        self.assertFalse(preferences.load()['keyboard_maps'])
        tool.key('B')
        saved = preferences.load()
        mapped = next(iter(saved['keyboard_maps'].values()))['keys']
        self.assertEqual(mapped, {k:f'Play slot {i}' for i,k in enumerate(keys,1)})
        self.assertEqual(router.hub.shared_keys, calculator.DEFAULTS)
        self.assertFalse(tool.restart_pending)
        # Releasing the newly learned Escape must not close another menu or
        # invoke its previous Stop action. It now plays the first pad.
        panel.midi_menu(False)
        self.send(keyboard, ('Escape',1), ('Escape',0))
        for _ in range(2):
            router.handle(router.hub.poll(), time.monotonic())
        self.assertEqual(panel.b.trigger_count, 1)
        self.assertFalse(panel.open)

    def test_wizard_collects_quick_taps_but_never_leaks_into_review(self):
        names = [*'0123456789', 'Left Ctrl', 'Left shift', 'Key Z', 'Key A',
                 'Slash', 'Period', 'Key X', 'Quote', 'Backslash']
        keyboard = self.attach(1, names+['Enter'])
        self.scan.scan()
        panel, router = self.learning_panel()
        panel.b.pad_layout = 'Piano'
        panel.tool.learn_slots()
        # One evdev read can contain multiple taps and typematic repeats.
        # The trailing key must not press Apply or arm recording.
        packet = [(name, value) for name in names+['Enter'] for value in (1,2,0)]
        self.send(keyboard, *packet)
        for _ in range(len(packet)):
            event = router.hub.poll()
            if event:
                self.assertNotEqual(event[0], 'Enter')
                router.handle(event, time.monotonic())
        self.assertEqual(panel.tool.screen()[0], 'Review keys')
        self.assertEqual(panel.tool.learn_action.keys, names)
        self.assertEqual(panel.b.trigger_count, 0)
        self.assertFalse(panel.b.recording)
        self.assertEqual(preferences.load()['keypad_1'], 'Page pad 1')
        panel.tool.key('B')
        saved = preferences.load()
        for i, key in enumerate(names, 1):
            self.assertEqual(router.hub.controls.keymap[key], f'Play slot {i}')
            self.assertEqual(saved[calculator.field(key)], f'Play slot {i}')

    def test_wizard_learns_escape_then_discards_queued_taps_on_pause(self):
        keyboard = self.attach(1, ['Key A', 'Escape', 'Key B', 'Key C'])
        self.scan.scan()
        panel, router = self.learning_panel()
        panel.tool.learn_slots()
        self.send(keyboard, ('Key A',1), ('Escape',1), ('Escape',0), ('Escape',1), ('Key B',1))
        for _ in range(4):
            router.handle(router.hub.poll(), time.monotonic())
        self.assertEqual(panel.tool.learn_action.state, 'options')
        panel.tool.key('B')
        self.send(keyboard, ('Key C', 1))
        router.handle(router.hub.poll(), time.monotonic())
        self.assertEqual(panel.tool.learn_action.keys[:4], ['Key A','Escape','Key C',None])

    def test_learn_consumes_the_local_copy_of_enter_only_once(self):
        keyboard = self.attach(1, ['Return', 'Enter', 'Row 1'])
        self.scan.scan()
        panel, router = self.learning_panel(desktop=True)
        panel.tool.start_learn('Navigate Up')
        self.send(keyboard, ('Enter', 1), ('Enter', 0))
        router.handle(router.hub.poll(), time.monotonic())
        self.assertEqual(panel.tool.kind, 'confirm')
        self.assertTrue(router.hub.terminal_echo(('Enter',)))
        self.assertFalse(router.hub.terminal_echo(('Enter',)))
        self.assertEqual(preferences.load()[calculator.field('Enter')], 'Record / finish')

    def test_learn_prefers_the_physical_key_when_getch_wakes_first(self):
        import keypad_config
        from pad_navigation import Window
        keyboard = self.attach(1, ['Row 4', '4'])
        self.scan.scan()
        c = terminal_ui.Controls(self.bank, NS(level=80))
        hub = Hub(c, '', False, [])
        self.addCleanup(hub.close)
        win = MagicMock()
        win.getmaxyx.return_value = (12, 42)
        def input_event():
            self.send(keyboard, ('Row 4', 1), ('Row 4', 0))
            return ord('4')
        win.getch.side_effect = input_event
        target = Window(win, Router(hub, {}), lambda: True)
        self.assertEqual(keypad_config.capture(target, preferences.defaults(), 'Learn'), 'Row 4')
        self.assertFalse(hub.terminal_echo(('Row 4',)))
        self.assertEqual(hub.poll()[0], calculator.KeyUp('Row 4'))
        self.assertEqual(self.bank.trigger_count, 0)

    def test_panel_learn_opens_unassigned_hid_and_ignores_gamepad(self):
        button = self.attach(1, ['Button SIDE'])
        gamepad = self.gamepad(2, bus=5)
        panel, router = self.learning_panel()
        hub = router.hub
        self.assertIsNone(hub.poll())
        button.read.assert_not_called()
        panel.tool.start_learn('Record / finish')
        self.press(router, gamepad, 'DPAD_DOWN')
        self.assertTrue(panel.learning_key)
        self.send(button, ('Button SIDE', 1))
        router.handle(hub.poll(), time.monotonic())
        self.assertFalse(panel.learning_key)
        self.assertEqual(preferences.load()[calculator.field('Button SIDE')], 'Record / finish')
        self.assertFalse(panel.b.record_button.source)
        self.assertIsNone(hub.poll())
        reader = next(p for p, config, _ in hub.queue if not config.get('gamepad'))
        self.assertIs(reader.device, button)
        self.assertIn('Button SIDE', reader.allowed)

    def test_learn_modifiers_live_without_reopening_or_counting_probe(self):
        media = self.attach(0, ['Mute', 'Volume up'])
        keyboard = self.attach(1, ['Right', 'Left Ctrl', 'Left shift', 'Key Z'])
        self.scan.scan()
        panel, router = self.learning_panel()
        hub = router.hub
        panel.controls.headless = True
        panel.b.isolate_mapped_keys = True
        panel.b.pad_layout = 'Piano'
        bindings = panel.controls.keymap
        hub.poll()
        keyboard.close.reset_mock()  # Ignore the discovery capability check.
        status = hub.status()
        for key, action in (('Left Ctrl', 'Navigate Down'), ('Left shift', 'Navigate Up')):
            panel.tool.start_learn(action)
            hub.poll()
            self.assertEqual(hub.status(), status)
            for value in (1, 0):  # Save occurs before the modifier is released.
                self.send(keyboard, (key, value))
                router.handle(hub.poll(), time.monotonic())
            self.assertEqual(bindings[key], action)
            self.assertEqual(preferences.load()[calculator.field(key)], action)
            self.assertFalse(panel.tool.restart_pending)
        self.assertIs(panel.controls.keymap, bindings)
        self.assertTrue(media.read.called)
        panel.midi_menu(False)
        self.assertFalse(panel.modal)

        def adjust(device, key, expected):
            self.send(device, (key, 1), (key, 0))
            for _ in range(3):
                router.handle(hub.poll(), time.monotonic())
            self.assertEqual(panel.b.levels[0], expected)
            self.assertIsNone(router.strip_repeat)
        adjust(keyboard, 'Left Ctrl', 95)
        adjust(keyboard, 'Left shift', 100)
        keyboard.grab.assert_called_once()
        keyboard.close.assert_not_called()
        keyboard.ungrab.assert_not_called()
        self.evdev.UInput.return_value.write_event.assert_not_called()
        replacement = self.attach(1, ['Right', 'Left Ctrl', 'Left shift', 'Key Z'])
        self.scan.scan()
        adjust(replacement, 'Left Ctrl', 95)
        adjust(replacement, 'Left shift', 100)

    def test_copy_both_and_paste_both_use_the_held_pad_gesture(self):
        import samples
        from sound_layers import B_OFFSET as B
        b = self.bank
        b.pad_layout = 'Piano'
        b.pad_ab = True
        b.ensure_b()
        samples.put(b, B, [300] * 16, samples.Pad(name='Second'), 70)
        b.pad_balances[0] = 38.6
        keyboard = self.attach(3, ['Row 2', 'Row 3', 'Key Z', 'Key S'])
        self.scan.scan()
        r = self.router(**{'Row 2':'Copy both', 'Row 3':'Paste both'})
        for key, pad in (('Row 2', 'Key Z'), ('Row 3', 'Key S')):
            self.send(keyboard, (key, 1), (pad, 1), (key, 0), (pad, 0))
            for _ in range(4):
                r.handle(r.hub.poll(), time.monotonic())
        self.assertEqual((b.pads[1+B].name, b.pad_balances[1]), ('Second', 38.6))
        self.assertFalse(b.trigger_count or b.clipboard_holds)
        self.assertIsNone(b.clipboard)

    def test_copy_and_paste_require_overlapping_keys_on_the_same_hid(self):
        b = self.bank
        b.pad_layout = 'Piano'
        b.isolate_mapped_keys = True
        b.audio[0, :32] = 1200
        b.audio[1, :32] = 700
        b.audio[2, :32] = 0
        first = self.attach(3, ['Row 2', 'Row 3', 'Key Z', 'Key S', 'Key X', 'F9', 'Left Ctrl'])
        other = self.attach(4, ['Row 2', 'Row 3', 'Key S', 'Key X'])
        self.scan.scan()
        r = self.router(**{'Row 2':'Copy pad', 'Row 3':'Paste pad'})
        def packet(device, *events):
            self.send(device, *events)
            for _ in events:
                r.handle(r.hub.poll(), time.monotonic())

        # Each pair can be down and up by the time the HID is polled.
        packet(first, ('Row 2', 1), ('Row 2', 0), ('Key S', 1), ('Key S', 0))
        self.assertIsNone(b.clipboard)
        self.assertEqual(b.trigger_count, 1)
        packet(first, ('Row 2', 1), ('Key Z', 1), ('Row 2', 0), ('Key Z', 0))
        self.assertEqual(b.clipboard[0], 0)
        packet(first, ('Row 3', 1))
        packet(other, ('Key S', 1), ('Key S', 0))
        self.assertEqual(b.audio[1, 0], 700)
        self.assertEqual(b.trigger_count, 2)
        packet(first, ('Key S', 1), ('Key S', 0), ('F9', 1), ('F9', 0), ('Row 3', 0))
        self.assertEqual((b.audio[1, 0], b.audio[8, 0]), (1200, 1200))
        self.assertEqual(b.trigger_count, 2)
        packet(first, ('Key X', 1), ('Key X', 0))
        self.assertEqual(b.trigger_count, 3)
        self.assertEqual(b.audio[2, 0], 0)
        r.hub.remap({'Left Ctrl':'Paste pad'})
        packet(first, ('Left Ctrl', 1), ('Key X', 1), ('Key X', 0), ('Left Ctrl', 0))
        self.assertEqual(b.audio[2, 0], 1200)
        self.assertEqual(b.trigger_count, 3)
        self.evdev.UInput.return_value.write_event.assert_not_called()

    def test_live_remap_keeps_forwarded_release_and_device_overrides(self):
        self.bank.isolate_mapped_keys = True
        keyboard = self.attach(1, ['Row 1', 'Left Ctrl', 'Key Z'])
        self.scan.scan()
        router = self.router()
        hub = router.hub
        self.send(keyboard, ('Left Ctrl', 1))
        self.assertIsNone(hub.poll())
        reader, config, _ = hub.queue[0]
        config['keys']['Key Z'] = 'Disabled'
        hub.remap({'Left Ctrl': 'Navigate Down', 'Row 1': 'Disabled', 'Key Z': 'Navigate Up'})
        self.assertNotIn('Key Z', reader.allowed)
        self.assertNotIn('Key Z', reader.piano_keys)
        self.send(keyboard, ('Left Ctrl', 0), ('Row 1', 1), ('Row 1', 0))
        self.assertIsNone(hub.poll())
        output = self.evdev.UInput.return_value
        self.assertEqual([(c.args[0].code, c.args[0].value) for c in output.write_event.call_args_list],
                         [(self.codes.KEY_LEFTCTRL, 1), (self.codes.KEY_LEFTCTRL, 0),
                          (self.codes.KEY_1, 1), (self.codes.KEY_1, 0)])
        self.assertIn(self.codes.KEY_1, self.evdev.UInput.call_args.args[0][1])
        keyboard.grab.assert_called_once()

    def test_failed_learn_save_preserves_the_active_map(self):
        self.attach(1, ['Right', 'Left Ctrl'])
        self.scan.scan()
        panel, router = self.learning_panel()
        router.hub.poll()
        panel.tool.autosave.write = Mock(side_effect=OSError('Full disk'))
        panel.tool.start_learn('Navigate Up')
        panel.tool.capture_key('Left Ctrl')
        self.assertEqual(panel.controls.keymap['Left Ctrl'], 'Disabled')
        self.assertNotIn('Left Ctrl', router.hub.queue[0][0].allowed)
        self.assertFalse(panel.tool.restart_pending)

    def test_piano_hid_in_library_plays_once_and_releases_after_return_to_grid(self):
        from dataclasses import replace
        from pad_navigation import Window
        from sample_library import LibraryClosed
        import sampler_menu
        import samples
        b = self.bank
        b.sample_dir = str(self.root / 'Samples')
        b.pad_layout = 'Piano'
        b.pads[0] = replace(b.pads[0], mode='gate')
        samples.save_sample(b, 0, 'Example')
        keyboard = self.attach(3, ['Key Z', 'Key S'])
        self.scan.scan()
        r = self.router()
        win = Mock()
        win.getmaxyx.return_value = (24, 80)
        win.getch.return_value = 27
        b.dialog_open = True
        self.send(keyboard, ('Key Z', 1), ('Key Z', 0))
        with self.assertRaises(LibraryClosed):
            sampler_menu.pick_sample(Window(win, r, lambda: True), b)
        b.dialog_open = False
        self.assertEqual(b.gates[0], ('pad:/dev/input/event3','Key Z'))
        self.assertFalse(b.browsing_wavs)
        self.assertIsNone(b.library_preview)
        r.handle(r.hub.poll(), 1)
        self.assertIsNone(b.gates[0])
        self.assertEqual(b.trigger_count, 1)

    def test_piano_hid_gate_survives_menu_and_layout_change(self):
        from dataclasses import replace
        b = self.bank
        keyboard = self.attach(3, ['Key Z', 'Key S', 'Comma'])
        self.scan.scan()
        r = self.router()
        self.assertIsNone(r.hub.poll())
        b.pad_layout = 'Piano'
        b.pads[0] = replace(b.pads[0], mode='gate')
        self.send(keyboard, ('Key Z', 1), ('Key Z', 2))
        r.handle(r.hub.poll(), 0)
        self.assertEqual(b.gates[0], ('pad:/dev/input/event3','Key Z'))
        self.assertIsNone(r.hub.poll())
        r.c.mode = 'help'
        self.send(keyboard, ('Key Z', 0), ('Key S', 1))
        r.handle(r.hub.poll(), .1)
        self.assertIsNone(b.gates[0])
        self.assertIsNone(r.hub.poll())
        self.assertEqual(b.trigger_count, 1)
        r.c.mode = ''
        self.send(keyboard, ('Key Z', 1), ('Key Z', 0))
        r.handle(r.hub.poll(), .2)
        self.assertTrue(b.gates[0])
        b.pad_layout = '3x3'
        r.handle(r.hub.poll(), .3)
        self.assertIsNone(b.gates[0])
        self.assertIsNone(r.hub.poll())
        self.assertEqual(b.trigger_count, 2)

    def test_layer_modifiers_accept_piano_pads_in_the_same_hid_packet(self):
        from sound_layers import B_OFFSET
        from test_sequence_notes import render
        b = self.bank
        b.pad_layout = 'Piano'
        b.pad_ab = True
        b.ensure_b()
        b.lengths[B_OFFSET] = 32
        b.positions[:] = b.lengths
        b.audio[0, :32] = 1200
        b.audio[B_OFFSET, :32] = 700
        keyboard = self.attach(4, ['Left Ctrl', 'Key Z'])
        self.scan.scan()
        router = self.router(**{'Left Ctrl':'Layer B'})
        self.send(keyboard, ('Left Ctrl',1), ('Key Z',1), ('Left Ctrl',0), ('Key Z',0))
        for _ in range(4):
            router.handle(router.hub.poll(), time.monotonic())
        self.assertEqual(b.trigger_count, 1)
        self.assertFalse(b.layer_holds)
        self.assertEqual(render(b,16)[-1,0], 700)
        self.send(keyboard, ('Key Z',1), ('Key Z',0))
        for _ in range(2):
            router.handle(router.hub.poll(), time.monotonic())
        self.assertEqual(render(b,16)[-1,0], 1900)
        router.hub.remap({'Left Ctrl':'Layer A'})
        b.piano_start = 57
        b.key_mode(True)
        self.send(keyboard, ('Left Ctrl',1), ('Key Z',1), ('Key Z',0), ('Left Ctrl',0))
        for _ in range(4):
            router.handle(router.hub.poll(), time.monotonic())
        self.assertEqual((b.pads[0].transpose, b.pads[B_OFFSET].transpose), (-3, 0))
        self.assertFalse(b.layer_holds)

    def test_piano_respects_learned_keys_modifiers_and_local_echo(self):
        keyboard = self.attach(4, ['Key Z', 'Key S', 'Left shift', 'Left Ctrl', 'Comma',
                                   'Key L', 'Period', 'Semicolon'])
        self.bank.pad_layout = 'Piano'
        self.scan.scan()
        c = terminal_ui.Controls(self.bank, NS(level=50), True, calculator.DEFAULTS | {'Key Z':'Play slot 9'})
        hub = Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {})
        self.send(keyboard, ('Key Z',1), ('Key Z',0), ('Key S',1), ('Key S',0), ('Comma',1), ('Comma',0),
                  ('Key L',1), ('Key L',0), ('Period',1), ('Period',0), ('Semicolon',1), ('Semicolon',0))
        for key, slot in (('z',8), ('s',1), (',',12), ('l',13), ('.',14), (';',15)):
            router.handle(hub.poll(), 0)
            self.assertEqual(c.selected, slot)
            self.assertTrue(hub.terminal_echo(terminal_ui.hid_keys(key)))
            router.handle(hub.poll(), .1)
        self.assertEqual(self.bank.trigger_count, 6)
        for mod in ('Left shift','Left Ctrl'):
            self.send(keyboard, (mod,1), ('Key S',1), ('Key S',0), (mod,0))
            self.assertIsNone(hub.poll())
            self.assertFalse(hub.terminal_echo(('Key S',)))
        self.assertEqual(self.bank.trigger_count, 6)
        keyboard.grab.assert_not_called()

    def test_custom_piano_notes_do_not_return_as_automatic_shortcuts(self):
        from sample_library import slot_for_key
        b = self.bank
        b.pad_layout = 'Piano'
        keyboard = self.attach(1, ['Key A', 'Key S', 'Key Z', 'Key X', 'Backslash', 'Quote'])
        self.scan.scan()
        router = self.router(**{'Key A':'Play slot 2', 'Quote':'Play slot 19'})
        self.assertIsNone(router.hub.poll())
        reader, config, src = router.hub.queue[0]
        self.assertIn('Key Z', reader.piano_keys)
        self.assertNotIn('Key S', reader.piano_keys)
        self.assertNotIn('Backslash', reader.piano_keys)
        self.send(keyboard, ('Key S',1), ('Key S',0), ('Backslash',1), ('Backslash',0))
        self.assertIsNone(router.hub.poll())
        self.assertIsNone(slot_for_key(b,'Key S','Disabled',router.c.keymap))
        router.hub.dispatch(('Key S', config, src))
        self.assertEqual(b.trigger_count, 0)
        self.send(keyboard, ('Key A',1), ('Key A',0))
        router.handle(router.hub.poll(), 0)
        self.assertEqual(b.control_slot, 1)
        router.handle(router.hub.poll(), .1)
        router.hub.remap({'Key A':'Disabled', 'Key X':'Play slot 2'})
        self.assertNotIn('Key S', reader.piano_keys)
        self.assertNotIn('Key A', reader.allowed)
        self.assertIn('Key X', reader.allowed)
        self.assertIs(reader.device, keyboard)

    def test_learning_and_performance_filter(self):
        keyboard = self.attach(1,['Key A','Row 1','Key Z','F12'])
        self.scan.scan()
        r = self.router(**{'Key A':'Play slot 7'})
        self.send(keyboard,('Key Z',1),('Key A',1),('F12',1))
        r.handle(r.hub.poll(),0)
        self.assertEqual(self.bank.control_slot,6)
        r.handle(r.hub.poll(),.1)
        self.assertEqual(self.bank.control_slot,11)
        self.send(keyboard,('Key Z',1))
        self.assertEqual(r.hub.poll(learn=True)[0],'Key Z')
        keyboard.grab.assert_not_called()

    def test_optional_isolation_requires_output_first(self):
        self.bank.isolate_mapped_keys = True
        d = self.attach(1,['Key A','Row 1'])
        self.scan.scan()
        r = self.router()
        self.evdev.UInput.side_effect = PermissionError()
        self.send(d,('Row 1',1))
        r.handle(r.hub.poll(),0)
        self.assertEqual(self.bank.trigger_count,1)
        self.assertIn('shared',r.hub.status())
        d.grab.assert_not_called()

    def test_only_unassigned_keys_pass_through_on_request(self):
        self.bank.isolate_mapped_keys = True
        d = self.attach(1,['Key A','Row 1'])
        self.scan.scan()
        r = self.router()
        self.send(d,('Row 1',1),('Key A',1),('Key A',0),('Row 1',0))
        r.handle(r.hub.poll(),0)
        r.handle(r.hub.poll(),1)
        d.grab.assert_called_once()
        output = self.evdev.UInput.return_value
        self.assertEqual([(c.args[0].code,c.args[0].value) for c in output.write_event.call_args_list],
                         [(self.codes.KEY_A,1),(self.codes.KEY_A,0)])
        r.hub.close()
        d.ungrab.assert_called_once()
        output.close.assert_called_once()

    def test_held_hid_key_wraps_on_both_layers_after_turning_on_key_loop(self):
        import numpy as np
        import grid_keys
        from samples import Pad, put
        for bus, role in [(3,'USB'),(5,'Bluetooth')]:
            with self.subTest(role=role):
                b = self.bank
                b.stop()
                b.key_mode(False)
                b.pad_layout = 'Piano'
                b.strip = ('loop','menu')
                for i in range(2):
                    put(b,i,np.full(31,300*(i+1),'i2'),Pad(mode='one-shot',loop_start=7,
                                                            loop_end=26,release=0),100)
                b.set_key_layers(0,1)
                b.strip_index = grid_keys.control_items(b).index('key_loop')
                device = self.attach(bus,['Key Z','Left shift','Left Ctrl'],bus=bus)
                device.active_keys = Mock(return_value=[self.codes.KEY_Z])
                self.scan.scan()
                r = self.router(**{'Key Z':'Play slot 1', 'Left shift':'Navigate Up',
                                    'Left Ctrl':'Navigate Down'})
                def send(*events):
                    self.send(device,*events)
                    for _ in events:
                        r.handle(r.hub.poll(),time.monotonic())
                data = np.empty(1456,'i2')
                send(('Key Z',1))
                b.render(data,1)
                self.assertFalse(data[-1])
                send(('Left shift',1),('Left shift',0))
                self.assertTrue(b.pads[0].key_loop and b.pads[1].key_loop)
                for _ in range(5):
                    send(('Key Z',2))
                    b.render(data,1)
                    self.assertTrue(np.all(data == 900))
                send(('Key Z',0))
                self.assertFalse(b.voices or b.key_group.down)
                send(('Key Z',1))
                b.render(data,1)
                self.assertTrue(np.all(data == 900))
                send(('Key Z',0))
                b.render(data,1)
                self.assertFalse(data.any())
                self.nodes.clear()
                r.hub.close()

    def korg_player(self, *, layers=True, release=0, bus=3):
        from samples import Pad, put
        import numpy as np
        b = self.bank
        b.pad_layout = 'Piano'
        b.piano_start = 57
        b.max_voices = 8 if layers else 4
        for i in range(2):
            put(b, i, np.full(120, (i+1)*300, 'i2'),
                Pad(mode='gate', key_loop=True, attack=5, release=release), 100)
        b.set_key_layers(0, 1 if layers else None)
        b.chords.configure(b, dict(chord_enabled=True, chord_preset='Korg'))
        device = self.attach(3, ['Key E', 'Key D', 'Key F'], bus=bus)
        self.scan.scan()
        router = self.router(**{'Key E':'Play slot 2', 'Key D':'Play slot 7',
                                'Key F':'Play slot 1'})
        def packet(*events):
            self.send(device, *events)
            for _ in events:
                router.handle(router.hub.poll(), time.monotonic())
            self.assertIsNone(router.hub.poll())
        return packet

    def test_korg_whole_chord_restarts_shared_keys_in_both_layers_at_full_capacity(self):
        from key_voices import source_key
        from test_sequence_notes import render
        b = self.bank
        packet = self.korg_player()
        for timing in ('Roll', 'Humanize'):
            with self.subTest(timing=timing):
                b.chords.configure(b, dict(chord_retrigger='Whole chord', chord_timing=timing,
                                           chord_roll=12, chord_humanize_timing=3, chord_humanize=0))
                packet(('Key D', 1))
                render(b, 2000)
                previous = set(b.voices)
                packet(('Key E', 1))
                shared = previous & b.voices.keys()
                self.assertEqual(len(shared), 6)
                render(b, 2000)
                self.assertEqual(len(b.voices), b.max_voices)
                interval = 576 if timing == 'Roll' else 144
                for key in shared:
                    order = (62, 65, 69).index(source_key(key)[-1].pitch) + 1
                    self.assertEqual(b.voices[key][3].age, 2000-order*interval)
                packet(('Key E', 0), ('Key D', 0))
                render(b, 480)  # The restored fourth pitch gets the normal 10 ms HID tap.
                self.assertFalse(b.voices or b.chords.held or b.key_group.down)

    def test_korg_full_layers_resume_a_held_chord_without_restarting_shared_tones(self):
        from test_bgwxchords import pitches, render
        b = self.bank
        packet = self.korg_player()
        packet(('Key E', 1))
        render(b, 512)
        first = pitches(b)
        self.assertEqual(len(first), 4)
        packet(('Key D', 1))
        render(b, 300)
        self.assertEqual(len(b.voices), b.max_voices)
        self.assertNotEqual(pitches(b), first)
        playing = {k:v[3] for k,v in b.voices.items()}
        packet(('Key D', 0))
        for layer in (0, 1):
            self.assertEqual(pitches(b, layer), first)
        shared = playing.keys() & b.voices.keys()
        self.assertTrue(shared)
        for key in shared:
            self.assertIs(b.voices[key][3], playing[key])
        self.assertTrue(render(b, 256).any())
        packet(('Key E', 0))
        self.assertFalse(b.voices or b.chords.held or b.key_group.down)

    def test_korg_fast_hid_tap_after_chord_audible_even_in_one_read(self):
        from test_bgwxchords import render
        b = self.bank
        packet = self.korg_player(layers=False, bus=5)
        for key in ('Key F', 'Key D', 'Key E'):
            packet(('Key E', 1))
            self.assertTrue(render(b, 256).any())
            packet(('Key E', 0), (key, 1), (key, 2), (key, 0))
            self.assertFalse(b.chords.held or b.chords.owners or b.key_group.down)
            self.assertTrue(render(b, 512).any(), key)
            self.assertFalse(b.voices)
            self.assertFalse(render(b, 100).any())
        # Panic and unplug must still silence a short tap immediately.
        for stop in (b.stop, lambda: b.disconnect('pad:/dev/input/event3')):
            packet(('Key D', 1), ('Key D', 0))
            stop()
            self.assertFalse(b.voices)
            self.assertFalse(render(b, 512).any())

    def test_korg_release_and_next_hid_hit_keep_new_attacks_over_old_tails(self):
        from test_bgwxchords import pitches, render
        b = self.bank
        packet = self.korg_player(release=120)
        for key, size in (('Key F',1), ('Key D',4), ('Key E',4)):
            packet(('Key E', 1))
            render(b, 256)
            packet(('Key E', 0), (key, 1))
            for layer in (0, 1):
                self.assertEqual(len(pitches(b, layer)), size)
            self.assertLessEqual(len(b.voices), b.max_voices)
            self.assertTrue(render(b, 256).any())
            packet((key, 0))
        render(b, 6000)
        self.assertFalse(b.voices or b.chords.held or b.key_group.down)

    def test_hid_chord_recovers_only_the_lost_release_and_preserves_a_held_note(self):
        import numpy as np
        b = self.bank
        b.pad_layout = 'Piano'
        b.isolate_mapped_keys = True
        b.pads[0] = replace(b.pads[0], mode='gate', key_loop=True, release=5)
        b.audio[0, :32] = 1000
        b.key_mode(True)
        keys = self.attach(3, ['Key E', 'Key D', 'Key F', 'Key J', 'Key A'])
        keys.active_keys = Mock(return_value=[])
        self.scan.scan()
        r = self.router(**{'Key E':'Play slot 1', 'Key D':'Play slot 2',
                           'Key F':'Play slot 4', 'Key J':'Play slot 9'})
        held = ('pad:/dev/input/event3', 'Key E')
        lost = ('pad:/dev/input/event3', 'Key F')
        self.send(keys, ('Key E', 1), ('Key D', 1), ('Key F', 1), ('Key J', 1),
                  ('Key J', 0), ('Key D', 0))
        out = np.empty(b.sample_rate // 100, 'i2')  # Allow the 5 ms release to finish.

        def check():
            reader = r.hub.queue[0][0]
            reader.next_release_check = 0
            r.handle(r.hub.poll(), time.monotonic())
            b.render(out, 1)
        for _ in range(6):
            r.handle(r.hub.poll(), time.monotonic())
        b.render(out, 1)
        self.assertEqual(set(b.voices), {held, lost})
        # A single stale snapshot and a failed query must not end any note.
        check()
        keys.active_keys.side_effect = OSError('retry')
        check()
        keys.active_keys.side_effect = None
        keys.active_keys.return_value = [self.codes.KEY_E]
        check()
        self.assertEqual(set(b.voices), {held, lost})
        check()
        self.assertEqual(set(b.voices), {held})
        for _ in range(5):
            check()
        self.assertEqual(set(b.voices), {held})
        self.assertTrue(out.any())
        self.send(keys, ('Key E', 0), ('Key F', 0))  # Late real release is harmless.
        check()
        check()
        self.assertFalse(b.voices or out.any())
        self.assertEqual(b.trigger_count, 4)
        keys.ungrab.assert_not_called()

    def test_missed_piano_up_is_recovered_without_cutting_a_restrike(self):
        b = self.bank
        b.pad_layout = 'Piano'
        b.pads[0] = replace(b.pads[0], mode='gate', key_loop=True, release=0)
        b.key_mode(True)
        keys = self.attach(1, ['Key Z', 'Key S'])
        keys.active_keys = Mock(return_value=[])
        self.scan.scan()
        r = self.router()
        self.send(keys, ('Key Z', 1))
        r.handle(r.hub.poll(), 0)
        reader = r.hub.queue[0][0]
        self.assertIsNone(r.hub.poll())
        keys.active_keys.return_value = [self.codes.KEY_Z]
        self.send(keys, ('Key Z', 0), ('Key Z', 1))
        for _ in range(4):
            reader.next_release_check = 0
            r.handle(r.hub.poll(), 1)
        self.assertEqual(len(b.voices), 1)
        self.assertEqual(b.trigger_count, 2)
        keys.active_keys.return_value = []
        for _ in range(2):
            reader.next_release_check = 0
            r.handle(r.hub.poll(), 2)
        self.assertFalse(b.voices or reader.piano_down)

    def test_numpad_missing_release_stops_browsing_and_value_repeat(self):
        # The 8BitDo Retro 18 can be isolated or shared. The release may be
        # absent from our event queue even though the kernel saw it.
        d = self.attach(1)
        d.active_keys = Mock(return_value=[self.codes.KEY_KP2])
        self.scan.scan()
        r = self.router(**{'1':'Navigate Left', '2':'Navigate Right',
                           '3':'Navigate Up', '.':'Navigate Down'})
        self.send(d, ('2',1))
        r.handle(r.hub.poll(), 0)
        self.assertEqual(self.bank.strip_index, 1)
        r.handle(r.hub.poll(), .4)
        self.assertEqual(self.bank.strip_index, 2)
        d.active_keys.return_value = [self.codes.KEY_KP3]  # Not the original key.
        r.handle(r.hub.poll(), .7)
        self.assertEqual(self.bank.strip_index, 2)
        self.assertIsNone(r.strip_repeat)
        self.send(d, ('1',1), ('1',0))
        r.handle(r.hub.poll(), .8)
        r.handle(r.hub.poll(), .9)
        self.assertEqual(self.bank.strip_index, 1)
        self.bank.strip_index = 0
        self.send(d, ('.',1))
        r.handle(r.hub.poll(), 1)
        self.assertEqual(self.bank.levels[0], 95)
        d.active_keys.return_value = []
        r.handle(r.hub.poll(), 1.4)
        self.assertEqual(self.bank.levels[0], 95)
        self.assertIsNone(r.strip_press)
        self.send(d, ('3',1), ('3',0))
        r.handle(r.hub.poll(), 2)
        r.handle(r.hub.poll(), 2.1)
        self.assertEqual(self.bank.levels[0], 100)

    def test_numpad_checks_real_chord_order_and_recovers_from_a_stale_shift(self):
        d = self.attach(1)
        d.active_keys = Mock(return_value=[])
        self.scan.scan()
        r = self.router(**{'2':'Navigate Right', '3':'Navigate Up', '.':'Navigate Down'})
        r.options.update(nav_enabled=True, nav_hold='0')
        self.bank.levels[0] = 50
        self.send(d, ('3',1), ('.',1), ('3',0), ('.',0))
        for i in range(4):
            r.handle(r.hub.poll(), i/100)
        self.assertEqual(self.bank.levels[0], 100)
        self.bank.levels[0] = 50
        self.send(d, ('3',1))
        r.handle(r.hub.poll(), 1)
        self.send(d, ('.',1), ('.',0))
        r.handle(r.hub.poll(), 1.1)
        r.handle(r.hub.poll(), 1.2)
        self.assertEqual(self.bank.levels[0], 50)  # No false Up + Down reset.
        self.send(d, ('0',1))
        r.handle(r.hub.poll(), 2)
        r.handle(r.hub.poll(), 2.7)
        self.assertIsNone(r.held)
        self.assertFalse(r.c.menu.open)
        self.send(d, ('2',1))
        r.handle(r.hub.poll(), 3)
        self.assertEqual(self.bank.strip_index, 1)
        d.active_keys.side_effect = OSError('device stopped responding')
        r.handle(r.hub.poll(), 3.5)
        self.assertIsNone(r.strip_repeat)

    def test_library_hold_uses_actual_pressed_keys_even_when_evdev_sends_repeat_codes(self):
        d = self.attach(1)
        d.active_keys = Mock(return_value=[self.codes.KEY_KP0, self.codes.KEY_KP2])
        self.scan.scan()
        r = self.router(**{'0':'Sample library', '2':'Navigate Up'})
        steps = self.bank.library_steps
        self.send(d, ('0',1), ('2',1), ('2',2))
        for i in range(3):
            r.handle(r.hub.poll(), i*.01)
        self.assertEqual(steps.pending.offset, 1)
        self.assertFalse(steps.pending.automatic)
        steps.pending = None  # The WAV reader and playback have their own integration tests.
        r.handle(r.hub.poll(), .45)
        self.assertTrue(steps.pending.automatic)
        d.active_keys.return_value = [self.codes.KEY_KP2]  # No modifier key-up delivered.
        r.handle(r.hub.poll(), .5)
        r.handle(r.hub.poll(), 1)
        self.assertFalse(steps.pending or steps.repeat_key or r.strip_repeat)

    def test_numpad_repeats_are_bounded_if_firmware_keeps_reporting_a_press(self):
        from pad_navigation import MAX_REPEAT_SECONDS
        d = self.attach(1)
        d.active_keys = Mock(return_value=[self.codes.KEY_KP2])
        self.scan.scan()
        r = self.router(**{'2':'Navigate Right'})
        self.send(d, ('2',1))
        r.handle(r.hub.poll(), 0)
        r.handle(r.hub.poll(), 1)
        self.assertEqual(self.bank.strip_index, 2)
        r.handle(r.hub.poll(), MAX_REPEAT_SECONDS)
        self.assertEqual(self.bank.strip_index, 2)
        self.assertIsNone(r.strip_repeat)
        self.send(d, ('2',0), ('2',1))
        r.handle(r.hub.poll(), MAX_REPEAT_SECONDS + .1)
        r.handle(r.hub.poll(), MAX_REPEAT_SECONDS + .2)
        self.assertEqual(self.bank.strip_index, 3)

    def test_numpad_dropped_input_packet_cancels_holds_without_triggering_stale_keys(self):
        d = self.attach(1)
        self.scan.scan()
        r = self.router(**{'2':'Navigate Right'})
        self.send(d, ('2',1))
        r.handle(r.hub.poll(), 0)
        self.assertIsNotNone(r.strip_repeat)
        d.read.side_effect = [[NS(type=0, code=3, value=0),
                               NS(type=1, code=self.codes.KEY_KP1, value=1),
                               NS(type=0, code=0, value=0)]]
        self.assertIsNone(r.hub.poll())
        self.assertIsNone(r.strip_repeat)
        r.tick(1)
        self.assertEqual(self.bank.strip_index, 1)
        self.assertEqual(self.bank.trigger_count, 0)
        r.hub.queue[0][0].retry = 0
        self.send(d, ('2',1), ('2',0))
        r.handle(r.hub.poll(), 2)
        r.handle(r.hub.poll(), 2.1)
        self.assertEqual(self.bank.strip_index, 2)
        self.assertIsNone(r.strip_repeat)

    def test_numpad_menu_stops_repeating_when_release_or_focus_is_lost(self):
        d = self.attach(1)
        d.active_keys = Mock(return_value=[])
        self.scan.scan()
        c = terminal_ui.Controls(self.bank, NS(level=80))
        c.keymap.update({'0':'Open menu', '2':'Navigate Right', '.':'Navigate Down'})
        c.win = Screen()
        hub = Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {})
        self.send(d, ('0',1), ('0',0), ('.',1))
        for i in range(3):
            router.handle(hub.poll(), i/10)
        self.assertEqual(c.menu.group_row, 1)
        router.handle(hub.poll(), .8)
        self.assertEqual(c.menu.group_row, 1)
        self.assertIsNone(router.repeat)
        c.menu.open = False  # Another controller closed it between polls.
        self.send(d, ('2',1), ('2',0))
        router.handle(hub.poll(), 1)
        router.handle(hub.poll(), 1.1)
        self.assertIsNone(router.owner)
        self.assertEqual(self.bank.strip_index, 1)

    def test_remapped_shared_keys_navigate_once_and_prompts_still_accept_text(self):
        from pad_navigation import Window
        keyboard = self.attach(1, ['Row 2', 'Row 4', 'Key A'])
        self.scan.scan()
        c = terminal_ui.Controls(self.bank, NS(level=80))
        c.keymap.update({'Row 2':'Navigate Right', 'Row 4':'Navigate Down'})
        c.win = Screen()
        hub = Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {})
        c.open_strip_menu()
        self.send(keyboard, ('Row 4',1), ('Row 4',0))
        router.handle(hub.poll(), 0)
        self.assertEqual(c.menu.group_row, 1)
        self.assertTrue(hub.terminal_echo(terminal_ui.hid_keys('4')))
        router.handle(hub.poll(), .1)
        self.assertIsNone(router.repeat)
        self.bank.dialog_open = True
        c.win.getch = Mock(side_effect=[ord('2'),ord('2'),ord('4')])
        win = Window(c.win, router, lambda:True)
        self.send(keyboard, ('Row 2',1), ('Row 2',2), ('Row 2',0))
        self.assertEqual(win.getch(), curses.KEY_RIGHT)
        self.assertEqual(win.getch(), -1)  # Native terminal copy.
        self.assertEqual(win.getch(), -1)  # OS key repeat.
        win.typing = True
        self.send(keyboard, ('Row 4',1))
        self.assertEqual(win.getch(), ord('4'))
        keyboard.grab.assert_not_called()
        self.assertEqual(self.bank.trigger_count, 0)

    def test_terminal_echo_is_local_only(self):
        import keyboard_maps
        keyboard = self.attach(1,['Row 1','Key A'], uniq='Keys')
        self.scan.scan()
        for ssh, custom in (('', False), ('remote', False), ('', True), ('remote', True)):
            with self.subTest(ssh=ssh, custom=custom), patch.dict(os.environ,SSH_CONNECTION=ssh):
                panel = fixture()
                self.addCleanup(panel.close)
                b = panel.b
                b.hid_discovery = self.scan
                if custom:
                    b.keyboard_maps = {keyboard_maps.identify(keyboard).id:
                                       dict(name='Keys', keys={'Key A':'Play slot 2'})}
                b.saved_version = b.version
                win = Screen()
                win.keypad = win.timeout = lambda v:None
                win.getch = Mock(side_effect=[ord('1'),ord('q'),ord('q')])
                self.send(keyboard,('Row 1',1),('Row 1',0))
                with patch('curses.wrapper',side_effect=lambda f:f(win)),patch('curses.curs_set'):
                    terminal_ui.run(b,12000,lambda:True,panel.monitor,self.root/'bank.zip',panel.gain,
                                    None,interface_settings={'theme':'mono'})
                self.assertEqual(b.trigger_count, int(not custom) + int(bool(ssh)))

    def test_two_shared_keyboards_and_late_event_while_waiting_for_tty(self):
        one = self.attach(1, ['Row 1', 'Key Q', 'Enter', 'Return', 'Escape'])
        two = self.attach(2, ['Row 1', 'Key A'])
        self.scan.scan()
        c = terminal_ui.Controls(self.bank, NS(level=80))
        h = Hub(c, '', False, [])
        self.addCleanup(h.close)
        router = Router(h, {})
        self.assertIsNone(h.poll())
        self.assertFalse(h.terminal_echo(terminal_ui.hid_keys(chr(10))))
        self.assertFalse(h.terminal_echo(('Row 1',)))
        self.send(one, ('Row 1', 1), ('Row 1', 0), ('Row 1', 1), ('Row 1', 0))
        self.send(two, ('Row 1', 1), ('Row 1', 0))
        # getch was woken by a number before the controller loop ran again.
        self.assertTrue(h.terminal_echo(('Row 1',)))
        for _ in range(6):
            router.handle(h.poll(), 0)
        self.assertEqual(self.bank.trigger_count, 3)
        self.assertTrue(h.terminal_echo(('Row 1',)))
        self.assertTrue(h.terminal_echo(('Row 1',)))
        self.assertFalse(h.terminal_echo(('Row 1',)))
        self.send(one, ('Escape', 1))
        router.handle(h.poll(), 1)
        self.assertFalse(h.terminal_echo(('Escape',)))
        one.grab.assert_not_called()
        two.grab.assert_not_called()

    def test_enabled_saved_device_and_auto_do_not_double_open(self):
        path = '/dev/input/by-id/usb-Pad-event-kbd'
        self.scan.reserved = (path,)
        c = terminal_ui.Controls(self.bank, NS(level=80), False)
        h = Hub(c, path, True, [])
        self.addCleanup(h.close)
        r = Router(h, {}, headless=True)
        self.scan.scan()
        self.assertIsNone(h.poll())
        d = self.attach(4)
        self.aliases[path] = '/dev/input/event4'
        self.scan.scan()
        self.assertFalse(self.scan.devices)
        h.queue[0][0].retry = 0
        self.send(d, ('4', 1))
        r.handle(h.poll(), 1)
        self.assertEqual(self.bank.trigger_count, 1)
        self.assertEqual(self.bank.control_slot, 3)
        d.grab.assert_called_once()
        self.assertFalse(c.calculator)

    def test_button_controller_learn_accepts_one_press_per_assignment(self):
        pad = self.attach(7, ['Button SOUTH', 'Button EAST'])
        self.scan.scan()
        r = self.router()
        self.assertIsNone(r.hub.poll())
        pad.read.assert_not_called()
        self.assertIn('map keys', r.hub.status())
        self.send(pad, ('Button SOUTH', 1), ('Button EAST', 1), ('Button SOUTH', 0))
        self.assertEqual(r.hub.poll(learn=True)[0], 'Button SOUTH')
        self.assertIsNone(r.hub.poll(learn=True))
        self.assertIsNone(r.hub.poll())
        self.assertEqual(self.bank.trigger_count, 0)
        r = self.router(**{'Button SOUTH': 'Play slot 9'})
        self.send(pad, ('Button SOUTH', 1))
        r.handle(r.hub.poll(), 2)
        self.assertEqual(self.bank.control_slot, 8)
        pad.grab.assert_not_called()

    @skipUnless(find_spec('pygame'), 'optional desktop')
    def test_desktop_handles_hid_and_sdl_copy_once(self):
        with patch.dict(os.environ, SDL_VIDEODRIVER='dummy', SSH_TTY='/dev/pts/1'):
            import desktop
            pg = desktop.pg
            panel = fixture()
            self.addCleanup(panel.close)
            b = panel.b
            b.hid_discovery = self.scan
            keyboard = self.attach(1, ['F1', 'Key L'])
            pad = self.attach(2)
            self.scan.scan()
            c = terminal_ui.Controls(b, panel.gain)
            hub = Hub(c, '', False, [], desktop=True)
            self.addCleanup(hub.close)
            router = Router(hub, {}, headless=True)
            self.assertFalse(hub.remote)  # SDL is local even if launched from SSH.
            frames = iter(range(3))
            def active():
                frame = next(frames)
                if frame == 0:
                    self.send(keyboard, ('F1', 1), ('F1', 0))
                    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_F1))
                    pg.event.post(pg.event.Event(pg.KEYUP, key=pg.K_F1))
                elif frame == 1:
                    self.assertEqual(b.trigger_count, 1)
                    self.send(pad, ('2', 1), ('2', 0))
                else:
                    self.assertEqual(b.trigger_count, 2)
                    self.assertEqual(b.control_slot, 1)
                    pg.event.post(pg.event.Event(pg.QUIT))
                return True
            desktop.run(b, 12000, active, [0,0], pad_router=router)
            keyboard.grab.assert_not_called()
            pad.grab.assert_called_once()

    def test_headless_sn30_only_connects_after_boot_and_reappears_with_new_event_number(self):
        sd = MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .01
        argv = ['sampler.py','--headless','--demo','--no-midi','--no-defaults',
                '--gamepad','--no-calculator','--no-auto-hid']
        keyboard = self.attach(2)
        self.send(keyboard, ('1',1))
        ticks = []
        def start(scan, stack):
            self.assertTrue(scan.gamepads)
            self.assertFalse(scan.keyboards)
            self.scan = scan
            return scan
        def advance(_):
            ticks.append(len(ticks))
            if len(ticks) in (2,4):
                d = self.gamepad(len(ticks)+1, bus=5, model=(0x2dc8,0x6101))
                if len(ticks) == 2:
                    self.send(d,('Button TL',1),('Button TL',0),('Button EAST',1),('Button EAST',0))
                else:
                    self.send(d,('Button EAST',1),('Button EAST',0))
            if len(ticks) == 3:
                del self.nodes['/dev/input/event3']
            if len(ticks) == 5:
                raise KeyboardInterrupt
            self.scan.scan()
        with patch.dict('sys.modules',sounddevice=sd),patch('sys.argv',argv), \
                patch('hardware.select'),patch('sampler.output_device'),patch('controller_discovery.start'), \
                patch.object(local_hid.Discovery,'start',start), \
                patch('sampler.time',wraps=time) as clock,patch.object(Bank,'trigger') as play:
            clock.sleep.side_effect = advance
            with self.assertRaises(KeyboardInterrupt):
                sampler.main()
        self.assertEqual([c.args[0] for c in play.call_args_list],[4,0])
        keyboard.read.assert_not_called()
        self.nodes['/dev/input/event5'].grab.assert_not_called()

    def test_headless_boot_with_no_controller_and_late_connect(self):
        sd = MagicMock()
        sd.RawOutputStream.return_value.__enter__.return_value.latency = .01
        argv = ['sampler.py','--headless','--demo','--no-midi','--no-defaults']
        ticks = []
        def advance(_):
            ticks.append(len(ticks))
            if len(ticks)==2:
                d = self.attach(4)
                self.send(d,('2',1),('2',0))
            if len(ticks)==4:
                raise KeyboardInterrupt
            self.scan.scan()
        with patch.dict('sys.modules',sounddevice=sd),patch('sys.argv',argv), \
                patch('hardware.select'),patch('sampler.output_device'),patch('controller_discovery.start'), \
                patch.object(local_hid.Discovery,'start',return_value=self.scan), \
                patch('sampler.time',wraps=time) as clock,patch.object(Bank,'trigger') as play:
            clock.sleep.side_effect = advance
            with self.assertRaises(KeyboardInterrupt):
                sampler.main()
        self.assertEqual(len(ticks),4)
        self.assertEqual([c.args[0] for c in play.call_args_list],[1])
        d = self.nodes['/dev/input/event4']
        d.ungrab.assert_called_once()
