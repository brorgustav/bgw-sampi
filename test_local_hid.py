"""Exercise real key dispatch with disposable Linux HID device descriptions."""
from dataclasses import replace
from importlib.util import find_spec
from unittest import skipUnless
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, MagicMock, patch
import os
import time

import audio_settings
from bank import Bank
import calculator
from controllers import Hub
import local_hid
from pad_navigation import Router
import preferences
import sampler
import terminal_ui
from test_standalone import fixture
from test_ui_simplicity import Screen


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
            assign = 1 + calculator.ACTIONS.index('Play slot 9')
            choices = Mock(side_effect=[0,assign] if path else [assign])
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
        self.assertFalse(parse('--tui', '--no-calculator').all_keyboards)
        self.assertFalse(parse('--line').all_keyboards)
        self.assertFalse(parse('--numpad', path).all_keyboards)
        self.assertTrue(parse('--numpad', path, '--auto-hid').all_keyboards)
        audio_settings.save('defaults.json', '{"all_keyboards":false}')
        self.assertFalse(parse('--headless').all_keyboards)
        self.assertTrue(parse('--headless', '--auto-hid').all_keyboards)
        self.assertFalse(preferences.load()['all_keyboards'])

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
        self.assertEqual(self.bank.pads[0].transpose, -1)
        self.assertEqual(self.bank.levels[0], 100)
        self.assertIsNone(self.bank.chromatic)
        self.assertFalse(self.bank.key_mode_holds)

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
        self.assertEqual(win.getch(), 10)
        self.assertEqual(win.getch(), -1)  # Native terminal copy.
        self.assertEqual(win.getch(), -1)  # OS key repeat.
        win.typing = True
        self.send(keyboard, ('Row 4',1))
        self.assertEqual(win.getch(), ord('4'))
        keyboard.grab.assert_not_called()
        self.assertEqual(self.bank.trigger_count, 0)

    def test_terminal_echo_is_local_only(self):
        keyboard = self.attach(1,['Row 1','Key A'])
        self.scan.scan()
        for ssh in ('','remote connection'):
            with self.subTest(ssh=ssh), patch.dict(os.environ,SSH_CONNECTION=ssh):
                panel = fixture()
                self.addCleanup(panel.close)
                b = panel.b
                b.hid_discovery = self.scan
                b.saved_version = b.version
                win = Screen()
                win.keypad = win.timeout = lambda v:None
                win.getch = Mock(side_effect=[ord('1'),ord('q'),ord('q')])
                self.send(keyboard,('Row 1',1),('Row 1',0))
                with patch('curses.wrapper',side_effect=lambda f:f(win)),patch('curses.curs_set'):
                    terminal_ui.run(b,12000,lambda:True,panel.monitor,self.root/'bank.zip',panel.gain,
                                    None,interface_settings={'theme':'mono'})
                self.assertEqual(b.trigger_count,2 if ssh else 1)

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
