import curses
from unittest import TestCase
from unittest.mock import MagicMock, patch

import install_dialog
import pi_setup
import preferences
import sampi_config


class Wizard(TestCase):
    def setUp(self):
        self.win = MagicMock()
        self.win.getmaxyx.return_value = (24, 80)
        self.values = pi_setup.options(preferences.defaults(), pi_setup.parse([]))

    def run_keys(self, keys, plan=False):
        self.win.getch.side_effect = keys
        with patch('curses.curs_set'):
            return install_dialog.run_dialog(self.win, self.values, pi_setup.STEPS, pi_setup.FIELDS,
                                             pi_setup.HELP, pi_setup.validate, plan)

    def test_select_buttons_and_review(self):
        self.assertTrue(self.run_keys([9, 10]*2 + [32, curses.KEY_DOWN, curses.KEY_DOWN, 32] + [9, 10]*4))
        self.assertTrue(self.values['button_matrix'])
        self.assertTrue(self.values['rgb'])
        self.assertFalse(self.values['lcd'])

    def test_review_and_finish_with_four_arrows(self):
        # Up wraps to the last row, then Down reaches Next and finally Finish.
        self.assertTrue(self.run_keys([ord('+'), ord('-'), curses.KEY_RIGHT] * (len(pi_setup.STEPS) + 1), plan=True))
        self.assertFalse(self.run_keys([curses.KEY_LEFT]))

    def test_back_cancel_and_gpio(self):
        self.assertFalse(self.run_keys([9,10]*2 + [curses.KEY_UP, 10, *map(ord, '17,27'), 10, 27, ord('q')]))
        self.assertEqual(self.values['gpio'], '17,27')

    def test_default_interactive_preview(self):
        with patch('pi_setup.install') as install, patch('pi_setup.wizard', return_value=True) as dialog, \
                patch('sys.stdin.isatty', return_value=True), patch('pi_setup.summary'), \
                patch('preferences.read_all', return_value=preferences.defaults()), patch.dict('os.environ', {'SAMPI_UPDATE':''}):
            pi_setup.main(['--wizard', '--plan'])
            dialog.assert_called_once_with(self.values, True)
            install.assert_not_called()
            pi_setup.main([])
            install.assert_called_once()


class Support(TestCase):
    def setUp(self):
        self.win = MagicMock()
        self.original = preferences.defaults()
        self.values = dict(self.original, button_matrix=True)
        for key in ('def_prog_mode', 'endwin', 'reset_prog_mode'):
            obj = patch('curses.'+key)
            obj.start()
            self.addCleanup(obj.stop)
        config = self.enterContext(patch('speaker_boot.CONFIG'))
        config.is_file.return_value = True
        config.read_bytes.return_value = b'dtparam=audio=on\n'
        self.backup = self.enterContext(patch('speaker_boot.backup'))
        for name, result in [('hardware_setup.on_pi', True), ('shutil.which', 'raspi-config'),
                             ('importlib.util.find_spec',None), ('pathlib.Path.exists',False),
                             ('preferences.save',None), ('subprocess.run',None), ('sampi_config.choose',1)]:
            obj = patch(name,return_value=result)
            setattr(self, name.split('.')[-1] if name != 'subprocess.run' else 'execute',obj.start())
            self.addCleanup(obj.stop)

    def apply(self):
        return sampi_config.save_with_hardware(self.win,self.values,self.original)

    def test_both_missing(self):
        self.assertTrue(self.apply())
        self.assertIn('python3-spidev', self.execute.call_args_list[1].args[0])
        self.assertIn('do_spi', self.execute.call_args.args[0])
        self.backup.assert_called_once()
        self.save.assert_called_once()

    def test_available(self):
        self.find_spec.return_value = object()
        self.exists.return_value = True
        self.assertTrue(self.apply())
        self.execute.assert_not_called()
        self.choose.assert_not_called()

    def test_cancel_or_failure(self):
        self.choose.return_value = 0
        self.assertFalse(self.apply())
        self.execute.assert_not_called()
        self.choose.return_value = 1
        self.execute.side_effect = OSError('offline')
        with self.assertRaises(ValueError):
            self.apply()
        self.save.assert_not_called()
