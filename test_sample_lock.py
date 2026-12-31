"""One bank flag protects a sample across the hardware and terminal menus."""
import curses
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np

from bank import Bank
import calculator
import config_schema
import controllers
import grid_keys
import interface
import live_menu
from pad_navigation import Router
import preferences
import quick_settings
import samples
import storage
from terminal_ui import Controls
from test_standalone import fixture


class SampleLock(unittest.TestCase):
    def setUp(self):
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.c = self.p.controls = Controls(self.b, self.p.gain)

    def test_terminal_lock_blocks_record_and_disarms_before_next_hit(self):
        b, c, p = self.b, self.c, self.p
        c.press(chr(9))
        for _ in range(live_menu.ROOT.index('Settings')):
            c.press(curses.KEY_DOWN)
        c.press(curses.KEY_RIGHT)
        self.assertEqual(p.detail[1][0], 'Shortcuts')
        self.assertIn('Shortcuts', p.display[0])
        c.press(curses.KEY_RIGHT)
        self.assertEqual(p.detail[0], 'Shortcuts')
        for _ in range(p.shortcuts.index('sample_lock')):
            c.press(curses.KEY_DOWN)
        self.assertIn('#1 Off', p.display[1])
        c.press(chr(10))
        self.assertIn('#1 On', p.display[1])
        self.assertTrue(b.pads[0].locked)
        c.press(chr(9))
        version, audio = b.version, b.audio[0].copy()
        c.press('r')
        c.press('1')
        p.poll()
        interface.update(c, None)
        self.assertIn('Sample #1 locked', c.notice)
        self.assertIn('LOCK', p.display[0])
        self.assertEqual(p.display[1], 'Record blocked')
        self.assertFalse(b.recording or b.record_button.strip)
        self.assertIsNone(b.record_button.source)
        b.capture(bytes(80), 1)
        self.assertEqual(b.version, version)
        np.testing.assert_array_equal(b.audio[0], audio)
        c.press('4')
        self.assertFalse(b.recording)
        self.assertLess(b.positions[3], b.lengths[3])
        c.press('1')
        self.assertLess(b.positions[0], b.lengths[0])

    def test_lock_survives_bank_save_and_unlock_restores_recording(self):
        p, b = self.p, self.b
        p.open_quick()
        p.row = p.shortcuts.index('sample_lock')
        b.select_slot(3)
        p.poll()
        self.assertIn('#4 Off', p.detail[1][p.row])
        p.navigate('B')
        self.assertTrue(b.pads[3].locked)
        self.assertFalse(b.pads[0].locked)
        self.assertFalse(b.edit(3, 'delete'))
        with self.assertRaises(ValueError):
            samples.edit(b, 3, 'paste_audio', None)
        with TemporaryDirectory() as folder:
            path = Path(folder)/'protected.zip'
            storage.save(b, b.sample_rate, path)
            restored = Bank(24000, 128, 12000)
            storage.load(restored, b.sample_rate, path)
        restored.record(3)
        self.assertFalse(restored.recording)
        self.assertEqual(restored.lengths[3], 12000)
        restored.toggle_sample_lock(3)
        restored.record(3)
        self.assertTrue(restored.recording)
        restored.capture(bytes(64), 1)
        restored.release()
        self.assertEqual(restored.lengths[3], 32)

    def test_midi_pedal_latch_and_hid_use_the_same_lock(self):
        b, c = self.b, self.c
        b.toggle_sample_lock(0)
        b.trigger_level = 100
        for port in ('USB', 'BLE'):
            for value in (127, 0, 127, 0):
                b.midi(SimpleNamespace(type='control_change', channel=0,
                                       control=b.mapping['pedal'], value=value), port)
            self.assertTrue(b.record_button.latched)
            b.midi(SimpleNamespace(type='note_on', channel=0, note=48, velocity=100), port)
            b.midi(SimpleNamespace(type='note_off', channel=0, note=48), port)
            self.assertFalse(b.recording or b.armed or b.record_button.strip)
            self.assertEqual(b.blocked_record[1], 0)
        hub = controllers.Hub(c, '', False, [])
        self.addCleanup(hub.close)
        router = Router(hub, {}, headless=True)
        pad = controllers.profile('test', True)
        for key in ('Enter', calculator.KeyUp('Enter'), '1', calculator.KeyUp('1')):
            router.handle((key, pad, 'pad:test'), 1.0)
            if key == 'Enter':
                self.assertIsNotNone(b.record_button.source)
        self.assertFalse(b.recording or b.armed or b.record_button.strip)
        self.assertEqual(b.lengths[0], 12000)

    def test_custom_lists_keep_the_pad_route_and_saved_shortcuts(self):
        p, b = self.p, self.b
        values = {f'quick_{k}': int(k == 'tempo') for k in quick_settings.LABELS}
        p.set_quick(values)
        self.assertEqual(p.shortcuts, ('tempo',))
        p.enter()
        p.group = live_menu.ROOT.index('Pad')
        p.navigate('B')
        p.row = p.groups['Pad'].index('Pad tools')
        p.navigate('B')
        p.row = p.groups['Pad'].index('sample_lock')
        p.navigate('B')
        self.assertTrue(b.pads[0].locked)
        p.navigate('B')
        self.assertFalse(b.pads[0].locked)
        title = next(page.title for page in config_schema.MENU['Interface']
                     if 'quick_sample_lock' in page.keys)
        self.assertEqual(title, 'Shortcuts')
        field = preferences.FIELDS['letter_e']
        self.assertEqual(field.label('Quick Settings'), title)
        self.assertEqual(field.label('Sample settings'), 'Pad editor')
        self.c.query = title
        self.assertEqual(grid_keys.matches(self.c), ['Quick Settings'])

    def test_lock_errors_leave_bank_untouched(self):
        b = self.b
        version = b.version
        with self.assertRaisesRegex(ValueError, 'empty'):
            b.toggle_sample_lock(7)
        b.readonly = True
        with self.assertRaisesRegex(ValueError, 'Read-only'):
            b.toggle_sample_lock(0)
        b.readonly = False
        self.assertEqual(b.version, version)
        b.record(6)
        with self.assertRaisesRegex(ValueError, 'Finish recording'):
            b.toggle_sample_lock(0)
        self.assertFalse(b.pads[0].locked)

    def test_locked_pad_skips_record_and_delete_confirmations(self):
        p, b, c = self.p, self.b, self.c
        b.toggle_sample_lock(0)
        c.press('d')
        self.assertNotEqual(c.mode, 'delete')
        self.assertIn('locked', c.notice)
        p.enter()
        p.group = live_menu.ROOT.index('Record')
        p.navigate('B')
        p.row = p.groups['Record'].index('Take options')
        p.navigate('B')
        p.row = p.groups['Record'].index('record_pad')
        p.navigate('B')
        p.poll()
        self.assertIsNone(p.confirm)
        self.assertEqual(p.display[1], 'Record blocked')
        self.assertFalse(b.recording or b.record_button.source)

    def test_terminal_without_panel(self):
        b = Bank(32, 8)
        b.lengths[0] = 8
        c = Controls(b, self.p.gain)
        c.win = Mock()
        c.win.getmaxyx.return_value = (24, 80)
        c.open_strip_menu()
        c.menu.group_row = live_menu.ROOT.index('Settings')
        c.press(curses.KEY_RIGHT)
        c.press(curses.KEY_RIGHT)
        c.menu.general_row = grid_keys.GENERAL_SETTINGS.index('sample_lock')
        c.press(curses.KEY_RIGHT)
        c.menu.draw(c.win, c, None)
        self.assertTrue(b.pads[0].locked)
        self.assertFalse(c.menu.edit_general)
        c.press(curses.KEY_LEFT)
        self.assertIs(c.menu.open, True)
