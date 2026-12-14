"""Local HTTP entry point for PUMA Canvas."""

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import action_catalog
import compatibility_execution
import blueprints
import export
import farm_domain
import integration_hub
import location_provider
import presentation_catalog
import preview_seed
import scenario_engine
import session_recorder
import upstream_updates
import workbench as wb

TOKEN = secrets.token_urlsafe(32)
STATIC = wb.PROJECT / "ui"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
       "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

APP_ICON_NAME = re.compile(r"registry\.json|[a-z0-9_]{1,64}\.png")
SOFT_SOUND_NAME = re.compile(r"[a-z0-9-]{1,48}\.(?:mp3|ogg)")
GTL_LOG_NAMES = frozenset({"puma_gtl.log", "puma_native_gtl.log"})
CAPTURE_MAX_BYTES = 24 * 1024 * 1024

SERVE = {
    "/": ("canvas.html", "text/html"),
    "/canvas.css": ("canvas.css", "text/css"),
    "/canvas.js": ("canvas.js", "text/javascript"),
    "/upstream-updates.js": ("upstream-updates.js", "text/javascript"),
    "/pickers.js": ("pickers.js", "text/javascript"),
    "/uisfx-soft.js": ("uisfx-soft.js", "text/javascript"),
    "/vendor/leaflet/leaflet.js": ("vendor/leaflet/leaflet.js", "text/javascript"),
    "/vendor/leaflet/leaflet.css": ("vendor/leaflet/leaflet.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/components.js": ("components.js", "text/javascript"),
    "/icons.js": ("icons.js", "text/javascript"),
    "/views-devices.js": ("views-devices.js", "text/javascript"),
    "/views-automation.js": ("views-automation.js", "text/javascript"),
    "/puma-classic.css": ("puma-classic.css", "text/css"),
    "/styles.css": ("puma-classic.css", "text/css"),
    "/classic.css": ("puma-classic.css", "text/css"),
    "/assets/mascot.png": ("assets/mascot.png", "image/png"),
    "/assets/canvas-mark.png": ("assets/canvas-mark.png", "image/png"),
    "/favicon.ico": ("assets/mascot.png", "image/png"),
    "/assets/puma-classic.tokens.json": ("assets/puma-classic.tokens.json", "application/json"),
}


class FarmHTTPServer(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR lets a second process bind an already-listening port silently.
    allow_reuse_address = os.name != "nt"
    request_queue_size = 64

    def __init__(self, *args, **kwargs):
        self.upstream_checker = upstream_updates.build_checker()
        super().__init__(*args, **kwargs)


class Handler(BaseHTTPRequestHandler):
    def _send(self, body: bytes, media: str, status: int = 200, filename: str = "", cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            # A browser may cancel pending requests when it switches views or closes.
            self.close_connection = True

    def _json(self, payload: object, status: int = 200) -> None:
        self._send(json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

    def _trusted(self) -> bool:
        host = f"127.0.0.1:{self.server.server_port}"
        return self.headers.get("Host") == host and self.headers.get("Origin", f"http://{host}") == f"http://{host}"

    def _handle(self, action) -> None:
        if not self._trusted():
            self._json({"error": "Open PUMA Canvas using its 127.0.0.1 address."}, 403)
            return
        parsed = urlsplit(self.path)
        route = parsed.path.rstrip("/") or "/"
        query = {k: v[0] if len(v) == 1 else v for k, v in parse_qs(parsed.query).items()}
        try:
            action(route, query)
        except wb.ConflictError as err:
            self._json({"error": str(err), "current": err.current}, 409)
        except PermissionError as err:
            self._json({"error": str(err)}, 403)
        except LookupError as err:
            self._json({"error": str(err)}, 404)
        except (ValueError, TypeError, OSError, subprocess.SubprocessError) as err:
            self._json({"error": str(err) or type(err).__name__}, 400)

    def do_GET(self) -> None:
        self._handle(self._get)

    def _upstream_checker(self):
        checker = getattr(self.server, "upstream_checker", None)
        if checker is None:
            checker = upstream_updates.build_checker()
            self.server.upstream_checker = checker
        return checker

    def _get(self, route: str, query: dict) -> None:
        if route == "/api/upstream-updates":
            self._json(self._upstream_checker().status())
            return
        if route.startswith("/assets/app-icons/"):
            # Local-only application artwork: whitelisted filenames from one folder, never a path.
            name = route[len("/assets/app-icons/"):]
            if not APP_ICON_NAME.fullmatch(name):
                self._json({"error": "Asset not found."}, 404)
                return
            file_path = STATIC / "assets" / "app-icons" / name
            if name == "registry.json" and not file_path.is_file():
                self._json({"packages": {}})
                return
            if not file_path.is_file():
                self._json({"error": "Asset not found."}, 404)
                return
            media = "application/json; charset=utf-8" if name.endswith(".json") else "image/png"
            self._send(file_path.read_bytes(), media, cache="private, max-age=300")
            return
        if route.startswith("/assets/sounds/soft/"):
            # Local-only uisfx.com CC0 Soft pack audio assets: whitelisted filenames, zero path traversal.
            name = route[len("/assets/sounds/soft/"):]
            if not SOFT_SOUND_NAME.fullmatch(name):
                self._json({"error": "Asset not found."}, 404)
                return
            file_path = STATIC / "assets" / "sounds" / "soft" / name
            if not file_path.is_file():
                self._json({"error": "Asset not found."}, 404)
                return
            media = "audio/ogg" if name.endswith(".ogg") else "audio/mpeg"
            self._send(file_path.read_bytes(), media, cache="private, max-age=300")
            return
        if route in SERVE:
            filename, media = SERVE[route]
            file_path = STATIC / filename
            if not file_path.is_file():
                self._json({"error": "Asset not found."}, 404)
                return
            self._send(file_path.read_bytes(), media if media.startswith("image/") else f"{media}; charset=utf-8")
            return

        if route == "/api/bootstrap":
            devs = [{**d, "color": scenario_engine.device_color(d["id"])} for d in wb.devices()]
            native = action_catalog.native_distribution(wb.RESEARCH)
            self._json({
                "token": TOKEN,
                "product_name": "PUMA Canvas",
                "cases": [] if native else [{"id": key, "name": name, "expected": expected}
                                             for key, (name, expected) in wb.CASES.items()],
                "pin": native.get("version", wb.PIN),
                "app_version": "0.1.0-alpha.1",
                "mode": "demonstration" if self.server.preview else "normal",
                "supported_platforms": [
                    "Host: Windows 10/11 (x64, Python 3.12)",
                    "Android: Physical-device execution tested on a Motorola Moto G32 running Android 13; wider device and application compatibility has not been established",
                    "iOS: Action catalogue included; physical-device execution has not been tested for this release",
                ],
                "default_import": "" if native else str(wb.RESEARCH / "exploration"),
                "appium_url": wb.APPIUM,
                "runner_commit": native.get("revision", wb.DEMO_COMMIT),
                "native_distribution": native,
                "action_apps": action_catalog.definitions(wb.RESEARCH),
                "state_models": action_catalog.app_state_models(wb.RESEARCH),
                "activity_types": [{"id": k, "label": v} for k, v in farm_domain.ACTIVITY_TYPES],
                "devices": devs,
                "personas": farm_domain.list_personas(),
                "scenarios": scenario_engine.list_scenarios(devs={d["id"]: d for d in devs}),
                "blueprint_library": blueprints.list_books_and_blueprints(),
                "preview": self.server.preview,
                "data_dir": str(wb.DATA),
                "recording_session": session_recorder.active_session(),
                "owned_compatibility_batch": compatibility_execution.owned_batch(),
                "active_scenario_runs": scenario_engine.list_active_scenario_runs(),
            })
            return

        if route == "/api/overview":
            self._json(farm_domain.overview_summary())
            return

        getters = {
            "/api/runs": wb.runs,
            "/api/devices": lambda: [{**d, "color": scenario_engine.device_color(d["id"])} for d in wb.devices()],
            "/api/personas": farm_domain.list_personas,
            "/api/apps": wb.catalog,
            "/api/catalogue": lambda: action_catalog.full_registry(wb.RESEARCH),
            "/api/state-models": lambda: action_catalog.app_state_models(wb.RESEARCH),
            "/api/templates": wb.templates,
            "/api/scenarios": scenario_engine.list_scenarios,
            "/api/jobs": wb.jobs,
            "/api/appium": wb.appium_health,
            "/api/fixtures": farm_domain.list_fixtures,
        }
        if route in getters:
            self._json(getters[route]())
        elif route == "/api/reconciliations":
            self._json(farm_domain.list_reconciliations(str(query.get("status", "pending"))))
        elif route == "/api/review-tasks":
            self._json(farm_domain.list_review_tasks(str(query.get("status", "pending"))))
        elif route == "/api/accounts":
            self._json(farm_domain.list_accounts(query.get("device_id"), query.get("epoch_id")))
        elif route == "/api/recording-sessions":
            self._json(session_recorder.list_sessions())
        elif route == "/api/recording-sessions/active":
            self._json({"session": session_recorder.active_session()})
        elif route.startswith("/api/recording-sessions/") and route.endswith("/export.xlsx"):
            filename, payload = session_recorder.session_xlsx(route.split("/")[3])
            self._send(payload, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=filename)
        elif route.startswith("/api/recording-sessions/") and route.endswith("/export.jsonl"):
            filename, payload = session_recorder.session_jsonl(route.split("/")[3])
            self._send(payload, "application/x-ndjson; charset=utf-8", filename=filename)
        elif route.startswith("/api/recording-sessions/") and route.endswith("/export.csv"):
            filename, payload = session_recorder.session_csv(route.split("/")[3])
            self._send(payload, "text/csv; charset=utf-8", filename=filename)
        elif route.startswith("/api/recording-sessions/"):
            self._json(session_recorder.get_session(route.split("/")[3]))
        elif route == "/api/preflight":
            self._json(farm_domain.compute_preflight(
                str(query.get("device_id") or ""),
                str(query.get("template_id") or ""),
                int(query.get("revision") or 0),
            ))
        elif route.startswith("/api/devices/"):
            parts = route.split("/")
            dev_id = parts[3] if len(parts) >= 4 else ""
            if len(parts) == 4:
                self._json(farm_domain.get_device_workspace(dev_id, str(query.get("epoch_id") or "")))
            elif len(parts) == 5 and parts[4] == "activities":
                self._json(farm_domain.list_activities(
                    dev_id,
                    epoch_id=str(query.get("epoch_id") or ""),
                    activity_type=str(query.get("activity_type") or ""),
                    app_package=str(query.get("app_package") or ""),
                    source=str(query.get("source") or ""),
                    q=str(query.get("q") or ""),
                    limit=int(query.get("limit") or 50),
                    offset=int(query.get("offset") or 0),
                ))
            else:
                self._json({"error": "Device resource not found."}, 404)
        elif route == "/api/integrations":
            self._json(integration_hub.discover_device_apps(str(query.get("device_id") or "")))
        elif route == "/api/interruptions/rules":
            import interruption_registry
            self._json(interruption_registry.load_registry())
        elif route.startswith("/api/integrations/") and route.endswith("/export"):
            app_id = route.split("/")[3]
            self._json(integration_hub.export_integration_bundle(app_id, wb.RESEARCH))
        elif route.startswith("/api/integrations/") and route.endswith("/history"):
            app_id = route.split("/")[3]
            self._json({"app_id": app_id, "history": integration_hub.list_compatibility_history(app_id)})
        elif route == "/api/blueprints":
            self._json(blueprints.list_books_and_blueprints(
                search=str(query.get("q") or ""),
                book_id=str(query.get("book_id") or ""),
                category=str(query.get("category") or ""),
            ))
        elif route.startswith("/api/blueprints/") and route.endswith("/export"):
            self._json(blueprints.export_blueprint_package(
                route.split("/")[3],
                revision=int(query.get("revision") or 0),
            ))
        elif route.startswith("/api/blueprints/") and route.endswith("/campaign-contract"):
            self._json(blueprints.blueprint_campaign_contract(
                route.split("/")[3],
                revision=int(query.get("revision") or 0),
            ))
        elif route.startswith("/api/blueprints/"):
            self._json(blueprints.get_blueprint(
                route.split("/")[3],
                revision=int(query.get("revision") or 0),
            ))
        elif route.startswith("/api/scenarios/from-template/"):
            tpl_id = route.split("/")[-1]
            self._json(scenario_engine.template_to_scenario(tpl_id))
        elif route.startswith("/api/scenarios/") and route.endswith("/script.py"):
            scn_id = route.split("/")[3]
            self._send(scenario_engine.compile_scenario_to_python(scn_id).encode(), "text/x-python; charset=utf-8",
                       filename=f"puma-scenario-{scn_id[:10]}.py")
        elif route.startswith("/api/scenarios/") and route.endswith("/runs"):
            self._json(scenario_engine.list_scenario_runs(route.split("/")[3]))
        elif route.startswith("/api/scenarios/"):
            self._json(scenario_engine.get_scenario(route.split("/")[-1]))
        elif route == "/api/scenario-runs":
            self._json(scenario_engine.list_all_scenario_runs(
                q=str(query.get("q") or ""),
                status=str(query.get("status") or ""),
                review=str(query.get("review") or ""),
                channel=str(query.get("channel") or ""),
                scenario_id=str(query.get("scenario_id") or ""),
                limit=int(query.get("limit") or 200),
            ))
        elif route.startswith("/api/scenario-runs/"):
            parts = route.split("/")
            if len(parts) == 4:
                self._json(scenario_engine.get_scenario_run(parts[3]))
            elif len(parts) == 5 and parts[4] == "export.csv":
                fname, data = export.make_scenario_run_csv(parts[3])
                self._send(data, "text/csv; charset=utf-8", filename=fname)
            elif len(parts) == 5 and parts[4] == "export.jsonl":
                fname, data = export.make_scenario_run_jsonl(parts[3])
                self._send(data, "application/x-ndjson; charset=utf-8", filename=fname)
            elif len(parts) == 5 and parts[4] == "export.xlsx":
                fname, data = export.make_scenario_run_workbook(parts[3])
                self._send(
                    data,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    filename=fname,
                )
            elif len(parts) == 5 and parts[4] == "export.json":
                fname, manifest = export.make_scenario_run_manifest(parts[3])
                self._send(
                    json.dumps(manifest, indent=2, ensure_ascii=False).encode(),
                    "application/json; charset=utf-8",
                    filename=fname,
                )
            elif len(parts) == 5 and parts[4] == "export-package.zip":
                fname, data = export.make_scenario_run_evidence_package(parts[3])
                self._send(data, "application/zip", filename=fname)
            else:
                self._json({"error": "Execution action not found."}, 404)
        elif re.fullmatch(r"/api/compatibility-runs/compat-[0-9a-f]{32}", route):
            self._json(compatibility_execution.get(route.split("/")[3]))
        elif route.startswith("/api/scenario-tests/"):
            self._json(scenario_engine.get_scenario_test(route.split("/")[-1]))
        elif route.startswith("/api/templates/") and route.endswith("/revisions"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid template ID.")
            self._json(farm_domain.list_template_revisions(parts[3]))
        elif route.startswith("/api/app-profile/"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid app profile.")
            self._json(wb.device_app_profile(parts[3], parts[4]))
        elif re.fullmatch(r"/api/runs/([^/]+)/artifacts/(\d+)/download", route):
            parts = route.split("/")
            fname, mime, data = export.make_native_artifact_download(parts[3], int(parts[5]))
            self._send(data, mime, filename=fname)
        elif route.startswith("/api/runs/"):
            self._json(wb.get_run(route.split("/")[-1]))
        elif route.startswith("/api/capture/"):
            parts = route.split("/")
            if len(parts) != 5 or not parts[-1].isdigit():
                raise ValueError("Invalid capture reference.")
            artifacts = wb.get_run(parts[3])["artifacts"]
            index = int(parts[4])
            if not 0 <= index < len(artifacts):
                raise ValueError("Capture not found.")
            artifact = artifacts[index]
            file = Path(artifact["path"])
            name = file.name
            is_gtl_log = artifact["kind"] == "Log" and (name in GTL_LOG_NAMES or ("gtl" in name.lower() and file.suffix.lower() in {".log", ".txt", ".gtl"}))
            is_ui_xml = artifact["kind"] == "UI hierarchy" and file.suffix.lower() == ".xml"
            media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(file.suffix.lower())
            is_screenshot = artifact["kind"] == "Screenshot" and bool(media)
            if not (is_gtl_log or is_ui_xml or is_screenshot):
                raise ValueError("This capture cannot be previewed.")
            if not file.is_file():
                raise LookupError("The registered capture file is unavailable.")
            with file.open("rb") as handle:
                # Bound the read as the file may grow after it is selected.
                data = handle.read(CAPTURE_MAX_BYTES + 1)
            if len(data) > CAPTURE_MAX_BYTES:
                raise ValueError("This capture cannot be previewed.")
            if not artifact.get("sha256") or hashlib.sha256(data).hexdigest() != artifact["sha256"]:
                raise ValueError("The capture changed since import.")
            download = query.get("download") == "1"
            if is_gtl_log:
                self._send(data, "text/plain; charset=utf-8", filename=name if download else "")
            elif is_ui_xml:
                self._send(data, "application/xml; charset=utf-8", filename=name if download else "")
            else:
                self._send(data, media, filename=name if download else "")
        elif route.startswith("/api/evidence-preview/"):
            evd_id = route.split("/")[-1]
            with wb.transaction() as db:
                row = db.execute("SELECT * FROM evidence_artifacts WHERE id = ?", (evd_id,)).fetchone()
            if not row:
                raise LookupError("Evidence artifact not found.")
            file = Path(row["absolute_path"])
            media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(file.suffix.lower())
            if not file.is_file() or not media or file.stat().st_size > 24 * 1024 * 1024:
                raise ValueError("This evidence file cannot be previewed.")
            data = file.read_bytes()
            if not row["sha256"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
                raise ValueError("Evidence SHA-256 mismatch detected.")
            self._send(data, media)
        elif route.startswith("/api/console/"):
            self._json({"console": wb.console(route.split("/")[-1])})
        elif route == "/api/export.xlsx" or route.startswith("/api/export.xlsx/"):
            run_id = route.split("/")[-1] if route.startswith("/api/export.xlsx/") else None
            wb_bytes = (
                export.make_workbook(run_id=run_id)
                if run_id is not None
                else export.make_workbook(allow_all_runs=True)
            )
            self._send(wb_bytes,
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       filename=f"PUMA-run-{run_id[:8]}.xlsx" if run_id else "PUMA-results.xlsx")
        elif route.startswith("/api/export/device/"):
            tail = route.split("/")[-1]
            if tail.endswith(".xlsx"):
                dev_id = tail[:-5]
                self._send(export.make_device_workbook(dev_id, epoch_id=str(query.get("epoch_id") or "")),
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           filename=f"PUMA-device-{dev_id[:10]}.xlsx")
            elif tail.endswith(".json"):
                dev_id = tail[:-5]
                manifest = export.make_json_manifest("device", dev_id, epoch_id=str(query.get("epoch_id") or ""))
                self._send(json.dumps(manifest, indent=2, ensure_ascii=False).encode(),
                           "application/json; charset=utf-8",
                           filename=f"PUMA-device-{dev_id[:10]}-manifest.json")
            else:
                self._json({"error": "Unsupported export format."}, 404)
        elif route.startswith("/api/export/run/") and route.endswith(".json"):
            run_id = route.split("/")[-1][:-5]
            manifest = export.make_json_manifest("run", run_id)
            self._send(json.dumps(manifest, indent=2, ensure_ascii=False).encode(),
                       "application/json; charset=utf-8",
                       filename=f"PUMA-run-{run_id[:10]}-manifest.json")
        elif route == "/api/catalog/audit":
            defs = action_catalog.definitions(wb.RESEARCH)
            self._json(presentation_catalog.audit_catalog(defs))
        elif route == "/api/pickers/location/config":
            self._json(location_provider.get_location_config())
        elif route == "/api/pickers/location/search":
            self._json(location_provider.search_places(str(query.get("q") or ""), int(query.get("limit") or 6)))
        elif route == "/api/pickers/location/reverse":
            lat = float(query.get("lat") or 0)
            lon = float(query.get("lon") or 0)
            self._json(location_provider.reverse_geocode(lat, lon))
        elif route.startswith("/api/pickers/location/tile/"):
            parts = route.split("/")
            if len(parts) == 8 and parts[7].endswith(".png"):
                try:
                    z = int(parts[5])
                    x = int(parts[6])
                    y = int(parts[7][:-4])
                except ValueError:
                    self._json({"error": "Invalid tile coordinates."}, 400)
                    return
                png = location_provider.fetch_tile(z, x, y)
                if png is not None:
                    self._send(png, "image/png")
                else:
                    self.send_response(204)
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
            else:
                self._json({"error": "Tile not found."}, 404)
        elif route.startswith("/api/script/"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid template revision.")
            template = wb.get_template(parts[3], int(parts[4]))
            self._send(wb.python_script(template).encode(), "text/x-python; charset=utf-8",
                       filename=f"puma-{template.get('app_id', 'template')}-r{template['revision']}.py")
        else:
            self._json({"error": "Page not found."}, 404)

    def do_POST(self) -> None:
        self._handle(self._post)

    def _require_live(self, action_name: str) -> None:
        if self.server.preview:
            raise PermissionError(
                f"Preview mode is isolated and execution-disabled: '{action_name}' cannot run on devices in preview mode."
            )

    def _post(self, route: str, query: dict) -> None:
        if not hmac.compare_digest(self.headers.get("X-PUMA-Token", "").encode(), TOKEN.encode()):
            self._json({"error": "Refresh PUMA Canvas and try again."}, 403)
            return
        size = int(self.headers.get("Content-Length", "-1"))
        if not 0 <= size <= 24 * 1024 * 1024:
            raise ValueError("The request is too large or incomplete.")
        body = json.loads(self.rfile.read(size))
        if not isinstance(body, dict):
            raise ValueError("Expected an object.")

        if route == "/api/upstream-updates/check":
            checker = self._upstream_checker()
            checker.request()
            self._json(checker.status())
        elif route == "/api/upstream-updates/settings":
            checker = self._upstream_checker()
            checker.configure(body.get("automatic"))
            self._json(checker.status())
        elif route == "/api/upstream-updates/acknowledge":
            checker = self._upstream_checker()
            checker.acknowledge(body.get("key"), body.get("disposition"))
            self._json(checker.status())
        elif route == "/api/import":
            raw_path = str(body.get("path", "")).strip().strip('"')
            if not raw_path:
                raise ValueError("Enter a local folder or result file path.")
            path = Path(raw_path).expanduser()
            if not path.is_absolute():
                raise ValueError("Use an absolute local path.")
            self._json(wb.import_runs(path, str(body.get("app_id") or "")))
        elif route == "/api/import-history":
            self._json(wb.import_history())
        elif route == "/api/discover":
            self._require_live("ADB discovery")
            self._json(wb.discover_devices())
        elif route == "/api/devices":
            self._json(farm_domain.register_device(body), 201)
        elif route.startswith("/api/devices/"):
            parts = route.split("/")
            dev_id = parts[3] if len(parts) >= 4 else ""
            if len(parts) == 5 and parts[4] == "update":
                self._json(farm_domain.update_device_config(dev_id, body))
            elif len(parts) == 5 and parts[4] == "discover-or-reconcile":
                discovery_result = None
                if body.get("discover") is True:
                    self._require_live("ADB discovery")
                    discovery_result = wb.discover_devices()
                if body.get("reconciliation_id"):
                    farm_domain.resolve_reconciliation(str(body["reconciliation_id"]), body)
                self._json({
                    "discovery": discovery_result,
                    "device": farm_domain.get_device_workspace(dev_id),
                    "pending_reconciliations": farm_domain.list_reconciliations("pending"),
                })
            elif len(parts) == 5 and parts[4] == "epochs":
                self._json(farm_domain.start_device_epoch(dev_id, body), 201)
            elif len(parts) == 5 and parts[4] == "activities":
                self._json(farm_domain.log_activity(dev_id, body), 201)
            elif len(parts) == 5 and parts[4] == "evidence":
                self._json(farm_domain.attach_device_evidence(dev_id, body), 201)
            else:
                self._json({"error": "Device action not found."}, 404)
        elif route == "/api/personas":
            self._json(farm_domain.save_persona(body), 201)
        elif route.startswith("/api/personas/") and route.endswith("/delete"):
            self._json(farm_domain.delete_persona(route.split("/")[3]))
        elif route.startswith("/api/activities/") and route.endswith("/correct"):
            ev_id = route.split("/")[3]
            self._json(farm_domain.correct_activity(ev_id, body), 201)
        elif route.startswith("/api/reconciliations/") and route.endswith("/resolve"):
            rec_id = route.split("/")[3]
            self._json(farm_domain.resolve_reconciliation(rec_id, body))
        elif route == "/api/accounts":
            self._json(farm_domain.save_account(body), 201)
        elif route == "/api/recording-sessions":
            self._json(session_recorder.start_session(
                str(body.get("name") or ""), classification=str(body.get("classification") or ""),
            ), 201)
        elif (route.startswith("/api/recording-sessions/") and
              route.endswith(("/export.csv", "/export.xlsx", "/export.jsonl"))):
            if body.get("mode") != "synthetic" or body.get("authorised") is not True:
                raise PermissionError("Synthetic export requires mode=synthetic and authorised=true.")
            session_id = route.split("/")[3]
            if route.endswith("/export.xlsx"):
                filename, payload = session_recorder.session_xlsx(
                    session_id, mode="synthetic", authorised=True,
                )
                media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            elif route.endswith("/export.jsonl"):
                filename, payload = session_recorder.session_jsonl(
                    session_id, mode="synthetic", authorised=True,
                )
                media = "application/x-ndjson; charset=utf-8"
            else:
                filename, payload = session_recorder.session_csv(
                    session_id, mode="synthetic", authorised=True,
                )
                media = "text/csv; charset=utf-8"
            self._send(payload, media, filename=filename)
        elif route.startswith("/api/recording-sessions/") and route.endswith("/stop"):
            self._json(session_recorder.stop_session(route.split("/")[3]))
        elif route.startswith("/api/recording-sessions/") and route.endswith("/manual"):
            self._json(session_recorder.add_manual_activity(route.split("/")[3], body), 201)
        elif "/activities/" in route and route.endswith("/correct") and route.startswith("/api/recording-sessions/"):
            parts = route.split("/")
            self._json(session_recorder.correct_activity(parts[3], parts[5], body), 201)
        elif route.startswith("/api/accounts/") and route.endswith("/confirm"):
            acct_id = route.split("/")[3]
            self._json(farm_domain.confirm_account_login(acct_id, body))
        elif route.startswith("/api/accounts/") and route.endswith("/delete"):
            acct_id = route.split("/")[3]
            self._json(farm_domain.delete_account(acct_id))
        elif route == "/api/contacts":
            self._json(farm_domain.save_contact_binding(body), 201)
        elif route.startswith("/api/contacts/") and route.endswith("/delete"):
            farm_domain.delete_contact_binding(route.split("/")[3])
            self._json({"ok": True})
        elif route == "/api/device-label":
            wb.label_device(str(body.get("id") or ""), str(body.get("alias") or ""),
                            category=str(body["category"]) if "category" in body else None,
                            notes=str(body["notes"]) if "notes" in body else None, profile=body.get("profile"))
            self._json({"ok": True})
        elif route == "/api/app-profile":
            wb.save_app_profile(str(body.get("device_id") or ""), str(body.get("package") or ""), body.get("profile"))
            self._json({"ok": True})
        elif route == "/api/link-run":
            wb.link_run_asset(str(body.get("run_id") or ""), str(body.get("device_id") or ""),
                              reason=str(body.get("reason") or ""), epoch_id=str(body.get("epoch_id") or ""))
            self._json({"ok": True})
        elif route == "/api/pickers/location/config":
            self._json(location_provider.save_location_config(body))
        elif route == "/api/scenarios":
            self._json(scenario_engine.save_scenario(body), 201)
        elif route == "/api/scenarios/export-portable":
            target = body.get("scenario") if isinstance(body.get("scenario"), dict) else str(body.get("scenario_id") or "")
            self._json(scenario_engine.export_portable_scenario(target))
        elif route == "/api/scenarios/import-portable":
            rb = body.get("role_bindings") if isinstance(body.get("role_bindings"), dict) else None
            save_flag = bool(body.get("save"))
            payload = body.get("payload") if isinstance(body.get("payload"), dict) else body
            self._json(scenario_engine.import_portable_scenario(payload, role_bindings=rb, save=save_flag), 201 if save_flag else 200)
        elif route == "/api/scenarios/validate":
            self._json(scenario_engine.validate_scenario(body, require_live_devices=bool(body.get("require_live_devices"))))
        elif route == "/api/scenarios/classify-next":
            self._json(scenario_engine.classify_next_actions(body.get("scenario") or body, str(body.get("selected_node_id") or "")))
        elif route == "/api/scenarios/resolve-node":
            scn = scenario_engine.normalize_scenario(body.get("scenario") or body)
            nid = str(body.get("node_id") or "")
            node = next((n for n in scn["nodes"] if n["id"] == nid), None)
            if not node:
                raise LookupError("Node not found.")
            devs = {d["id"]: d for d in wb.devices()}
            res = scenario_engine.resolve_node_configuration(node, scn, devs)
            res["variables"] = scenario_engine.available_node_variables(scn, nid)
            self._json(res)
        elif route == "/api/scenarios/variables":
            scn = scenario_engine.normalize_scenario(body.get("scenario") or body)
            nid = str(body.get("node_id") or "")
            self._json(scenario_engine.available_node_variables(scn, nid))
        elif route == "/api/scenarios/exploratory-authorisation":
            self._require_live("Authorise exploratory execution")
            if body.get("confirmed_physical_artifacts") is not True:
                raise PermissionError("Confirm physical execution and review the version drift first.")
            self._json({"grant": scenario_engine.authorise_exploratory_execution(
                body["scenario"], str(body.get("fingerprint") or ""),
                mode=str(body.get("mode") or "complete"), iterations=int(body.get("iterations") or 1),
                selected_node_ids=list(body.get("selected_node_ids") or []) or None,
            )}, 201)
        elif route == "/api/scenarios/test/start":
            self._require_live("Physical device test")
            self._json(scenario_engine.start_scenario_test(
                body.get("scenario") or body,
                confirmed_physical_artifacts=bool(body.get("confirmed_physical_artifacts")),
                recording_session_id=str(body.get("recording_session_id") or ""),
                exploratory_grant=str(body.get("exploratory_grant") or ""),
            ), 201)
        elif route.startswith("/api/scenario-tests/") and route.endswith("/step"):
            self._require_live("Step physical test")
            self._json(scenario_engine.step_scenario_test(route.split("/")[3]))
        elif route.startswith("/api/scenario-tests/") and route.endswith("/pause"):
            self._json(scenario_engine.pause_scenario_test(route.split("/")[3]))
        elif route.startswith("/api/scenario-tests/") and route.endswith("/abort"):
            self._json(scenario_engine.abort_scenario_test(route.split("/")[3]))
        elif route == "/api/scenarios/execute":
            self._require_live("Execute scenario")
            scn_payload = body.get("scenario") if isinstance(body.get("scenario"), dict) else body
            res = scenario_engine.start_scenario_execution(
                scn_payload,
                mode=str(body.get("mode") or "complete"),
                iterations=int(body.get("iterations") or 1),
                selected_node_ids=list(body.get("selected_node_ids") or []) or None,
                confirmed_physical_artifacts=body.get("confirmed_physical_artifacts") is True,
                recording_session_id=str(body.get("recording_session_id") or ""),
                exploratory_grant=str(body.get("exploratory_grant") or ""),
            )
            self._json(res, 202)
        elif route == "/api/scenarios/validate-subset":
            self._json(scenario_engine.validate_selected_subset(
                body.get("scenario") or body,
                list(body.get("selected_node_ids") or []),
            ))
        elif route == "/api/integrations/import-preview":
            self._json(integration_hub.preview_integration_bundle(body))
        elif route == "/api/integrations/import":
            review = str(body.get("review_digest") or "")
            if not review or not isinstance(body.get("bundle"), dict):
                raise PermissionError("Review and approve this exact bundle before registration.")
            self._json(integration_hub.import_integration_bundle(body["bundle"], review_digest=review), 201)
        elif route == "/api/integrations/scaffold":
            self._json(integration_hub.scaffold_onboarding_kit(
                str(body.get("package") or ""),
                name=str(body.get("name") or ""),
                app_version=str(body.get("app_version") or ""),
                device_id=str(body.get("device_id") or ""),
            ))
        elif route.startswith("/api/integrations/") and route.endswith("/remove-preview"):
            self._json(integration_hub.preview_integration_removal(route.split("/")[3]))
        elif route.startswith("/api/integrations/") and route.endswith("/remove"):
            review = str(body.get("review_digest") or "")
            if not review:
                raise PermissionError("Confirm the exact Custom revision before retirement.")
            self._json(integration_hub.remove_integration_bundle(route.split("/")[3], review_digest=review))
        elif route.startswith("/api/integrations/") and route.endswith("/regression"):
            self._json(integration_hub.run_integration_regression(
                route.split("/")[3],
                device_id=str(body.get("device_id") or ""),
                mode=str(body.get("mode") or "offline"),
            ))
        elif re.fullmatch(r"/api/compatibility-runs/compat-[0-9a-f]{32}/cancel", route):
            self._json(compatibility_execution.cancel(route.split("/")[3]))
        elif route.startswith("/api/integrations/") and route.endswith("/compatibility-test"):
            self._require_live("Physical compatibility test")
            self._json(compatibility_execution.start(
                route.split("/")[3],
                device_id=str(body.get("device_id") or ""),
                scope=str(body.get("scope") or "scenario"),
                action_id=str(body.get("action_id") or ""),
                scenario=body.get("scenario") if isinstance(body.get("scenario"), dict) else None,
                confirm_artefacts=bool(body.get("confirm_artefacts")),
                allow_drifted=bool(body.get("allow_drifted")),
                allow_state_changing=bool(body.get("allow_state_changing")),
                inputs_override=body.get("inputs_override") if isinstance(body.get("inputs_override"), dict) else None,
            ))
        elif route.startswith("/api/integrations/") and route.endswith("/repair-commission"):
            self._json(integration_hub.generate_repair_commission(
                route.split("/")[3],
                device_id=str(body.get("device_id") or ""),
            ))
        elif route == "/api/interruptions/rules":
            import interruption_registry
            saved = interruption_registry.upsert_rule(
                body.get("rule") or body,
                actor=str(body.get("actor") or "operator"),
                reason=str(body.get("reason") or "Operator created/updated rule"),
            )
            self._json({"rule": saved, "registry": interruption_registry.load_registry()})
        elif route.startswith("/api/interruptions/rules/") and route.endswith("/approve"):
            import interruption_registry
            rule_id = route.split("/")[4]
            approved = interruption_registry.approve_rule(
                rule_id,
                actor=str(body.get("actor") or "operator"),
                authorisation_ref=str(body.get("authorisation_ref") or ""),
                notes=str(body.get("notes") or ""),
            )
            self._json({"rule": approved})
        elif route.startswith("/api/interruptions/rules/") and route.endswith("/rollback"):
            import interruption_registry
            rule_id = route.split("/")[4]
            rolled = interruption_registry.rollback_rule(
                rule_id,
                target_version=int(body.get("target_version") or 1),
                actor=str(body.get("actor") or "operator"),
            )
            self._json({"rule": rolled})
        elif route == "/api/interruptions/classify":
            import interruption_classifier
            self._json(interruption_classifier.classify_interruption(
                str(body.get("ui_hierarchy_xml") or ""),
                app_id=str(body.get("app_id") or ""),
                app_version=str(body.get("app_version") or ""),
            ))
        elif route == "/api/interruptions/resolve":
            import interruption_registry
            decision = str(body.get("decision") or "stop").strip().lower()
            remember = bool(body.get("remember"))
            saved_rule = None
            if remember:
                raw_rule = body.get("rule") or {}
                saved_rule = interruption_registry.upsert_rule(
                    raw_rule,
                    actor=str(body.get("actor") or "operator"),
                    reason=f"Remembered from step inspector ({decision})",
                )
            self._json({
                "ok": True,
                "decision": decision,
                "remembered_rule": saved_rule,
                "recorded_at": wb.now(),
            })
        elif route == "/api/scenarios/generate":
            self._json(scenario_engine.generate_seeded_scenario(
                list(body.get("app_ids") or []), list(body.get("device_ids") or []),
                seed=int(body.get("seed") or 1), length=int(body.get("length") or 3),
            ))
        elif route == "/api/scenarios/mutate":
            self._json(scenario_engine.mutate_scenario(body.get("scenario") or body, seed=body.get("seed")))
        elif route == "/api/scenarios/crossover":
            self._json(scenario_engine.crossover_scenarios(body.get("a") or {}, body.get("b") or {}, seed=int(body.get("seed") or 1)))
        elif route == "/api/blueprints":
            self._json(blueprints.save_blueprint(
                body.get("blueprint") or body,
                bump=str(body.get("bump") or "minor"),
                change_note=str(body.get("change_note") or ""),
            ), 201)
        elif route == "/api/blueprints/from-scenario":
            book_id = str(body.get("book_id") or "").strip()
            new_book = body.get("new_book")
            if isinstance(new_book, dict) and str(new_book.get("name") or "").strip():
                created_bk = blueprints.save_book(new_book)
                book_id = created_bk["id"]
            extracted = blueprints.extract_blueprint_from_scenario(
                body.get("scenario") or body,
                selected_node_ids=list(body.get("selected_node_ids") or []) or None,
                name=str(body.get("name") or ""),
                description=str(body.get("description") or ""),
                book_id=book_id,
                icons=list(body.get("icons") or []) or None,
                version=str(body.get("version") or "1.0"),
                exposed_field_keys=list(body.get("exposed_param_keys") or body.get("exposed_field_keys") or []) or None,
                exposed_output_node_ids=list(body.get("exposed_output_node_ids") or []) or None,
                role_names=(body.get("role_names") or body.get("role_labels")) if isinstance(body.get("role_names") or body.get("role_labels"), dict) else None,
            )
            result = (
                blueprints.save_blueprint(extracted, bump="minor", change_note="Extracted from canvas")
                if body.get("save", True) else extracted
            )
            self._json(result, 201)
        elif route == "/api/blueprint-books":
            self._json(blueprints.save_book(body), 201)
        elif route.startswith("/api/blueprint-books/") and route.endswith("/move"):
            self._json(blueprints.move_book(
                route.split("/")[3],
                str(body.get("parent_book_id") or ""),
            ))
        elif route.startswith("/api/blueprint-books/") and route.endswith("/delete"):
            self._json(blueprints.delete_book(
                route.split("/")[3],
                mode=str(body.get("mode") or "move_children"),
            ))
        elif route.startswith("/api/blueprints/") and route.endswith("/move"):
            self._json(blueprints.move_blueprint(
                route.split("/")[3],
                str(body.get("book_id") or ""),
            ))
        elif route.startswith("/api/blueprints/") and route.endswith("/meta"):
            self._json(blueprints.update_blueprint_metadata(
                route.split("/")[3],
                name=body.get("name"),
                description=body.get("description"),
                icons=body.get("icons"),
            ))
        elif route == "/api/blueprints/import":
            self._json(blueprints.import_blueprint_package(
                body.get("payload") or body.get("blueprint_string") or body,
                book_id=str(body.get("book_id") or ""),
            ), 201)
        elif route == "/api/blueprints/classify":
            self._json(scenario_engine.classify_blueprints_next(
                body.get("scenario") or body,
                str(body.get("selected_node_id") or ""),
            ))
        elif route.startswith("/api/blueprints/") and route.endswith("/duplicate"):
            self._json(blueprints.duplicate_blueprint(
                route.split("/")[3],
                new_name=str(body.get("name") or ""),
            ), 201)
        elif route.startswith("/api/blueprints/") and route.endswith("/diff"):
            bp_id = route.split("/")[3]
            pinned = body.get("pinned_snapshot") if isinstance(body.get("pinned_snapshot"), dict) else {}
            latest = blueprints.get_blueprint(bp_id, revision=int(body.get("revision") or 0))
            self._json(blueprints.compare_blueprint_versions(pinned, latest))
        elif route.startswith("/api/blueprints/") and route.endswith("/delete"):
            blueprints.delete_blueprint(route.split("/")[3])
            self._json({"ok": True})
        elif route == "/api/scenarios/unlink-blueprint":
            self._json(scenario_engine.unlink_blueprint_node(
                body.get("scenario") or body,
                str(body.get("node_id") or ""),
            ))
        elif route == "/api/scenarios/upgrade-blueprint":
            self._json(scenario_engine.upgrade_blueprint_node(
                body.get("scenario") or body,
                str(body.get("node_id") or ""),
            ))
        elif route == "/api/scenarios/expand-campaign-row":
            self._json(blueprints.expand_blueprint_for_campaign_row(
                str(body.get("blueprint_id") or ""),
                role_bindings=dict(body.get("role_bindings") or {}),
                param_values=dict(body.get("param_values") or {}),
                revision=int(body.get("revision") or 0),
                trial_index=int(body.get("trial_index") or 1),
            ))
        elif route.startswith("/api/scenarios/") and route.endswith("/delete"):
            scenario_engine.delete_scenario(route.split("/")[3])
            self._json({"ok": True})
        elif route.startswith("/api/scenario-runs/") and route.endswith("/cancel"):
            self._json(scenario_engine.cancel_scenario_run(route.split("/")[3]))
        elif route.startswith("/api/scenario-runs/") and route.endswith("/duplicate-scenario"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid scenario execution duplication path.")
            if body is not None and not isinstance(body, dict):
                raise ValueError("Request body must be a JSON object.")
            new_name = str((body or {}).get("name") or "")
            self._json(scenario_engine.duplicate_historical_scenario(parts[3], new_name=new_name), 201)
        elif route.startswith("/api/scenario-runs/") and route.endswith("/export"):
            parts = route.split("/")
            if len(parts) != 5:
                raise ValueError("Invalid scenario execution export path.")
            if not isinstance(body, dict):
                raise ValueError("Export request body must be a JSON object.")
            fname, mime, data = export.make_scenario_run_export_bundle(parts[3], body.get("formats"))
            self._send(data, mime, filename=fname)
        elif route == "/api/templates":
            self._json(wb.save_template(body), 201)
        elif route == "/api/templates/preview-bindings":
            self._json(farm_domain.resolve_template_preview(
                str(body.get("template_id") or ""), int(body.get("revision") or 0), str(body.get("device_id") or "")
            ))
        elif route.startswith("/api/templates/") and route.endswith("/clone"):
            tpl_id = route.split("/")[3]
            self._json(farm_domain.clone_template(tpl_id, int(body.get("revision") or 1), str(body.get("name") or "")), 201)
        elif route == "/api/batch":
            self._require_live("Queue batch runs")
            self._json({
                "ids": wb.queue_jobs(body.get("assignments"), body.get("confirmed"),
                                     idempotency_key=str(body.get("idempotency_key") or ""))
            }, 202)
        elif route == "/api/jobs":
            self._require_live("Queue run")
            self._json({"id": wb.queue_job(body)}, 202)
        elif route.startswith("/api/jobs/") and route.endswith("/cancel"):
            self._json(farm_domain.request_cancel(route.split("/")[3]))
        elif route == "/api/cancel":
            wb.cancel_queued(str(body.get("id") or ""))
            self._json({"ok": True})
        elif route == "/api/runs/verify-steps-batch":
            items = body.get("items") if "items" in body else body
            self._json(farm_domain.verify_run_steps_batch(items))
        elif route.startswith("/api/runs/") and route.endswith("/verify-step"):
            run_id = route.split("/")[3]
            self._json(farm_domain.verify_run_step(run_id, str(body.get("step_id") or ""), body))
        elif route.startswith("/api/runs/") and route.endswith("/retry"):
            self._require_live("Retry run")
            run_id = route.split("/")[3]
            new_id = farm_domain.retry_run_attempt(
                run_id, confirmed=body.get("confirmed") is True,
                idempotency_key=str(body.get("idempotency_key") or ""),
            )
            self._json({"id": new_id}, 202)
        elif route == "/api/evidence/verify":
            self._json(farm_domain.verify_evidence_integrity(
                device_id=str(body.get("device_id") or ""), run_id=str(body.get("run_id") or "")
            ))
        elif route == "/api/fixtures":
            self._json(farm_domain.save_fixture(body), 201)
        elif route.startswith("/api/review-tasks/") and route.endswith("/resolve"):
            self._json(farm_domain.resolve_review_task(route.split("/")[3], body))
        elif route == "/api/preflight/confirm":
            acct_id = str(body.get("account_id") or "").strip()
            if acct_id:
                self._json(farm_domain.confirm_account_login(acct_id, body))
            else:
                self._json(farm_domain.log_activity(str(body.get("device_id") or ""), body), 201)
        elif route == "/api/export/runs.xlsx":
            if not isinstance(body, dict):
                raise ValueError("Export request body must be a JSON object.")
            if "all_runs" in body and not isinstance(body.get("all_runs"), bool):
                raise ValueError("all_runs must be a boolean.")
            all_runs = body.get("all_runs") is True
            has_run_ids = "run_ids" in body and body.get("run_ids") is not None
            if all_runs and has_run_ids:
                raise ValueError("Provide either run_ids or all_runs=true, not both.")
            if all_runs:
                wb_bytes = export.make_workbook(allow_all_runs=True)
                fname = "PUMA-all-runs.xlsx"
            elif has_run_ids:
                wb_bytes = export.make_workbook(run_ids=body.get("run_ids"))
                fname = "PUMA-selected-runs.xlsx"
            else:
                raise ValueError("Provide a non-empty run_ids list, or explicitly set all_runs=true.")
            self._send(wb_bytes,
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       filename=fname)
        else:
            self._json({"error": "Action not found."}, 404)


def _prepare_native_startup(parser, args):
    native = action_catalog.native_distribution(wb.RESEARCH)
    if not native:
        if args.native_only:
            parser.error("Generate the verified public PUMA catalogue before starting the native installation.")
        return False
    from native_catalogue import build_register
    try:
        expected = build_register(wb.RESEARCH)
    except (OSError, ValueError) as error:
        parser.error(f"Cannot verify public PUMA source: {error}")
    register = wb.RESEARCH / "docs" / "puma_app_capabilities.json"
    if json.loads(register.read_text(encoding="utf-8-sig")) != expected:
        parser.error("The installed catalogue does not match the pinned public PUMA source.")
    if not args.data_dir:
        parser.error("Supply a dedicated native installation data directory.")
    marker = wb.DATA / ".canvas-native-profile.json"
    if marker.is_file():
        if json.loads(marker.read_text(encoding="utf-8")) != native:
            parser.error("The data directory belongs to a different Native pin. Historical migration requires review.")
    else:
        if wb.DATA.exists() and any(wb.DATA.iterdir()):
            parser.error("Choose an empty data directory for a fresh native installation.")
        wb.DATA.mkdir(parents=True, exist_ok=True)
        with marker.open("x", encoding="utf-8") as file:
            json.dump(native, file)
    os.environ["PUMA_MAP_OFFLINE"] = "1"
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--preview", action="store_true", help="Run isolated preview with execution disabled")
    parser.add_argument("--native-only", action="store_true", help="Require a verified public Native installation")
    args = parser.parse_args()

    if args.data_dir is not None:
        wb.DATA = args.data_dir.expanduser().resolve()
    elif args.preview:
        wb.DATA = (wb.PROJECT / "local-data" / "preview").resolve()

    # Safety guard: preview mode must never write to the main production data directory.
    prod_dir = (wb.PROJECT / "local-data").resolve()
    if args.preview and wb.DATA == prod_dir:
        wb.DATA = (prod_dir / "preview").resolve()

    native = _prepare_native_startup(parser, args)
    port = args.port if args.port is not None else int(os.environ.get("PUMA_WORKBENCH_PORT", 8643 if args.preview else 8642))

    with FarmHTTPServer(("127.0.0.1", port), Handler) as server:
        server.preview = args.preview
        if args.preview:
            if native:
                preview_seed.ensure_native_demo_db()
            else:
                preview_seed.ensure_preview_db()
        else:
            wb.setup()
        worker = None
        if not args.preview:
            worker = threading.Thread(target=wb.worker, name="puma-worker")
            worker.start()
        threading.Thread(target=server.upstream_checker.request, kwargs={"automatic": True},
                         name="canvas-upstream-startup", daemon=True).start()
        address = f"http://127.0.0.1:{server.server_port}/"
        if args.preview:
            mode = "DEMONSTRATION MODE (ISOLATED SYNTHETIC / PHYSICAL EXECUTION DISABLED)"
        else:
            mode = "NORMAL PRACTITIONER MODE (LIVE BENCH)"
        print(f"PUMA Canvas 0.1.0-alpha.1 | {mode} | {address}", flush=True)
        print(f"Local data | {wb.DATA}", flush=True)
        if not args.no_browser:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            wb.STOP.set()
            wb.WAKE.set()
            if worker:
                if worker.is_alive():
                    print("Closing PUMA Canvas. Active scripts finish cleanup before shutdown.", flush=True)
                worker.join()


if __name__ == "__main__":
    main()
