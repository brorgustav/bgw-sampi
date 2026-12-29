from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import time
import unittest
from zipfile import ZipFile

import numpy as np
from bank import Bank
import grid_keys
import midi_pickup
from panel_view import compact, snapshot
from samples import Pad, edit, put
import storage
from terminal_ui import Controls
from test_standalone import fixture


def instrument(block=17, rate=1000, **changes):
    b = Bank(4000, block, rate)
    put(b, 0, np.arange(4000, dtype='i2')*5, replace(Pad(mode='gate'), **changes), 100)
    b.key_mode(True)
    return b


def render(b, n):
    out = np.empty(n, 'i2')
    b.render(out, 1)
    return out


class KeyVoices(unittest.TestCase):
    def test_priority_releases_and_overlapping_envelopes(self):
        for style in ('poly', 'mono', 'legato'):
            b = instrument(key_voice=style)
            a, z = ('usb', 0), ('ble', 1)
            b.trigger(0, key=a)
            render(b, 20)
            first = b.voices[a][3]
            b.trigger(12, key=z)
            self.assertEqual(len(b.voices), 2 if style == 'poly' else 1)
            self.assertEqual(b.voices[z][1], 20 if style == 'legato' else 0)
            self.assertEqual(b.voices[z][3] is first, style == 'legato')
            render(b, 15)
            b.release_gate(z)
            self.assertEqual(list(b.voices), [a])
            self.assertEqual(b.voices[a][1], {'poly':35, 'mono':0, 'legato':50}[style])
            b.release_gate(a)
            self.assertFalse(b.voices or b.key_group.held)

    def test_releasing_a_one_shot_ends_legato_eligibility(self):
        b = instrument(key_voice='legato', mode='one-shot')
        b.trigger(0, key=('a', 1))
        render(b, 10)
        b.release_gate(('a', 1))
        b.trigger(12, key=('a', 2))
        self.assertEqual(b.voices['a', 2][1], 0.)

    def test_glide_is_continuous_across_partial_and_oversize_blocks(self):
        for count in (1, 7, 37, 512):
            b = instrument(block=count, key_voice='legato', glide=100)
            b.trigger(0, key=('midi', 60))
            render(b, 150)
            b.trigger(12, key=('midi', 72))
            x = np.arange(137)
            expected = 150 + np.where(x < 100, x + .005*x*x, 150 + 2*(x-100))
            np.testing.assert_allclose(render(b, 137), expected*5, atol=1)
            self.assertAlmostEqual(b.voices['midi',72][1], 150 + 150 + 2*37)
            b.release_gate(('midi', 72))
            render(b, 50)
            self.assertAlmostEqual(b.voices['midi',60][3].glide_speed, 1.5)
            b.trigger(-12, key=('midi', 48))
            self.assertAlmostEqual(b.voices['midi',48][3].glide_speed, 1.5)
            b.mute.add(0)
            self.assertFalse(render(b, 100).any())
            self.assertFalse(b.voices['midi',48][3].glide_left)

    def test_optional_key_loop_and_release_use_only_the_pinned_audio(self):
        b = instrument(block=13, mode='one-shot', key_loop=True, loop_start=50,
                       loop_end=57, trim_start=5, trim_end=75, release=5)
        b.trigger(0, key=('usb', 1))
        np.testing.assert_array_equal(render(b, 70), np.tile(np.arange(50,57)*5, 10))
        self.assertFalse(b.looping[0] or b.cycle)
        b.trim(0, 'trim_start', 10)
        np.testing.assert_array_equal(render(b, 9), (50+np.arange(9)%7)*5)
        b.release_gate(('usb', 1))
        out = render(b, 18)
        self.assertTrue(out[:5].all())
        self.assertFalse(out[5:].any() or b.voices)
        b.key_mode(False)
        b.trigger(0)
        self.assertFalse(render(b, 100)[65:].any())

    def test_glide_loop_crossfade_keeps_identical_phase(self):
        def play(size):
            b = instrument(block=size, key_voice='legato', glide=57,
                           loop_start=13, loop_end=41, crossfade=4, key_loop=True)
            b.trigger(0, key=('a',0))
            render(b, 23)
            b.trigger(7, key=('a',1))
            return render(b, 178)
        np.testing.assert_allclose(play(1), play(123), atol=1)

    def test_disconnect_sustain_and_panic_without_stale_hold(self):
        b = instrument(key_voice='legato', key_loop=True)
        b.pedal_action = 'Sustain'
        def send(src, note, velocity):
            b.midi(SimpleNamespace(type='note_on', channel=0, note=note, velocity=velocity), src)
        def pedal(raw):
            b.midi(SimpleNamespace(type='control_change', channel=0, control=b.mapping['pedal'], value=raw), 'A')
        send('A', 60, 127)
        pedal(127)
        send('B', 62, 127)
        send('A', 60, 0)
        b.disconnect('B')
        self.assertIn(('A',0,60), b.voices)
        pedal(0)
        self.assertFalse(b.key_group.held or b.voices)
        for stop in (lambda: b.disconnect('A'), b.stop, lambda: b.key_mode(False)):
            send('A', 60, 127)
            send('A', 64, 127)
            stop()
            self.assertFalse(b.key_group.held or b.voices)

    def test_presets_roundtrip_and_legacy_safe_pad_comment(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'keys.zip'
            b = instrument(key_voice='mono', glide=22, key_loop=True)
            storage.save(b, 1000, path)
            with ZipFile(path) as bank:
                meta = json.loads(bank.getinfo(storage.name(0)).comment.split(b':',1)[1])
                self.assertEqual(len(bank.namelist()), 16)
                self.assertNotIn('glide', meta['pads'][0])
            dest = Bank(4000, 64, 1000)
            storage.load(dest, 1000, path)
            self.assertEqual(dest.pads[0], b.pads[0])
            self.assertEqual(Pad().key_voice, 'poly')
            self.assertFalse(Pad().key_loop or Pad().glide)
        for bad in (dict(glide=-1), dict(glide=True), dict(glide=2001),
                    dict(key_voice='bad'), dict(key_loop=1)):
            with self.assertRaises(ValueError):
                Pad(**bad)

    def test_shared_context_knob_reset_and_custom_order(self):
        p = fixture()
        self.addCleanup(p.close)
        b = p.b
        c = Controls(b, p.gain)
        b.key_mode(True)
        self.assertEqual(grid_keys.strip_heading(b)[0], 'Key')
        self.assertNotIn('glide', grid_keys.control_items(b))
        b.strip_index = grid_keys.control_items(b).index('key_voice')
        grid_keys.set_strip_value(c, 127)
        self.assertEqual(b.pads[0].key_voice, 'legato')
        self.assertEqual(p.value('key_voice'), 'Legato')
        self.assertEqual(grid_keys.strip_key(b), 'key_voice')
        p.show_strip()
        p.poll()
        view = snapshot(p, time.monotonic())
        self.assertIn('[Lg]', compact(view, p.display)[0])
        grid_keys.move_strip(c, 1, 0)
        self.assertEqual(grid_keys.strip_key(b), 'glide')
        grid_keys.set_strip_value(c, 127)
        self.assertEqual(midi_pickup.target(b, 'glide')[1], 127)
        grid_keys.reset_strip(c)
        self.assertFalse(b.pads[0].glide)
        p.edit_knob('key_loop', 127)
        self.assertIn('crossfade', grid_keys.control_items(b))
        self.assertEqual(p.value('key_loop'), 'On')
        b.record_button.strip = True
        self.assertEqual(grid_keys.strip_items(b), grid_keys.RECORD_STRIP)
        b.record_button.strip = False
        b.strip_index = grid_keys.control_items(b).index('menu')
        b.key_mode(False)
        self.assertEqual(grid_keys.strip_key(b), 'menu')
        b.toggle_loop(0)
        self.assertEqual(grid_keys.strip_heading(b)[0], 'Loop')
        self.assertIn('free_loop', grid_keys.control_items(b))
        self.assertEqual(grid_keys.strip_key(b), 'menu')
        b.strip = ('pan', 'level', 'menu')
        self.assertEqual(grid_keys.control_items(b), b.strip)
        b.key_mode(True)
        items = grid_keys.control_items(b)
        self.assertEqual(items[:2], ('pan','level'))
        self.assertEqual(items[-1], 'menu')
        self.assertIn('chord_settings',items)
        self.assertNotIn('chord_enabled',items)
        self.assertEqual(grid_keys.strip_key(b), 'pan')
        b.key_mode(False)
        self.assertEqual(grid_keys.control_items(b), b.strip)

    def test_enable_loop_in_a_sounding_terminal_note_and_stop_on_next_tap(self):
        for mode in ('one-shot','gate','loop'):
            b = instrument(mode=mode, loop_start=50,loop_end=57,trim_end=75)
            c = Controls(b,None)
            c.press('1')
            render(b,25)
            grid_keys.adjust_strip(c,1,key='key_loop')
            out = render(b,700)
            np.testing.assert_array_equal(out[7:], np.tile(np.arange(50,57)*5,99))
            c.press('1')
            self.assertFalse(render(b,100).any() or b.voices or b.key_group.down)

    def test_enabling_loop_from_custom_strip_replays_only_physically_held_notes(self):
        b = instrument(mode='one-shot', loop_start=50, loop_end=57, trim_end=75)
        b.strip = ('loop', 'menu')
        c = Controls(b, None)
        first, second = ('pad:usb', 'Key Z'), ('pad:usb', 'Key X')
        b.trigger(0, key=first)
        b.trigger(3, key=second)
        b.release_gate(second)
        render(b, 100)
        self.assertFalse(b.voices)
        hits = b.trigger_count
        grid_keys.move_strip(c, 0, -1)
        self.assertEqual(set(b.voices), {first})
        self.assertEqual(b.trigger_count, hits)
        np.testing.assert_array_equal(render(b, 35), np.tile(np.arange(50, 57)*5, 5))
        grid_keys.move_strip(c, 0, 1)
        self.assertFalse(render(b, 20).any())
        grid_keys.move_strip(c, 0, -1)
        self.assertEqual(set(b.voices), {first})
        b.release_gate(first)
        self.assertFalse(b.voices or b.looping[0])
        self.assertFalse(render(b, 20).any())

    def test_keyboard_latched_held_loop_and_settings_change(self):
        b = instrument(mode='one-shot', key_loop=True)
        c = Controls(b, None)
        c.press('1')
        render(b, 4050)
        self.assertTrue(b.voices)
        c.press('1')
        self.assertFalse(b.voices)
        c.press('1')
        edit(b, 0, 'settings', {'key_loop':False})
        self.assertFalse(b.voices)
