"""Linux USB fixtures. Never touch a real sound card, mixer or privileged command."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import usb_audio_reset as usb


class UsbReset(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for key in ('ALSA', 'USB'):
            p = patch.object(usb, key, root/key)
            p.start()
            self.addCleanup(p.stop)
        self.add_card()
        self.card, = usb.cards()
        self.proc = usb.ALSA/'card1'
        self.port = usb.USB/'1-1.2'
        p = patch.object(usb.subprocess, 'run', side_effect=AssertionError('unexpected command'))
        self.runner = p.start()
        self.addCleanup(p.stop)
        p = patch.object(usb.shutil, 'which', return_value='/usr/bin/usbreset')
        self.tool = p.start()
        self.addCleanup(p.stop)

    def add_card(self, index=1, port='1-1.2', device=5, pcms=('pcm0p', 'pcm0c')):
        base = usb.ALSA/f'card{index}'
        base.mkdir(parents=True)
        for pcm in pcms:
            f = base/pcm/'sub0/status'
            f.parent.mkdir(parents=True)
            f.write_text('closed\n')
        (base/'id').write_text('Audio\n')
        (base/'usbbus').write_text(f'001/{device:03}\n')
        (base/'usbid').write_text('0bda:4ba6\n')
        folder = usb.USB/port
        folder.mkdir(parents=True)
        info = dict(busnum=1, devnum=device, idVendor='0bda', idProduct='4ba6',
                    product='Realtek USB2.0 Audio', serial=f'card{index}')
        for name, value in info.items():
            (folder/name).write_text(str(value)+'\n')

    def test_idle_duplex_card_only_and_list_has_no_side_effects(self):
        (usb.ALSA/'card0/pcm0p').mkdir(parents=True)  # I2S
        (usb.ALSA/'card2/pcm0p').mkdir(parents=True)  # HDMI
        (usb.USB/'1-1').mkdir()  # hub
        self.add_card(3, '1-1.3', 6, ('pcm1c',))
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(0, usb.main(['--list']))
        self.assertIn('Card 1  Port 1-1.2  In/Out  Idle', out.getvalue())
        self.assertIn('Card 3  Port 1-1.3  In  Idle', out.getvalue())
        self.assertEqual(2, out.getvalue().count('Realtek'))
        self.assertNotIn('card1', out.getvalue())  # serial is private
        self.runner.assert_not_called()
        self.tool.assert_not_called()

    def test_mismatch_and_no_card(self):
        (self.port/'idProduct').write_text('1234')
        with redirect_stdout(StringIO()) as out, patch('builtins.input', side_effect=['r', '']):
            self.assertEqual(0, usb.main([]))
        self.assertIn(usb.NO_CARDS, out.getvalue())
        self.assertEqual([], usb.cards())
        self.runner.assert_not_called()

    def test_picker_confirm_second_identical_card_or_cancel(self):
        self.add_card(3, '1-1.3', 6)
        with patch.object(usb, 'confirmed', return_value=0) as reset, redirect_stdout(StringIO()):
            with patch('builtins.input', side_effect=['2', '']):
                self.assertEqual(0, usb.main([]))
            reset.assert_not_called()
            with patch('builtins.input', side_effect=['bad', '0', 'r', '2', 'Y']):
                self.assertEqual(0, usb.main([]))
            reset.assert_called_once_with(usb.cards()[1])

    def test_capture_busy_even_if_playback_closed(self):
        status = self.proc/'pcm0c/sub0/status'
        status.write_text('state: RUNNING\nowner_pid : 5164')
        with patch.object(usb, 'Path', return_value=Path('/no-such-process')):
            with self.assertRaisesRegex(RuntimeError, 'Card in use'):
                usb.reset(self.card)
        status.unlink()
        with self.assertRaisesRegex(RuntimeError, 'Cannot check'):
            usb.reset(self.card)
        self.runner.assert_not_called()

    def test_own_stream_only_allowed_during_menu(self):
        (self.proc/'pcm0p/sub0/status').write_text('state: RUNNING\nowner_pid : 5164')
        with patch.object(usb, 'Path', return_value=usb.ALSA):
            (usb.ALSA/'5164').mkdir()
            usb.verify(self.card, running=True)
            with self.assertRaisesRegex(RuntimeError, 'Card in use'):
                usb.reset(self.card)
        self.runner.assert_not_called()

    def test_no_reset_of_usb_device_shared_by_multiple_cards(self):
        (usb.ALSA/'card2').symlink_to(self.proc)
        with self.assertRaisesRegex(RuntimeError, 'share'):
            usb.reset(self.card)
        self.runner.assert_not_called()

    @patch('usb_audio_reset.os.geteuid', return_value=1000)
    def test_unattended_reset_never_requests_sudo_credentials(self, _):
        self.runner.side_effect = [subprocess.CompletedProcess([], 0, b'', b''),
                                   subprocess.CompletedProcess([], 1, b'', b'a password is required')]
        result = usb.unattended(self.card)
        self.assertIn('USB reset failed', result)
        self.assertIn('sudo', result)
        self.assertEqual([call.args[0] for call in self.runner.call_args_list], [
            ['amixer', '-c', '1', 'contents'], ['sudo', '-n', '/usr/bin/usbreset', self.card.address]])

    def test_external_service_owner_applies_only_to_the_live_selection(self):
        (self.proc/'pcm0p/sub0/status').write_text('state: RUNNING\nowner_pid : 5164')
        tasks = self.proc/'threads'
        (tasks/'5164').mkdir(parents=True)
        with patch.object(usb, 'Path', side_effect=lambda p: tasks if p == '/proc/42/task' else self.port):
            usb.verify(self.card, running=True, owner_pid=42)
            with self.assertRaisesRegex(RuntimeError,'Card in use'):
                usb.verify(self.card, running=True, owner_pid=77)
            self.assertIn('Card in use',usb.unattended(self.card))
        self.runner.assert_not_called()

    def test_missing_utility(self):
        self.tool.return_value = None
        with self.assertRaisesRegex(RuntimeError, 'usbutils'):
            usb.reset(self.card)
        self.runner.assert_not_called()

    @patch('usb_audio_reset.os.geteuid', return_value=1000)
    def test_recheck_after_password_prompt(self, _):
        def change_device(args, **kw):
            self.assertEqual(['sudo', '-v'], args)
            (self.port/'serial').write_text('another')
        self.runner.side_effect = change_device
        with self.assertRaisesRegex(RuntimeError, 'changed'):
            usb.reset(self.card)
        self.assertEqual(1, self.runner.call_count)

    @patch('usb_audio_reset.os.geteuid', return_value=0)
    def test_zero_exit_with_failed_ioctl_is_failure(self, _):
        self.runner.side_effect = [
            subprocess.CompletedProcess([], 0, b'', b''),
            subprocess.CompletedProcess([], 0, b'Resetting ... failed [busy]\n', b'')]
        with self.assertRaisesRegex(RuntimeError, 'failed'):
            usb.reset(self.card)
        self.assertEqual(2, self.runner.call_count)

    @patch('usb_audio_reset.os.geteuid', return_value=1000)
    @patch('usb_audio_reset.time.sleep')
    def test_targeted_reset_renumber_volume_balance_mute_and_silence(self, *_):
        self.add_card(2, '1-1.3', 6)
        values = ['111,89', 'off']
        writes = []
        def execute(args, **kw):
            output = ''
            if args[:2] == ['sudo', '-v']:
                self.assertTrue(kw['check'])
            elif args[0] == 'amixer' and args[-1] == 'contents':
                self.assertEqual(args[2], '1' if self.proc.exists() else '3')
                output = f"""numid=7,iface=MIXER,name='Headphone Playback Switch'
  ; type=BOOLEAN,access=rw------,values=1
  : values={values[1]}
numid=3,iface=MIXER,name='Headphone Playback Volume'
  ; type=INTEGER,access=rw---R--,values=2,min=0,max=174,step=0
  : values={values[0]}
numid=1,iface=MIXER,name='Mic Playback Switch'
  ; type=BOOLEAN,access=rw------,values=1
  : values={'off' if self.proc.exists() else 'on'}
"""
            elif args == ['sudo', '-n', '/usr/bin/usbreset', '001/005']:
                values[:] = ['150,150', 'on']
                self.proc.rename(usb.ALSA/'card3')
                (usb.ALSA/'card3/usbbus').write_text('001/009')
                (self.port/'devnum').write_text('9')
                output = 'Resetting Realtek ... ok\n'
            elif args[:5] == ['amixer', '-q', '-c', '3', 'cset']:
                writes.append(args[-2:])
                values[{'numid=3': 0, 'numid=7': 1}[args[-2]]] = args[-1]
            elif args[0] == 'aplay':
                self.assertIn('plughw:3,0', args)
                self.assertEqual(set(kw['input']), {0})
            else:
                self.fail(args)
            return subprocess.CompletedProcess(args, 0, output.encode(), b'')
        self.runner.side_effect = execute
        self.assertIn('Silent playback test passed', usb.reset(self.card))
        self.assertEqual([['numid=3', '111,89'], ['numid=7', 'off']], writes)

    @patch('usb_audio_reset.os.geteuid', return_value=0)
    @patch('usb_audio_reset.time.sleep')
    def test_input_only_never_opens_audio(self, *_):
        self.add_card(2, '1-1.3', 6, ('pcm0c',))
        self.runner.side_effect = [subprocess.CompletedProcess([], 0, b'Resetting USB ... ok\n', b'')]
        self.assertIn('Capture device detected', usb.reset(usb.cards()[1]))
        self.assertEqual(['/usr/bin/usbreset', '001/006'], self.runner.call_args.args[0])

    @patch('usb_audio_reset.time.sleep')
    @patch('usb_audio_reset.time.monotonic', side_effect=[1, 2, 8])
    def test_reconnect_does_not_follow_identical_card_elsewhere(self, *_):
        self.add_card(2, '1-1.3', 6)
        (self.port/'serial').write_text('replacement')
        with self.assertRaisesRegex(RuntimeError, 'did not return'):
            usb.returned(self.card)

    @patch('usb_audio_reset.reset', side_effect=RuntimeError('Card busy'))
    @patch('usb_audio_reset.sys.stdin.isatty', return_value=True)
    def test_failure_does_not_block_relaunch(self, *_):
        with patch('builtins.input', side_effect=EOFError), redirect_stderr(StringIO()) as out:
            self.assertEqual(1, usb.confirmed(self.card, restart=True))
        self.assertIn('Card busy', out.getvalue())
