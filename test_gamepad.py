"""Controller layouts, configuration and BlueZ reconnect without a physical radio."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import MagicMock, patch

import audio_settings
import calculator
import config_schema
import controller_discovery
import gamepad
import preferences
import sampi_config


class GamepadEvents(TestCase):
    def setUp(self):
        self.codes = NS(EV_KEY=1, EV_ABS=3, BTN_SOUTH=304, BTN_EAST=305, BTN_NORTH=307,
                        BTN_WEST=308, BTN_TL2=312, BTN_DPAD_LEFT=546, BTN_TRIGGER_HAPPY1=704,
                        ABS_X=0, ABS_Y=1, ABS_Z=2, ABS_RX=3, ABS_RZ=5, ABS_GAS=9, ABS_BRAKE=10,
                        ABS_HAT0X=16, ABS_HAT0Y=17)

    def decoder(self, buttons=(), axes=(), **kw):
        return gamepad.Decoder(self.codes, {1: buttons, 3: [(n, NS(min=a,max=b,value=c))
                                                          for n,a,b,c in axes]}, **kw)

    @staticmethod
    def changes(decoder, *events):
        return [v for kind, code, value in events
                for v in decoder.decode(NS(type=kind, code=code, value=value))]

    def test_hat_left_stick_and_button_alias_only_fire_once(self):
        decoder = self.decoder(axes=[(0,-32768,32767,0),(16,-1,1,0)])
        self.assertEqual(self.changes(decoder, (3,0,-30000), (1,546,1), (1,546,2), (3,16,-1),
                                      (1,546,0), (3,0,0), (3,16,0)),
                         [('Button DPAD_LEFT',1), ('Button DPAD_LEFT',0)])
        self.assertEqual(self.changes(decoder, (1,704,1), (1,704,0)),
                         [('Button DPAD_LEFT',1), ('Button DPAD_LEFT',0)])

    def test_stick_threshold_hysteresis_and_digital_dpad(self):
        axes = [(0,-100,100,0), (1,-100,100,0), (16,-1,1,0)]
        decoder = self.decoder(axes=axes, threshold=80)
        self.assertEqual(self.changes(decoder, *((3,0,v) for v in (10,79,80,74,83,50,5,0))),
                         [('Button DPAD_RIGHT',1), ('Button DPAD_RIGHT',0)])
        decoder = self.decoder(axes=axes, stick=False)
        self.assertEqual(self.changes(decoder, (3,0,100), (3,1,100), (3,16,1)), [('Button DPAD_RIGHT',1)])
        decoder = self.decoder(axes=[(0,-1,1,0),(1,-1,1,0)], stick=False)
        self.assertEqual(self.changes(decoder, (3,1,-1)), [('Button DPAD_UP',1)])

    def test_digital_triggers_take_priority_and_right_stick_does_not_record(self):
        decoder = self.decoder(buttons=[312], axes=[(10,0,255,0),(2,0,255,128),(5,0,255,128)])
        self.assertFalse(self.changes(decoder, (3,10,255), (3,2,255), (3,5,255)))
        self.assertEqual(self.changes(decoder, (1,312,1), (1,312,0)),
                         [('Button TL2',1), ('Button TL2',0)])
        decoder = self.decoder(axes=[(9,0,255,0),(10,0,255,0)])
        self.assertEqual(self.changes(decoder, (3,10,210), (3,9,220), (3,10,155), (3,10,32)),
                         [('Button TL2',1), ('Button TR2',1), ('Button TL2',0)])

    def test_manual_layout_override_and_generic_xinput(self):
        device = NS(info=NS(vendor=0x045e,product=0x02e0), name='Xbox Wireless Controller')
        self.assertEqual(gamepad.resolve_layout(device), 'standard')
        self.assertEqual(gamepad.resolve_layout(device, 'sn30-x'), 'sn30-x')
        device.name = '8Bitdo SN30 Pro'
        self.assertEqual(gamepad.resolve_layout(device), 'sn30-x')
        self.assertEqual(gamepad.resolve_layout(device, 'standard'), 'standard')
        self.assertFalse(gamepad.detect(self.codes, {1:[304]}))
        self.assertFalse(gamepad.detect(self.codes, {3:[(0,0)]}))
        self.assertTrue(gamepad.detect(self.codes, {1:[304,305,307,308]}))


class GamepadSettings(TestCase):
    def setUp(self):
        self.enterContext(patch('hardware_setup.on_pi', return_value=False))
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        home = patch.object(audio_settings, 'ROOT', Path(root.name))
        home.start()
        self.addCleanup(home.stop)

    def test_upgrade_custom_hid_binding_once_and_keep_numpad_maps_separate(self):
        field = calculator.field('Button SOUTH')
        audio_settings.save('defaults.json', json.dumps({field:'Play slot 7', 'unrelated':42}))
        old = preferences.read_all()
        self.assertEqual(old['gamepad_south'], 'Play slot 7')
        preferences.save(dict(old, gamepad_south='Group pad 1'), old)
        new = preferences.read_all()
        self.assertEqual(new['gamepad_south'], 'Group pad 1')
        self.assertEqual(new[field], 'Play slot 7')
        self.assertEqual(json.loads(audio_settings.read('defaults.json','{}'))['unrelated'], 42)
        imported = {field:'Play slot 8'}
        preferences.upgrade_pad_actions(imported)
        self.assertNotIn('gamepad_south', imported)

    def test_previous_configuration_profile_keeps_gamepad_assignments(self):
        import setup_ui
        values = preferences.defaults()
        previous = {k:v for k,v in values.items() if k not in preferences.SECTIONS['Gamepad']}
        previous[calculator.field('Button TL')] = 'Undo'
        path = audio_settings.ROOT / 'old.json'
        path.write_text(json.dumps(previous))
        msg = setup_ui.profile_file(MagicMock(), values, MagicMock(return_value=1), 1, str(path))
        self.assertIn('Imported', msg)
        self.assertEqual(values['gamepad_tl'], 'Undo')
        self.assertEqual(values['gamepad_south'], 'Group pad 1')

    def test_bluetooth_power_off_explained_without_changing_it(self):
        win = MagicMock()
        win.getmaxyx.return_value = (20, 72)
        values = dict(preferences.defaults(), bluetooth_enabled=False)
        with patch('sampi_config.menu_key', return_value=27) as screen:
            sampi_config.edit(win, 'Gamepad', values)
        self.assertIn('USB only', screen.call_args.args[4])
        self.assertIn('Bluetooth power', screen.call_args.args[4])
        self.assertFalse(values['bluetooth_enabled'])

    def test_new_and_live_configuration_share_fields_and_learn_round_trips(self):
        group = 'MIDI & Controllers'
        page = next(p for p in config_schema.MENU[group] if p.title == 'Gamepad')
        self.assertIn(page, config_schema.menu_for(True)[group])
        values = preferences.defaults()
        index = preferences.FIELDS['gamepad_south'].choices.index('Play slot 12')
        with patch('sampi_config.menu_key', side_effect=[ord('T'), ord('L'), 27]) as screen, \
                patch('sampi_config.choose', return_value=index), \
                patch('keypad_config.capture', return_value='Button SOUTH') as capture:
            win = MagicMock()
            win.getmaxyx.return_value = (24,80)
            sampi_config.edit(win, group, values, page=page)
        self.assertTrue(capture.call_args.kwargs['gamepad_only'])
        self.assertIn('Group pad 1', screen.call_args_list[1].args[4])
        self.assertEqual(values['gamepad_south'], 'Play slot 12')
        self.assertEqual(values[calculator.field('Button SOUTH')], 'Disabled')
        preferences.save(values, preferences.defaults())
        self.assertEqual(gamepad.bindings(preferences.read_all())['Button SOUTH'], 'Play slot 12')

    def test_only_trusted_disconnected_gamepad_hids_get_a_reconnect_attempt(self):
        details = ['Name: 8BitDo SN30 Pro', 'Name: 8BitDo Retro 18 Mechanical Numpad',
                   'Name: 8BitDo Keyboard', 'Name: 8BitDo SN30 Pro', 'Name: 8BitDo SN30 Pro',
                   'Name: 8BitDo SN30 Pro', 'Name: 8BitDo SN30 Pro']
        addresses = [f'11:00:00:00:00:{i:02}' for i in range(len(details))]
        connected = []

        def ctl(*args, **kw):
            if args[0] == 'devices':
                return '\n'.join('Device '+a+' input' for a in addresses)
            i = addresses.index(args[-1])
            if args[0] == 'info':
                return '\n'.join([details[i], 'Paired: yes', 'Trusted: no' if i == 3 else 'Trusted: yes',
                                 'Connected: yes' if i == 4 else 'Connected: no',
                                 'headphones' if i == 5 else controller_discovery.HID[1]])
            self.assertEqual(args[:3], ('--timeout', '8', 'connect'))
            connected.append(i)
        with patch.object(controller_discovery, 'ctl', side_effect=ctl):
            controller_discovery.reconnect(Event(), False, False, {addresses[6]}, gamepads=False)
            self.assertFalse(connected)
            controller_discovery.reconnect(Event(), False, False, {addresses[6]}, gamepads=True)
        self.assertEqual(connected, [0])
