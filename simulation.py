"""Run real Sampi pad, recording and display controls with synthetic PCM."""
from types import SimpleNamespace
import curses
import numpy as np
from bank import Bank
from lcd_menu import Menu
from terminal_ui import Controls


def run(keys):
    bank = Bank(48000, 256)
    gain = SimpleNamespace(level=50)
    controls = Controls(bank, gain)
    lcd = Menu(bank, gain, None)
    arrows = {'left': curses.KEY_LEFT, 'right': curses.KEY_RIGHT,
              'up': curses.KEY_UP, 'down': curses.KEY_DOWN}
    tone = (12000*np.sin(np.arange(4800)*440*2*np.pi/48000)).astype(np.int16)
    for key in keys:
        if key in arrows:
            controls.press(arrows[key])
        elif key in ('r', 'p', 's', 'l', 'u', *'0123456789'):
            controls.press(key)
        else:
            raise ValueError(f'Unsupported simulation key {key}')
        if bank.recording:
            bank.capture(tone, 1)
        output = np.empty((256, 2), np.int16)
        bank.render(output, 2)
        lcd.poll()
        print(key, *lcd.display, 'peak', int(abs(output).max()))
    return bank


if __name__ == '__main__':
    import sys
    run(sys.argv[1:] or ['r', '1', 'r', '1', 'right', 'up'])
