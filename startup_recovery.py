"""Startup choices before audio opens and a live, non-blocking panel after it opens."""
from functools import partial
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

from panel_forms import Form, Item


def terminal_menu(win, problem):
    """Can run even if the defaults, MIDI map or remembered bank won't load."""
    import curses
    import interface
    import sampi_config
    from sampler_menu import CANCEL, ENTER, NAV, menu_key, navigate
    win.keypad(True)
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    interface.palette('studio')
    row = 0
    rows = ['Retry startup' if problem else 'Start Sampi', 'Temporary safe mode',
            'Choose another project', 'Open sampi-config', 'Exit to console']
    if problem:
        rows.insert(-1, 'Show startup error')
    message = problem
    while True:
        hint = ['Use the current settings.', 'Automatic audio and a temporary project. Keeps saved files.',
                'Open a ZIP from ~/Sampi.', 'Review or repair saved settings.'][row] if row < 4 else ''
        code = menu_key(win, 'Sampi / Recovery', rows, row, message or hint,
                        footer='Enter select  Esc exit  Up/Down move')
        message = ''
        if code in CANCEL or code == curses.KEY_LEFT:
            return
        if code in NAV:
            row = navigate(win, code, row, len(rows))
        if code not in ENTER:
            continue
        if row == 0:
            return 'retry'
        if row == 1:
            return 'safe'
        if row == 2:
            folder = Path.home()/'Sampi'
            paths = sorted((p for p in folder.glob('*.zip') if p.is_file()), key=lambda p:p.name.casefold())
            if not paths:
                message = 'No projects found in ~/Sampi.'
                continue
            index = sampi_config.choose(win, 'Choose project', [p.stem for p in paths])
            if index is not None:
                return paths[index]
        elif row == 3:
            sampi_config.menu(win)
            message = 'Choose Retry or Start to load your settings.'
        elif rows[row] == 'Show startup error':
            sampi_config.help_page(win,'Startup error',problem)
        else:
            return


def launch(main):
    """Recover startup failures only. Never catch a fault from a running session."""
    import boot_guard
    import audio_settings
    flags = set(sys.argv[1:])
    if '--safemode' in flags:
        # A manual, screen-free diagnostic must not enter boot recovery or curses.
        return main()
    inspect = flags.intersection(('--list','--devices','--help','-h','--version','--simulate',
                                  '--latency','--optimize','--midi-config'))
    requested = '--recovery' in flags and not inspect
    interactive = (not inspect and ('--tui' in flags or requested)
                   and not flags.intersection(('--headless','--gui','--line'))
                   and os.isatty(0) and os.isatty(1) and os.environ.get('TERM','dumb') != 'dumb')
    if requested and not interactive:
        raise SystemExit('Run sampi --recovery from an interactive terminal. Use --startup on the panel.')
    marker = boot_guard.launch()
    if not interactive:
        return main(marker)
    import curses
    args = [v for v in sys.argv[1:] if v != '--recovery']
    if '--tui' not in args:
        args.append('--tui')
    problem = ''
    while True:
        if requested or problem:
            audio_settings.safe_mode = False
            choice = curses.wrapper(terminal_menu,problem)
            if choice is None:
                boot_guard.ready(marker)
                return
            args = [v for v in args if v != '--safe-mode']
            if choice == 'safe':
                args.append('--safe-mode')
            elif isinstance(choice, Path):
                from runtime_config import Restart, launch_args
                args = launch_args(args, Restart(frozenset(),choice))
        session = SimpleNamespace(ready=False, parsed=False)
        sys.argv[1:] = args
        try:
            return main(marker, session)
        except (SystemExit, ValueError, RuntimeError, ImportError, OSError) as exc:
            if session.ready or not session.parsed or (isinstance(exc,SystemExit) and not exc.code):
                raise
            problem = ' '.join(str(exc).split()) or 'Startup failed'


class Startup(Form):
    """Live connection summary and recovery actions, shared by every display."""
    def __init__(self, panel, opening=False, *, from_settings=False):
        super().__init__()
        self.panel = panel
        self.opening = opening
        self.from_settings = from_settings
        self.status = getattr(panel.b, 'hardware_status', None)
        self.next_check = 0
        self.push('Startup', self.rows, kind='startup')

    def leave(self):
        if self.opening:
            self.panel.open = self.panel.inside = False
        return ''

    def pads(self):
        self.opening = True
        return self.leave()

    def devices(self):
        from plug_detect import connections
        p = self.panel
        audio = getattr(self.status, 'audio', None)
        checks = p.checks()
        if audio:
            # The last status lines are launch snapshots. Show current
            # device state here even if a USB device has just returned.
            checks = checks[:len(checks)-len(audio.specs)]
            checks += [side.title()+(' ready' if side in audio.streams else ' waiting')
                       for side in audio.specs]
        rows = [*checks, *connections(p.b,p.monitor), *p.audio_details()]
        for row in rows:
            yield Item(row,partial(self.message,'Device check',row))

    def rows(self):
        p, b = self.panel, self.panel.b
        waiting = self.status.missing() if self.status else ()
        faults = self.status.faults if self.status else []
        if getattr(b,'safe_mode',False):
            self.page.title = 'Safe mode'
        else:
            self.page.title = 'Recovery' if waiting or faults else 'Sampi ready'
        bank = Path(b.project).stem if b.project else 'Temporary project'
        route = 'Waiting for '+', '.join(waiting) if waiting else (
            'Check '+faults[0] if faults else f'{b.sample_rate} Hz / {p.monitor.block} frames')
        issue = getattr(p.monitor, 'speaker_issue', None)
        if issue:
            route = issue.title + ' / ' + issue.hint
        if not self.from_settings:
            yield Item('Continue to pads', self.pads,route)
        yield Item(bank, partial(self.message, 'Current project', str(b.project or 'Temporary project')),route)
        yield Item('Device checks',partial(self.push,'Device checks',self.devices,kind='checks'),route)
        if issue:
            yield Item(issue.title, partial(self.message, issue.title, issue.message), issue.hint)
        yield Item('Retry audio',self.retry,route)
        if not self.from_settings:
            yield Item('All settings', self.settings)
        yield Item('Restart Sampi', self.restart,'Stops playback')

    def screen(self):
        if self.kind in ('startup','checks') and time.monotonic() >= self.next_check:
            self.next_check = time.monotonic()+1
            previous = self.changed_at
            self.refresh()
            self.changed_at = previous
        return super().screen()

    def character(self, detail, now):
        title, labels, index, hint = detail
        if self.kind == 'startup' and not index and title == 'Recovery':
            return hint.replace('Waiting for ', 'Waiting ')[:16], labels[0]
        return super().character(detail,now)

    def retry(self):
        from runtime_config import busy
        if busy(self.panel.b):
            raise ValueError('Finish recording before retrying.')
        if not self.status or not self.status.audio:
            raise ValueError('Audio engine unavailable.')
        inputs = getattr(self.panel.b,'inputs',None)
        if inputs and inputs.error:
            inputs.switch(inputs.mode)
        if not self.status.missing():
            self.message('Audio ready','No streams waiting.')
            return
        self.status.audio.retry_now()
        self.message('Retry audio','Retry requested. Check Device checks for updates.')

    def settings(self):
        from panel_settings import Settings
        self.panel.open_tool(Settings(self.panel))

    def restart(self):
        from runtime_config import defer_restart, ready_to_restart
        p = self.panel
        if not ready_to_restart(p.b):
            raise ValueError('Finish recording and save your project before restarting.')
        def confirm():
            from runtime_config import Restart
            p.restart_request = Restart(frozenset(),p.b.project)
            return 'Restarting'
        self.confirm('Stop playback?', 'Restart now', confirm, on_cancel=partial(defer_restart, p.b))
