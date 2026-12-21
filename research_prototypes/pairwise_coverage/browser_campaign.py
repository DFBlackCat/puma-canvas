"""Controlled browser forensic campaign and 17-dimension benchmark presets.

This isolated prototype intentionally performs zero imports from ``puma_canvas``.
Generated browser campaign rows map deterministically to declarative JSON specs
matching the loopback route layout of ``controlled_browser_harness.py``:
``/s/<nonce>/ok``, ``/s/<nonce>/redir``, ``/s/<nonce>/missing``, and
``/s/<nonce>/download``.

All terminology follows British English conventions.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Mapping

from .generator import (
    Constraint,
    CoveringArrayResult,
    Dimension,
    export_rows_csv,
    export_rows_json,
    forbid_combination,
    generate_pairwise_covering_array,
    require_value_if,
)

# Deterministic mapping from navigation outcome to controlled harness routes.
ROUTE_METADATA: dict[str, dict[str, Any]] = {
    "direct_ok": {
        "route_template": "/s/{nonce}/ok",
        "expected_http_status": 200,
        "expected_witness_route": "/s/{nonce}/ok",
        "expected_content_disposition": "inline",
        "notes": "Direct HTTP 200 response expected to record the primary URL witness.",
    },
    "redirect_302": {
        "route_template": "/s/{nonce}/redir",
        "expected_http_status": 302,
        "expected_witness_route": "/s/{nonce}/ok",
        "expected_content_disposition": "inline",
        "notes": (
            "Initial 302 redirect targeting /s/{nonce}/ok; harness verifies both "
            "the redirect hit and the final destination witness."
        ),
    },
    "http_404": {
        "route_template": "/s/{nonce}/missing",
        "expected_http_status": 404,
        "expected_witness_route": "/s/{nonce}/missing",
        "expected_content_disposition": "inline",
        "notes": "Synthetic HTTP 404 response served non-cacheably for negative-path probing.",
    },
    "download": {
        "route_template": "/s/{nonce}/download",
        "expected_http_status": 200,
        "expected_witness_route": "/s/{nonce}/download",
        "expected_content_disposition": "attachment",
        "notes": "Attachment download fixture expected to produce a download artefact.",
    },
}


def build_browser_campaign_spec() -> tuple[tuple[Dimension, ...], tuple[Constraint, ...]]:
    """Define the realistic controlled browser forensic campaign model.

    ``expected_witness_route`` is derived deterministically from ``navigation``
    during spec mapping rather than modelled as an independent factor.
    """
    dimensions = (
        Dimension("mode", ("normal", "incognito")),
        Dimension("navigation", ("direct_ok", "redirect_302", "http_404", "download")),
        Dimension("entry_source", ("address_bar", "link_click", "external_intent")),
        Dimension("cookie_policy", ("first_party", "none")),
        Dimension("referrer", ("present", "omitted")),
        Dimension("content_type", ("html", "txt", "binary")),
        Dimension("cache_hint", ("cacheable", "no_store")),
        Dimension("repeat_visit", ("single", "twice")),
    )

    constraints = (
        forbid_combination(
            "download_not_html",
            "Controlled download endpoint serves attachment payloads (binary or txt), not inline HTML.",
            navigation="download",
            content_type="html",
        ),
        forbid_combination(
            "direct_ok_not_binary",
            "Inline /ok fixture serves html or txt rather than a binary attachment stream.",
            navigation="direct_ok",
            content_type="binary",
        ),
        forbid_combination(
            "redirect_302_not_binary",
            "Target page behind /redir serves html or txt rather than a binary stream.",
            navigation="redirect_302",
            content_type="binary",
        ),
        forbid_combination(
            "http_404_not_binary",
            "Error body on /missing is html or txt rather than a binary stream.",
            navigation="http_404",
            content_type="binary",
        ),
        forbid_combination(
            "http_404_no_store_only",
            "Synthetic 404 probes are served with Cache-Control: no-store to prevent stale error caching.",
            navigation="http_404",
            cache_hint="cacheable",
        ),
        forbid_combination(
            "address_bar_omits_referrer",
            "Direct address-bar navigation does not send an HTTP Referer header.",
            entry_source="address_bar",
            referrer="present",
        ),
        forbid_combination(
            "external_intent_omits_referrer",
            "External VIEW intents do not supply an in-page HTTP Referer header.",
            entry_source="external_intent",
            referrer="present",
        ),
    )
    return dimensions, constraints


def derive_expected_witness_route(
    navigation: str,
    nonce_placeholder: str = "<nonce>",
) -> str:
    """Derive the expected witness route from a campaign row's ``navigation`` value."""
    if navigation not in ROUTE_METADATA:
        raise ValueError(f"Unsupported navigation value: {navigation!r}.")
    template = ROUTE_METADATA[navigation]["expected_witness_route"]
    return str(template).format(nonce=nonce_placeholder)


def map_row_to_harness_spec(
    row: Mapping[str, Any],
    case_index: int,
    nonce_placeholder: str = "<nonce>",
) -> dict[str, Any]:
    """Convert one generated campaign row into a declarative harness JSON spec.

    This dictionary intentionally uses plain JSON types and matches the
    ``/s/<nonce>/ok|redir|missing|download`` routes without importing
    ``controlled_browser_harness.py`` or any ``puma_canvas`` module.
    """
    navigation = str(row["navigation"])
    if navigation not in ROUTE_METADATA:
        raise ValueError(f"Unsupported navigation value: {navigation!r}.")
    meta = ROUTE_METADATA[navigation]
    visits = 2 if row["repeat_visit"] == "twice" else 1
    route_template = str(meta["route_template"]).format(nonce=nonce_placeholder)
    expected_witness_route = derive_expected_witness_route(navigation, nonce_placeholder)

    return {
        "case_id": f"pw-browser-{case_index:03d}",
        "mode": row["mode"],
        "entry_source": row["entry_source"],
        "navigation": navigation,
        "route_template": route_template,
        "expected_http_status": meta["expected_http_status"],
        "expected_witness_route": expected_witness_route,
        "expected_content_disposition": meta["expected_content_disposition"],
        "visits": visits,
        "repeat_visit": row["repeat_visit"],
        "query_params": {
            "cookie_policy": row["cookie_policy"],
            "content_type": row["content_type"],
            "cache_hint": row["cache_hint"],
        },
        "request_headers": {
            "referer_expected": row["referrer"] == "present",
        },
        "notes": str(meta["notes"]).format(nonce=nonce_placeholder),
    }


def generate_browser_campaign(
    *,
    seed: int = 42,
    candidates_per_row: int = 24,
) -> tuple[CoveringArrayResult, list[dict[str, Any]]]:
    """Generate the controlled browser pairwise campaign and declarative specs."""
    dimensions, constraints = build_browser_campaign_spec()
    result = generate_pairwise_covering_array(
        dimensions,
        constraints,
        seed=seed,
        candidates_per_row=candidates_per_row,
        compact=True,
    )
    specs = [
        map_row_to_harness_spec(row, idx)
        for idx, row in enumerate(result.rows, start=1)
    ]
    return result, specs


def build_forensic_17d_benchmark_spec() -> tuple[tuple[Dimension, ...], tuple[Constraint, ...]]:
    """Build an independent 17-dimension forensic benchmark preset.

    Models 17 mobile-browser and forensic-acquisition dimensions with an
    unconstrained Cartesian product of ``22,394,880,000`` combinations
    (``6^2 * 5^4 * 4^6 * 3^5``), testing whether this pure-stdlib generator
    reproduces the Strategic Research R10-11 order of magnitude (``>10^9``
    combinations compressed below ``60`` constrained rows with 100% valid-pair
    coverage and zero violations).
    """
    dimensions = (
        Dimension("android_api", ("api_33", "api_34", "api_35")),
        Dimension("browser_engine", ("chrome", "firefox", "webview")),
        Dimension("session_mode", ("normal", "incognito", "guest")),
        Dimension("sync_state", ("disabled", "history_only", "full_sync")),
        Dimension("account_state", ("signed_out", "signed_in", "work_profile")),
        Dimension("protocol", ("https", "http", "file", "content")),
        Dimension("status_code", ("200", "302", "404", "none")),
        Dimension("navigation_trigger", ("typed", "link", "redirect", "external_intent")),
        Dimension("cookie_policy", ("first_party", "third_party", "blocked", "none")),
        Dimension("cache_policy", ("cacheable", "revalidated", "no_store", "offline_cache")),
        Dimension("download_state", ("none", "completed", "cancelled", "failed")),
        Dimension("content_type", ("html", "txt", "pdf", "binary", "none")),
        Dimension(
            "storage_location",
            ("internal_app", "external_downloads", "sdcard_public", "saf_picker", "memory_only"),
        ),
        Dimension(
            "acquisition_method",
            ("adb_logical", "app_backup", "full_filesystem", "physical_image", "live_triage"),
        ),
        Dimension(
            "timezone_context",
            ("utc", "europe_amsterdam", "america_new_york", "asia_tokyo", "dst_transition"),
        ),
        Dimension(
            "referrer_state",
            ("same_origin", "cross_origin", "origin_only", "omitted", "meta_refresh", "intent_extra"),
        ),
        Dimension(
            "network_condition",
            ("wifi_normal", "cellular_nat", "offline", "captive_portal", "proxy_mitm", "loopback_harness"),
        ),
    )

    constraints = (
        # Session, account, engine, and sync realism.
        require_value_if(
            "incognito_no_sync",
            {"session_mode": "incognito"},
            "sync_state",
            ("disabled",),
            "Incognito sessions do not run account sync.",
        ),
        require_value_if(
            "guest_no_sync",
            {"session_mode": "guest"},
            "sync_state",
            ("disabled",),
            "Guest sessions do not run account sync.",
        ),
        require_value_if(
            "signed_out_no_sync",
            {"account_state": "signed_out"},
            "sync_state",
            ("disabled",),
            "Signed-out profiles cannot synchronise browser state.",
        ),
        require_value_if(
            "guest_signed_out_only",
            {"session_mode": "guest"},
            "account_state",
            ("signed_out",),
            "Guest sessions operate signed out.",
        ),
        require_value_if(
            "webview_no_sync",
            {"browser_engine": "webview"},
            "sync_state",
            ("disabled",),
            "Embedded Android System WebView does not provide browser sync.",
        ),
        require_value_if(
            "webview_normal_mode_only",
            {"browser_engine": "webview"},
            "session_mode",
            ("normal",),
            "Android System WebView has no built-in Chrome Incognito or Guest profile.",
        ),
        # Protocol and HTTP status/header semantics.
        require_value_if(
            "file_protocol_no_http_status",
            {"protocol": "file"},
            "status_code",
            ("none",),
            "Local file:// reads have no HTTP status code.",
        ),
        require_value_if(
            "content_protocol_no_http_status",
            {"protocol": "content"},
            "status_code",
            ("none",),
            "Android content:// URIs have no HTTP status code.",
        ),
        forbid_combination(
            "https_requires_http_status",
            "HTTPS requests must carry an HTTP status code.",
            protocol="https",
            status_code="none",
        ),
        forbid_combination(
            "http_requires_http_status",
            "HTTP requests must carry an HTTP status code.",
            protocol="http",
            status_code="none",
        ),
        require_value_if(
            "file_protocol_no_network_cookies",
            {"protocol": "file"},
            "cookie_policy",
            ("blocked", "none"),
            "file:// resources do not send or receive HTTP cookies.",
        ),
        require_value_if(
            "content_protocol_no_network_cookies",
            {"protocol": "content"},
            "cookie_policy",
            ("blocked", "none"),
            "content:// URIs do not send or receive HTTP cookies.",
        ),
        require_value_if(
            "file_protocol_no_http_referrer",
            {"protocol": "file"},
            "referrer_state",
            ("omitted", "intent_extra"),
            "file:// navigations do not emit HTTP Referer headers.",
        ),
        forbid_combination(
            "file_no_offline_http_cache",
            "file:// reads are not served from an HTTP offline cache.",
            protocol="file",
            cache_policy="offline_cache",
        ),
        # Navigation triggers and Referer expectations.
        require_value_if(
            "typed_no_http_referrer",
            {"navigation_trigger": "typed"},
            "referrer_state",
            ("omitted",),
            "Typed URLs emit no HTTP Referer or intent extra.",
        ),
        require_value_if(
            "external_intent_no_http_referrer",
            {"navigation_trigger": "external_intent"},
            "referrer_state",
            ("omitted", "intent_extra"),
            "External intents may include an intent extra, not an HTTP origin Referer.",
        ),
        # Downloads, status codes, content MIME type, and storage location.
        forbid_combination(
            "download_completed_requires_mime",
            "A completed download artefact must have a non-'none' content type.",
            download_state="completed",
            content_type="none",
        ),
        forbid_combination(
            "download_completed_not_memory_only",
            "A completed download artefact must persist beyond memory_only.",
            download_state="completed",
            storage_location="memory_only",
        ),
        forbid_combination(
            "status_302_no_completed_download",
            "An unfollowed 302 redirect response is not a completed download artefact.",
            status_code="302",
            download_state="completed",
        ),
        forbid_combination(
            "status_404_no_completed_download",
            "An HTTP 404 error response does not yield a completed download artefact.",
            status_code="404",
            download_state="completed",
        ),
        forbid_combination(
            "http_404_not_offline_cache",
            "Offline cache does not originate synthetic HTTP 404 probes.",
            status_code="404",
            cache_policy="offline_cache",
        ),
        # Network conditions and protocol compatibility.
        require_value_if(
            "loopback_harness_http_only",
            {"network_condition": "loopback_harness"},
            "protocol",
            ("http", "https"),
            "Loopback test harness operates over HTTP or HTTPS.",
        ),
        require_value_if(
            "proxy_mitm_http_only",
            {"network_condition": "proxy_mitm"},
            "protocol",
            ("http", "https"),
            "An intercepting HTTP proxy applies only to HTTP/HTTPS traffic.",
        ),
        require_value_if(
            "captive_portal_http_only",
            {"network_condition": "captive_portal"},
            "protocol",
            ("http", "https"),
            "Captive portals affect HTTP/HTTPS navigation only.",
        ),
        forbid_combination(
            "offline_no_302",
            "Offline runs cannot receive live HTTP 302 redirects.",
            network_condition="offline",
            status_code="302",
        ),
        forbid_combination(
            "offline_no_404",
            "Offline runs cannot receive live HTTP 404 responses.",
            network_condition="offline",
            status_code="404",
        ),
        # Higher-order (ternary) constraints to verify non-binary pruning.
        Constraint(
            name="offline_https_requires_offline_cache",
            dimensions=("network_condition", "protocol", "cache_policy"),
            predicate=lambda a: (
                a["network_condition"] == "offline"
                and a["protocol"] == "https"
                and a["cache_policy"] != "offline_cache"
            ),
            description="Offline HTTPS loads can succeed only when served from offline_cache.",
        ),
        Constraint(
            name="offline_http_requires_offline_cache",
            dimensions=("network_condition", "protocol", "cache_policy"),
            predicate=lambda a: (
                a["network_condition"] == "offline"
                and a["protocol"] == "http"
                and a["cache_policy"] != "offline_cache"
            ),
            description="Offline HTTP loads can succeed only when served from offline_cache.",
        ),
    )
    return dimensions, constraints


def run_forensic_17d_benchmark(
    *,
    seed: int = 42,
    candidates_per_row: int = 24,
) -> CoveringArrayResult:
    """Execute the 17-dimension forensic benchmark preset."""
    dimensions, constraints = build_forensic_17d_benchmark_spec()
    return generate_pairwise_covering_array(
        dimensions,
        constraints,
        seed=seed,
        candidates_per_row=candidates_per_row,
        compact=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run isolated pairwise coverage browser campaign and 17D benchmark.",
    )
    parser.add_argument("--seed", type=int, default=42, help="Deterministic PRNG seed.")
    parser.add_argument(
        "--candidates",
        type=int,
        default=24,
        help="Greedy candidate rows evaluated per covering-array step.",
    )
    parser.add_argument(
        "--export-dir",
        type=Path,
        default=None,
        help="Optional directory to write JSON/CSV outputs for manual inspection.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON summary to stdout.",
    )
    args = parser.parse_args(argv)

    browser_result, harness_specs = generate_browser_campaign(
        seed=args.seed,
        candidates_per_row=args.candidates,
    )
    bench_result = run_forensic_17d_benchmark(
        seed=args.seed,
        candidates_per_row=args.candidates,
    )

    if args.export_dir is not None:
        args.export_dir.mkdir(parents=True, exist_ok=True)
        export_rows_json(browser_result, args.export_dir / "browser_campaign.json")
        export_rows_csv(browser_result, args.export_dir / "browser_campaign.csv")
        (args.export_dir / "browser_harness_specs.json").write_text(
            json.dumps(harness_specs, indent=2) + "\n",
            encoding="utf-8",
        )
        export_rows_json(bench_result, args.export_dir / "benchmark_17d.json")
        export_rows_csv(bench_result, args.export_dir / "benchmark_17d.csv")

    summary = {
        "browser_campaign": {
            **browser_result.to_summary_dict(),
            "harness_spec_count": len(harness_specs),
            "sample_harness_spec": harness_specs[0] if harness_specs else None,
        },
        "benchmark_17d": bench_result.to_summary_dict(),
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        for label, data in (
            ("Controlled browser campaign", summary["browser_campaign"]),
            ("17-dimension forensic benchmark", summary["benchmark_17d"]),
        ):
            print(f"=== {label} ===")
            print(f"  Dimensions:           {data['dimension_count']}")
            print(f"  Constraints:          {data['constraint_count']}")
            print(f"  Cartesian size:       {data['cartesian_size']:,}")
            print(f"  Covering-array rows:  {data['row_count']}")
            print(f"  Compression ratio:    {data['compression_ratio']:,.2f}x")
            print(f"  Raw pairs:            {data['total_raw_pairs']:,}")
            print(f"  Excluded pairs:       {data['excluded_impossible_pairs']:,}")
            print(
                f"  Valid pairs covered:  {data['covered_pairs']:,}/{data['total_valid_pairs']:,}"
            )
            print(f"  Constraint violations:{data['constraint_violations']}")
            print(f"  Runtime:              {data['runtime_ms']:.3f} ms")
            print(f"  Verification passed:  {data['verification_passed']}")
        print(f"  Mapped harness specs: {len(harness_specs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
