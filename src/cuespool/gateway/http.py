import json
from urllib.parse import urlsplit

from ..desk.service import ACTIONS, MUTATIONS, Absent, run
from .contracts import MAX_BODY, Reply


def perform(journal, action, payload):
    if action not in MUTATIONS:
        return run(journal.view(), action, payload)
    with journal.transaction() as state:
        return run(state, action, payload)


def dispatch(journal, method, target, payload=None):
    path = urlsplit(target).path
    if method == 'GET':
        if path == '/healthz':
            return Reply(200, {'status': 'ready', 'journal': journal.status()})
        if path == '/overview':
            return Reply(200, journal.summary())
        if path == '/routes':
            return Reply(200, {'post': [f'/api/{action}' for action in ACTIONS]})
    action = path.removeprefix('/api/')
    if not path.startswith('/api/') or action not in ACTIONS:
        return Reply.error(404, 'unknown route')
    if method != 'POST':
        return Reply.error(405, 'use POST for a spool operation')
    try:
        return Reply(200, perform(journal, action, payload))
    except Absent as exc:
        return Reply.error(404, str(exc))
    except ValueError as exc:
        return Reply.error(422, str(exc))
    except OSError:
        return Reply.error(503, 'spool temporarily unavailable')


def handler(journal):
    from http.server import BaseHTTPRequestHandler

    class SpoolHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def reply(self, result):
            body = json.dumps(result.data, ensure_ascii=False).encode('utf-8')
            self.send_response(result.code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self.reply(dispatch(journal, 'GET', self.path))

        def do_POST(self):
            if self.headers.get_content_type() != 'application/json':
                self.reply(Reply.error(415, 'expected application/json'))
                return
            try:
                length = int(self.headers.get('Content-Length') or 0)
                if length < 1 or length > MAX_BODY:
                    self.reply(Reply.error(413, 'invalid body length'))
                    return
                payload = json.loads(self.rfile.read(length))
            except (ValueError, OSError):
                self.reply(Reply.error(400, 'invalid JSON body'))
            else:
                self.reply(dispatch(journal, 'POST', self.path, payload))

    return SpoolHandler


def serve(journal, host, port):
    from http.server import ThreadingHTTPServer

    with ThreadingHTTPServer((host, port), handler(journal)) as server:
        server.serve_forever()
