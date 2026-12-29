import curses
import json
import socket
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from bank import Bank
import midi_settings
import rgb_driver
import rgb_matrix as rgb
from terminal_ui import Controls


class MatrixTest(unittest.TestCase):
    def setUp(self):
        self.b = Bank(1000, 64, 1000)
        self.b.pad_layout = "4x4"
        self.ui = Controls(self.b, SimpleNamespace(level=25))

    def pixels(self):
        return rgb.draw(self.b, 0)[0]

    def test_key_marker_tracks_source_and_excludes_slices(self):
        from hardware import character_lines
        b = self.b
        b.lengths[0] = b.positions[0] = 500
        b.key_mode(True)
        b.trigger(3, key=('test', 3))
        view = rgb.snapshot(b, 0)
        self.assertEqual(view.key_slot, 0)
        self.assertIn('K', character_lines(('',''), view)[0])
        self.assertEqual(self.pixels()[view.grid.pixel(0)+8], 0xffffff)
        b.slice_count = 4
        self.assertIsNone(rgb.snapshot(b, 0).key_slot)
        b.key_mode(False)
        self.assertIsNone(rgb.snapshot(b, 0).key_slot)

    def test_snapshot_names_only_loaded_pads(self):
        from dataclasses import replace
        self.b.pads[0] = replace(self.b.pads[0], name='Kick')
        self.b.pads[1] = replace(self.b.pads[1], name='Old name')
        self.b.lengths[0] = 100
        self.b.positions[0] = 100
        view = rgb.snapshot(self.b, 0)
        self.assertEqual(view.names[:2], ('Kick', ''))
        self.assertEqual(rgb.snapshot(self.b, 0, leds=True).names, ())

    def test_colour_grid_draws_loaded_sample_names(self):
        from dataclasses import replace
        import graphic_display
        self.b.pads[0] = replace(self.b.pads[0], name='Kick')
        self.b.lengths[0] = self.b.positions[0] = 100
        draw = MagicMock()
        draw.textlength.return_value = 10
        with patch.object(graphic_display, 'font_at', return_value=object()):
            graphic_display.draw_matrix(draw, rgb.snapshot(self.b, 0), True)
        self.assertIn('Kick', [call.args[1] for call in draw.text.call_args_list])

    def test_static_selection(self):
        self.b.lengths[:2] = self.b.positions[:2] = [100, 100]
        self.b.pad_colors = rgb.palette({'color_selected': 'Orange', 'color_loaded': 'Red'})
        frame = self.pixels()
        self.assertEqual(frame, rgb.draw(self.b, 1.5)[0])
        self.assertEqual([frame[i] for i in (48,49,56,57)], [rgb.RED,rgb.COLORS['Orange'],rgb.RED,rgb.RED])
        self.assertEqual(frame[50], 0xd80000)
        self.b.pad_colors = rgb.palette({'color_selected': 'Default', 'color_loaded': 'Red'})
        self.assertEqual(self.pixels()[48], rgb.RED)
        self.b.pad_colors['selected'] = 0
        self.assertEqual(self.pixels()[50], rgb.RED)

    def test_dynamic_selection(self):
        self.b.pad_colors = rgb.palette({'color_selected': 'Orange', 'color_pad_1': 'Pink'})
        self.b.lengths[0] = self.b.positions[0] = 100
        for expected in (rgb.COLORS['Pink'],rgb.GREEN,rgb.PURPLE,rgb.CYAN):
            if expected == rgb.GREEN:
                self.b.play(0)
            elif expected == rgb.PURPLE:
                self.b.toggle_loop(0)
            elif expected == rgb.CYAN:
                self.b.starts[0] = 200
            screen = rgb.snapshot(self.b,0)
            self.assertEqual(screen.accent,rgb.COLORS['Orange'])
            self.assertEqual(screen.pixels[48:50],(expected,expected))
            self.assertEqual(self.pixels()[48:50],[expected,rgb.COLORS['Orange']])

    def test_pads(self):
        self.ui.press('2')
        self.assertEqual(self.pixels()[48], 0)
        self.assertNotEqual(self.pixels()[50], 0)
        self.b.lengths[4] = self.b.positions[4] = 100
        for index in (32, 33, 40, 41):
            self.assertEqual(self.pixels()[index], rgb.dim(rgb.BLUE))
        self.b.play(4)
        self.assertEqual(self.b.control_slot, 4)
        self.assertEqual(self.pixels()[32], rgb.GREEN)
        self.b.toggle_loop(4)
        self.assertEqual(self.pixels()[32], rgb.PURPLE)
        self.b.starts[4] = 200
        self.assertEqual(self.pixels()[32], rgb.CYAN)

    def test_recording_overrides_pads_until_release(self):
        self.b.record(15)
        self.assertEqual(self.pixels()[0], rgb.RED)
        self.b.capture(bytes([0, 32])*64, 1)
        self.assertEqual(self.pixels()[56:], [rgb.GREEN]*8)
        self.assertEqual(self.b.rgb_mode, 0)
        self.b.release()
        self.assertEqual(self.pixels()[15], rgb.BLUE)

    def test_arm_cancel_and_auto_finish(self):
        before = self.pixels()
        self.b.trigger_level = 500
        self.b.record(0)
        self.assertEqual(self.pixels()[0], rgb.YELLOW)
        self.b.release()
        self.assertEqual(self.pixels(), before)
        self.b.record(0)
        self.b.capture(bytes([0, 32])*64, 1)
        self.assertEqual(self.pixels()[0], rgb.RED)
        self.b.rgb_mode = 3
        self.b.tempo = 120
        self.assertEqual(self.pixels()[63], rgb.GREEN)
        self.b.capture(bytes(2000), 1)
        self.assertEqual(self.pixels()[0], rgb.CYAN)

    def test_layout(self):
        for rotation in (0,90,180,270):
            for zigzag in (False,True):
                self.assertEqual(sorted(rgb.layout(rotation, zigzag)), list(range(64)))
        self.assertEqual(rgb.layout(0,True)[8], 15)
        self.assertEqual(rgb.layout(90,False)[0], 7)

    def test_other_modes(self):
        self.b.rgb_mode = 1
        self.assertFalse(any(self.pixels()))
        self.b.peak = 32768
        self.assertEqual(self.pixels()[0], rgb.RED)
        self.assertEqual(self.pixels()[63], rgb.GREEN)
        self.b.rgb_mode = 2
        self.b.record()
        self.b.lengths[0] = 500
        self.assertEqual(self.pixels()[7::8], [rgb.BLACK]*4 + [rgb.RED]*4)
        self.assertEqual(self.pixels()[56], rgb.GREEN)
        self.b.release()
        self.b.rgb_mode = 3
        self.b.cycle = 1000
        self.b.clock = 500
        self.assertEqual(self.pixels()[4], rgb.PURPLE)

    def test_live_and_migrated_midi(self):
        old = {k:v for k,v in midi_settings.DEFAULTS.items() if not k.startswith(('rgb_', 'chord_'))}
        old['tempo'] = 27
        with patch('audio_settings.read', return_value=json.dumps(old)):
            self.b.mapping = midi_settings.load()
        self.assertEqual(self.b.mapping['tempo'], 27)
        self.assertNotEqual(self.b.mapping['chord_preset'], 27)
        for key in ('rgb_mode', 'rgb_brightness'):
            self.b.midi(SimpleNamespace(type='control_change', control=self.b.mapping[key], value=127))
        self.assertEqual((self.b.rgb_mode, self.b.rgb_brightness), (3,20))
        self.ui.press(':')
        for _ in range(6):
            self.ui.press(curses.KEY_DOWN)
        self.ui.press(curses.KEY_LEFT)
        self.assertEqual(self.b.rgb_brightness, 19)

    def test_layout_colors(self):
        import preferences
        import pad_layout
        import runtime_config
        values = dict(preferences.defaults(), pad_layout='4x2', color_loaded='Yellow',
                      color_pad_10='Pink', color_playing='Mint')
        runtime_config.Runtime(self.ui, MagicMock()).apply(
            ['pad_layout','color_loaded','color_pad_10','color_playing'], values)
        self.b.lengths[9] = self.b.positions[9] = 100
        self.ui.press('0')
        start = pad_layout.grid(self.b).pixel(9)
        self.assertEqual(self.pixels()[start], rgb.dim(rgb.COLORS['Pink']))
        self.ui.press('2')
        self.assertEqual(self.pixels()[start+1], rgb.COLORS['Mint'])
        for grid in pad_layout.LAYOUTS.values():
            for page in range(0, 16, grid.size):
                leds = [point for i in grid.slots(page) for point in grid.leds(i)]
                self.assertEqual(len(leds), 62 if grid.piano else 4 * len(grid.slots(page)))
                self.assertEqual(len(set(leds)), len(leds))
                self.assertTrue(all(0 <= n < 64 for n in leds))

    def test_calculator_pages(self):
        self.b.pad_layout = '3x3'
        self.ui.press('j')
        self.ui.press('3')
        self.assertNotEqual(self.pixels()[54], 0)
        self.b.lengths[0] = self.b.positions[0] = 100
        self.assertEqual(self.pixels()[48], rgb.dim(rgb.BLUE))
        self.ui.press('0')
        self.assertEqual(self.ui.selected, 11)
        self.assertEqual(self.pixels()[48], rgb.BLACK)
        self.assertNotEqual(self.pixels()[54], 0)

    def test_stream_from_sampler_to_strip(self):
        client, server = socket.socketpair()
        strip = MagicMock()
        sent = threading.Event()
        strip.show.side_effect = sent.set
        self.b.lengths[2] = 100
        self.b.play(2)
        with server, patch('rgb_matrix.connect', return_value=client):
            client.settimeout(2)
            thread = threading.Thread(target=rgb_driver.serve, args=(server, strip), daemon=True)
            thread.start()
            self.assertEqual(client.recv(1), b'R')
            with rgb.Matrix(self.b, 0, False):
                self.assertTrue(sent.wait(2))
            thread.join(2)
            self.assertFalse(thread.is_alive())
            strip.setPixelColor.assert_any_call(52, rgb.GREEN)
            self.assertEqual(strip.setPixelColor.call_args.args, (63, 0))

    def test_driver_roundtrip(self):
        strip = MagicMock()
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(2)
            thread = threading.Thread(target=rgb_driver.serve, args=(server, strip), daemon=True)
            thread.start()
            self.assertEqual(client.recv(1), b'R')
            frame = rgb.packet(self.pixels(), rgb.layout(0,False), 255)
            client.sendall(frame[:5])
            rgb.send(client, frame[5:])
            strip.setBrightness.assert_called_once_with(20)
            strip.setPixelColor.assert_any_call(0, self.pixels()[0])
            client.shutdown(socket.SHUT_WR)
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(strip.show.call_count, 2)
            self.assertEqual([x.args for x in strip.setPixelColor.call_args_list[-64:]],
                             [(i,0) for i in range(64)])

    def test_worker_disconnect(self):
        matrix = rgb.Matrix(self.b, 0, False)
        with patch('rgb_matrix.connect', side_effect=OSError('unavailable')), patch(
                'rgb_matrix.sys.stderr'), patch.object(matrix.done, 'wait', side_effect=lambda n: matrix.done.set()):
            matrix.refresh()
        self.assertEqual(self.b.rgb_status, 'offline')
        self.b.record()
        self.assertTrue(self.b.recording)
