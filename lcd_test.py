"""Exercise both lines of the CrowPi2 LCD without opening audio or MIDI."""
import shutil
import subprocess
import time

from hardware import crowpi_lcd


def main():
    if shutil.which('fuser') and subprocess.run(
            ['fuser', '-s', '/dev/i2c-1']).returncode == 0:
        raise SystemExit('I2C bus 1 is in use. Close Sampi and other display tools first.')
    try:
        lcd = crowpi_lcd()
        try:
            for high in (False, True):
                lcd.backlight_enabled = high
                lcd.clear()
                lcd.write_string('SAMPI LCD TEST')
                lcd.cursor_pos = (1, 0)
                text = 'Line 2: ' + ('HIGH' if high else 'LOW')
                lcd.write_string(text)
                print('Check for SAMPI LCD TEST and', text, flush=True)
                time.sleep(5)
        finally:
            lcd.close(clear=False)
    except ImportError as exc:
        raise SystemExit(f'{exc}. Run bash setup-pi.sh to install the LCD drivers.') from exc
    except OSError as exc:
        raise SystemExit(f'MCP23008 on I2C bus 1 at 0x21: {exc}') from exc
    print('Writes finished. Verify both rows visually. Text stays until the next display update.')


if __name__ == '__main__':
    main()
