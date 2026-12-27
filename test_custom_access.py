import curses
from unittest import TestCase
from unittest.mock import Mock
import config_schema as schema
import grid_keys
import preferences
import quick_settings
from runtime_config import Runtime
from terminal_ui import Controls, draw
from test_standalone import fixture


class Access(TestCase):
    def setUp(self):
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.c = Controls(self.b,self.p.gain)
        self.runtime = Runtime(self.c,self.p.monitor)
        self.v = preferences.defaults()
        self.win = Mock()
        self.win.getmaxyx.return_value = (24,80)

    def apply(self):
        preferences.validate(self.v)
        changed = schema.pending(preferences.defaults(),self.v)
        self.assertLessEqual(set(changed), schema.LIVE)
        self.runtime.apply(changed,self.v)

    def screen(self):
        self.win.reset_mock()
        draw(self.win,self.c,self.b.sample_rate,(0,0),'',False)
        return ' '.join(call.args[2] for call in self.win.addnstr.call_args_list)

    def test_letter_swap_terminal_only(self):
        self.assertEqual(len(grid_keys.LETTERS),26)
        schema.set_value(self.v, 'letter_a','Record / finish')
        self.assertEqual(self.v['letter_r'],'Audio settings')
        self.apply()
        self.assertIn('A rec',self.screen())
        self.assertEqual(self.c.press('R'), 'audio')
        self.c.press('A')
        self.assertTrue(self.b.record_button.source)
        self.b.record_button.disarm()
        self.c.press('r',physical=False)
        self.assertTrue(self.b.record_button.source)
        self.b.record_button.disarm()
        self.c.press('?',physical=False)
        self.c.press('a')
        self.assertEqual(self.c.query,'a')
        self.assertIsNone(self.b.record_button.source)

    def test_swapped_confirmation_and_off(self):
        schema.set_value(self.v,'letter_x','Delete sample')
        schema.set_value(self.v,'letter_y','Quit')
        schema.set_value(self.v,'letter_v','Off')
        self.apply()
        self.assertIsNone(self.c.press('v'))
        self.c.press('x')
        self.assertEqual(self.c.mode,'delete')
        self.assertIn('X again',self.screen())
        self.c.press('X')
        self.assertFalse(self.b.lengths[0])
        self.c.press('y')
        self.assertIn('Y again',self.screen())
        self.assertEqual(self.c.press('y'),'quit')
        self.v['letter_a'] = 'Quit'
        with self.assertRaises(ValueError):
            preferences.validate(self.v)

    def test_menu_order_and_navigation(self):
        for key in quick_settings.LABELS:
            self.v['quick_'+key] = 0
        with self.assertRaisesRegex(ValueError,'Quick Settings'):
            preferences.validate(self.v)
        self.v.update(quick_volume=20,quick_power=1,quick_bt_live=1)
        schema.set_value(self.v,'letter_a','Quick Settings')
        self.apply()
        self.c.press('a')
        self.assertEqual(self.p.groups['Quick Settings'],('bt_live','power','volume'))
        self.c.press(curses.KEY_DOWN)
        self.assertEqual(self.p.key,'power')
        self.v.update(quick_power=0)
        self.runtime.apply(('quick_power',),self.v)
        self.assertEqual(self.p.key,'bt_live')
        self.assertIs(type(self.p).groups['Quick Settings'],quick_settings.DEFAULT)

    def test_mapped_numpad_and_calculator_independent(self):
        schema.set_value(self.v,'letter_v','Calculator')
        self.apply()
        self.c.press('v',physical=False,keyboard=True)
        self.assertTrue(self.c.calculator)
        self.assertEqual(self.c.press('j'),'settings')
        self.c.press('v')
        self.assertFalse(self.c.calculator)
