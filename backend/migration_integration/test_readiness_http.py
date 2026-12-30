"""Strict readiness probe contract: real loopback HTTP responses."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest

from app.services.readiness_http import BODY, check_ready


class ReadinessHTTPTests(unittest.TestCase):
    def setUp(self):
        self.status, self.content_type, self.cache, self.body = 200, "application/json", "no-store", BODY
        self.paths = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.paths.append(self.path)
                self.send_response(outer.status)
                self.send_header("Content-Type", outer.content_type)
                self.send_header("Cache-Control", outer.cache)
                self.send_header("Content-Length", str(len(outer.body)))
                if outer.status == 302:
                    self.send_header("Location", "/health/ready")
                self.end_headers()
                self.wfile.write(outer.body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 3)
        self.addCleanup(self.server.shutdown)

    def test_exact_direct_proxy(self):
        self.assertTrue(check_ready(self.port))
        self.assertTrue(check_ready(self.port, proxy=True))
        self.assertEqual(self.paths, ["/health/ready", "/api/health/ready"])

    def test_static_html_and_wrong_body(self):
        self.content_type, self.body = "text/html", b"<html>ready</html>"
        self.assertFalse(check_ready(self.port))
        self.content_type = "application/json"
        for body in (b'{"status":"running"}', b'{"status":"not-ready"}', BODY + b' '):
            self.body = body
            self.assertFalse(check_ready(self.port))

    def test_no_redirect_or_non_200(self):
        for status in (302, 503, 502):
            self.status = status
            self.assertFalse(check_ready(self.port))
        self.assertEqual(len(self.paths), 3)

    def test_no_missing_cache_control(self):
        self.cache = "public, max-age=30"
        self.assertFalse(check_ready(self.port))


if __name__ == "__main__":
    unittest.main()
