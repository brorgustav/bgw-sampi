"""Use the four-button System tools in the terminal with native text entry."""
from concurrent.futures import ThreadPoolExecutor, wait
import time
import textwrap

from panel_forms import Form
from sampler_menu import prompt, screen
from ui_errors import ERRORS, explain


class Terminal(Form):
    def __init__(self, win, choose):
        super().__init__()
        self.win, self.choose = win, choose
        self.push('System', lambda: ())

    def run(self, start):
        start(self)
        while len(self.stack) > 1:
            p = self.page
            options = p.items[:-1]  # The terminal adds its own Back row.
            pick = self.choose(self.win, p.title, [i.label for i in options],
                               min(p.index, len(options)-1), lambda i: options[i].hint)
            if pick is None:
                self.back()
                continue
            p.index = pick
            try:
                options[pick].run()
            except ERRORS as exc:
                self.message('Check settings', explain(exc))

    def message(self, title, text):
        width = max(10, self.win.getmaxyx()[1]-4)
        self.choose(self.win, title, textwrap.wrap(text, width) or ['OK'], message='Enter to return')

    def text(self, title, value, apply, *, on_back=False, secret=False):
        result = prompt(self.win, title, value, secret=secret, preserve_spaces=True)
        if result is not None:
            apply(result)

    def worker(self, title, run, done, failed=None):
        """Continue sampler and input maintenance during a scan or network switch."""
        from pad_navigation import PollingWindow
        win = self.win
        live = isinstance(win, PollingWindow)
        if live:
            delay = win.getdelay()
            win.timeout(35)
        started = time.monotonic()
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sampi setup') as pool:
                task = pool.submit(run)
                while True:
                    elapsed = int(time.monotonic()-started)
                    progress = getattr(run, 'progress', 'Working...')
                    screen(win, title, [f'{progress} {elapsed}s'], footer='Please wait')
                    if wait((task,), timeout=.1).done:
                        break
                    if live:
                        win.getch()
                result = task.result()
        except ERRORS as exc:
            if failed:
                failed()
            self.message(title+' failed', explain(exc))
            return
        finally:
            if live:
                win.timeout(delay)
        done(result)
