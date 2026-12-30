"""Tests for canvas.remote-node/2, TLS pinning, leases, qualification, and farm lifecycle."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import workbench as wb
from puma_canvas import farm_routes, farm_service
from puma_canvas.remote_client import RemoteNodeClient, make_remote_node_executor
from puma_canvas.remote_node import (
    CONTRACT_VERSION,
    LEGACY_CONTRACT_VERSION,
    SUPPORTED_CONTRACTS,
    RemoteNodeRuntime,
    build_ssl_context,
    cert_sha256_fingerprint,
    compute_qualification_state,
    probe_host_capabilities,
    validate_native_ios_enablement,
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
    """Generate a temporary self-signed loopback cert with SAN IP:127.0.0.1,DNS:localhost."""
    cert_path = out_dir / "node.crt.pem"
    key_path = out_dir / "node.key.pem"
    try:
        from datetime import datetime, timedelta, timezone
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


def _spawn_node(
    workdir: Path,
    *,
    node_id: str = "node-fnd-1",
    platform: str = "ios",
    token: str = "super-secret-node-token-99",
    tls_cert: Path | None = None,
    tls_key: Path | None = None,
    enable_native_ios: bool = False,
) -> tuple[subprocess.Popen, dict]:
    env = dict(os.environ)
    if token:
        env["PUMA_NODE_TOKEN"] = token
    else:
        env.pop("PUMA_NODE_TOKEN", None)
    cmd = [
        sys.executable, "-m", "puma_canvas.remote_node",
        "--host", "127.0.0.1", "--port", "0",
        "--node-id", node_id,
        "--platform", platform,
        "--workdir", str(workdir),
    ]
    if tls_cert is not None and tls_key is not None:
        cmd.extend(["--tls-cert", str(tls_cert), "--tls-key", str(tls_key)])
    if enable_native_ios:
        cmd.append("--enable-native-ios")
    proc = subprocess.Popen(
        cmd, cwd=str(REPO_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    assert proc.stdout is not None
    line = proc.stdout.readline().strip()
    if not line:
        err = proc.stderr.read() if proc.stderr else ""
        proc.kill()
        raise RuntimeError(f"Node failed to start: {err}")
    return proc, json.loads(line)


def _stop_node(proc: subprocess.Popen | None) -> None:
    if proc is not None:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def _make_fake_doctor_report(statuses: list[tuple[str, str, bool, str]], overall: str = "passed") -> dict:
    checks = [
        {
            "id": cid,
            "domain": domain,
            "status": status,
            "blocking": blocking,
            "severity": "info" if status == "passed" else "error",
        }
        for cid, status, blocking, domain in statuses
    ]
    blocking_failed = sum(1 for c in checks if c["blocking"] and c["status"] in {"failed", "blocked"})
    blocking_unknown = sum(1 for c in checks if c["blocking"] and c["status"] in {"unknown", "not_tested"})
    return {
        "schema_version": "canvas.doctor/2",
        "overall_status": overall,
        "physical_transport_qualified": False,
        "host_arch": "AMD64",
        "runtime_metadata": {"python_version": "3.12.0", "in_venv": True, "source": "test"},
        "summary": {
            "total_checks": len(checks),
            "blocking_failed_count": blocking_failed,
            "blocking_unknown_count": blocking_unknown,
        },
        "readiness": {
            "application_available": {"status": overall, "blocking_checks": [], "summary": "test"},
            "node_readiness": {"status": overall, "blocking_checks": [], "summary": "test"},
            "device_detection": {"status": overall, "blocking_checks": [], "summary": "test"},
            "mission_compatibility": {"status": overall, "blocking_checks": [], "summary": "test"},
        },
        "checks": checks,
    }


class TestFoundationNodes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-fnd-nodes-")
        self.tmp_dir = Path(self._tmp.name)
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        self._orig_token = os.environ.get("PUMA_NODE_TOKEN")
        wb.DATA = self.tmp_dir / "controller-data"
        wb.DATA.mkdir(parents=True, exist_ok=True)
        wb.PREVIEW_ONLY = False
        wb.setup()
        farm_service.ensure_schema()
        os.environ["PUMA_NODE_TOKEN"] = "super-secret-node-token-99"
        self._procs: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        for p in self._procs:
            _stop_node(p)
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        if self._orig_token is None:
            os.environ.pop("PUMA_NODE_TOKEN", None)
        else:
            os.environ["PUMA_NODE_TOKEN"] = self._orig_token
        self._tmp.cleanup()

    def test_minimal_unauthenticated_health_and_strict_401_boundaries(self) -> None:
        proc, info = _spawn_node(self.tmp_dir / "auth-node", node_id="node-auth")
        self._procs.append(proc)
        url = info["url"]

        # Unauthenticated /health exposes ONLY minimal non-sensitive fields
        with urlopen(Request(url + "/health", method="GET"), timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            anon_health = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(
            set(anon_health.keys()),
            {"ok", "contract", "supported_contracts", "node_id", "status"},
        )
        self.assertEqual(anon_health["contract"], CONTRACT_VERSION)
        self.assertEqual(anon_health["supported_contracts"], list(SUPPORTED_CONTRACTS))
        for sensitive in ("pid", "host_os", "host_boot_id", "monotonic_seq", "capabilities", "persisted_jobs"):
            self.assertNotIn(sensitive, anon_health)

        # Authenticated /health includes runtime metadata
        auth_client = RemoteNodeClient(url, token="super-secret-node-token-99")
        auth_health = auth_client.health()
        self.assertEqual(int(auth_health["pid"]), int(info["pid"]))
        self.assertIn("host_os", auth_health)
        self.assertIn("host_boot_id", auth_health)
        self.assertIn("monotonic_seq", auth_health)

        # Protected endpoints MUST reject unauthenticated calls with HTTP 401
        protected = [
            ("GET", "/capabilities", None),
            ("POST", "/qualify", b"{}"),
            ("POST", "/v1/jobs", b"{}"),
            ("GET", "/v1/jobs/job-none", None),
            ("POST", "/v1/jobs/job-none/cancel", b"{}"),
            ("GET", "/v1/jobs/job-none/artifacts/out.txt", None),
            ("POST", "/v1/leases", b"{}"),
            ("DELETE", "/v1/leases/lease-none", None),
            ("GET", "/v1/events", None),
        ]
        for method, path, data in protected:
            hdrs = {"Content-Type": "application/json"} if data is not None else {}
            req = Request(url + path, data=data, headers=hdrs, method=method)
            with self.assertRaises(HTTPError, msg=f"{method} {path} should return 401") as ctx:
                urlopen(req, timeout=3)
            self.assertEqual(ctx.exception.code, 401, f"Expected 401 for {method} {path}")

    def test_nine_lifecycle_states_and_honest_qualification_invariants(self) -> None:
        expected_states = (
            "discovered",
            "registered",
            "unqualified",
            "qualifying",
            "qualified",
            "degraded",
            "busy",
            "offline",
            "blocked",
        )
        self.assertEqual(farm_service.VALID_HOST_QUALIFICATION_STATES, expected_states)

        # Direct qualification_state='qualified' via upsert_host must be refused
        with self.assertRaises(ValueError):
            farm_service.upsert_host({
                "id": "host-forge",
                "name": "Forged Qualified Host",
                "platform": "ios",
                "endpoint_url": "http://127.0.0.1:9",
                "qualification_state": "qualified",
            })

        # Bearer tokens must never be accepted into SQLite
        with self.assertRaises(ValueError):
            farm_service.upsert_host({
                "id": "host-sec",
                "name": "Bad Token Host",
                "platform": "ios",
                "endpoint_url": "http://127.0.0.1:9",
                "bearer_token": "never-persist",
            })

        # Verify all non-qualified states can be persisted except forged 'qualified'
        for st in expected_states:
            if st == "qualified":
                continue
            rec, _ = farm_service.upsert_host({
                "id": "host-states",
                "name": "Lifecycle Test Host",
                "platform": "ios",
                "endpoint_url": "http://127.0.0.1:9",
                "qualification_state": st,
            })
            self.assertEqual(rec["qualification_state"], st)

        # compute_qualification_state invariants
        st_fail, _ = compute_qualification_state(_make_fake_doctor_report([("C1", "failed", True, "host")], "failed"))
        self.assertEqual(st_fail, "blocked")
        st_blk, _ = compute_qualification_state(_make_fake_doctor_report([("C1", "blocked", True, "host")], "blocked"))
        self.assertEqual(st_blk, "blocked")
        st_unk, _ = compute_qualification_state(_make_fake_doctor_report([("C1", "unknown", True, "host")], "unknown"))
        self.assertEqual(st_unk, "unqualified")
        st_nt, _ = compute_qualification_state(_make_fake_doctor_report([("C1", "not_tested", True, "host")], "not_tested"))
        self.assertEqual(st_nt, "unqualified")
        st_warn, _ = compute_qualification_state(_make_fake_doctor_report([
            ("C1", "passed", True, "host"),
            ("C2", "warning", False, "python"),
        ], "warning"))
        self.assertEqual(st_warn, "degraded")
        st_pass, _ = compute_qualification_state(_make_fake_doctor_report([("C1", "passed", True, "host")], "passed"))
        self.assertEqual(st_pass, "qualified")

        # Built-in local endpoint reassignment stays refused
        with self.assertRaises(ValueError):
            farm_service.upsert_host({"id": "local", "name": "Local", "endpoint_url": "http://127.0.0.1:9999"})

    def test_pumapy_version_pin_check_in_capabilities(self) -> None:
        mismatch = probe_host_capabilities(
            platform_target="ios",
            host_os_override="Windows",
            puma_version_probe=lambda: "7.2.0",
        )
        self.assertFalse(mismatch["pumapy_version_matches_pin"])
        self.assertFalse(mismatch["tools"]["pumapy"]["matches_pin"])
        self.assertIn("pumapy_version_mismatch", mismatch["missing_prerequisites"])

        matched = probe_host_capabilities(
            platform_target="ios",
            host_os_override="Windows",
            puma_version_probe=lambda: "7.1.0",
        )
        self.assertTrue(matched["pumapy_version_matches_pin"])
        self.assertNotIn("pumapy_version_mismatch", matched["missing_prerequisites"])

    def test_exclusive_device_leases_conflict_expiry_and_release(self) -> None:
        proc, info = _spawn_node(self.tmp_dir / "lease-node", node_id="node-lease")
        self._procs.append(proc)
        client = RemoteNodeClient(info["url"], token="super-secret-node-token-99")

        # Invalid TTL rejected
        bad_code, _ = client.acquire_lease("dev-1", client_id="owner-a", ttl_s=1801)
        self.assertEqual(bad_code, 400)
        bad_code2, _ = client.acquire_lease("dev-1", client_id="owner-a", ttl_s=0)
        self.assertEqual(bad_code2, 400)

        # Acquire exclusive lease
        code_acq, lease = client.acquire_lease("dev-1", client_id="owner-a", scenario_run_id="run-1", ttl_s=120)
        self.assertEqual(code_acq, 201)
        lid = lease["lease_id"]

        # Conflict from another owner -> 409
        code_conf, _ = client.acquire_lease("dev-1", client_id="owner-b", scenario_run_id="run-2", ttl_s=120)
        self.assertEqual(code_conf, 409)

        # Job targeting leased device without/mismatched lease_id -> 409
        code_jbad, _ = client.submit_job({
            "node_id": "node-lease",
            "scenario_run_id": "run-2",
            "step_id": "s1",
            "device_id": "dev-1",
            "idempotency_key": "k-lease-bad",
            "action_id": "synthetic.echo_observation",
            "lease_id": "lease-wrong",
        })
        self.assertEqual(code_jbad, 409)

        # Job with matching lease_id -> accepted (202)
        code_jok, job_ok = client.submit_job({
            "node_id": "node-lease",
            "scenario_run_id": "run-1",
            "step_id": "s1",
            "device_id": "dev-1",
            "idempotency_key": "k-lease-ok",
            "action_id": "synthetic.echo_observation",
        }, lease_id=lid)
        self.assertEqual(code_jok, 202)
        self.assertEqual(job_ok["lease_id"], lid)

        # Release lease and confirm subsequent job without lease succeeds
        code_rel, rel = client.release_lease(lid)
        self.assertEqual(code_rel, 200)
        self.assertTrue(rel["released"])

        code_rel2, _ = client.release_lease(lid)
        self.assertEqual(code_rel2, 404)

        # Lease expiry cleanup
        code_exp, lease_short = client.acquire_lease("dev-exp", client_id="owner-a", ttl_s=1)
        self.assertEqual(code_exp, 201)
        time.sleep(1.15)
        code_reacq, lease_after = client.acquire_lease("dev-exp", client_id="owner-b", ttl_s=120)
        self.assertEqual(code_reacq, 201)
        self.assertNotEqual(lease_short["lease_id"], lease_after["lease_id"])

    def test_mission_sha256_validation_and_secret_free_audit_events(self) -> None:
        proc, info = _spawn_node(self.tmp_dir / "audit-node", node_id="node-audit")
        self._procs.append(proc)
        secret = "super-secret-node-token-99"
        client = RemoteNodeClient(info["url"], token=secret)

        # Invalid mission_sha256 rejected with 400
        for bad_hash in ("not-hex", "A" * 64, "a" * 63):
            code_bad, _ = client.submit_job({
                "node_id": "node-audit",
                "scenario_run_id": "run-m",
                "step_id": "s1",
                "device_id": "dev-m",
                "idempotency_key": f"k-bad-{len(bad_hash)}-{bad_hash[:2]}",
                "action_id": "synthetic.echo_observation",
                "mission_sha256": bad_hash,
            })
            self.assertEqual(code_bad, 400)

        # Valid 64-char lowercase hex echoed in job and /v1/events
        valid_sha = hashlib.sha256(b"mission-spec-v2").hexdigest()
        code_ok, rec = client.submit_job({
            "contract": LEGACY_CONTRACT_VERSION,
            "node_id": "node-audit",
            "scenario_run_id": "run-m",
            "step_id": "s1",
            "device_id": "dev-m",
            "idempotency_key": "k-mission-ok",
            "action_id": "synthetic.echo_observation",
            "mission_sha256": valid_sha,
        })
        self.assertEqual(code_ok, 202)
        self.assertEqual(rec["mission_sha256"], valid_sha)
        self.assertEqual(rec["contract"], LEGACY_CONTRACT_VERSION)

        # Wait briefly for completion event
        time.sleep(0.15)
        ev_resp = client.events(limit=100)
        events_json = json.dumps(ev_resp)
        self.assertIn(valid_sha, events_json)
        self.assertNotIn(secret, events_json)
        self.assertNotIn("Authorization", events_json)
        ev_types = {e["event_type"] for e in ev_resp["events"]}
        self.assertIn("node.started", ev_types)
        self.assertIn("job.submitted", ev_types)
        self.assertIn("job.completed", ev_types)

    def test_qualify_host_readiness_pillars_routes_and_native_ios_refusal(self) -> None:
        proc, info = _spawn_node(self.tmp_dir / "qual-node", node_id="node-qual", platform="ios")
        self._procs.append(proc)
        farm_service.upsert_host({
            "id": "node-qual",
            "name": "Qualification Node",
            "platform": "ios",
            "endpoint_url": info["url"],
            "status": "offline",
        })

        # Qualify via service
        qres = farm_service.qualify_host("node-qual", timeout_s=15.0, platform_filter="ios")
        self.assertEqual(qres["host"]["status"], "online")
        self.assertIn(qres["host"]["qualification_state"], farm_service.VALID_HOST_QUALIFICATION_STATES)
        # Never qualified when doctor blocking checks fail/unverified
        readiness = farm_service.get_host_readiness("node-qual")
        expected_pillars = {
            "application_available",
            "node_readiness",
            "device_detection",
            "session_health",
            "mission_compatibility",
        }
        self.assertEqual(set(readiness["pillars"].keys()), expected_pillars)
        if qres["host"]["qualification_state"] != "qualified":
            self.assertFalse(readiness["overall_qualified"])
            self.assertTrue(len(readiness["blocking_issues"]) > 0)

        # Verify farm_routes endpoints dispatch cleanly
        captured: list[tuple[dict, int]] = []

        class _FakeHandler:
            def _json(self, obj: dict, status: int = 200) -> None:
                captured.append((obj, status))

        h = _FakeHandler()
        self.assertTrue(farm_routes.handle_get(h, "/api/farm/hosts/node-qual/readiness", {}))
        self.assertEqual(captured[-1][1], 200)
        self.assertEqual(set(captured[-1][0]["pillars"].keys()), expected_pillars)

        self.assertTrue(farm_routes.handle_post(h, "/api/farm/hosts/node-qual/qualify", {"platform_filter": "ios", "timeout_s": 15}))
        self.assertEqual(captured[-1][1], 200)
        self.assertIn("qualification", captured[-1][0])

        # --enable-native-ios refused on non-Darwin OS
        if sys.platform != "darwin":
            ok, reason, meta = validate_native_ios_enablement("node-ios-win")
            self.assertFalse(ok)
            self.assertIn("Darwin", reason)
            self.assertEqual(meta["qualification_state"], "blocked")
            with self.assertRaises(RuntimeError):
                RemoteNodeRuntime(
                    node_id="node-ios-win",
                    platform_target="ios",
                    workdir=self.tmp_dir / "ios-refuse",
                    enable_native_ios=True,
                )

    def test_non_synthetic_channel_does_not_force_is_synthetic_true(self) -> None:
        fake_resp = {
            "contract": CONTRACT_VERSION,
            "job_id": "job-live-1",
            "node_id": "node-live",
            "pid": 4321,
            "host_boot_id": "boot123",
            "host_os": "Darwin",
            "platform": "ios",
            "state": "passed",
            "execution_outcome": "returned",
            "artifacts": [],
            "observation": {"returned": True},
            "source_occurred_at": "2026-12-29T12:00:00.000+00:00",
            "source_finished_at": "2026-12-29T12:00:01.000+00:00",
            "source_monotonic_seq": 1,
        }
        with mock.patch.object(RemoteNodeClient, "health", return_value={"contract": CONTRACT_VERSION, "node_id": "node-live"}), \
             mock.patch.object(RemoteNodeClient, "submit_job", return_value=(200, fake_resp)):
            exec_fn = make_remote_node_executor({"id": "node-live", "platform": "ios", "endpoint_url": "http://127.0.0.1:9"})
            out_dir = self.tmp_dir / "non-syn-out"
            comp = exec_fn({
                "id": "safari",
                "name": "Safari",
                "execution_channel": "ios_native",
                "scenario_run_id": "r-live-1",
                "node_id": "st-1",
                "device_id": "dev-ios-1",
                "platform": "ios",
                "steps": [{"action": "ios.safari.open", "inputs": {}}],
            }, "SYNTH-IOS", out_dir, 5.0, threading.Event())
        self.assertEqual(comp.exit_code, 0)
        rep = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
        self.assertFalse(rep["metadata"]["is_synthetic_simulation"])
        self.assertEqual(rep["metadata"]["execution_channel"], "ios_native")

    def test_tls_loopback_pinning_and_fail_closed_verification(self) -> None:
        cert_dir = self.tmp_dir / "tls"
        cert_dir.mkdir(parents=True, exist_ok=True)
        cert_path, key_path, source = _generate_self_signed_cert(cert_dir)
        if cert_path is None or key_path is None:
            self.skipTest(f"TLS cert generation unavailable: {source}")

        # Verify server SSL context enforces TLS 1.2+
        ctx = build_ssl_context(cert_path, key_path)
        self.assertEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_2)

        # CLI refuses TLS without Bearer token
        cli_check = subprocess.run(
            [
                sys.executable, "-m", "puma_canvas.remote_node",
                "--host", "127.0.0.1", "--port", "0",
                "--node-id", "node-tls-notok",
                "--workdir", str(self.tmp_dir / "tls-notok"),
                "--tls-cert", str(cert_path),
                "--tls-key", str(key_path),
            ],
            cwd=str(REPO_ROOT),
            env={k: v for k, v in os.environ.items() if k != "PUMA_NODE_TOKEN"},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertNotEqual(cli_check.returncode, 0)

        proc, info = _spawn_node(
            self.tmp_dir / "tls-node",
            node_id="node-tls",
            tls_cert=cert_path,
            tls_key=key_path,
        )
        self._procs.append(proc)
        self.assertTrue(info["url"].startswith("https://"))
        self.assertTrue(info["tls_enabled"])
        expected_fp = cert_sha256_fingerprint(cert_path)
        self.assertEqual(info["tls_cert_sha256"], expected_fp)

        # 1. Valid CA + matching SHA-256 pin succeeds
        pinned_client = RemoteNodeClient(
            info["url"],
            token="super-secret-node-token-99",
            tls_ca_file=cert_path,
            tls_fingerprint_sha256=expected_fp,
        )
        h = pinned_client.health()
        self.assertEqual(h["node_id"], "node-tls")
        self.assertTrue(h["tls_enabled"])

        # 2. Wrong SHA-256 pin fails closed
        wrong_pin_client = RemoteNodeClient(
            info["url"],
            token="super-secret-node-token-99",
            tls_ca_file=cert_path,
            tls_fingerprint_sha256="0" * 64,
        )
        with self.assertRaises(ssl.SSLError):
            wrong_pin_client.health()

        # 3. Untrusted cert (no CA file) fails closed
        untrusted_client = RemoteNodeClient(info["url"], token="super-secret-node-token-99")
        with self.assertRaises(ssl.SSLError):
            untrusted_client.health()

        # 4. farm_service stores pin/CA without secrets and probes over TLS cleanly
        farm_service.upsert_host({
            "id": "node-tls",
            "name": "TLS Loopback Node",
            "platform": "ios",
            "endpoint_url": info["url"],
            "tls_ca_file": str(cert_path),
            "tls_fingerprint_sha256": expected_fp,
            "status": "offline",
        })
        probe = farm_service.probe_host("node-tls")
        self.assertTrue(probe["reachable"], f"TLS probe failed: {probe.get('error')}")
        self.assertEqual(probe["host"]["status"], "online")

    def test_backward_compatibility_with_v1_health_and_payload(self) -> None:
        proc, info = _spawn_node(self.tmp_dir / "v1-node", node_id="node-v1")
        self._procs.append(proc)
        client = RemoteNodeClient(info["url"], token="super-secret-node-token-99")
        code, rec = client.submit_job({
            "contract": "canvas.remote-node/1",
            "node_id": "node-v1",
            "scenario_run_id": "r-v1",
            "step_id": "s1",
            "device_id": "d-v1",
            "idempotency_key": "k-v1",
            "action_id": "synthetic.echo_observation",
            "parameters": {"value": "legacy-ok"},
        })
        self.assertEqual(code, 202)
        self.assertEqual(rec["contract"], "canvas.remote-node/1")

        # Unsupported contract rejected with 400
        bad_code, _ = client.submit_job({
            "contract": "canvas.remote-node/99",
            "node_id": "node-v1",
            "scenario_run_id": "r-v1",
            "step_id": "s2",
            "device_id": "d-v1",
            "idempotency_key": "k-v99",
            "action_id": "synthetic.echo_observation",
        })
        self.assertEqual(bad_code, 400)

        # probe_host accepts legacy canvas.remote-node/1 /health response
        farm_service.upsert_host({
            "id": "node-legacy-mock",
            "name": "Legacy Mock Node",
            "platform": "ios",
            "endpoint_url": "http://127.0.0.1:9",
            "status": "offline",
        })
        with mock.patch.object(
            RemoteNodeClient,
            "health",
            return_value={"ok": True, "contract": "canvas.remote-node/1", "node_id": "node-legacy-mock"},
        ), mock.patch.object(
            RemoteNodeClient,
            "capabilities",
            return_value={"capabilities": ["synthetic.echo_observation"]},
        ):
            probe = farm_service.probe_host("node-legacy-mock")
        self.assertTrue(probe["reachable"])
        self.assertEqual(probe["host"]["status"], "online")


if __name__ == "__main__":
    unittest.main()
