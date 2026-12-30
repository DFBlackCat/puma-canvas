"""Tests for bounded TLS handshakes, endpoint policy, persisted leases, and exchange locks."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import workbench as wb
from puma_canvas import farm_routes, farm_service
from puma_canvas.remote_client import (
    RemoteNodeClient,
    make_remote_node_executor,
    validate_remote_endpoint_url,
)
from puma_canvas.remote_node import (
    RemoteNodeRuntime,
    _BoundedTLSThreadingHTTPServer,
    _pid_alive,
    _safe_key_filename,
    _should_break_stale_exchange_lock,
    build_http_server,
    build_ssl_context,
    cert_sha256_fingerprint,
)


def _find_openssl() -> str | None:
    found = shutil.which("openssl")
    if found:
        return found
    for candidate in (
        Path(r"C:\Program Files\Git\usr\bin\openssl.exe"),
        Path(r"C:\Program Files\Git\mingw64\bin\openssl.exe"),
        Path("/usr/bin/openssl"),
        Path("/opt/homebrew/bin/openssl"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _generate_self_signed_cert(out_dir: Path) -> tuple[Path, Path, str] | tuple[None, None, str]:
    cert_path = out_dir / "node.crt.pem"
    key_path = out_dir / "node.key.pem"
    try:
        import ipaddress
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
        now = datetime.now(timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=2))
            .add_extension(
                x509.SubjectAlternativeName([
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                ]),
                critical=False,
            )
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256())
        )
        key_path.write_bytes(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return cert_path, key_path, "cryptography"
    except ImportError:
        pass

    openssl = _find_openssl()
    if not openssl:
        return None, None, "Neither cryptography package nor openssl binary is available."
    cnf_path = out_dir / "openssl.cnf"
    cnf_path.write_text(
        "[req]\n"
        "distinguished_name = req_distinguished_name\n"
        "x509_extensions = v3_req\n"
        "prompt = no\n"
        "[req_distinguished_name]\n"
        "CN = localhost\n"
        "[v3_req]\n"
        "basicConstraints = CA:TRUE\n"
        "keyUsage = critical, digitalSignature, keyEncipherment, keyCertSign\n"
        "extendedKeyUsage = serverAuth\n"
        "subjectAltName = @alt_names\n"
        "[alt_names]\n"
        "DNS.1 = localhost\n"
        "IP.1 = 127.0.0.1\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key_path),
            "-out", str(cert_path),
            "-days", "2",
            "-config", str(cnf_path),
            "-extensions", "v3_req",
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if proc.returncode != 0 or not cert_path.is_file() or not key_path.is_file():
        return None, None, f"openssl failed ({proc.returncode}): {proc.stderr.strip()[:200]}"
    return cert_path, key_path, f"openssl ({openssl})"


class _InProcessNode:
    def __init__(
        self,
        workdir: Path,
        *,
        node_id: str = "node-test",
        token: str = "test-secret-token-42",
        ssl_context: ssl.SSLContext | None = None,
        max_concurrent_connections: int = 32,
        tls_handshake_timeout_s: float = 5.0,
        request_timeout_s: float = 30.0,
    ) -> None:
        self.runtime = RemoteNodeRuntime(
            node_id=node_id,
            platform_target="ios",
            workdir=workdir,
            auth_token=token,
            tls_enabled=ssl_context is not None,
        )
        self.server = build_http_server(
            "127.0.0.1",
            0,
            self.runtime,
            ssl_context=ssl_context,
            max_concurrent_connections=max_concurrent_connections,
            tls_handshake_timeout_s=tls_handshake_timeout_s,
            request_timeout_s=request_timeout_s,
        )
        self.port = int(self.server.server_address[1])
        scheme = "https" if ssl_context is not None else "http"
        self.url = f"{scheme}://127.0.0.1:{self.port}"
        self.token = token
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self) -> "_InProcessNode":
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=3.0)


class TestRemoteTransportAndLeases(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-remote-tl-")
        self.tmp_dir = Path(self._tmp.name)
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        self._orig_token = os.environ.get("PUMA_NODE_TOKEN")
        wb.DATA = self.tmp_dir / "controller-data"
        wb.DATA.mkdir(parents=True, exist_ok=True)
        wb.PREVIEW_ONLY = False
        wb.setup()
        farm_service.ensure_schema()
        os.environ["PUMA_NODE_TOKEN"] = "test-secret-token-42"

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        if self._orig_token is None:
            os.environ.pop("PUMA_NODE_TOKEN", None)
        else:
            os.environ["PUMA_NODE_TOKEN"] = self._orig_token
        self._tmp.cleanup()

    def _tls_fixtures(self) -> tuple[Path, Path, ssl.SSLContext, str]:
        tls_dir = self.tmp_dir / "tls"
        tls_dir.mkdir(parents=True, exist_ok=True)
        cert_path, key_path, source = _generate_self_signed_cert(tls_dir)
        if cert_path is None or key_path is None:
            self.skipTest(f"TLS cert generation unavailable: {source}")
        return cert_path, key_path, build_ssl_context(cert_path, key_path), cert_sha256_fingerprint(cert_path)

    # --- Bounded TLS handshake ---
    def test_sec_m01_stalled_tls_client_does_not_block_healthy_tls_client(self) -> None:
        cert_path, _key_path, ctx, fp = self._tls_fixtures()
        stalled: list[socket.socket] = []
        try:
            with _InProcessNode(
                self.tmp_dir / "tls-stall",
                ssl_context=ctx,
                max_concurrent_connections=8,
                tls_handshake_timeout_s=2.0,
            ) as node:
                self.assertIsInstance(node.server, _BoundedTLSThreadingHTTPServer)
                self.assertTrue(node.server.daemon_threads)
                self.assertEqual(node.server.allow_reuse_address, os.name != "nt")
                # Listening socket must remain plain TCP so accept() never runs TLS handshake.
                self.assertNotIsInstance(node.server.socket, ssl.SSLSocket)

                for _ in range(3):
                    s = socket.create_connection(("127.0.0.1", node.port), timeout=2.0)
                    stalled.append(s)
                time.sleep(0.1)

                client = RemoteNodeClient(
                    node.url,
                    token=node.token,
                    timeout_s=2.0,
                    tls_ca_file=cert_path,
                    tls_fingerprint_sha256=fp,
                )
                t0 = time.monotonic()
                health = client.health()
                elapsed = time.monotonic() - t0
                self.assertEqual(health["node_id"], "node-test")
                self.assertLess(elapsed, 1.0, f"Healthy TLS /health stalled for {elapsed:.2f}s behind stalled TCP clients")

                # Garbage non-TLS client also must not crash or stall server.
                with socket.create_connection(("127.0.0.1", node.port), timeout=2.0) as bad_sock:
                    bad_sock.sendall(b"NOT_A_TLS_HANDSHAKE\r\n\r\n")
                health2 = client.health()
                self.assertEqual(health2["node_id"], "node-test")

            t_shut = time.monotonic()
            for s in stalled:
                s.close()
            self.assertLess(time.monotonic() - t_shut, 2.0)
        finally:
            for s in stalled:
                try:
                    s.close()
                except OSError:
                    pass

    def test_sec_m01_connection_cap_bounds_load_and_recovers_cleanly(self) -> None:
        cert_path, _key_path, ctx, fp = self._tls_fixtures()
        holders: list[socket.socket] = []
        try:
            with _InProcessNode(
                self.tmp_dir / "tls-cap",
                ssl_context=ctx,
                max_concurrent_connections=2,
                tls_handshake_timeout_s=0.6,
            ) as node:
                srv = node.server
                assert isinstance(srv, _BoundedTLSThreadingHTTPServer)
                for _ in range(2):
                    holders.append(socket.create_connection(("127.0.0.1", node.port), timeout=2.0))
                time.sleep(0.1)

                # Third connection exceeds cap=2 and must be rejected/closed immediately.
                t0 = time.monotonic()
                with socket.create_connection(("127.0.0.1", node.port), timeout=1.0) as excess:
                    excess.settimeout(1.0)
                    try:
                        data = excess.recv(16)
                        self.assertEqual(data, b"")
                    except (ConnectionResetError, ConnectionAbortedError, OSError):
                        pass
                self.assertLess(time.monotonic() - t0, 0.5)
                deadline = time.monotonic() + 0.5
                while srv.rejected_connections < 1 and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertGreaterEqual(srv.rejected_connections, 1)

                # Wait for stalled handshakes to time out and release slots cleanly.
                time.sleep(0.85)
                client = RemoteNodeClient(
                    node.url,
                    token=node.token,
                    timeout_s=2.0,
                    tls_ca_file=cert_path,
                    tls_fingerprint_sha256=fp,
                )
                health = client.health()
                self.assertEqual(health["node_id"], "node-test")
        finally:
            for s in holders:
                try:
                    s.close()
                except OSError:
                    pass

    # --- Endpoint URL policy ---
    def test_sec_m02_endpoint_policy_matrix_and_migration_guidance(self) -> None:
        for ok_url in (
            "http://127.0.0.1:8080",
            "http://127.0.0.1:8080/",
            "http://localhost:8080",
            "http://[::1]:8080",
            "https://mac-node.local:8443",
            "https://10.0.0.50:8443",
        ):
            self.assertTrue(validate_remote_endpoint_url(ok_url).startswith(("http://", "https://")))
        self.assertEqual(validate_remote_endpoint_url("", allow_empty=True), "")
        with self.assertRaises(ValueError):
            validate_remote_endpoint_url("", allow_empty=False)

        for insecure_http in (
            "http://10.0.0.50:4723",
            "http://192.168.1.25:8080",
            "http://example.com:8080",
            "http://127.0.0.2:8080",
        ):
            with self.assertRaises(ValueError, msg=insecure_http) as ctx:
                validate_remote_endpoint_url(insecure_http)
            msg = str(ctx.exception)
            self.assertIn("Plaintext HTTP is permitted only for loopback", msg)
            self.assertIn("https://", msg)
            self.assertIn("tls_fingerprint_sha256", msg)
            self.assertIn("SSH", msg)

        for bad_url in (
            "ftp://node.lab:21",
            "ssh://mac-node.local",
            "tcp://127.0.0.1:9000",
            "javascript:alert(1)",
            "https://user:pass@mac-node.local:8443",
            "http://user@127.0.0.1:8080",
            "http://0.0.0.0:8080",
            "https://0.0.0.0:8443",
            "https://[::]:8443",
            "http://169.254.169.254/latest/meta-data",
            "https://169.254.169.254:443",
            "https://[fe80::1]:8443",
            "https://[::ffff:169.254.169.254]:8443",
            "https://metadata.google.internal",
            "http://2130706433:8080",
            "http://[::1%25lo0]:8080",
        ):
            with self.assertRaises(ValueError, msg=bad_url):
                validate_remote_endpoint_url(bad_url)

    def test_sec_m02_preexisting_insecure_db_row_fails_closed_across_apis_and_routes(self) -> None:
        captured: list[tuple[dict, int]] = []

        class _FakeHandler:
            def _json(self, obj: dict, status: int = 200) -> None:
                captured.append((obj, status))

        h = _FakeHandler()
        # upsert_host via farm_routes returns 400 with clean message, no traceback.
        self.assertTrue(farm_routes.handle_post(h, "/api/farm/hosts", {
            "id": "bad-http-host",
            "name": "Insecure HTTP Host",
            "platform": "linux",
            "endpoint_url": "http://10.0.0.50:4723",
            "status": "offline",
        }))
        body, status = captured[-1]
        self.assertEqual(status, 400)
        self.assertIn("Plaintext HTTP is permitted only for loopback", body["error"])
        self.assertNotIn("Traceback", json.dumps(body))

        # Simulate a pre-existing insecure saved endpoint already stored in SQLite.
        ts = "2026-12-01T00:00:00.000+00:00"
        conn = sqlite3.connect(str(wb.DATA / "workbench.sqlite3"))
        try:
            conn.execute(
                """INSERT INTO farm_hosts
                   (id, name, platform, endpoint_url, status, qualification_state, qualification_json,
                    tls_fingerprint_sha256, tls_ca_file, last_heartbeat_at,
                    capabilities_json, notes, builtin, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, '{}', '', '', '', '[]', '', 0, ?, ?)""",
                ("legacy-http", "Legacy HTTP Node", "ios", "http://10.0.0.50:4723", "offline", "unqualified", ts, ts),
            )
            conn.commit()
        finally:
            conn.close()

        with mock.patch("socket.create_connection", side_effect=AssertionError("Must never connect!")):
            with self.assertRaises(ValueError) as ctx_p:
                farm_service.probe_host("legacy-http")
            self.assertIn("Plaintext HTTP is permitted only for loopback", str(ctx_p.exception))

            with self.assertRaises(ValueError) as ctx_q:
                farm_service.qualify_host("legacy-http")
            self.assertIn("Plaintext HTTP is permitted only for loopback", str(ctx_q.exception))

            # Ensure qualify_host did NOT leave the row stuck in 'qualifying'.
            row = next(r for r in farm_service.list_hosts() if r["id"] == "legacy-http")
            self.assertEqual(row["qualification_state"], "unqualified")

            # Routes return 400 with clean message.
            self.assertTrue(farm_routes.handle_post(h, "/api/farm/hosts/legacy-http/probe", {}))
            self.assertEqual(captured[-1][1], 400)
            self.assertIn("Plaintext HTTP is permitted only for loopback", captured[-1][0]["error"])

            self.assertTrue(farm_routes.handle_post(h, "/api/farm/hosts/legacy-http/qualify", {}))
            self.assertEqual(captured[-1][1], 400)
            self.assertIn("Plaintext HTTP is permitted only for loopback", captured[-1][0]["error"])

            # RemoteNodeClient & executor also fail closed before connecting.
            with self.assertRaises(ValueError) as ctx_c:
                RemoteNodeClient("http://10.0.0.50:4723", token="t")
            self.assertIn("Plaintext HTTP is permitted only for loopback", str(ctx_c.exception))

            exec_fn = make_remote_node_executor({"id": "legacy-http", "platform": "ios", "endpoint_url": "http://10.0.0.50:4723"})
            with self.assertRaises(ValueError):
                exec_fn({
                    "id": "synthetic", "name": "Synthetic", "scenario_run_id": "r1", "node_id": "n1",
                    "device_id": "d1", "platform": "ios",
                    "steps": [{"action": "synthetic.echo_observation", "inputs": {}}],
                }, "SYNTH-1", self.tmp_dir / "out-insecure", 2.0, threading.Event())

    def test_sec_m02_http_and_https_redirects_refused(self) -> None:
        target_hits = {"count": 0}
        redirect_code = {"value": 302}

        class _RedirectHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

            def _handle(self) -> None:
                if self.path == "/target":
                    target_hits["count"] += 1
                    data = b'{"ok":true}'
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                code = redirect_code["value"]
                self.send_response(code)
                self.send_header("Location", "/target")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                self._handle()

            def do_POST(self) -> None:  # noqa: N802
                self._handle()

        http_srv = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
        http_port = int(http_srv.server_address[1])
        http_thread = threading.Thread(target=http_srv.serve_forever, daemon=True)
        http_thread.start()
        try:
            client = RemoteNodeClient(f"http://127.0.0.1:{http_port}", token="t")
            for code in (301, 302, 303, 307, 308):
                redirect_code["value"] = code
                with self.assertRaises(ValueError, msg=f"HTTP {code} health"):
                    client.health()
                with self.assertRaises(ValueError, msg=f"HTTP {code} submit"):
                    client.submit_job({"action_id": "synthetic.echo_observation"})
                with self.assertRaises(ValueError, msg=f"HTTP {code} artifact"):
                    client.download_artifact("job-1", "out.txt")

            # Executor must fail closed on health redirect without retrying submit_job.
            redirect_code["value"] = 302
            exec_fn = make_remote_node_executor({"id": "redir-node", "platform": "ios", "endpoint_url": f"http://127.0.0.1:{http_port}"})
            with self.assertRaises(ValueError):
                exec_fn({
                    "id": "synthetic", "name": "Synthetic", "scenario_run_id": "r1", "node_id": "n1",
                    "device_id": "d1", "platform": "ios",
                    "steps": [{"action": "synthetic.echo_observation", "inputs": {}}],
                }, "SYNTH-1", self.tmp_dir / "out-redir", 2.0, threading.Event())
            self.assertEqual(target_hits["count"], 0)
        finally:
            http_srv.shutdown()
            http_srv.server_close()
            http_thread.join(timeout=3.0)

        cert_path, _key_path, ctx, fp = self._tls_fixtures()
        https_srv = _BoundedTLSThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler, ssl_context=ctx)
        https_port = int(https_srv.server_address[1])
        https_thread = threading.Thread(target=https_srv.serve_forever, daemon=True)
        https_thread.start()
        try:
            tls_client = RemoteNodeClient(
                f"https://127.0.0.1:{https_port}",
                token="t",
                tls_ca_file=cert_path,
                tls_fingerprint_sha256=fp,
            )
            for code in (301, 302, 303, 307, 308):
                redirect_code["value"] = code
                with self.assertRaises(ValueError, msg=f"HTTPS {code} health"):
                    tls_client.health()
                with self.assertRaises(ValueError, msg=f"HTTPS {code} artifact"):
                    tls_client.download_artifact("job-1", "out.txt")
            self.assertEqual(target_hits["count"], 0)
        finally:
            https_srv.shutdown()
            https_srv.server_close()
            https_thread.join(timeout=3.0)

    # --- Persisted lease recovery ---
    def test_sec_m04_lease_persistence_reconciliation_expiry_and_uncertain_job(self) -> None:
        workdir = self.tmp_dir / "lease-persist"
        with _InProcessNode(workdir, node_id="node-lease-p") as node1:
            c1 = RemoteNodeClient(node1.url, token=node1.token)
            boot1 = node1.runtime.host_boot_id
            code_acq, lease = c1.acquire_lease("dev-1", client_id="owner-a", scenario_run_id="run-1", ttl_s=120)
            self.assertEqual(code_acq, 201)
            lid = lease["lease_id"]
            self.assertEqual(lease["state"], "active")
            self.assertEqual(lease["host_boot_id"], boot1)

            lease_file = workdir / "leases" / _safe_key_filename("dev-1")
            self.assertTrue(lease_file.is_file())
            persisted = json.loads(lease_file.read_text(encoding="utf-8"))
            for field in (
                "lease_id", "device_id", "client_id", "scenario_run_id",
                "acquired_at_utc", "expires_at_utc", "host_boot_id", "state",
            ):
                self.assertIn(field, persisted)
            self.assertEqual(persisted["state"], "active")

        # Simulate an in-flight job on disk before restart.
        inflight_key = "k-inflight-restart"
        inflight_path = workdir / "jobs" / _safe_key_filename(inflight_key)
        inflight_path.parent.mkdir(parents=True, exist_ok=True)
        inflight_job = {
            "contract": "canvas.remote-node/2",
            "job_id": "job-inflight-1",
            "idempotency_key": inflight_key,
            "request_digest": "",
            "node_id": "node-lease-p",
            "scenario_run_id": "run-1",
            "step_id": "s1",
            "attempt_index": 1,
            "device_id": "dev-1",
            "platform": "ios",
            "action_id": "synthetic.echo_observation",
            "correlation_id": "",
            "state": "running",
            "execution_outcome": "running",
            "exit_code": None,
            "source_occurred_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "source_finished_at": "",
            "source_monotonic_seq": 7,
            "observation": {},
            "error": "",
            "artifacts": [],
        }
        inflight_path.write_text(json.dumps(inflight_job), encoding="utf-8")

        # Expired lease written on disk must be cleaned up on restart.
        expired_file = workdir / "leases" / _safe_key_filename("dev-expired")
        past_dt = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat(timespec="milliseconds")
        expired_file.write_text(json.dumps({
            "lease_id": "lease-expired-1",
            "device_id": "dev-expired",
            "client_id": "old-owner",
            "scenario_run_id": "old-run",
            "acquired_at_utc": past_dt,
            "expires_at_utc": past_dt,
            "host_boot_id": "old-boot",
            "state": "active",
        }), encoding="utf-8")

        # Second lease to test DELETE release clearing reconciliation_required.
        del_file = workdir / "leases" / _safe_key_filename("dev-del")
        future_dt = (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat(timespec="milliseconds")
        del_file.write_text(json.dumps({
            "lease_id": "lease-del-1",
            "device_id": "dev-del",
            "client_id": "owner-del",
            "scenario_run_id": "run-del",
            "acquired_at_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "expires_at_utc": future_dt,
            "host_boot_id": "old-boot-del",
            "state": "active",
        }), encoding="utf-8")

        # Restart node with new host_boot_id.
        with _InProcessNode(workdir, node_id="node-lease-p") as node2:
            self.assertNotEqual(node2.runtime.host_boot_id, boot1)
            c2 = RemoteNodeClient(node2.url, token=node2.token)

            # Expired lease cleaned up on restart.
            self.assertFalse(expired_file.exists())
            c_exp, _ = c2.acquire_lease("dev-expired", client_id="new-owner", ttl_s=60)
            self.assertEqual(c_exp, 201)

            # In-flight job recovered as uncertain and never auto-re-executed.
            jc, jrec = c2.get_job("job-inflight-1")
            self.assertEqual(jc, 200)
            self.assertEqual(jrec["state"], "uncertain")
            self.assertEqual(jrec["execution_outcome"], "uncertain")

            # Re-submitting same idempotency_key returns cached uncertain job (no replay).
            rc_dup, jdup = c2.submit_job({
                "node_id": "node-lease-p",
                "scenario_run_id": "run-1",
                "step_id": "s1",
                "device_id": "dev-1",
                "idempotency_key": inflight_key,
                "action_id": "synthetic.echo_observation",
            })
            self.assertEqual(rc_dup, 200)
            self.assertTrue(jdup["deduplicated"])
            self.assertEqual(jdup["state"], "uncertain")

            # Persisted lease on dev-1 is now reconciliation_required and persisted to disk.
            self.assertEqual(json.loads(lease_file.read_text(encoding="utf-8"))["state"], "reconciliation_required")

            # Competing POST /v1/leases (both different owner and same owner) -> 409 device_reconciliation_required.
            for cid, srun in (("owner-b", "run-2"), ("owner-a", "run-1")):
                code_l, err_l = c2.acquire_lease("dev-1", client_id=cid, scenario_run_id=srun, ttl_s=60)
                self.assertEqual(code_l, 409)
                self.assertEqual(err_l.get("error_code"), "device_reconciliation_required")

            # Competing POST /v1/jobs (without lease, wrong lease, and even old lease_id) -> 409 device_reconciliation_required.
            for sup_lid in (None, "lease-wrong", lid):
                code_j, err_j = c2.submit_job({
                    "node_id": "node-lease-p",
                    "scenario_run_id": "run-2",
                    "step_id": "s2",
                    "device_id": "dev-1",
                    "idempotency_key": f"k-blk-{sup_lid}",
                    "action_id": "synthetic.echo_observation",
                }, lease_id=sup_lid)
                self.assertEqual(code_j, 409)
                self.assertEqual(err_j.get("error_code"), "device_reconciliation_required")

            # Unauthenticated reconcile -> 401.
            req_unauth = Request(
                f"{node2.url}/v1/leases/{lid}/reconcile",
                data=json.dumps({"client_id": "op-1", "resolution": "release"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as ctx_401:
                urlopen(req_unauth, timeout=2.0)
            self.assertEqual(ctx_401.exception.code, 401)

            # Invalid resolution -> 400.
            bad_res_code, _ = c2.reconcile_lease(lid, client_id="op-1", resolution="force_skip")
            self.assertEqual(bad_res_code, 400)

            # Valid reconcile clears block and removes file.
            ok_rec_code, ok_rec = c2.reconcile_lease(lid, client_id="op-1", resolution="confirm_clear", note="device idle")
            self.assertEqual(ok_rec_code, 200)
            self.assertTrue(ok_rec["reconciled"])
            self.assertFalse(lease_file.exists())

            # Now acquire & submit succeed cleanly on dev-1.
            c_new, new_lease = c2.acquire_lease("dev-1", client_id="owner-b", scenario_run_id="run-3", ttl_s=60)
            self.assertEqual(c_new, 201)
            c_job, _ = c2.submit_job({
                "node_id": "node-lease-p",
                "scenario_run_id": "run-3",
                "step_id": "s3",
                "device_id": "dev-1",
                "idempotency_key": "k-after-reconcile",
                "action_id": "synthetic.echo_observation",
            }, lease_id=new_lease["lease_id"])
            self.assertEqual(c_job, 202)

            # DELETE /v1/leases/<id> must refuse a reconciliation_required lease until reconciled.
            del_blk, err_d = c2.acquire_lease("dev-del", client_id="owner-x", ttl_s=60)
            self.assertEqual(del_blk, 409)
            self.assertEqual(err_d.get("error_code"), "device_reconciliation_required")
            d_code, d_obj = c2.release_lease("lease-del-1")
            self.assertEqual(d_code, 409)
            self.assertEqual(d_obj.get("error_code"), "device_reconciliation_required")
            self.assertTrue(del_file.exists())
            rec_code, rec_obj = c2.reconcile_lease(
                "lease-del-1",
                client_id="owner-x",
                resolution="release",
                note="Confirmed idle before re-lease.",
            )
            self.assertEqual(rec_code, 200)
            self.assertEqual(rec_obj["state"], "released")
            self.assertFalse(del_file.exists())
            re_code, _ = c2.acquire_lease("dev-del", client_id="owner-x", ttl_s=60)
            self.assertEqual(re_code, 201)

            events = c2.events(limit=200)["events"]
            ev_types = {e["event_type"] for e in events}
            self.assertIn("lease.reconciliation_required", ev_types)
            self.assertIn("lease.reconciled", ev_types)
            self.assertIn("lease.expired", ev_types)
            self.assertIn("job.recovered_uncertain", ev_types)

    # --- Exchange lock PID check ---
    def test_sec_l01_exchange_lock_preserves_live_pid_and_clears_dead_or_corrupt(self) -> None:
        exch_file = self.tmp_dir / "exchange.json"
        lock_path = exch_file.parent / f".{exch_file.name}.lock"
        rt = RemoteNodeRuntime(node_id="node-lock", platform_target="ios", workdir=self.tmp_dir / "lock-w", exchange_file=exch_file)

        # 1. Fresh lock is never broken even if corrupt.
        lock_path.write_text("corrupt{", encoding="utf-8")
        self.assertFalse(_should_break_stale_exchange_lock(lock_path, max_age_s=10.0))

        # 2. Old lock held by LIVE PID (this process) must NOT be broken.
        old_ts = time.time() - 60.0
        lock_path.write_text(json.dumps({"pid": os.getpid(), "created_ts": old_ts}), encoding="utf-8")
        os.utime(lock_path, (old_ts, old_ts))
        self.assertTrue(_pid_alive(os.getpid()))
        self.assertFalse(_should_break_stale_exchange_lock(lock_path, max_age_s=10.0))
        with mock.patch("puma_canvas.remote_node.time.sleep", return_value=None):
            with self.assertRaises(TimeoutError):
                rt._exchange_append("CORR-LIVE", {"msg": "blocked"})
        self.assertTrue(lock_path.is_file(), "Live-PID exchange lock must be preserved!")

        # 3. Old lock held by confirmed DEAD PID IS cleared and append succeeds.
        dead_proc = subprocess.run([sys.executable, "-c", "pass"], check=True)
        dead_pid = int(dead_proc.pid) if hasattr(dead_proc, "pid") else 0
        if dead_pid <= 0:
            p = subprocess.Popen([sys.executable, "-c", "pass"])
            p.wait(timeout=5)
            dead_pid = int(p.pid)
        self.assertFalse(_pid_alive(dead_pid))
        lock_path.write_text(json.dumps({"pid": dead_pid, "created_ts": old_ts}), encoding="utf-8")
        os.utime(lock_path, (old_ts, old_ts))
        self.assertTrue(_should_break_stale_exchange_lock(lock_path, max_age_s=10.0))
        rt._exchange_append("CORR-DEAD", {"msg": "recovered"})
        self.assertFalse(lock_path.exists())
        self.assertIn("CORR-DEAD", json.loads(exch_file.read_text(encoding="utf-8"))["messages"])

        # 4. Old corrupt/unreadable lock IS cleared and append succeeds.
        lock_path.write_text("not-json{{{", encoding="utf-8")
        os.utime(lock_path, (old_ts, old_ts))
        self.assertTrue(_should_break_stale_exchange_lock(lock_path, max_age_s=10.0))
        rt._exchange_append("CORR-CORRUPT", {"msg": "recovered-corrupt"})
        self.assertFalse(lock_path.exists())
        self.assertIn("CORR-CORRUPT", json.loads(exch_file.read_text(encoding="utf-8"))["messages"])

        # 5. Verify _exchange_append writes JSON {"pid", "created_ts"} into the lock file.
        seen_lock_payload: dict = {}
        orig_read = rt._exchange_read

        def _capture_lock():
            if lock_path.is_file():
                seen_lock_payload.update(json.loads(lock_path.read_text(encoding="utf-8")))
            return orig_read()

        with mock.patch.object(rt, "_exchange_read", side_effect=_capture_lock):
            rt._exchange_append("CORR-JSON", {"msg": "check"})
        self.assertEqual(seen_lock_payload.get("pid"), os.getpid())
        self.assertIsInstance(seen_lock_payload.get("created_ts"), (int, float))

    def test_release_lease_refuses_reconciliation_required_and_reuse_addr_policy(self) -> None:
        from puma_canvas.remote_node import _BoundedTLSThreadingHTTPServer

        self.assertEqual(_BoundedTLSThreadingHTTPServer.allow_reuse_address, os.name != "nt")
        workdir = self.tmp_dir / "node-rel-guard"
        rt = RemoteNodeRuntime(
            node_id="node-rel-guard",
            platform_target="ios",
            workdir=workdir,
            auth_token="tok-rel-guard",
        )
        acquired, st = rt.acquire_lease({
            "device_id": "dev-rel-1",
            "client_id": "ctrl-a",
            "scenario_run_id": "srun-rel-1",
            "ttl_s": 120,
        })
        self.assertEqual(st, 201)
        lid = acquired["lease_id"]

        # Simulate node restart recovering lease into reconciliation_required.
        restarted = RemoteNodeRuntime(
            node_id="node-rel-guard",
            platform_target="ios",
            workdir=workdir,
            auth_token="tok-rel-guard",
        )
        blocked, st_del = restarted.release_lease(lid)
        self.assertEqual(st_del, 409)
        self.assertEqual(blocked["error_code"], "device_reconciliation_required")

        # Competing acquire stays blocked until explicit reconciliation.
        comp, st_comp = restarted.acquire_lease({
            "device_id": "dev-rel-1",
            "client_id": "ctrl-b",
            "scenario_run_id": "srun-rel-2",
            "ttl_s": 120,
        })
        self.assertEqual(st_comp, 409)
        self.assertEqual(comp["error_code"], "device_reconciliation_required")

        reconciled, st_rec = restarted.reconcile_lease(lid, {
            "client_id": "ctrl-a",
            "resolution": "release",
            "note": "Confirmed idle.",
        })
        self.assertEqual(st_rec, 200)
        self.assertEqual(reconciled["state"], "released")
        fresh, st_fresh = restarted.acquire_lease({
            "device_id": "dev-rel-1",
            "client_id": "ctrl-b",
            "scenario_run_id": "srun-rel-2",
            "ttl_s": 120,
        })
        self.assertEqual(st_fresh, 201)
        self.assertEqual(fresh["state"], "active")


if __name__ == "__main__":
    unittest.main()
