"""Keep Pirate Audio drawing and SPI transfers outside the audio interpreter."""
from contextlib import contextmanager, suppress
import multiprocessing
import signal

from graphic_display import outputs
from screen_colors import DEFAULT_FONT


def _serve(link, options, open_display):
    # The sampler owns terminal interrupts. EOF also releases the HAT if the
    # sampler exits unexpectedly. No audio devices or bank enter this process.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    with link:
        try:
            with open_display(True, False, None, options) as draw:
                link.send(None)
                while True:
                    try:
                        lines, view, fps, urgent, theme, font = link.recv()
                    except EOFError:
                        return
                    options['screen_theme'] = theme
                    options['screen_font'] = font
                    draw(lines, view, fps, urgent=urgent)
                    link.send(None)
        except Exception as exc:
            with suppress(OSError):
                link.send(f'{type(exc).__name__}: {exc}')


def _ready(link, timeout):
    if not link.poll(timeout):
        raise TimeoutError('Pirate LCD stopped responding')
    try:
        error = link.recv()
    except EOFError as exc:
        raise RuntimeError('Pirate LCD process exited') from exc
    if error:
        raise RuntimeError(error)


@contextmanager
def pirate_screen(options, *, open_display=outputs):
    # Spawn a fresh interpreter. Never fork a running threaded sampler.
    ctx = multiprocessing.get_context('spawn')
    display, child = ctx.Pipe()
    initial = dict(screen_rotate=options.get('screen_rotate', 90),
                   screen_font=options.get('screen_font', DEFAULT_FONT),
                   screen_theme=options.get('screen_theme', 'Mint'))
    process = ctx.Process(target=_serve, args=(child, initial, open_display),
                          name='Sampi Pirate LCD', daemon=True)

    def show(lines, view=None, fps=5, *, urgent=False):
        # Only startup and hardware.LCD.refresh call this. One frame in flight
        # keeps latency bounded. Input wakes coalesce while the LCD is busy.
        display.send((lines, view, fps, urgent, options.get('screen_theme', 'Mint'),
                      options.get('screen_font', DEFAULT_FONT)))
        _ready(display, 2)

    with display, child:
        process.start()
        child.close()
        try:
            _ready(display, 10)
            yield show
        finally:
            display.close()
            process.join(1)
            if process.is_alive():
                process.terminate()
                process.join(1)
            if process.is_alive():
                process.kill()
                process.join()
            process.close()
