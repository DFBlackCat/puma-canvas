"""HTTP performance, static caching, and bootstrap payload contract tests."""

from __future__ import annotations

import gzip
import hashlib
import http.client
import json
from pathlib import Path
import re
import tempfile
import threading
import unittest

import server
import workbench as wb


class TestHttpPerformanceAndBootstrap(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="puma-http-perf-")
        self._orig_data = wb.DATA
        self._orig_db = getattr(wb, "DB", None)
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name).resolve() / "data"
        wb.PREVIEW_ONLY = True
        wb.setup()
        self.httpd = server.FarmHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.preview = True
        self.port = self.httpd.server_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        wb.DATA = self._orig_data
        if self._orig_db is None:
            if hasattr(wb, "DB"):
                del wb.DB
        else:
            wb.DB = self._orig_db
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        connection: http.client.HTTPConnection | None = None,
    ) -> tuple[int, dict[str, str], bytes, int]:
        conn = connection or http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            conn.request(method, path, headers=headers or {})
            response = conn.getresponse()
            body = response.read()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            return response.status, response_headers, body, response.version
        finally:
            if connection is None:
                conn.close()

    def test_http_11_keep_alive_supports_sequential_gets(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            for _ in range(2):
                status, _, body, version = self._request("GET", "/canvas.js", connection=conn)
                self.assertEqual(status, 200)
                self.assertEqual(version, 11)
                self.assertTrue(body)
        finally:
            conn.close()

    def test_head_returns_headers_without_body(self) -> None:
        for path in ("/", "/canvas.js"):
            with self.subTest(path=path):
                status, headers, body, version = self._request("HEAD", path)
                self.assertEqual(status, 200)
                self.assertEqual(version, 11)
                self.assertGreater(int(headers["content-length"]), 0)
                self.assertEqual(body, b"")

    def test_gzip_negotiation_and_vary(self) -> None:
        for path in ("/canvas.js", "/api/catalog"):
            with self.subTest(path=path, encoding="gzip"):
                status, headers, body, _ = self._request(
                    "GET", path, {"Accept-Encoding": "gzip"},
                )
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("content-encoding"), "gzip")
                self.assertEqual(headers.get("vary"), "Accept-Encoding")
                self.assertEqual(int(headers["content-length"]), len(body))
                self.assertTrue(gzip.decompress(body))

        for accept_encoding in (None, "gzip;q=0"):
            with self.subTest(accept_encoding=accept_encoding):
                headers_in = {} if accept_encoding is None else {"Accept-Encoding": accept_encoding}
                status, headers, body, _ = self._request("GET", "/canvas.js", headers_in)
                self.assertEqual(status, 200)
                self.assertNotIn("content-encoding", headers)
                self.assertEqual(headers.get("vary"), "Accept-Encoding")
                self.assertEqual(int(headers["content-length"]), len(body))

        status, headers, _, _ = self._request(
            "GET", "/assets/canvas-mark.png", {"Accept-Encoding": "gzip"},
        )
        self.assertEqual(status, 200)
        self.assertNotIn("content-encoding", headers)

    def test_etag_if_none_match_variants_return_bodyless_304(self) -> None:
        status, headers, _, _ = self._request("GET", "/canvas.js")
        self.assertEqual(status, 200)
        etag = headers["etag"]
        for if_none_match in (etag, f"W/{etag}", f'"unrelated", {etag}', "*"):
            with self.subTest(if_none_match=if_none_match):
                status, headers, body, _ = self._request(
                    "GET", "/canvas.js", {"If-None-Match": if_none_match},
                )
                self.assertEqual(status, 304)
                self.assertEqual(body, b"")
                self.assertNotIn("content-length", headers)
                self.assertEqual(headers.get("etag"), etag)

    def test_cache_control_for_versioned_static_html_and_api(self) -> None:
        raw = (server.STATIC / "canvas.js").read_bytes()
        hash10 = hashlib.sha1(raw).hexdigest()[:10]
        expected = {
            f"/canvas.js?v={hash10}": "private, max-age=31536000, immutable",
            "/canvas.js": "private, no-cache",
            "/canvas.js?v=stale": "private, no-cache",
            "/": "private, no-cache",
            "/api/bootstrap": "no-store",
            "/api/bootstrap?part=shell": "no-store",
            "/api/catalog": "no-store",
        }
        for path, cache_control in expected.items():
            with self.subTest(path=path):
                status, headers, _, _ = self._request("GET", path)
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("cache-control"), cache_control)

    def test_canvas_html_has_versioned_assets_import_map_and_nonce_csp(self) -> None:
        status, headers, body, _ = self._request("GET", "/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn('<script type="importmap" nonce="', html)
        self.assertIn('<meta name="puma-asset-versions"', html)
        self.assertRegex(html, r'(?:href|src)="/[^"]+\?v=[a-f0-9]{10}"')
        self.assertLess(html.index('<script type="importmap"'), html.index("<script", html.index("<script") + 1))
        csp = headers["content-security-policy"]
        script_src = re.search(r"(?:^|; )script-src ([^;]+)", csp)
        self.assertIsNotNone(script_src)
        self.assertRegex(script_src.group(1), r"^'self' 'nonce-[^']+'$")
        self.assertNotIn("'unsafe-inline'", script_src.group(1))

    def test_bootstrap_shell_and_catalog_split(self) -> None:
        status, _, shell_raw, _ = self._request("GET", "/api/bootstrap?part=shell")
        self.assertEqual(status, 200)
        self.assertLess(len(shell_raw), 16384)
        shell = json.loads(shell_raw)
        for key in ("action_apps", "state_models", "blueprint_library"):
            self.assertNotIn(key, shell)

        for path in ("/api/bootstrap", "/api/catalog"):
            with self.subTest(path=path):
                status, _, raw, _ = self._request("GET", path)
                self.assertEqual(status, 200)
                payload = json.loads(raw)
                for key in ("action_apps", "state_models", "blueprint_library"):
                    self.assertIn(key, payload)


if __name__ == "__main__":
    unittest.main()
