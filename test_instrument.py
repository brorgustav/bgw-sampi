"""Offline Instrument mode tests. No physical devices or personal samples."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np

import audio_settings
import calculator
import instrument as command
from instrument_engine import Engine
import instrument_sets as sets
from instrument_ui import Keyboards, Player, Programs
import preferences
import sampi_quit


def write_wav(path, data, rate=48000, width=2):
    samples = np.asarray(data, dtype='<i2')
    raw = samples.tobytes()
    if width == 1:
        raw = ((samples.astype('i') >> 8) + 128).astype('B').tobytes()
    elif width > 2:
        high = np.zeros((samples.size, width), 'B')
        high[:, -2:] = samples.view('B').reshape(-1, 2)
        raw = high.tobytes()
    with wave.open(str(path), 'wb') as wav:
        wav.setparams((1 if samples.ndim == 1 else samples.shape[1], width, rate, 0, 'NONE', ''))
        wav.writeframes(raw)


def cc(engine, number, value, ch=0, source='keyboard'):
    engine.midi(SimpleNamespace(type='control_change', channel=ch, control=number, value=value), source)


def render(engine, n=None):
    out = np.empty((n or engine.block, engine.outputs), np.int16)
    engine.render(out)
    return out


class Files(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(audio_settings, 'ROOT', self.temp/'prefs'))
        self.library = self.temp/'instruments'
        self.folder = self.library/'Piano'
        self.folder.mkdir(parents=True)
        self.packed = self.library/'Portable.sampiinst'

    def prepare(self, data=None, rate=48000):
        if data is None:
            data = np.full(48000, 12000, np.int16)
        write_wav(self.folder/'C4.wav', data, rate)
        s = sets.load(self.folder)
        s.preload()
        return s


class Mapping(Files):
    def test_scientific_sharps_flats_numeric_and_alternate_octave(self):
        self.assertEqual(sets.note_number('C-1'), 0)
        self.assertEqual(sets.note_number('G9'), 127)
        for name in ('C#4', 'Db4', 'piano_C#4', '61'):
            self.assertEqual(sets.inferred(name), (61, 127))
        self.assertEqual(sets.inferred('Piano_C3-V102', 3), (60, 102))
        self.assertEqual(sets.inferred('60_102', 3), (60, 102))
        self.assertEqual(sets.inferred('002_A#2'), (46, 127))
        self.assertEqual(sets.inferred('C4v80'), (60, 80))
        self.assertIsNone(sets.inferred('room noise'))
        with self.assertRaises(ValueError):
            sets.note_number('A9')

    def test_samplerbox_velocity_levels_and_nearest_root(self):
        (self.folder/'definition.txt').write_text(
            '%%velmode=accurate\n%%voice:1=Piano\n# Note names include sharps\n' +
            ''.join(f'GrandPiano_%notenamev{v}.wav,%velocity={i},%velolevs=4\n'
                    for i, v in enumerate((3, 7, 11, 16), 1)))
        for key in ('C4', 'F#4'):
            for v in (3, 7, 11, 16):
                write_wav(self.folder/f'GrandPiano_{key}v{v}.WAV', [v]*80)
        write_wav(self.folder/'Noise.wav', [100]*72)
        s = sets.load(self.folder)
        self.assertEqual(len(s.regions), 8)
        self.assertEqual(s.warnings, ('1 unmapped WAVs skipped',))
        self.assertEqual([s.choose(60, v).velocity for v in (1, 32, 33, 64, 65, 95, 96, 127)],
                         [32, 32, 64, 64, 95, 95, 127, 127])
        self.assertEqual([s.choose(n, 50).root for n in (1, 63, 64, 126)], [60, 60, 66, 66])
        self.assertEqual(s.choose(66, 80).path.name, 'GrandPiano_F#4v11.WAV')

    def test_box_numeric_mapping_sample_dynamics_and_gain(self):
        (self.folder/'definition.txt').write_text(
            '%%velmode=sample\n%%mode=keyb\n%%gain=1.8\nkeys_%midinote-v%velocity.wav\n')
        write_wav(self.folder/'keys_48-v127.wav', [10000]*10000)
        s = sets.load(self.folder)
        s.preload()
        engine = Engine(s, 48000, 256, 1)
        engine.note('a', 0, 48, 1)
        self.assertEqual(render(engine)[200, 0], 9000)

    def test_ambiguous_malformed_or_unsupported_inputs_fail_clearly(self):
        with self.assertRaisesRegex(ValueError, 'No mapped WAVs'):
            sets.load(self.folder)
        self.prepare()
        write_wav(self.folder/'60.wav', [4, 5])
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            sets.load(self.folder)
        definition = self.folder/'definition.txt'
        definition.write_text('%%mode=loop\n')
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            sets.load(self.folder)
        definition.write_text('%%gain=nan\n%notename.wav')
        with self.assertRaisesRegex(ValueError, 'gain'):
            sets.load(self.folder)
        definition.write_text('%notename.wav\n')
        (self.folder/'C4.wav').write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError, 'PCM WAV'):
            sets.load(self.folder)

    def test_all_pcm_widths_pack_lossless_at_engine_precision(self):
        original = np.arange(-24576, 24576, dtype='<i2').reshape(-1, 2)
        for width in range(1, 5):
            write_wav(self.folder/f'{59+width}.wav', original, 44100, width)
        sets.pack(sets.load(self.folder), self.packed)
        packed = sets.load(self.packed)
        packed.preload()
        self.assertEqual(packed.head_bytes, sum(x.nbytes for x in packed.attacks.values()))
        for r in packed.regions:
            expected = (original >> 8) << 8 if r.root == 60 else original
            np.testing.assert_array_equal(packed.attacks[r], expected[:r.head+1])
            joined = np.concatenate([r.page(i)[:-1] for i in range(3)])
            np.testing.assert_array_equal(joined, expected)
        with self.assertRaises(FileExistsError):
            sets.pack(sets.load(self.folder), self.packed)

    def test_catalogue_excludes_unrelated_folders_and_uses_numeric_order(self):
        sets.pack(self.prepare(), self.packed)
        for folder in ('10 Keys', '2 Keys', '.hidden'):
            path = self.library/folder
            path.mkdir()
            write_wav(path/'60.WAV', [1]*32)
        (self.library/'Other files').mkdir()
        (self.library/'bank.zip').write_bytes(b'unrelated')
        self.assertEqual([p.name for p in sets.catalogue(self.library)],
                         ['2 Keys', '10 Keys', 'Piano', 'Portable.sampiinst'])

    def test_packed_file_validated_before_audio(self):
        sets.pack(self.prepare(), self.packed)
        ok = self.packed.read_bytes()
        for bad in (b'', sets.MAGIC, ok[:-1], ok+b'!', ok[:len(sets.MAGIC)]+b'\xff'*4):
            self.packed.write_bytes(bad)
            with self.assertRaises(ValueError):
                sets.load(self.packed)

    def test_large_virtual_library_uses_bounded_attacks(self):
        regions = [sets.Region(n, v, 48000, 2, 480000, self.folder/'sound.wav')
                   for n in range(85) for v in range(10, 110, 10)]
        s = sets.Instrument(self.folder, regions)
        self.assertLessEqual(s.head_bytes, 32*1024**2)
        self.assertEqual(len(s.regions), 850)
        self.assertGreaterEqual(s.regions[0].head, 4800)


class Playing(Files):
    def test_pcm_streaming_matches_original_across_pages(self):
        original = np.random.default_rng(42).integers(-16000, 16000, (60000, 2), dtype=np.int16)
        sets.pack(self.prepare(original), self.packed)
        for source in (self.folder, self.packed):
            s = sets.load(source)
            s.preload()
            e = Engine(s, 48000, 333, 2)
            e.note('a', 0, 60, 127)
            output = []
            for _ in range(190):
                with patch.object(sets.Region, 'read', side_effect=AssertionError('audio thread read')):
                    output.append(render(e))
                e.tails.fill()
            audio = np.concatenate(output)
            np.testing.assert_array_equal(audio[200:59800], (original[200:59800]*.5).astype('h'))
            self.assertFalse(audio[60000:].any())
            self.assertEqual((e.misses, len(e.voices), len(e.tails.pages)), (0, 0, 0))

    def test_pitch_rate_bend_transpose_and_channel_filter(self):
        e = Engine(self.prepare(rate=44100), 48000, 512, 2, channel=2, transpose=2, bend=12)
        event = SimpleNamespace(type='note_on', channel=0, note=70, velocity=112)
        e.midi(event, 'midi')
        self.assertFalse(render(e).any())
        event.channel = 1
        e.midi(event, 'midi')
        render(e)
        self.assertAlmostEqual(e.voices[0].position, 512*2*44100/48000)
        e.midi(SimpleNamespace(type='pitchwheel', pitch=-8192, channel=1), 'midi')
        render(e)
        self.assertAlmostEqual(e.voices[0].position, 512*3*44100/48000)
        event.velocity = 0
        e.midi(event, 'midi')
        render(e, 5120)
        self.assertFalse(e.voices)

    def test_velocity_pedal_retrigger_disconnect_and_panic(self):
        e = Engine(self.prepare(), 48000, 256, 2, release=8)
        e.note('keyboard', 0, 60, 50)
        quiet = render(e)[200, 0]
        cc(e, 64, 127)
        e.note('keyboard', 0, 60, 0)
        render(e, 512)
        self.assertFalse(e.voices[0].held)
        self.assertFalse(e.voices[0].release)
        e.note('keyboard', 0, 60, 127)
        loud = render(e)[200, 0]
        self.assertGreater(loud, 2*quiet)
        self.assertEqual(len(e.voices), 1)
        e.note('other', 0, 60, 127)
        e.note('keyboard', 0, 60, 0)
        cc(e, 64, 0)
        render(e, 512)
        self.assertEqual([v.key for v in e.voices], [('other', 0, 60)])
        e.disconnect('other')
        render(e)
        self.assertFalse(e.voices)
        e.note('other', 0, 60, 100)
        e.panic()
        self.assertFalse(render(e).any())

    def test_lost_tail_drops_only_affected_voice_and_counts_it(self):
        e = Engine(self.prepare(), 48000, 256, 1)
        e.note('keyboard', 0, 60, 120)
        render(e, 7500)
        e.note('keyboard', 1, 62, 70)
        block = render(e, 700)
        self.assertEqual(e.misses, 1)
        self.assertTrue(block[-1, 0])
        self.assertEqual([v.key for v in e.voices], [('keyboard', 1, 62)])

    def test_audio_reconnection_does_not_replay_stale_notes(self):
        e = Engine(self.prepare(), 48000, 256, 1)
        e.note('port', 0, 60, 127)
        render(e)
        e.output_available(False)
        e.note('port', 0, 61, 100)
        e.output_available(True)
        self.assertFalse(render(e).any())
        e.note('port', 0, 64, 100)
        self.assertTrue(render(e).any())

    def test_sustain_and_all_notes_off_are_channel_local(self):
        e = Engine(self.prepare(), 48000, 256, 1, release=1)
        e.note('keyboard', 0, 63, 127)
        e.note('keyboard', 1, 63, 127)
        cc(e, 64, 127)
        cc(e, 123, 0)
        render(e)
        self.assertEqual([v.key for v in e.voices], [('keyboard', 1, 63)])
        cc(e, 120, 0, 1)
        self.assertFalse(render(e).any())

    def test_polyphony_and_downmix_do_not_wrap(self):
        e = Engine(self.prepare(np.full((48000, 2), 32000, np.int16)), 48000, 256, 1, voices=6)
        for n in range(52, 64):
            e.note('keyboard', 0, n, 127)
        self.assertEqual(render(e)[-1, 0], 32767)
        self.assertEqual((len(e.voices), e.stolen, e.limited), (6, 6, 1))
        cc(e, 7, 0)
        self.assertFalse(render(e).any())
        cc(e, 121, 0)
        self.assertTrue(render(e).any())

    def test_switch_during_performance_keeps_earlier_audio_until_ready(self):
        first = self.prepare()
        dest = self.library/'Strings'
        dest.mkdir()
        write_wav(dest/'60.wav', [-7000]*48000)
        e = Engine(first, 48000, 512, 1)
        programs = Programs(e, [self.folder, dest, self.temp/'broken'], 0)
        self.addCleanup(programs.close)
        e.note('port', 0, 60, 100)
        render(e)
        e.midi(SimpleNamespace(type='program_change', channel=0, program=1), 'port')
        programs.poll()
        if programs.task:
            programs.task.result(2)
        if not e.changes:
            self.assertGreater(render(e)[200, 0], 0)
        programs.poll()
        e.note('port', 0, 60, 100)
        self.assertLess(render(e)[200, 0], 0)
        programs.poll()
        self.assertFalse(first.attacks)
        programs.select(2)
        for _ in range(100):
            programs.poll()
            if programs.task is None:
                break
            time.sleep(.005)
        self.assertEqual(programs.index, 1)
        self.assertTrue(programs.message)
        e.note('port', 0, 60, 100)
        self.assertLess(render(e)[200, 0], 0)



class FakeAudio:
    class PortAudioError(Exception):
        pass

    def __init__(self):
        self.default = SimpleNamespace(device=[-1, 0])
        self.devices = [dict(name='USB DAC', max_output_channels=2, hostapi=0)]
        self.opened = []

    def query_devices(self, index=None, kind=None):
        return self.devices if index is None and not kind else self.devices[index or 0]

    def check_output_settings(self, device, channels, dtype, samplerate):
        if channels > self.devices[device or 0]['max_output_channels']:
            raise ValueError('mono only')

    def RawOutputStream(self, **options):
        class Output:
            device = options['device'] or 0
            active = True

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()

            def close(self):
                self.active = False
        self.opened.append(options)
        return Output()


class Integration(Files):
    def make_player(self):
        from warning_monitor import WarningMonitor
        engine = Engine(self.prepare(), 48000, 256, 2)
        audio = SimpleNamespace(monitor=WarningMonitor(48000, 256), streams={'output': 1},
                                poll=lambda: None)
        player = Player(engine, audio, [self.folder, self.packed], 0, preferences.defaults())
        self.addCleanup(player.close)
        return player

    def test_device_specific_keys_and_true_release_across_octaves(self):
        p = self.make_player()
        keys = Keyboards(p, p.saved)
        board = dict(keys={'ISO key': 'Play slot 1', 'Key Z': 'Play slot 2',
                           'Key E': 'Navigate Up', 'Key W': 'Stop all'})
        keys.dispatch('1', board, 'usb')
        keys.dispatch('Key S', board, 'usb')
        render(p.engine)
        self.assertFalse(p.engine.voices)  # No inherited keypad or piano defaults.
        keys.dispatch('Key Z', board, 'usb')
        keys.dispatch('Key E', board, 'usb')
        keys.dispatch('ISO key', board, 'usb')
        render(p.engine)
        self.assertEqual([v.key[2] for v in p.engine.voices], [61, 72])
        p.engine.tails.fill()
        keys.dispatch(calculator.KeyUp('Key Z'), board, 'usb')
        render(p.engine, 5000)
        self.assertEqual([v.key[2] for v in p.engine.voices], [72])
        keys.disconnect('usb')
        render(p.engine)
        self.assertFalse(p.engine.voices)
        self.assertFalse(keys.held)

    def test_terminal_tap_expires_and_rapid_panic(self):
        p = self.make_player()
        p.key('z', 1)
        p.key('s', 1.25)
        render(p.engine)
        self.assertEqual(len(p.engine.voices), 2)
        p.release_previews(1.71)
        render(p.engine, 5120)
        self.assertEqual([v.key[2] for v in p.engine.voices], [61])
        p.key(' ', 1.8)
        self.assertFalse(render(p.engine).any())
        self.assertTrue(p.key('q', 2))
        self.assertFalse(p.preview)

    def test_program_selection_skips_stale_loads(self):
        p = self.make_player()
        sets.pack(p.engine.instrument, self.packed)
        ready = threading.Event()
        finish = threading.Event()

        def paused(path, cancelled, middle):
            ready.set()
            finish.wait(2)
            return sets.load(path)

        with patch('instrument_ui.load', side_effect=paused):
            p.programs.select(1)
            task = p.programs.task
            self.assertTrue(ready.wait(1))
            p.programs.select(0)
            finish.set()
            self.assertIsNone(task.result(2))
        p.programs.poll()
        render(p.engine)
        self.assertEqual(p.engine.instrument.path, self.folder)

    def test_saved_project_preferences_are_untouched(self):
        p = self.make_player()
        audio_settings.save('last-bank', 'Keep.zip')
        p.saved['project'] = 'Other.zip'
        with redirect_stdout(io.StringIO()), patch('time.sleep'):
            stop = iter((False, True))
            p.run(True, lambda: next(stop))
        p.close()
        self.assertEqual(audio_settings.read('last-bank', ''), 'Keep.zip')
        self.assertEqual(audio_settings.read('last-instrument', ''), str(self.folder))
        self.assertFalse((audio_settings.ROOT/'defaults.json').exists())
        self.assertEqual(p.screen(p.status()).menu[2], 0)

    def test_audio_opens_only_saved_output_and_restores_on_reconnect(self):
        sd = FakeAudio()
        args = command.arguments([])
        sd.devices.append(dict(name='Pirate DAC', max_output_channels=2, hostapi=0))
        audio_settings.save('audio', 'pirate-dac')
        audio_settings.save('output', 'USB DAC')
        with ExitStack() as stack:
            stack.enter_context(patch('pirate_speaker.configured', return_value=None))
            engine, streams = command.start_output(stack, sd, args, preferences.defaults(), self.prepare())
            output, = sd.opened
            self.assertEqual(output['device'], 0)
            self.assertEqual(set(streams.specs), {'output'})
            data = bytearray(output['blocksize']*output['channels']*2)
            engine.note('port', 0, 60, 100)
            output['callback'](data, output['blocksize'], None, None)
            self.assertTrue(any(data))
            sd.devices.reverse()
            streams.streams['output'][1].active = False
            streams.poll(allow_refresh=False)
            streams.pending['output'].result(2)
            streams.poll(allow_refresh=False)
            self.assertEqual(sd.opened[-1]['device'], 1)
            self.assertFalse(streams.monitor.reconnecting)
        self.assertFalse(engine.tails.thread.is_alive())

    def test_late_mono_device_is_negotiated_before_rendering(self):
        sd = FakeAudio()
        sd.default.device[1] = -1
        sd.devices = []
        args = command.arguments(['--out-channels', 'auto'])
        with ExitStack() as stack:
            stack.enter_context(patch('pirate_speaker.configured', return_value=None))
            stack.enter_context(redirect_stderr(io.StringIO()))
            engine, streams = command.start_output(stack, sd, args, preferences.defaults(), self.prepare())
            self.assertFalse(sd.opened)
            sd.devices.append(dict(name='USB mono', max_output_channels=1, hostapi=0))
            sd.default.device[1] = 0
            streams.poll(allow_refresh=False)
            streams.pending['output'].result(2)
            streams.poll(allow_refresh=False)
            self.assertEqual(engine.outputs, 1)
            self.assertEqual(sd.opened[0]['channels'], 1)
            engine.note('port', 0, 60, 100)
            self.assertTrue(render(engine).any())

    def test_routes_follow_saved_input_and_allow_overrides(self):
        saved = preferences.defaults()
        self.assertEqual(command.midi_route(command.arguments([]), saved), (None, 'all', None, None))
        saved.update(route='usb', usb_filter='Akai')
        self.assertEqual(command.midi_route(command.arguments([]), saved)[-1], 'Akai')
        self.assertEqual(command.midi_route(command.arguments(['--ble', 'Keys']), saved), ('Keys', None, None, None))
        saved.update(route='ble', ble='Keys', bluetooth_enabled=False)
        self.assertIsNone(command.midi_route(command.arguments([]), saved))
        self.assertIsNone(command.midi_route(command.arguments(['--no-midi']), saved))

    def test_list_pack_and_check_leave_live_session_alone(self):
        self.prepare()
        with patch('sampi_quit.replace_session') as replace, redirect_stdout(io.StringIO()), \
                redirect_stderr(io.StringIO()), patch('instrument.live') as live:
            args = ['--library', str(self.library)]
            self.assertEqual(command.main(args+['--list']), 0)
            self.assertEqual(command.main(args+['Piano', '--pack', str(self.packed)]), 0)
            self.assertEqual(command.main(args+['2', '--check']), 0)
            self.assertEqual(command.main(args+['Missing']), 1)
            self.assertEqual(command.main(args+['Piano', '--pack', str(self.packed)]), 1)
            live.assert_not_called()
            replace.assert_not_called()
            self.assertFalse(audio_settings.ROOT.exists())

    def test_only_live_instrument_processes_own_audio(self):
        for args in (['instrument.py'], ['sampler.py', '--instrument']):
            def match(*extra):
                return sampi_quit.identify(['python3', *args, *extra], sampi_quit.ROOT)
            self.assertEqual(match('Strings', '--headless')[0], args[0])
            self.assertIsNone(match('Strings', '--check'))
            self.assertIsNone(match('--list'))
            self.assertIsNone(match('Strings', '--pack=Keys.sampiinst'))



    def test_bad_program_can_be_passed_without_interrupting_audio(self):
        p = self.make_player()
        sets.pack(p.engine.instrument, self.packed)
        invalid = self.temp/'broken.sampiinst'
        invalid.write_bytes(b'wrong format')
        p.programs.paths.insert(1, invalid)
        p.navigate('Right')
        for _ in range(100):
            p.programs.poll()
            if not p.programs.task:
                break
            time.sleep(.005)
        self.assertEqual(p.programs.cursor, 1)
        self.assertEqual(p.programs.index, 0)
        p.navigate('Right')
        p.programs.task.result(2)
        p.programs.poll()
        render(p.engine)
        self.assertEqual(p.engine.instrument.path, self.packed)

    def test_real_host_receives_note_release_and_closed_port(self):
        from ble_midi import Inputs
        p = self.make_player()
        host = Inputs(None, p.engine, None, 'all')
        host.ports['port'] = SimpleNamespace(name='USB Keys', close=lambda: None)
        host.receive(SimpleNamespace(type='note_on', channel=0, note=60, velocity=100), 'port')
        self.assertTrue(render(p.engine).any())
        host.receive(SimpleNamespace(type='note_off', channel=0, note=60), 'port')
        render(p.engine, 5120)
        self.assertFalse(p.engine.voices)
        host.receive(SimpleNamespace(type='note_on', channel=0, note=60, velocity=111), 'port')
        render(p.engine)
        host.close('port')
        render(p.engine)
        self.assertFalse(p.engine.voices)

    def test_packed_set_matches_fractional_pcm_reference(self):
        raw = np.random.default_rng(128).integers(-24000,24000,(50000,2),dtype=np.int16)
        preset = self.prepare(raw,44100)
        sets.pack(preset,self.packed)
        piano = sets.load(self.packed)
        piano.preload()
        engine = Engine(piano,48000,512,2)
        engine.note('port',0,62,127)
        output=[]
        for _ in range(98):
            output.append(render(engine))
            engine.tails.fill()
        actual=np.concatenate(output)
        step=(44100/48000)*2**(2/12)
        x=np.arange(len(actual))*step
        reference=np.column_stack([np.interp(x,np.arange(len(raw)),ch) for ch in raw.T])
        inside=(x>200)&(x<len(raw)-200)
        np.testing.assert_allclose(actual[inside],.5*reference[inside],atol=1.01,rtol=0.)
        self.assertEqual(engine.misses,0)
        self.assertFalse(engine.voices)
