"""Use real mapped presses and releases. No Enter key, monitor or Pi required."""
import curses
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import audio_settings
import calculator
from controllers import Hub, profile
from pad_navigation import HOLD_SECONDS, Router, Window
from panel_view import snapshot
from terminal_ui import Controls
from test_standalone import fixture


class FourWayMenu(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(audio_settings, 'ROOT', self.root))
        self.p = fixture()
        self.addCleanup(self.p.close)
        self.b = self.p.b
        self.b.project = self.root / 'Practice.zip'
        self.p.controls = Controls(self.b, self.p.gain, True)
        self.hub = Hub(self.p.controls, '', False, [])
        self.addCleanup(self.hub.close)
        self.router = Router(self.hub, {}, headless=True)
        self.device = profile('controller', True)
        self.device['keys'] = {'0': 'Open menu', '4': 'Navigate Left', '6': 'Navigate Right',
                               '+': 'Navigate Up', '-': 'Navigate Down'}
        self.now = 0.

    def event(self, key):
        self.now += .05
        self.router.handle((key, self.device, 'pad:test'), self.now)
        self.p.poll()

    def press(self, keys):
        for key in keys:
            self.event(key)
            self.event(calculator.KeyUp(key))

    def open(self, *labels):
        for label in labels:
            _, rows, row, _ = self.p.detail
            matches = [i for i, item in enumerate(rows) if item.split('  ')[0] == label]
            self.assertEqual(len(matches), 1, (label, rows))
            self.press('-' * ((matches[0] - row) % len(rows)) + '6')

    def test_device_menu_hold_respects_order_release_navigation_and_unplug(self):
        self.p.set_quick({'quick_input': 1, 'quick_volume': 2, 'quick_tempo': 0})
        self.press('0')
        self.router.tick(self.now + 1)
        self.assertTrue(self.p.at_root)
        self.press('4')
        self.event('0')
        with patch.object(self.hub, 'key_held', return_value=True):
            self.now += HOLD_SECONDS
            self.router.tick(self.now)
        self.event(calculator.KeyUp('0'))
        self.assertEqual((self.p.section, self.p.key), ('Shortcuts', 'input'))
        self.assertIn('Input source', self.p.detail[1][0])
        self.press('4')
        self.assertEqual((self.p.category, self.p.key), ('Settings', 'Shortcuts'))
        self.press('44')
        self.event('0')
        self.press('-')
        self.now += 1
        self.event(calculator.KeyUp('0'))
        self.assertEqual(self.p.category, 'Record')
        self.assertTrue(self.p.at_root)
        self.press('4')
        self.event('0')
        self.router.disconnect('pad:test')
        self.router.tick(self.now+1)
        self.assertIsNone(self.router.shortcut_hold)
        self.assertFalse(self.p.modal)

    def test_one_menu_cursor_from_terminal_hid_and_hat(self):
        c = self.p.controls
        c.press('\t')
        self.open('Edit pad 01', 'Playback')
        view = snapshot(self.p, time.monotonic())
        self.assertEqual(view.menu_links, (1, 2, 3, 4))
        self.assertEqual(dict(view.buttons)['4'], 'Back')
        self.assertEqual(dict(view.buttons)['6'], 'Adjust')
        self.open('Envelope', 'Release')
        before = self.b.pads[0].release
        self.press('+')
        self.assertGreater(self.b.pads[0].release, before)
        self.p.navigate('A')
        self.assertFalse(self.p.edit)
        self.assertEqual(self.p.key, 'release')
        c.press(curses.KEY_LEFT)
        self.assertEqual((self.p.key, self.p.row), ('Envelope', 2))
        self.press('4')
        self.assertEqual((self.p.key, self.p.row), ('Playback', 2))

    def test_short_controllers_follow_connections_and_full_setup_stays_reachable(self):
        self.press('0')
        self.open('Settings', 'Controllers')
        self.assertEqual(self.p.detail[1], ('USB HID', 'MIDI', 'Back'))
        self.open('USB HID')
        self.assertEqual(self.p.detail[1], ('Map keyboard', 'Saved keyboards', 'Shared keymap',
                                            'Input options', 'Check a key', 'Back'))
        self.open('Map keyboard')
        self.assertEqual(self.p.detail[1], ('Quick setup', 'Map one key', 'Map by action', 'Back'))
        self.press('4')
        self.open('Saved keyboards')
        self.assertIn('No keyboards saved', self.p.detail[1])
        self.press('444')
        with patch.object(self.hub, 'gamepad_label', return_value='1-4'):
            self.open('Controllers')
            self.assertIn('Gamepad', self.p.detail[1])
        self.press('4')
        self.open('All settings', 'MIDI & Controllers')
        self.assertIn('Gamepad', self.p.detail[1])
        self.press('4')
        self.open('Advanced settings')
        self.assertIn('Audio engine', self.p.detail[1])
        self.assertIn('Calibration  Offline', self.p.detail[1])

    def test_record_here_requires_selection_and_finishes_from_terminal(self):
        self.b.select_slot(8)
        self.press('0')
        self.open('Empty pad 09')
        self.assertEqual(self.p.detail[1], ('Record here', 'Load sound', 'Back'))
        self.open('Record here')
        self.assertEqual(self.p.detail[2], 0)
        self.assertFalse(self.p.repeat_allowed())
        self.press('6')
        self.assertFalse(self.b.recording)
        self.press('6-6')
        self.assertEqual(self.b.target, 8)
        self.assertTrue(self.b.recording)
        self.assertFalse(self.p.modal)
        self.p.controls.press('r')
        self.assertFalse(self.b.recording)

    def test_context_controls_only_when_they_affect_sound(self):
        self.press('0')
        self.open('Edit pad 01', 'Trim & loop')
        self.assertNotIn('loop_launch', self.p.groups['Pad'])
        self.b.looping[0] = True
        self.p.poll()
        self.assertIn('loop_launch', self.p.groups['Pad'])
        self.press('4')
        self.open('Key Mode', 'Voice & tuning')
        self.assertNotIn('layer_balance', self.p.groups['Pad'])
        self.b.set_key_layers(0, 1)
        self.p.poll()
        self.assertIn('layer_balance', self.p.groups['Pad'])

    def test_terminal_auxiliary_screens_use_mapped_right_and_left(self):
        from input_router import Inputs
        self.router.headless = False
        c = self.p.controls
        self.b.inputs = Inputs(self.b, 128, 'Mic', Mock(), lambda bt: Mock(active=True))
        c.press('o')
        self.press('6')
        self.assertTrue(c.input_edit)
        self.press('+44')
        self.assertEqual((self.b.inputs.mode, c.mode), ('Mic', ''))
        c.press('h')
        self.press('6')
        self.assertEqual((c.mode, c.help_page), ('help', 1))
        self.press('4')
        self.assertEqual(c.mode, '')

    def test_trust_selection_needs_a_fresh_choice_for_each_phone(self):
        self.press('0')
        session = self.p.pairing = Mock(cancel=Event(), answer=Event())
        session.screen = ('Trust for reconnect?', 'First phone', '00:01', 'Y trust   N skip')
        self.p.poll()
        self.assertIn('First phone', self.p.detail[3])
        self.assertEqual(snapshot(self.p, time.monotonic()).menu_kind, 'confirm')
        self.press('-6')
        self.assertTrue(session.answer.is_set())
        self.assertTrue(session.trust)
        session.screen = ('Trust for reconnect?', 'Second phone', '00:02', 'Y trust   N skip')
        session.answer.clear()
        self.p.poll()
        self.assertEqual(self.p.detail[2], 0)
        self.press('6')
        self.assertTrue(session.answer.is_set())
        self.assertFalse(session.trust)
        self.p.pairing = None

    def test_isolated_controller_can_name_a_preset_from_a_text_prompt(self):
        from sampler_menu import prompt
        self.router.headless = False
        raw = Mock()
        raw.getmaxyx.return_value = (10, 28)
        raw.getch.return_value = -1
        win = Window(raw, self.router, lambda: True)
        # Pick characters, Digits, 1, 2, Back, Apply. No owner on entry.
        with patch.object(self.hub, 'poll', side_effect=[
                (key, self.device, 'pad:test') for key in '--6--6-6-64++6']):
            self.assertEqual(prompt(win, 'Preset name'), '12')
        self.assertFalse(win.typing)

    def test_terminal_picker_remains_available_from_action_search(self):
        import grid_keys
        c = self.p.controls
        c.calculator = False
        c.win = Mock()
        for key in '?strip':
            c.press(key)
        c.press(curses.KEY_RIGHT)
        self.assertEqual(c.menu.open, 'strip')
        c.press(curses.KEY_DOWN)
        c.press(curses.KEY_RIGHT)
        self.assertFalse(c.menu.open)
        self.assertEqual(grid_keys.strip_key(self.b), 'pitch')

    def test_copy_and_export_write_distinct_projects_without_switching(self):
        original = self.b.project
        self.press('0')
        self.open('Project', 'Save / Save as', 'Save a copy', 'Automatic name')
        self.finish_copy()
        self.press('44')
        self.open('Import / export', 'Export ZIP')
        self.assertEqual(self.p.detail[2], 0)
        self.press('6')
        self.assertEqual(len(list(self.root.glob('*.zip'))), 1)
        self.open('Export ZIP')
        self.press('-6')
        self.finish_copy()
        copies = list(self.root.glob('*.zip'))
        self.assertEqual(len(copies), 2)
        for path in copies:
            with ZipFile(path) as archive:
                self.assertIsNone(archive.testzip())
        self.assertEqual(self.b.project, original)
        self.assertFalse(original.exists())

    def finish_copy(self):
        tool = self.p.tool
        if tool.job:
            tool.job.result(timeout=3)
            self.p.poll()
        self.assertEqual(tool.kind, 'result')
        self.assertIn('Created', str(self.p.detail))


if __name__ == '__main__':
    unittest.main()
