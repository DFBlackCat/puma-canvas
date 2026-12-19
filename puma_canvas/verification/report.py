"""Render a self-contained inert comparison report and bind the exact input bytes."""
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from html import escape
import json
from pathlib import Path

from .core import compare

MAX_INPUT_BYTES = 12 * 1024 * 1024


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("Input JSON contains duplicate keys.")
        result[k] = v
    return result


def _reject_constant(_):
    raise ValueError("NaN and Infinity are not data values.")


def compare_blobs(blobs, *, max_input_bytes=MAX_INPUT_BYTES, mapped_content_fields=None):
    inputs = {}
    hashes = {}
    for role in ("expected", "decoded", "scope"):
        raw = blobs[role]
        if not isinstance(raw, bytes) or len(raw) > max_input_bytes:
            raise ValueError("A comparison input exceeds the size limit.")
        inputs[role] = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant)
        hashes[role] = {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)}
    result = compare(inputs["expected"], inputs["decoded"], inputs["scope"], mapped_content_fields=mapped_content_fields)
    result["input_files"] = hashes
    return result


def load_comparison(paths):
    blobs = {}
    for role in ("expected", "decoded", "scope"):
        path = Path(paths[role])
        if not path.is_file() or path.suffix.lower() != ".json":
            raise ValueError("Choose the three exact typed JSON files explicitly.")
        with path.open("rb") as f:
            blobs[role] = f.read(MAX_INPUT_BYTES + 1)
    return compare_blobs(blobs)


def html_report(result):
    def e(x):
        return escape(str(x), quote=True)

    def serial(x):
        return e(json.dumps(x, ensure_ascii=False, sort_keys=True, indent=2))

    rows = []
    for r in result["results"]:
        rows.append("<tr>" + "".join(
            f"<td>{e(', '.join(v) if isinstance(v, list) else v)}</td>"
            for v in (r["status"], r["kind"], r["identity"], r.get("occurrence") or "Not recorded", r["expected_ids"], r["decoded_ids"])
        ) + f"<td><pre>{serial(r['timing']) if 'timing' in r else 'Not assessed'}</pre></td>"
            + f"<td><pre>{serial(r['content']) if 'content' in r else 'Not assessed'}</pre></td>"
            + f"<td><pre>{serial(r['differences']) if r['differences'] else 'None recorded'}</pre></td></tr>")
    counts = "".join(f"<li>{e(label)}: {count}</li>" for label, count in result["summary"].items())
    denom = "".join(f"<li>{e(label.replace('_',' '))}: {count}</li>" for label, count in result["denominator"].items())
    sources = "".join(f"<li>{e(label)}: <code>{e(data['sha256'])}</code> ({data['bytes']} bytes). {e(data.get('role_note',''))}</li>"
                      for label, data in result["input_files"].items())
    mapping = ""
    if ingress := result.get("mapped_ingress"):
        def location(item):
            if ingress["source_format"] == "json":
                return f"JSON Pointer {e(item['pointer'])}"
            return f"line {item['physical_start_line']}–{item['physical_end_line']}"
        refrows = "".join(f'<li>{e(item["id"])}: {location(item)}</li>' for item in ingress["source_rows"])
        mapping = (f'<h2>Original mapped input</h2><p>{e(ingress["source_format"].upper())} source SHA-256: '
                   f'<code>{e(ingress["source_sha256"])}</code></p><p>Mapping SHA-256: '
                   f'<code>{e(ingress["mapping_sha256"])}</code></p><p>Original record locations:</p><ul>{refrows}</ul>')

    limits = "".join(f"<li>{e(note)}</li>" for note in result["limitations"])
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; object-src 'none'">
<title>Canvas comparison: {e(result['experiment'])}</title>
<style>
body {{ font:16px system-ui,sans-serif;line-height:1.5;margin:auto;max-width:80rem;padding:1.4rem;color:#152435;background:#fff }}
h1,h2 {{line-height:1.2}} code,pre {{overflow-wrap:anywhere;white-space:pre-wrap}}
section {{overflow:auto}} table {{border-collapse:collapse;width:100%}} th,td {{padding:.55rem;text-align:left;border-bottom:1px solid #ccd3da;vertical-align:top}}
</style>
<main><h1>Typed record comparison</h1><p><strong>Review required</strong> · Experiment {e(result['experiment'])} · Specimen {e(result['specimen'])}</p>
<h2>Scope and limits</h2><p>Kinds: {e(', '.join(result['scope']['kinds']))} · supplied ID namespace: {e(result['scope']['supplied_identity_namespace'])} · decoder clock minus reference: {result['scope']['clock_offset_ms']} ms · tolerance: {result['scope']['tolerance_ms']} ms.</p>
<p>Claimed independent occurrence basis: {e(result['scope']['independent_occurrence_basis_claim'] or "Not supplied")}.</p>
<ul>{limits}</ul><h2>Input and pairing counts</h2><ul>{denom}</ul>
<h2>Comparison results</h2><p>Counts are result rows; an unresolved row can contain multiple source rows.</p><ul>{counts}</ul>
<section aria-label="Result table"><table><thead><tr><th>Status</th><th>Kind</th><th>Identity</th><th>Occurrence</th><th>Expected IDs</th><th>Decoded IDs</th><th>Timing</th><th>Content assessed</th><th>Differences</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></section>
<h2>Input SHA-256</h2><p>These checksums identify the files read. They do not authenticate the source.</p><ul>{sources}</ul>{mapping}</main></html>
"""


def xlsx_report(result):
    """Use the already pinned workbook writer; all input text remains inert."""
    import xlsxwriter

    sink = BytesIO()
    book = xlsxwriter.Workbook(sink, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
    book.set_properties({"title": "Canvas typed comparison", "created": datetime(2000, 1, 1)})
    label = book.add_format({"bold": True, "bottom": 1})
    summary = book.add_worksheet("Scope and inputs")
    summary.set_column(0, 0, 42)
    summary.set_column(1, 1, 96)
    summary.write_row(0, 0, ("Item", "Recorded value"), label)
    lines = [("Experiment", result["experiment"]), ("Specimen", result["specimen"]),
             ("Review", "Operator review required; no accreditation or fitness finding."),
             ("Kinds", ", ".join(result["scope"]["kinds"])),
             ("Supplied ID namespace", result["scope"]["supplied_identity_namespace"]),
             ("Decoder clock offset (ms)", result["scope"]["clock_offset_ms"]),
             ("Tolerance (ms)", result["scope"]["tolerance_ms"]),
             ("Occurrence basis claimed", result["scope"]["independent_occurrence_basis_claim"] or "Not supplied")]
    lines.extend((n.replace("_"," "), v) for n, v in result["denominator"].items())
    lines.extend(("Result rows: " + n, v) for n, v in result["summary"].items())
    lines.extend((role + " input SHA-256", receipt["sha256"]) for role, receipt in result["input_files"].items())
    lines.extend(("Limit", limit) for limit in result["limitations"])
    for row, pair in enumerate(lines, start=1):
        summary.write_row(row, 0, pair)

    records = book.add_worksheet("Records")
    headers = ("Result", "Kind", "Identity", "Occurrence", "Expected UTC", "Reported UTC", "Residual ms",
               "Time within tolerance", "Content checked", "Fields checked", "Fields not assessed", "Result index")
    records.write_row(0, 0, headers, label)
    records.freeze_panes(1, 2)
    records.set_column(0, len(headers)-1, 23)
    sources = book.add_worksheet("Record links")
    sources.write_row(0, 0, ("Result index", "Side", "Source record ID"), label)
    sources.set_column(1, 2, 32)
    discrepancies = book.add_worksheet("Discrepancies")
    discrepancies.write_row(0, 0, ("Result index", "Kind", "Field", "Expected value", "Reported value", "Expected UTC",
                                      "Reported UTC", "Residual ms", "Tolerance ms"), label)
    discrepancies.set_column(1, 6, 24)
    source_row = detail_row = 1
    for index, finding in enumerate(result["results"], start=1):
        timing = finding.get("timing") or {}
        content = finding.get("content") or {}
        records.write_row(index, 0, (finding["status"], finding["kind"], finding["identity"], finding.get("occurrence"),
                                    timing.get("expected_utc"), timing.get("reported_utc"),
                                    timing.get("delta_after_correction_ms"), timing.get("within_tolerance"),
                                    content.get("assessed"), ", ".join(content.get("checked_fields",[])),
                                    ", ".join(content.get("not_assessed_fields",[])), index))
        for side in ("expected", "decoded"):
            for ident in finding[side + "_ids"]:
                sources.write_row(source_row, 0, (index, side, ident))
                source_row += 1
        for difference in finding["differences"]:
            timed = difference["kind"] == "timestamp"
            def typed(key):
                return json.dumps(difference[key], ensure_ascii=False) if not timed and key in difference else None
            discrepancies.write_row(detail_row, 0, (index, difference["kind"], difference.get("field"),
                                    typed("expected"), typed("decoded"), difference.get("expected") if timed else None,
                                    difference.get("decoded") if timed else None, difference.get("delta_after_correction_ms"),
                                    difference.get("tolerance_ms")))
            detail_row += 1
    if ingress := result.get("mapped_ingress"):
        lines = book.add_worksheet("Mapped ingress")
        lines.set_column(0, 0, 28)
        lines.set_column(1, 1, 67)
        lines.write_row(0, 0, ("Source dataset SHA-256", ingress["source_sha256"]), label)
        lines.write_row(1, 0, ("Mapping SHA-256", ingress["mapping_sha256"]), label)
        json_pointers = ingress["source_format"] == "json"
        headers = ("Decoded ID", "JSON Pointer") if json_pointers else ("Decoded ID", "First physical line", "Last physical line")
        lines.write_row(3, 0, headers, label)
        for index, source in enumerate(ingress["source_rows"], start=4):
            positions = (source["pointer"],) if json_pointers else (source["physical_start_line"], source["physical_end_line"])
            lines.write_row(index, 0, (source["id"], *positions))
    book.close()
    return sink.getvalue()


def write_report(path, result):
    output = Path(path)
    suffix = output.suffix.lower()
    if suffix == ".html":
        binary = html_report(result).encode("utf-8")
    elif suffix == ".json":
        binary = (json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
    elif suffix == ".xlsx":
        binary = xlsx_report(result)
    else:
        raise ValueError("Choose a new .html, .xlsx or .json output filename.")
    with output.open("xb") as out:
        out.write(binary)
    return {"output_sha256": sha256(binary).hexdigest(), "output_bytes": len(binary)}
