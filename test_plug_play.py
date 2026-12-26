from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import audio_settings
import boot_guard
import config_web
import hardware
import pi_setup
import preferences
import sampler
import session_restore
from test_standalone import fixture


class PlugPlay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for mock in (patch.object(audio_settings, 'ROOT', self.root), patch('pathlib.Path.home', return_value=self.root)):
            mock.start()
            self.addCleanup(mock.stop)

    def test_missing_devices_then_connected(self):
        sd, ui = MagicMock(), MagicMock()
        sd.PortAudioError = OSError
        sd.default.device = [-1, -1]
        devices = []
        sd.query_devices.side_effect = lambda i=None: devices if i is None else devices[i]
        for i, factory in enumerate((sd.RawInputStream, sd.RawOutputStream)):
            factory.return_value.__enter__.return_value = SimpleNamespace(device=i, active=True)
        def run(bank, rate, active, monitor, *args, **kw):
            self.assertTrue(bank.input_offline)
            self.assertFalse(sd.RawOutputStream.called)
            devices.extend([dict(name='USB Mic', max_input_channels=1, max_output_channels=0),
                            dict(name='USB DAC', max_input_channels=0, max_output_channels=2)])
            import time
            for _ in range(100):
                active()
                if not monitor.reconnecting:
                    break
                time.sleep(.005)
            self.assertFalse(bank.input_offline)
            self.assertEqual([x.device for x in monitor.streams], [0,1])
        ui.run.side_effect = run
        with patch.dict('sys.modules', sounddevice=sd, terminal_ui=ui), patch('sys.argv', ['sampler.py','--tui','--no-midi']):
            sampler.main()
        self.assertEqual(audio_settings.read('working-output',''), 'USB DAC')

    def test_card_renumber(self):
        audio_settings.save('working-output','USB (hw:3,0)')
        sd = MagicMock()
        sd.query_devices.return_value = [dict(name=n,max_output_channels=2) for n in ('HDMI','USB (hw:4,0)')]
        self.assertEqual(hardware.select(sd,'output',None,'auto'),1)
        self.assertEqual(hardware.select(sd,'output',0,'auto'),0)

    def test_resume_scoped_to_bank(self):
        panel = fixture()
        self.addCleanup(panel.close)
        b = panel.b
        b.selected, b.strip_index, panel.base = 13, 3, 'Mixer'
        session_restore.remember(b, self.root/'a')
        b.selected, b.strip_index, panel.base = 0, 0, 'Pads'
        session_restore.restore(b, self.root/'b', panel)
        self.assertEqual(b.selected, 0)
        session_restore.restore(b, self.root/'a', panel)
        self.assertEqual((b.selected,b.strip_index,panel.base),(13,3,'Mixer'))

    def test_attempts(self):
        path = self.root/'attempts'
        self.assertEqual([boot_guard.begin(path,t) for t in (1,9,15,200)], [False,False,True,False])
        boot_guard.ready(path)
        self.assertFalse(path.exists())

    def test_shutdown_guard(self):
        panel = fixture()
        self.addCleanup(panel.close)
        with patch('subprocess.run') as power:
            panel.action('Shutdown')
            panel.navigate('A')
            panel.action('Shutdown')
            panel.navigate('B')
            power.assert_not_called()
            panel.b.saved_version = panel.b.version
            panel.action('Shutdown')
            panel.navigate('B')
            power.assert_called_once()

    def test_presets(self):
        for preset in pi_setup.PRESETS:
            p = pi_setup.options(preferences.read_all(), pi_setup.parse(['--preset',preset,'--no-oled']))
            pi_setup.validate(p)
            self.assertEqual(p['pirate_audio'], preset == 'pirate-audio')
            self.assertEqual(p['joystick'], preset == 'crowpi2')

    def test_web(self):
        self.assertIn('Monitoring at startup',config_web.page('token'))
        values = preferences.read_all()
        form = {k:[str(values[k])] for k in config_web.KEYS}
        for token,gain in [('wrong','50'),('ok','800')]:
            with self.assertRaises(ValueError):
                config_web.save(dict(form,token=[token],gain=[gain]),'ok')
        config_web.save(dict(form,token=['ok'],gain=['80']),'ok')
        self.assertEqual(preferences.read_all()['gain'],80)
