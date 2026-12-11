from concurrent.futures import ThreadPoolExecutor
from http.server import HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from cuespool.gateway.service import bench, demo, dispatch, handler, perform, replay
from cuespool.journal.service import Journal
from cuespool.media.service import encode


class TestGateway(unittest.TestCase):
    def test_routes_and_missing_show_statuses(self):
        desk = Journal()
        self.assertEqual(dispatch(desk, 'GET', '/healthz').data['journal']['serial'], 0)
        self.assertIn('/api/emit', dispatch(desk, 'GET', '/routes').data['post'])
        self.assertEqual(dispatch(desk, 'GET', '/api/sheet').code, 405)
        self.assertEqual(dispatch(desk, 'POST', '/missing').code, 404)
        self.assertEqual(dispatch(desk, 'POST', '/api/status', {'pass': 'unknown'}).code, 404)

    def test_request_validation_rejects_bad_sheet_without_commit(self):
        desk = Journal()
        self.assertEqual(dispatch(desk, 'POST', '/api/open', {'show': 'gallery', 'frames': 4}).code, 200)
        self.assertEqual(dispatch(desk, 'POST', '/api/sheet', []).code, 422)
        self.assertEqual(dispatch(desk, 'POST', '/api/sheet', {'rows': 'broken'}).code, 422)
        view = dispatch(desk, 'GET', '/overview').data
        self.assertEqual(view['serial'], 1)
        self.assertEqual(view['wav_bytes'], 0)

    def test_real_http_uses_same_desk_for_sheet_intake(self):
        desk = Journal()
        perform(desk, 'open', {'show': 'gallery', 'frames': 2})
        with HTTPServer(('127.0.0.1', 0), handler(desk)) as server:
            server.timeout = 2
            endpoint = f'http://127.0.0.1:{server.server_port}/api/sheet'
            request = Request(endpoint, data=b'{"name":"n","revision":1,"rows":[[1,"strike",4]]}',
                              headers={'Content-Type': 'application/json'})
            with ThreadPoolExecutor(max_workers=1) as worker:
                handled = worker.submit(server.handle_request)
                with urlopen(request, timeout=2) as result:
                    self.assertEqual(result.status, 200)
                    self.assertEqual(json.load(result)['status'], 'accepted')
                handled.result(timeout=3)
                serial = desk.status()['serial']
                invalid = Request(endpoint, data=b'plain', headers={'Content-Type': 'text/plain'})
                handled = worker.submit(server.handle_request)
                with self.assertRaises(HTTPError) as rejected:
                    urlopen(invalid, timeout=2)
                with rejected.exception as response:
                    self.assertEqual(response.code, 415)
                    self.assertEqual(json.load(response), {'error': 'expected application/json'})
                handled.result(timeout=3)
                self.assertEqual(desk.status()['serial'], serial)
        self.assertEqual(perform(desk, 'preview', {})['frames'], [[0, 0], [4, 0]])

    def test_cli_reads_material_without_journal(self):
        src = Path(__file__).resolve().parents[1] / 'src'
        with TemporaryDirectory() as scratch:
            target = Path(scratch) / 'issued.wav'
            target.write_bytes(encode(((6, -1), (4, 0))))
            proc = subprocess.run([sys.executable, '-m', 'cuespool', 'decode', str(target), '--start', '1'],
                                  cwd=scratch, env={**os.environ, 'PYTHONPATH': str(src)},
                                  check=True, capture_output=True, text=True, timeout=8)
            self.assertEqual(json.loads(proc.stdout)['samples'], [[4, 0]])
            self.assertEqual(sorted(path.name for path in Path(scratch).iterdir()), ['issued.wav'])

    def test_demo_issues_and_confirms_normal_audio(self):
        result = demo()
        self.assertEqual(result['played'], 3)
        self.assertEqual(result['last'], [0, 2])
        self.assertEqual(result['amplifier']['over_limit'], 0)
        self.assertEqual(result['desk']['finished'], ['fixture'])

    def test_benchmark_and_random_replay_are_small_and_configurable(self):
        run = bench(12)
        self.assertEqual(run['frames'], 12)
        for field in ('p95_ms', 'peak_bytes', 'rows_per_second'):
            self.assertGreater(run[field], 0)
        self.assertEqual(replay(2, 47), replay(2, 47))
        with self.assertRaises(ValueError):
            replay(0, 1)
