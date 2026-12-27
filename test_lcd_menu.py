import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from bank import Bank
from button_matrix import Buttons
from lcd_menu import Menu
import storage


class Standalone(unittest.TestCase):
    def setUp(self):
        self.b = Bank(128, 16)
        self.menu = self.b.lcd_menu = Menu(self.b, SimpleNamespace(level=50), None)
        self.buttons = Buttons(self.b)
        self.send(None)

    def send(self, slot):
        for _ in range(3):
            self.buttons.update(None if slot is None else slot-1)
        self.menu.poll()

    def tap(self, *slots):
        for slot in slots:
            self.send(slot)
            self.send(None)

    def test_enter_edit_and_return(self):
        with patch('button_matrix.time.monotonic', return_value=1):
            self.send(16)
        with patch('button_matrix.time.monotonic', return_value=3):
            self.send(16)
        self.send(None)
        self.assertTrue(self.menu.open)
        self.tap(3, 4, 4, 2)
        self.assertEqual(self.b.selected, 15)
        self.assertEqual(self.b.levels[15], 99)
        self.tap(1, 1, 1)
        self.assertFalse(self.menu.open)
        self.tap(2)
        self.assertEqual(self.b.selected, 1)

    def test_record_tune_save(self):
        self.menu.enter()
        self.tap(5, 5, 1)
        self.b.capture(np.full(16, 2000, 'i2'), 1)
        self.tap(5)
        self.assertEqual(self.b.lengths[0], 16)
        self.tap(3, 4, 2, 2, 2, 2, 4, 3)
        self.assertEqual(self.b.pads[0].pitch, 1)
        with tempfile.TemporaryDirectory() as root:
            self.menu.project = Path(root)/'bank.zip'
            self.tap(8, 4)
            self.assertFalse(self.menu.project.exists())
            self.tap(4)
            restored = Bank(128, 16)
            storage.load(restored, 48000, self.menu.project)
            self.assertEqual(restored.pads[0].pitch, 1)

    def test_input_confirm(self):
        from unittest.mock import Mock
        self.b.inputs = Mock(mode='Mic', modes=('Mic','Apps','Bluetooth','Mix'), error='')
        self.menu.enter()
        self.tap(4, 3, 4, 3, 3)
        self.b.inputs.switch.assert_not_called()
        self.tap(4)
        self.b.inputs.switch.assert_called_once_with('Bluetooth')
