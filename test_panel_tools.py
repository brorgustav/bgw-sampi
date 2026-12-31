import curses
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
import interface
import panel_tools as tools
from panel_view import snapshot
import rgb_matrix
import storage
from test_standalone import fixture


class TestPanelTools(unittest.TestCase):
    def setUp(self):
        self.p = fixture()
        self.b = self.p.b
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self.p.close)
        self.b.sample_dir = folder.name
        self.b.project = Path(folder.name)/'first.zip'

    def open(self,kind):
        p = self.p
        p.enter()
        if kind in ('style', 'browse', 'devices'):
            p.set_quick({'quick_' + kind: 1})
            p.open_quick()
        elif kind == 'steps':
            p.group = tuple(p.groups).index('Sequencer')
            p.navigate('B')
        else:
            p.navigate('B')
            path = ('Pad tools', 'Tools & slices') if kind == 'slices' else ('Load sound',)
            for section in path:
                p.row = p.groups['Pad'].index(section)
                p.navigate('B')
        p.row = p.groups[p.category].index(kind)
        p.navigate('B')
        p.poll()
        self.assertIsNotNone(p.tool)
        return p.tool

    def keys(self,keys):
        for key in keys:
            self.p.navigate(key)
            self.p.poll()

    def test_sample(self):
        self.open('library')
        self.keys('B')
        self.b.select_slot(6)
        self.open('library')
        self.keys('YBB')
        self.assertEqual(len(self.b.library_preview),10700)
        self.keys('YB')
        self.assertIsNone(self.b.library_preview)
        self.assertIsNone(self.p.tool)
        self.assertEqual(self.b.lengths[6],10700)
        self.assertTrue(self.b.restore())
        self.assertFalse(self.b.lengths[6])

    def test_usb_sample(self):
        self.open('library')
        self.keys('B')
        self.b.select_slot(6)
        with patch('usb_bank.volumes', return_value=[Path(self.b.sample_dir)]):
            tool = self.open('usb_files')
            if tool.job:
                tool.job.result(timeout=2)
            self.p.poll()
            self.keys('BB')
            self.assertEqual(len(self.b.library_preview),10700)
            self.keys('YBYB')
            self.assertEqual(self.b.lengths[6],10700)

    def test_new_bank_on_buttons_saves_current_bank_and_returns_to_grid(self):
        b, p = self.b, self.p
        source = b.project
        reserved = source.with_name('Bank 01.zip')
        reserved.write_bytes(b'existing')
        b.levels[0] = 77
        b.version += 1
        tool = self.open('browse')
        self.keys('YB')
        self.assertEqual(tool.kind, 'new_bank')
        self.assertIn('Project 02', tool.rows()[0])
        self.keys('B')  # Cancel
        self.assertEqual(tool.kind, 'browse')
        self.assertEqual(b.project, source)
        self.assertFalse(source.exists())
        self.keys('BYB')  # New bank, Save and open
        self.assertEqual(b.project.name, 'Project 02.zip')
        self.assertEqual(b.lengths, [0]*16)
        self.assertFalse(any(b.looping) or p.modal)
        self.assertEqual(snapshot(p, time.monotonic()).page, 'Pads')
        self.assertEqual(b.saved_version, b.version)
        self.assertEqual(reserved.read_bytes(), b'existing')
        self.assertTrue(b.project.is_file())
        storage.load(b, b.sample_rate, source)
        self.assertEqual(b.levels[0], 77)
        self.assertTrue(b.lengths[0])

    def test_new_bank_discard_guard_and_recording(self):
        b = self.b
        source = b.project
        storage.save(b, b.sample_rate, source)
        before = source.read_bytes()
        b.version += 1
        tool = tools.Tools(b, 'new_bank')
        self.addCleanup(tool.close)
        b.version += 1
        tool.index = 2
        with self.assertRaisesRegex(ValueError, 'changed since'):
            tool.key('B')
        self.assertFalse(tool.new_path.exists())
        b.record(15)
        with self.assertRaisesRegex(ValueError, 'Finish recording'):
            tools.Tools(b, 'new_bank')
        b.release()
        tool = tools.Tools(b, 'new_bank')
        self.addCleanup(tool.close)
        tool.index = 2
        tool.key('B')
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(b.project, tool.new_path)
        self.assertFalse(any(b.lengths))

    def test_bank(self):
        self.open('browse')
        self.keys('BYB')
        self.assertTrue(self.b.project.exists())
        path = self.b.project.with_name('second.zip')
        path.write_bytes(self.b.project.read_bytes())
        self.open('browse')
        self.keys('YYYBB')
        self.assertEqual(len(self.b.library_preview),12000)
        self.assertNotEqual(self.b.project,path)
        self.assertTrue(self.p.modal)
        self.p.select_page('Mixer')
        self.keys('YBYB')
        self.assertEqual(self.b.project,path)
        self.assertFalse(self.p.modal)
        self.assertIsNone(self.b.library_preview)
        view = snapshot(self.p, time.monotonic())
        self.assertEqual(view.page, 'Pads')
        self.assertEqual(view.matrix.selected, 0)
        self.p.update_page(time.monotonic()+10)
        self.assertEqual(self.p.page, 'Pads')

    def test_reload_returns_to_grid_after_discard_but_cancel_and_failure_stay_in_picker(self):
        b, p = self.b, self.p
        storage.save(b, b.sample_rate, b.project)
        broken = b.project.with_name('second.zip')
        broken.write_bytes(b'broken')
        tool = self.open('browse')
        self.keys('YYYBYBYB')
        self.assertIs(p.tool, tool)
        self.assertEqual(tool.kind, 'confirm')
        self.assertEqual(b.project.name, 'first.zip')
        self.keys('AAXBYB')
        self.assertEqual(tool.kind, 'confirm')
        self.keys('A')
        self.assertEqual(tool.kind, 'file')
        b.version += 1
        self.keys('B')
        self.assertEqual(tool.kind, 'bank_changes')
        self.keys('YYB')
        self.assertFalse(p.modal)
        self.assertEqual(b.saved_version, b.version)
        self.assertEqual(snapshot(p, time.monotonic()).page, 'Pads')

    def test_program_change_returns_to_pads_and_preserves_a_locked_page(self):
        from midi_transport import Programs
        b, p = self.b, self.p
        storage.save(b, b.sample_rate, b.project)
        other = b.project.with_name('second.zip')
        storage.save(b, b.sample_rate, other)
        b.bank_program = 'Alphabetical'
        player = Programs(b)
        self.addCleanup(player.close)
        for program, path, locked in [(1, other, False), (0, b.project, True)]:
            p.select_page('Mixer')
            p.locked = locked
            p.show_strip()
            b.midi(SimpleNamespace(type='program_change', channel=0, program=program), 'Keys')
            player.poll()
            player.job.result(2)
            player.poll()
            p.poll()
            self.assertEqual(b.project, path)
            self.assertEqual(snapshot(p, time.monotonic()).page, 'Mixer' if locked else 'Pads')

    def test_dirty_bank_choices_and_guard(self):
        storage.save(self.b, self.b.sample_rate, self.b.project)
        target = self.b.project.with_name('second.zip')
        target.write_bytes(self.b.project.read_bytes())
        self.b.levels[0] = 77
        self.b.version += 1
        tool = tools.Tools(self.b, 'browse')
        self.addCleanup(tool.close)
        tool.is_bank = True
        tool.path = target
        tool.kind = 'file'
        tool.index = 1
        tool.key('B')
        self.assertEqual(tool.kind, 'bank_changes')
        self.assertEqual(tool.rows()[1], ['Cancel', 'Save and open', 'Discard and open'])
        version = self.b.version
        self.b.version += 1
        tool.index = 2
        with self.assertRaisesRegex(ValueError, 'changed since'):
            tool.key('B')
        self.assertEqual(self.b.levels[0], 77)
        tool.discard_version = self.b.version
        self.assertEqual(tool.key('B'), 'Project loaded')
        self.assertEqual(self.b.project, target)
        self.assertNotEqual(version, self.b.version)

    def test_dirty_bank_save_and_cancel(self):
        storage.save(self.b, self.b.sample_rate, self.b.project)
        target = self.b.project.with_name('second.zip')
        target.write_bytes(self.b.project.read_bytes())
        self.b.levels[0] = 77
        self.b.version += 1
        tool = tools.Tools(self.b, 'browse')
        self.addCleanup(tool.close)
        tool.is_bank, tool.path = True, target
        tool.kind, tool.index = 'file', 1
        tool.key('B')
        tool.index = 0
        tool.key('B')
        self.assertEqual(self.b.project, self.b.project.with_name('first.zip'))
        self.assertNotEqual(self.b.version, self.b.saved_version)
        tool.index = 1
        tool.key('B')
        tool.index = 1
        self.assertEqual(tool.key('B'), 'Project loaded')
        restored = type(self.b)(24000, 128, 12000)
        storage.load(restored, 12000, target.with_name('first.zip'))
        self.assertEqual(restored.levels[0], 77)
        self.assertEqual(self.b.project, target)

    def test_slice(self):
        self.open('slices')
        self.keys('BXBYYB')
        self.assertEqual(len(self.b.library_preview),3567)
        self.keys('XBYB')
        self.assertIsNone(self.b.library_preview)
        self.assertEqual(self.b.lengths[5:8],[3567,3567,3566])
        np.testing.assert_array_equal(np.concatenate([self.b.audio[i,:self.b.lengths[i]] for i in range(5,8)]),
                                      self.b.audio[0,300:11000])
        self.assertTrue(self.b.restore())
        self.assertFalse(any(self.b.lengths[5:8]))

    def test_slice_protection(self):
        for first,version in [(0,self.b.version),(4,self.b.version),(5,-1)]:
            with self.assertRaises(ValueError):
                tools.split(self.b,0,2,first,version)
        self.assertFalse(self.b.lengths[5])

    def test_steps(self):
        self.open('steps')
        self.keys('YB')
        self.assertIn(0,self.b.seq.bars[0][1])
        self.b.readonly = True
        self.keys('B')
        self.assertIn(0,self.b.seq.bars[0][1])
        self.b.readonly = False
        self.keys('B')
        self.assertFalse(self.b.seq.bars[0][1])

    def test_step_undo_keeps_editor_and_transport_open(self):
        tool = self.open('steps')
        self.keys('BXXB')
        self.assertTrue(self.b.seq.running and self.b.seq.bars[0][0])
        self.keys('XXX')
        self.assertIn('undo', self.p.detail[1][tool.index])
        self.keys('B')
        self.assertFalse(self.b.seq.bars[0][0])
        self.assertTrue(self.b.seq.running)
        self.assertIs(self.p.tool, tool)

    def test_transport_controls_do_not_write_steps(self):
        tool = self.open('steps')
        self.keys('Y' * 16)
        self.assertIn('Tempo',self.p.detail[1][tool.index])
        self.b.looping[1] = False
        self.keys('BXB')
        self.assertGreater(self.b.tempo, 108)
        self.keys('YBXB')
        self.assertTrue(self.b.seq.metronome)
        self.assertFalse(any(self.b.seq.bars[0]))

    def test_pattern_and_transport(self):
        self.open('steps')
        self.keys('XXB')
        self.assertTrue(self.b.seq.running)
        self.keys('BXBXBXBXBXXX')
        self.assertFalse(self.b.seq.running)
        self.assertEqual(self.b.seq.edit,1)
        self.assertEqual(self.p.tool.slot,1)

    def test_switch_to_calculator_origin(self):
        import config_schema
        import pad_layout
        for layout in ('4x2', '4x4'):
            values = dict(pad_layout=layout, pad_origin='Top left')
            config_schema.set_value(values, 'pad_layout', '3x3')
            self.assertEqual(values['pad_origin'], 'Bottom left')
            config_schema.set_value(values, 'pad_origin', 'Top left')
            config_schema.set_value(values, 'pad_layout', '3x3')
            self.assertEqual(values['pad_origin'], 'Top left')
        self.open('style')
        self.b.pad_layout, self.b.pad_origin = '4x4', 'Top left'
        self.keys('BX')
        self.assertEqual(self.b.pad_layout, 'Piano')
        self.assertEqual(pad_layout.grid(self.b).cell(0), (1, 0))
        self.assertEqual(self.b.pad_origin, 'Top left')
        self.keys('X')
        grid = pad_layout.grid(self.b)
        self.assertEqual(grid.cell(0), (2, 0))
        self.assertEqual(grid.cell(3), (1, 0))
        self.assertEqual(grid.cell(9), (2, 0))

    def test_pad_appearance_selects_piano_start_in_place_of_corner(self):
        self.b.pad_layout = 'Piano'
        self.open('style')
        self.keys('YBYYYB')
        self.assertEqual(self.b.piano_root, 57)
        self.assertEqual(self.b.pad_origin, 'Bottom left')

    def test_four_by_three_starts_at_bottom_and_keeps_manual_flip(self):
        import config_schema
        import pad_layout
        self.open('style')
        self.b.pad_layout, self.b.pad_origin = '4x2', 'Top left'
        self.keys('BX')
        self.assertEqual((self.b.pad_layout, self.b.pad_origin), ('4x3', 'Bottom left'))
        grid = pad_layout.grid(self.b)
        for n in range(12):
            self.assertEqual(grid.cell(n), (2 - n//4, n%4))
            self.assertEqual(grid.turn(n), 12 + n%4)
        self.assertEqual(list(grid.slots(12)), [12, 13, 14, 15])
        for n in range(12, 16):
            self.assertEqual(grid.cell(n), (2, n-12))
            self.assertEqual(grid.turn(n), n-12)
            self.assertEqual(grid.move(n, -1, 0), n)
        values = dict(pad_layout='4x4', pad_origin='Top left')
        config_schema.set_value(values, 'pad_layout', '4x3')
        self.assertEqual(values['pad_origin'], 'Bottom left')
        config_schema.set_value(values, 'pad_origin', 'Top left')
        config_schema.set_value(values, 'pad_layout', '4x3')
        self.assertEqual(values['pad_origin'], 'Top left')

    def test_three_across_four_rows_and_short_page(self):
        import pad_layout
        self.open('style')
        self.b.pad_layout, self.b.pad_origin = '4x3', 'Top left'
        self.keys('BX')
        self.assertEqual((self.b.pad_layout, self.b.pad_origin), ('3x4', 'Bottom left'))
        grid = pad_layout.grid(self.b)
        self.assertEqual([grid.cell(i) for i in grid.slots(0)],
                         [(row, col) for row in (3, 2, 1, 0) for col in range(3)])
        self.assertEqual([grid.cell(i) for i in grid.slots(12)], [(3,0), (3,1), (3,2), (2,0)])
        self.assertEqual([grid.turn(i) for i in range(16)],
                         [12,13,14, 15,13,14, 15,13,14, 15,13,14, 0,1,2,3])
        self.assertEqual(grid.move(12, -1, 0), 15)
        self.assertEqual(grid.move(15, 0, 1), 15)
        self.assertEqual(grid.move(13, -1, 0), 13)
        self.assertEqual([grid.pixel(i) for i in (0, 2, 9, 11)], [48, 54, 0, 6])

    def test_appearance(self):
        self.open('style')
        self.keys('BXBYBXBYBXXB')
        b = self.b
        self.assertEqual((b.pad_layout,b.pad_origin),('4x2','Top left'))
        self.assertEqual(b.pad_colors['pad_1'],rgb_matrix.BLUE)
        b.positions[0] = b.lengths[0]
        matrix = rgb_matrix.snapshot(b,0)
        self.assertEqual(matrix.grid.cell(0),(0,0))
        self.assertEqual(matrix.pixels[matrix.grid.pixel(0)],rgb_matrix.BLUE)
        c = SimpleNamespace(bank=b,colors={rgb_matrix.BLUE:42})
        b.pad_colors['selected'] = rgb_matrix.RED
        c.colors[rgb_matrix.RED] = 9
        self.assertEqual(interface.pad_attr(c,0,'READY',True),42 | curses.A_UNDERLINE | curses.A_BOLD)
        with patch.object(tools.preferences,'save') as save:
            self.keys('YB')
            self.assertEqual(save.call_args.args[0]['color_pad_1'],'Blue')

    def test_reconnect_and_disconnect(self):
        addr = '00:11:22:33:44:55'
        with patch.object(tools.bt,'request_audio_profile') as connect, patch.object(tools.bt,'query') as query:
            tools.device_action('Reconnect audio',addr)
            connect.assert_called_once_with(addr)
            tools.device_action('Disconnect',addr)
            query.assert_called_once_with('bluetoothctl','disconnect',addr)

    def test_devices(self):
        addr = '00:11:22:33:44:55'
        path = self.b.project.with_name('audio-peer')
        path.write_text(addr)
        with patch.object(tools.bt,'paired_devices',return_value={addr:'Tablet'}), \
             patch.object(tools.bt,'query') as query,patch.object(tools.bt,'reconnect_path',return_value=path):
            t = self.open('devices')
            if t.job:
                t.job.result(timeout=2)
                self.p.poll()
            self.keys('BYYBB')
            query.assert_not_called()
            self.keys('BYB')
            if t.job:
                t.job.result(timeout=2)
            query.assert_called_once_with('bluetoothctl','remove',addr)
            self.assertFalse(path.exists())

    def test_browser_knob_only_highlights(self):
        path = Path(self.b.sample_dir)
        for name in ('a.wav','b.wav'):
            (path/name).touch()
        tool = self.open('library')
        tool.knob(127)
        self.assertEqual(tool.rows()[1][tool.index], 'Filter files')
        tool.knob(80)
        self.assertEqual(tool.index,2)
        self.keys('B')
        self.assertEqual(tool.path.name,'b.wav')
        tool.knob(127)
        self.assertEqual(tool.rows()[1][tool.index], 'Copy sound')
        self.assertIsNone(self.b.clipboard)
        tool.knob(85)
        self.assertEqual(tool.rows()[1][tool.index], 'Add favorite')
        with patch.object(tools.samples,'edit') as edit:
            tool.knob(42)
            self.assertEqual(tool.index,1)
            self.assertIn('Load to pad', tool.rows()[1][1])
            edit.assert_not_called()
            self.keys('A')
            edit.assert_not_called()
