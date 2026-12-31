import contextlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import physical_controls as hw
import power_monitor as power
import preferences
import pi_setup
from startup_status import Status
from test_standalone import fixture


class FakePin:
    instances = {}

    def __init__(self, number, *args, **kwargs):
        self.instances[number] = self
        self.closed = False
        self.value = kwargs.get('initial_value')

    def off(self):
        self.value = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True


class PhysicalControls(unittest.TestCase):
    def setUp(self):
        self.p = fixture(pad_ab=True)
        self.b = self.p.b
        self.addCleanup(self.p.close)
        self.v = dict(preferences.defaults(), encoder_a=17, encoder_b=27, encoder_press=22,
                      encoder2_a=23,encoder2_b=24, encoder2_reverse=True,
                      footswitch=4,led1=14,led2=15,led3=18)
        self.io = hw.Controls(self.b,self.p,self.v)

    def test_duplicates_and_shared_buses(self):
        preferences.validate(self.v)
        for override in (dict(encoder_a=0),dict(led1=17),dict(led2=1),dict(footswitch=22),
                         dict(gpio='17,5'),dict(rgb=True,led1=12),dict(oled=True,led1=3),
                         dict(joystick=True,led1=8),dict(pirate_audio=True),dict(audio='pirate-dac')):
            with self.subTest(override=override), self.assertRaises(ValueError):
                preferences.validate(dict(self.v, **override))
        p = dict(self.v,drivers='selected',startup='headless',route='off',tests='quick',bluetooth='off')
        pi_setup.validate(p)
        self.assertIn('python3-gpiozero',pi_setup.packages(p))
        self.assertFalse(hw.enabled(preferences.defaults()))

    def test_layer_buttons_switch_on_press_and_optional_leds_follow(self):
        config = dict(preferences.defaults(), pad_ab=True, layer_a_pin=17, layer_b_pin=27,
                      led1=22, led1_role='Layer A', led2=23, led2_role='Layer B')
        preferences.validate(config)
        self.assertTrue(hw.controls(config))
        for override in (dict(layer_a_pin=27), dict(led1=17), dict(gpio='27,5')):
            with self.assertRaises(ValueError):
                preferences.validate(dict(config, **override))
        pins = FakePin.instances = {}
        io = hw.Controls(self.b, self.p, config)
        gpio = SimpleNamespace(Button=FakePin, LED=FakePin)
        with patch.dict('sys.modules', gpiozero=gpio), contextlib.ExitStack() as stack:
            io.start(stack, Status(self.b))
            for pin, side in ((27, 'B'), (17, 'A')):
                pins[pin].when_pressed()
                io.poll()
                self.assertEqual(self.b.edit_layer, side)
                self.assertTrue(self.b.layer_holds)
                self.assertEqual(self.b.holding_b, side == 'B')
                self.assertEqual((pins[22].value, pins[23].value), (side == 'A', side == 'B'))
                pins[pin].when_released()
                io.poll()
                self.assertEqual(self.b.edit_layer, side)
                self.assertFalse(self.b.layer_holds)
            self.assertEqual(self.b.trigger_count, 0)
            for pin in (27, 17):
                pins[pin].when_pressed()
            io.poll()
            for pin in (17, 27):
                pins[pin].when_released()
            io.poll()
            self.assertTrue(self.b.layers_linked)
            self.assertFalse(self.b.layer_holds)
            self.assertTrue(pins[22].value and pins[23].value)
        self.assertTrue(all(pin.closed for pin in pins.values()))

    def test_layer_b_pedal_and_switch_have_independent_releases(self):
        opts = dict(self.v, layer_b_pin=27, foot_action='Layer B')
        io = hw.Controls(self.b, self.p, opts)
        io.events.put(('layer_b_pin', 'down', 1))
        io.events.put(('footswitch', 'down', 1.1))
        io.events.put(('layer_b_pin', 'up', 1.2))
        io.poll()
        self.assertEqual(len(self.b.layer_holds), 1)
        self.b.trigger(0)
        self.p.poll()
        self.assertIn('B empty', self.p.display[0])
        io.close()
        self.assertFalse(self.b.layer_holds)

    def test_switch_navigation_rotation_pedal_and_cleanup(self):
        pins = FakePin.instances = {}
        gpio = SimpleNamespace(Button=FakePin, LED=FakePin, RotaryEncoder=FakePin)
        with patch.dict('sys.modules',gpiozero=gpio), contextlib.ExitStack() as stack:
            self.io.start(stack,Status(self.b))
            self.assertEqual(set(pins),{17,22,23,4,14,15,18})
            start = self.b.strip_index
            pins[17].when_rotated_clockwise()
            self.assertEqual(self.b.strip_index,start)
            self.io.poll()
            self.assertEqual(self.b.strip_index,start+1)
            pins[22].when_pressed()
            pins[22].when_released()
            self.io.poll()
            self.assertEqual(self.io.mode['encoder'],'Adjust')
            self.io.mode['encoder2'] = 'Volume'
            pins[23].when_rotated_clockwise()
            self.io.poll()
            self.assertEqual(self.b.pending_cc['master'],74)
            self.io.switch('encoder', True)
            self.assertTrue(self.p.modal)
            self.io.turn('encoder',1)
            self.assertEqual(self.p.group,1)
            self.io.switch('encoder',False)
            self.assertTrue(self.p.inside)
            self.io.switch('encoder',True)
            self.assertFalse(self.p.inside)
            pins[4].when_pressed()
            pins[4].when_released()
            self.io.poll()
            self.assertTrue(pins[15].value)
            self.b.trigger(6, key=('pad',6))
            self.io.poll()
            self.assertTrue(pins[14].value)
            self.assertFalse(pins[15].value)
        self.assertTrue(all(pin.closed for pin in pins.values()))
        self.assertFalse(pins[14].value)

    def test_hold_to_record_respects_owner(self):
        self.v['foot_action'] = 'Hold to record pad'
        self.b.record(0, 'someone')
        with self.assertRaises(ValueError):
            self.io.foot(True)
        self.io.foot(False)
        self.assertEqual(self.b.owner, 'someone')
        self.b.release('someone')
        self.io.foot(True)
        self.assertEqual(self.b.owner,'footswitch')
        self.io.foot(False)
        self.assertFalse(self.b.recording)
        self.v['foot_action'] = 'Play'
        with patch.object(self.b,'play_selected') as play, patch.object(self.b,'release_gate') as release:
            self.io.foot(True)
            self.io.foot(False)
            play.assert_called_once_with(hw.FOOT_KEY)
            release.assert_called_once_with(hw.FOOT_KEY)

    def test_power_sensors_and_warnings(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            def write(folder, **props):
                directory = root/folder
                directory.mkdir(parents=True,exist_ok=True)
                for k,v in props.items():
                    (directory/k).write_text(str(v))
            write('power_supply/kbd',type='Battery',scope='Device',capacity=1)
            self.assertEqual(power.measure('Auto',15,root).badge, '')
            write('power_supply/ups',type='Battery',capacity=12,status='Discharging',
                  current_now=-360000,voltage_now=5000000,power_now=1800000)
            write('hwmon/hwmon1',name='ina219',in1_input=5040, curr1_input=666,power1_input=3360000)
            result = power.measure('Auto',15,root)
            self.assertIn('5.000 V -0.360 A 1.800 W', result.lines[0])
            self.assertIn('ina219 curr1 0.666 A', result.lines)
            self.assertTrue(result.low)
            self.assertEqual(result.badge, 'LOW 12%')
            self.assertFalse(power.measure('Battery',0,root).low)
            self.assertEqual(power.measure('INA sensor',15,root).badge, '3.36 W')
            write('power_supply/ups',capacity='invalid')
            self.assertFalse(power.measure('Auto',15,root).low)
            self.assertFalse(power.measure('Off',15,root).low)
            self.b.power = SimpleNamespace(reading=result,low=True)
            self.assertTrue(hw.indicators(self.b,1)['Low battery'])
