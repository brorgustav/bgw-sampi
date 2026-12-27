"""Loopback-only quick preferences for a browser or SSH tunnel."""
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import secrets
from urllib.parse import parse_qs

import preferences as prefs

KEYS = ('performance', 'rate', 'in_channels', 'out_channels', 'gain', 'seconds',
        'monitor_default', 'monitor_level', 'screen_rotate', 'screen_dim')
HOST = '127.0.0.1:8765'


def page(token, message='Changes apply at the next launch.'):
    values = prefs.read_all()
    rows = []
    for key in KEYS:
        field = prefs.FIELDS[key]
        if field.choices:
            options = ''.join(f'<option value="{escape(str(item))}"{" selected" if item == values[key] else ""}>'
                              f'{escape(str(field.label(item)))}</option>' for item in field.choices)
            control = f'<select name="{key}">{options}</select>'
        else:
            lo, hi = field.limits
            control = f'<input required type="number" name="{key}" min="{lo}" max="{hi}" value="{escape(str(values[key]))}">'
        rows.append(f'<label>{escape(field.title)}{control}</label>')
    return f"""<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sampi settings</title><style>
body{{background:#16222b;color:white;font:16px system-ui;margin:auto;padding:1em;max-width:30em}}
label{{display:flex;align-items:center;justify-content:space-between;margin:.65em 0}}
input,select,button{{font:inherit;padding:.45em;border:0;border-radius:.3em}}
button{{background:#7de6bd;width:100%}}</style><h1>Sampi</h1><p>{escape(message)}</p>
<form method="post"><input type="hidden" name="token" value="{token}">
{''.join(rows)}<button>Save settings</button></form>"""


def save(form, token):
    if form.pop('token', None) != [token]:
        raise ValueError('Reload the settings page.')
    if set(form) != set(KEYS) or any(len(v) != 1 for v in form.values()):
        raise ValueError('Invalid settings form.')
    old = prefs.read_all()
    values = old.copy()
    for key in KEYS:
        field = prefs.FIELDS[key]
        values[key] = type(field.default)(form[key][0])
        field.check(values[key])
    prefs.save(values, old)


class Handler(BaseHTTPRequestHandler):
    def handle_page(self):
        if self.path != '/' or self.headers.get('Host') != HOST:
            return self.send_error(403)
        try:
            token = self.server.token
            if self.command == 'POST':
                size = int(self.headers.get('Content-Length', '-1'))
                if not 0 < size <= 4096 or self.headers.get('Origin') != 'http://' + HOST:
                    return self.send_error(403)
                save(parse_qs(self.rfile.read(size).decode(), max_num_fields=16), token)
                self.send_response(303)
                self.send_header('Location', '/')
                self.end_headers()
                return
            body = page(token).encode()
        except (ValueError, OSError) as exc:
            return self.send_error(400, explain=str(exc))
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = handle_page


def run():
    with ThreadingHTTPServer(('127.0.0.1', 8765), Handler) as server:
        server.token = secrets.token_hex(24)
        print('Open http://' + HOST + '/  |  Ctrl+C to stop', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
