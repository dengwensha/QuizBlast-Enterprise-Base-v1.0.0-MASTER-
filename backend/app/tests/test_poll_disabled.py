"""Disabled release profile: actual HTTP requests must not reach Poll handlers."""
import json
import socket
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import uvicorn
from app import main


class PollDisabledAcceptance(unittest.TestCase):
    def test_poll_routes_absent_and_quiz_event_routes_preserved(self):
        self.assertFalse(main.POLL_ENABLED)
        # Included routers can be represented by nested route objects.
        # Inspect the generated public schema instead of shallow route metadata.
        paths = main.app.openapi()['paths']
        self.assertFalse(any(p.startswith(('/polls', '/poll-invites', '/poll-sessions')) for p in paths))
        self.assertIn('get', paths['/events'])
        self.assertIn('post', paths['/start-game/{room_pin}'])
        sock = socket.socket()
        sock.bind(('127.0.0.1', 0))
        address = 'http://127.0.0.1:' + str(sock.getsockname()[1])
        server = uvicorn.Server(uvicorn.Config(main.app, log_level='critical', lifespan='off'))
        thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.02)
            self.assertTrue(server.started)
            with urlopen(address + '/release-features', timeout=5) as response:
                self.assertEqual(json.load(response), {'poll_enabled': False})
            with urlopen(address + '/', timeout=5) as response:
                self.assertEqual(json.load(response), {'status': 'running'})
            for method, path in [
                ('GET', '/polls'), ('POST', '/polls'),
                ('POST', '/polls/import/preview'), ('POST', '/polls/import/commit'),
                ('GET', '/polls/1'), ('POST', '/polls/1/sessions'), ('GET', '/polls/1/sessions'),
                ('GET', '/poll-invites/test'), ('POST', '/poll-invites/test/join'),
                ('GET', '/poll-sessions/test/me'), ('POST', '/poll-sessions/test/votes'),
                ('POST', '/poll-sessions/test/close'), ('GET', '/poll-sessions/test/results'),
                ('GET', '/poll-sessions/test/display-results'), ('GET', '/poll-sessions/test/export'),
            ]:
                with self.subTest(method=method, path=path):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(Request(address + path, method=method), timeout=5)
                    self.assertEqual(error.exception.code, 404)
        finally:
            server.should_exit = True
            thread.join(5)
            sock.close()
