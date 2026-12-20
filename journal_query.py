"""Deterministic Journal WHERE query compiler and SQLite executor for PUMA Canvas.

Ported from OpenVAL/Aperture ``farm/journal_query.py`` and targeted at Canvas's
``journal_entries`` + ``journal_entry_time_index`` schema. Uses parameterised
SQL placeholders exclusively — user literals are never interpolated into SQL.
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

RECORD_SCOPES = (
    "effective_only",
    "all_revisions",
    "all_including_tombstones",
    "superseded_only",
    "corrections_only",
    "originals_only",
)

# Handles both explicit v13 supersedes_entry_id chains AND legacy v12 amends_entry_id links.
# Split into separate EXISTS branches so SQLite uses partial covering indexes cleanly
# and short-circuits when j.amends_entry_id is empty (the common case).
IS_SUPERSEDED_SQL = (
    "(EXISTS (SELECT 1 FROM journal_entries n "
    "WHERE n.supersedes_entry_id = j.id AND n.supersedes_entry_id != '') "
    "OR EXISTS (SELECT 1 FROM journal_entries n "
    "WHERE n.entry_kind = 'amendment' AND n.amends_entry_id = j.id AND n.amends_entry_id != '' "
    "AND (n.seq > j.seq OR (n.seq = j.seq AND n.id > j.id))) "
    "OR (j.amends_entry_id != '' AND EXISTS (SELECT 1 FROM journal_entries n "
    "WHERE n.entry_kind = 'amendment' AND n.amends_entry_id = j.amends_entry_id AND n.amends_entry_id != '' "
    "AND (n.seq > j.seq OR (n.seq = j.seq AND n.id > j.id)))))"
)

RECORD_STATUS_SQL = (
    "CASE "
    "WHEN j.retracted = 1 THEN 'tombstoned' "
    f"WHEN {IS_SUPERSEDED_SQL} THEN 'superseded' "
    "WHEN j.revision_n > 1 OR j.entry_kind = 'amendment' THEN 'effective_correction' "
    "ELSE 'original' "
    "END"
)

JOURNAL_COLUMNS: tuple[dict[str, Any], ...] = (
    {"name": "seq", "type": "int"},
    {"name": "id", "type": "text"},
    {"name": "entry_kind", "type": "enum"},
    {"name": "device_id", "type": "text"},
    {"name": "device_label", "type": "text"},
    {"name": "device_epoch_id", "type": "text"},
    {"name": "scenario_id", "type": "text"},
    {"name": "scenario_name", "type": "text"},
    {"name": "scenario_revision", "type": "int"},
    {"name": "scenario_run_id", "type": "text"},
    {"name": "run_id", "type": "text"},
    {"name": "node_id", "type": "text"},
    {"name": "attempt_index", "type": "int"},
    {"name": "session_id", "type": "text"},
    {"name": "session_name", "type": "text"},
    {"name": "app_id", "type": "text"},
    {"name": "app_name", "type": "text"},
    {"name": "app_package", "type": "text"},
    {"name": "app_version", "type": "text"},
    {"name": "action_id", "type": "text"},
    {"name": "action_label", "type": "text"},
    {"name": "intended_activity", "type": "text"},
    {"name": "parameters_json", "type": "json"},
    {"name": "data_direction", "type": "enum"},
    {"name": "counterparty_device_id", "type": "text"},
    {"name": "counterparty_device_label", "type": "text"},
    {"name": "started_at", "type": "datetime"},
    {"name": "finished_at", "type": "datetime"},
    {"name": "duration_ms", "type": "int"},
    {"name": "run_outcome", "type": "enum"},
    {"name": "exit_code", "type": "int"},
    {"name": "practitioner_outcome", "type": "enum"},
    {"name": "practitioner_note", "type": "text"},
    {"name": "practitioner_reviewed_at", "type": "datetime"},
    {"name": "evidence_refs_json", "type": "json"},
    {"name": "amends_entry_id", "type": "text"},
    {"name": "amendment_reason", "type": "text"},
    {"name": "source_key", "type": "text"},
    {"name": "recorded_at", "type": "datetime"},
    {"name": "ledger_hash", "type": "text"},
    {"name": "root_entry_id", "type": "text"},
    {"name": "supersedes_entry_id", "type": "text"},
    {"name": "revision_n", "type": "int"},
    {"name": "truth_domain", "type": "enum"},
    {"name": "origin_class", "type": "enum"},
    {"name": "expected_artifact", "type": "text"},
    {"name": "media_descriptor", "type": "text"},
    {"name": "relations_json", "type": "json"},
    {"name": "retracted", "type": "bool"},
    {"name": "retraction_reason", "type": "text"},
    {"name": "record_status", "type": "enum"},
)

COL_NAMES: list[str] = [c["name"] for c in JOURNAL_COLUMNS]
COL_SET: set[str] = set(COL_NAMES)
COL_TYPES: dict[str, str] = {c["name"]: c["type"] for c in JOURNAL_COLUMNS}

COL_ALIASES: dict[str, str] = {
    "app": "app_name",
    "device": "device_label",
    "review": "practitioner_outcome",
    "outcome": "run_outcome",
    "state": "run_outcome",
    "session": "session_name",
    "run": "scenario_run_id",
    "origin": "origin_class",
    "note": "practitioner_note",
    "activity": "intended_activity",
    "occurred_at": "started_at",
    "timestamp": "started_at",
    "direction": "data_direction",
    "retracted": "retracted",
    "expected_artifact": "expected_artifact",
    "media": "media_descriptor",
    "truth_domain": "truth_domain",
    "id": "id",
    "seq": "seq",
    "entry_kind": "entry_kind",
}

VIRTUAL_BOOL_SQL: dict[str, str] = {
    "has_screenshot": """(LOWER(j.evidence_refs_json) LIKE '%"screenshot"%')""",
    "manual": "(j.entry_kind = 'manual_activity')",
}

SEARCHABLE_COLS: tuple[str, ...] = (
    "id",
    "device_label",
    "scenario_name",
    "session_name",
    "app_name",
    "app_package",
    "action_label",
    "intended_activity",
    "practitioner_note",
    "amendment_reason",
    "expected_artifact",
    "media_descriptor",
    "parameters_json",
)

COL_SQL_EXPR: dict[str, str] = {
    c: (RECORD_STATUS_SQL if c == "record_status" else f"j.{c}")
    for c in COL_NAMES
}

FROM_JOIN_SQL = "FROM journal_entries j LEFT JOIN journal_entry_time_index t ON t.entry_id = j.id"


class FilterSyntaxError(ValueError):
    """Structured syntax error for Journal WHERE expressions."""

    def __init__(self, message: str, position: int = 0, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.position = position
        self.hint = hint


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def parse_iso_to_utc_us(val: str) -> int:
    """Parse an ISO-8601 timestamp (Z or explicit +/-HH:MM, naive treated as UTC) into UTC microseconds."""
    raw = str(val or "").strip()
    if not raw:
        raise ValueError("Empty timestamp")
    norm = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    dt = datetime.fromisoformat(norm)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    delta = dt - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def _safe_parse_ts_us(val: Any, pos: int = 0) -> int:
    try:
        return parse_iso_to_utc_us(str(val))
    except Exception as exc:
        raise FilterSyntaxError(
            f"Invalid ISO-8601 timestamp '{val}': {exc}",
            pos,
            "Use YYYY-MM-DDTHH:MM:SS[.ffffff][Z|+HH:MM].",
        ) from exc


def _escape_like_literal(val: str) -> str:
    return val.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@dataclass
class Token:
    kind: str  # IDENT, STR, NUM, BOOL, OP, LPAREN, RPAREN, COMMA, KEYWORD
    value: str
    pos: int


KEYWORDS = frozenset({"AND", "OR", "NOT", "IS", "NULL", "IN", "LIKE", "ILIKE", "CONTAINS", "BETWEEN"})
MULTI_OPS = frozenset({"!=", "<>", "<=", ">=", "!~"})
SINGLE_OPS = frozenset({"=", "<", ">", "~"})


def tokenize_where(expr: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "(":
            tokens.append(Token("LPAREN", "(", i))
            i += 1
            continue
        if ch == ")":
            tokens.append(Token("RPAREN", ")", i))
            i += 1
            continue
        if ch == ",":
            tokens.append(Token("COMMA", ",", i))
            i += 1
            continue
        if expr[i : i + 3] == "===":
            raise FilterSyntaxError(
                "Unexpected operator '==='; use '=' for SQL equality.",
                i,
                "Replace '===' with '='.",
            )
        if expr[i : i + 2] == "==":
            raise FilterSyntaxError(
                "Unexpected operator '=='; use '=' for SQL equality.",
                i,
                "Replace '==' with '='.",
            )
        if expr[i : i + 2] in MULTI_OPS:
            tokens.append(Token("OP", expr[i : i + 2], i))
            i += 2
            continue
        if ch in SINGLE_OPS:
            tokens.append(Token("OP", ch, i))
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            start = i
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                c = expr[i]
                if c == "\\" and i + 1 < n:
                    buf.append(expr[i + 1])
                    i += 2
                    continue
                if c == quote:
                    if i + 1 < n and expr[i + 1] == quote:
                        buf.append(quote)
                        i += 2
                        continue
                    closed = True
                    i += 1
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise FilterSyntaxError(
                    f"Unterminated string literal starting at position {start}.",
                    start,
                    "Close the quoted string.",
                )
            tokens.append(Token("STR", "".join(buf), start))
            continue
        m_num = re.match(r"-?\d+(?:\.\d+)?", expr[i:])
        if m_num:
            tokens.append(Token("NUM", m_num.group(0), i))
            i += len(m_num.group(0))
            continue
        m_ident = re.match(r"[A-Za-z_][A-Za-z0-9_]*", expr[i:])
        if m_ident:
            word = m_ident.group(0)
            upper = word.upper()
            if upper in ("TRUE", "FALSE"):
                tokens.append(Token("BOOL", "1" if upper == "TRUE" else "0", i))
            elif upper in KEYWORDS:
                tokens.append(Token("KEYWORD", upper, i))
            else:
                tokens.append(Token("IDENT", word, i))
            i += len(word)
            continue
        raise FilterSyntaxError(
            f"Unexpected character '{ch}' at position {i}.",
            i,
            "Check syntax near operator or identifier.",
        )
    return tokens


def _resolve_col(raw: str) -> str:
    low = raw.lower()
    if low in VIRTUAL_BOOL_SQL:
        return low
    if low in COL_ALIASES:
        return COL_ALIASES[low]
    if raw in COL_SET:
        return raw
    if low in COL_SET:
        return low
    return raw


class WhereParser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.idx = 0

    def peek(self) -> Token | None:
        return self.tokens[self.idx] if self.idx < len(self.tokens) else None

    def consume(self) -> Token:
        tok = self.tokens[self.idx]
        self.idx += 1
        return tok

    def parse(self) -> tuple[str, list[Any]]:
        sql, params = self.parse_or()
        if self.idx < len(self.tokens):
            tok = self.tokens[self.idx]
            raise FilterSyntaxError(
                f"Unexpected token '{tok.value}' at position {tok.pos}.",
                tok.pos,
                "Combine multiple predicates with AND or OR.",
            )
        return sql, params

    def parse_or(self) -> tuple[str, list[Any]]:
        left_sql, params = self.parse_and()
        parts = [left_sql]
        while (tok := self.peek()) and tok.kind == "KEYWORD" and tok.value == "OR":
            self.consume()
            r_sql, r_params = self.parse_and()
            parts.append(r_sql)
            params.extend(r_params)
        if len(parts) == 1:
            return parts[0], params
        return "(" + " OR ".join(parts) + ")", params

    def parse_and(self) -> tuple[str, list[Any]]:
        left_sql, params = self.parse_not()
        parts = [left_sql]
        while (tok := self.peek()) and tok.kind == "KEYWORD" and tok.value == "AND":
            self.consume()
            r_sql, r_params = self.parse_not()
            parts.append(r_sql)
            params.extend(r_params)
        if len(parts) == 1:
            return parts[0], params
        return "(" + " AND ".join(parts) + ")", params

    def parse_not(self) -> tuple[str, list[Any]]:
        if (tok := self.peek()) and tok.kind == "KEYWORD" and tok.value == "NOT":
            self.consume()
            sql, params = self.parse_not()
            return f"(NOT {sql})", params
        return self.parse_primary()

    def parse_literal(self) -> Any:
        tok = self.peek()
        if not tok:
            raise FilterSyntaxError(
                "Expected literal value at end of WHERE expression.",
                0,
                "Provide a string, boolean, or numeric literal.",
            )
        if tok.kind == "STR":
            self.consume()
            return tok.value
        if tok.kind == "BOOL":
            self.consume()
            return int(tok.value)
        if tok.kind == "NUM":
            self.consume()
            return float(tok.value) if "." in tok.value else int(tok.value)
        raise FilterSyntaxError(
            f"Expected literal value instead of '{tok.value}' at position {tok.pos}.",
            tok.pos,
            "Wrap string literals in single quotes, e.g. app = 'WhatsApp'.",
        )

    def _parse_virtual_bool(self, col: str, col_tok: Token) -> tuple[str, list[Any]]:
        bool_expr = VIRTUAL_BOOL_SQL[col]
        nxt = self.peek()
        if not nxt or nxt.kind in ("RPAREN",) or (nxt.kind == "KEYWORD" and nxt.value in ("AND", "OR")):
            return bool_expr, []
        if nxt.kind == "OP" and nxt.value in ("=", "!=", "<>"):
            op = self.consume().value
            val = self.parse_literal()
            if isinstance(val, str):
                low = val.strip().lower()
                if low in ("true", "1", "yes"):
                    bval = 1
                elif low in ("false", "0", "no"):
                    bval = 0
                else:
                    raise FilterSyntaxError(
                        f"Expected boolean value for '{col}', got '{val}'.",
                        nxt.pos,
                        "Use true/false or 1/0.",
                    )
            else:
                bval = 1 if val else 0
            want_true = (bval == 1) if op == "=" else (bval == 0)
            return (bool_expr if want_true else f"(NOT {bool_expr})"), []
        raise FilterSyntaxError(
            f"Unsupported operator '{nxt.value}' after boolean filter '{col_tok.value}'.",
            nxt.pos,
            f"Use '{col_tok.value} = true', '{col_tok.value} = false', or standalone '{col_tok.value}'.",
        )

    def parse_primary(self) -> tuple[str, list[Any]]:
        tok = self.peek()
        if not tok:
            raise FilterSyntaxError(
                "Unexpected end of WHERE expression.",
                0,
                "Complete the condition or remove trailing logical operator.",
            )
        if tok.kind == "LPAREN":
            self.consume()
            sql, params = self.parse_or()
            close = self.peek()
            if not close or close.kind != "RPAREN":
                raise FilterSyntaxError(
                    f"Missing closing ')' for parenthesis opened at position {tok.pos}.",
                    tok.pos,
                )
            self.consume()
            return f"({sql})", params

        if tok.kind != "IDENT":
            raise FilterSyntaxError(
                f"Expected column identifier instead of '{tok.value}' at position {tok.pos}.",
                tok.pos,
            )

        col_tok = self.consume()
        col = _resolve_col(col_tok.value)
        if col in VIRTUAL_BOOL_SQL:
            return self._parse_virtual_bool(col, col_tok)
        if col not in COL_SET:
            valid_hint = sorted(set(COL_ALIASES.keys()) | set(VIRTUAL_BOOL_SQL.keys()))
            raise FilterSyntaxError(
                f"Unknown column '{col_tok.value}' at position {col_tok.pos}.",
                col_tok.pos,
                f"Try aliases: {', '.join(valid_hint)}",
            )
        col_expr = COL_SQL_EXPR[col]
        is_ts_col = col == "started_at"

        nxt = self.peek()
        if not nxt:
            raise FilterSyntaxError(f"Expected operator after column '{col_tok.value}'.", col_tok.pos)

        # IS [NOT] NULL
        if nxt.kind == "KEYWORD" and nxt.value == "IS":
            self.consume()
            neg = False
            if (t2 := self.peek()) and t2.kind == "KEYWORD" and t2.value == "NOT":
                neg = True
                self.consume()
            t3 = self.peek()
            if not t3 or t3.kind != "KEYWORD" or t3.value != "NULL":
                pos = t3.pos if t3 else col_tok.pos
                raise FilterSyntaxError("Expected 'NULL' after 'IS'.", pos)
            self.consume()
            return (f"{col_expr} IS NOT NULL" if neg else f"{col_expr} IS NULL"), []

        # NOT LIKE / NOT ILIKE / NOT CONTAINS / NOT IN
        neg_op = False
        if nxt.kind == "KEYWORD" and nxt.value == "NOT":
            neg_op = True
            self.consume()
            nxt = self.peek()
            if not nxt:
                raise FilterSyntaxError(f"Expected LIKE, CONTAINS, or IN after '{col_tok.value} NOT'.", col_tok.pos)

        if nxt.kind == "KEYWORD" and nxt.value in ("LIKE", "ILIKE"):
            self.consume()
            val = str(self.parse_literal())
            op_sql = "NOT LIKE" if neg_op else "LIKE"
            return f"LOWER(COALESCE(CAST({col_expr} AS TEXT), '')) {op_sql} LOWER(?)", [val]

        if nxt.kind == "KEYWORD" and nxt.value == "CONTAINS":
            self.consume()
            val = str(self.parse_literal())
            op_sql = "NOT LIKE" if neg_op else "LIKE"
            escaped = _escape_like_literal(val)
            return f"LOWER(COALESCE(CAST({col_expr} AS TEXT), '')) {op_sql} LOWER(?) ESCAPE '\\'", [f"%{escaped}%"]

        if nxt.kind == "KEYWORD" and nxt.value == "IN":
            self.consume()
            lp = self.peek()
            if not lp or lp.kind != "LPAREN":
                raise FilterSyntaxError("Expected '(' after IN.", nxt.pos)
            self.consume()
            vals = [self.parse_literal()]
            while (c := self.peek()) and c.kind == "COMMA":
                self.consume()
                vals.append(self.parse_literal())
            rp = self.peek()
            if not rp or rp.kind != "RPAREN":
                raise FilterSyntaxError("Missing ')' at end of IN (...) list.", lp.pos)
            self.consume()
            ph = ", ".join("?" for _ in vals)
            op_sql = "NOT IN" if neg_op else "IN"
            return f"{col_expr} {op_sql} ({ph})", vals

        if nxt.kind == "KEYWORD" and nxt.value == "BETWEEN":
            if neg_op:
                raise FilterSyntaxError("Use parentheses with NOT (... BETWEEN ...).", nxt.pos)
            self.consume()
            v1 = self.parse_literal()
            kw_and = self.peek()
            if not kw_and or kw_and.kind != "KEYWORD" or kw_and.value != "AND":
                raise FilterSyntaxError("Expected 'AND' inside BETWEEN expression.", nxt.pos)
            self.consume()
            v2 = self.parse_literal()
            if is_ts_col:
                return "(t.occurred_at_us >= ? AND t.occurred_at_us <= ?)", [
                    _safe_parse_ts_us(v1, nxt.pos),
                    _safe_parse_ts_us(v2, nxt.pos),
                ]
            return f"({col_expr} >= ? AND {col_expr} <= ?)", [v1, v2]

        if neg_op:
            raise FilterSyntaxError(f"Unexpected 'NOT' before '{nxt.value}'.", nxt.pos)

        if nxt.kind == "OP":
            op = self.consume().value
            val = self.parse_literal()
            if op == "~":
                escaped = _escape_like_literal(str(val))
                return f"LOWER(COALESCE(CAST({col_expr} AS TEXT), '')) LIKE LOWER(?) ESCAPE '\\'", [f"%{escaped}%"]
            if op == "!~":
                escaped = _escape_like_literal(str(val))
                return f"LOWER(COALESCE(CAST({col_expr} AS TEXT), '')) NOT LIKE LOWER(?) ESCAPE '\\'", [f"%{escaped}%"]
            if is_ts_col:
                return f"t.occurred_at_us {op} ?", [_safe_parse_ts_us(val, nxt.pos)]
            return f"{col_expr} {op} ?", [val]

        raise FilterSyntaxError(
            f"Unsupported operator '{nxt.value}' after column '{col_tok.value}'.",
            nxt.pos,
        )


def _coerce_for_col(col: str, val: Any) -> Any:
    ctype = COL_TYPES.get(col, "text")
    if ctype == "int":
        try:
            return int(val)
        except Exception:
            return val
    if ctype == "bool":
        if isinstance(val, str):
            low = val.strip().lower()
            if low in ("true", "1", "yes"):
                return 1
            if low in ("false", "0", "no"):
                return 0
        return 1 if val else 0
    return str(val)


def _scope_clause(record_scope: str) -> str:
    scope = str(record_scope or "effective_only").strip()
    if scope == "all_including_tombstones":
        return ""
    if scope == "all_revisions":
        return "j.retracted = 0"
    if scope == "superseded_only":
        return IS_SUPERSEDED_SQL
    if scope == "corrections_only":
        return "(j.revision_n > 1 OR j.entry_kind = 'amendment')"
    if scope == "originals_only":
        return "(j.revision_n = 1 AND j.entry_kind != 'amendment')"
    # Default: effective_only (latest non-retracted revision per lineage)
    return f"j.retracted = 0 AND NOT {IS_SUPERSEDED_SQL}"


def _superseded_id_set(conn: sqlite3.Connection) -> set[str]:
    """Compute exact superseded entry IDs from only the partial amendment/supersedes indexes."""
    sup: set[str] = set()
    for (sid,) in conn.execute(
        "SELECT DISTINCT supersedes_entry_id FROM journal_entries WHERE supersedes_entry_id != ''"
    ).fetchall():
        if sid:
            sup.add(str(sid))
    am_by_root: dict[str, list[tuple[int, str]]] = {}
    for eid, amends_id, seq in conn.execute(
        "SELECT id, amends_entry_id, seq FROM journal_entries "
        "WHERE entry_kind = 'amendment' AND amends_entry_id != ''"
    ).fetchall():
        aid = str(amends_id or "")
        if not aid:
            continue
        sup.add(aid)
        am_by_root.setdefault(aid, []).append((int(seq or 0), str(eid or "")))
    for items in am_by_root.values():
        if len(items) > 1:
            items.sort()
            for _, old_id in items[:-1]:
                sup.add(old_id)
    return sup


def sync_time_index(conn: sqlite3.Connection) -> None:
    """Populate missing journal_entry_time_index rows from started_at / recorded_at."""
    # Append-only triggers prevent deletes; matching counts avoid a full LEFT JOIN scan.
    je_cnt = int(conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0])
    ti_cnt = int(conn.execute("SELECT COUNT(*) FROM journal_entry_time_index").fetchone()[0])
    if je_cnt == ti_cnt:
        return
    has_missing = conn.execute(
        """SELECT EXISTS (
             SELECT 1 FROM journal_entries j
             LEFT JOIN journal_entry_time_index t ON t.entry_id = j.id
             WHERE t.entry_id IS NULL
           )"""
    ).fetchone()[0]
    if not has_missing:
        return
    now_iso = _utc_now()
    rows = conn.execute(
        """SELECT j.id, j.started_at, j.recorded_at
           FROM journal_entries j
           LEFT JOIN journal_entry_time_index t ON t.entry_id = j.id
           WHERE t.entry_id IS NULL"""
    ).fetchall()
    inserts: list[tuple[str, int]] = []
    for r in rows:
        src = r[1] or r[2] or now_iso
        try:
            us = parse_iso_to_utc_us(src)
        except Exception:
            us = parse_iso_to_utc_us(now_iso)
        inserts.append((str(r[0]), us))
    if inserts:
        conn.executemany(
            "INSERT OR IGNORE INTO journal_entry_time_index(entry_id, occurred_at_us) VALUES(?, ?)",
            inserts,
        )


def compile_journal_query(params_in: dict[str, Any]) -> tuple[str, list[Any], str, str]:
    clauses: list[str] = []
    bind_vals: list[Any] = []
    preview_parts: list[str] = []

    record_scope = str(params_in.get("record_scope") or "effective_only").strip()
    if record_scope not in RECORD_SCOPES:
        record_scope = "effective_only"
    sc_sql = _scope_clause(record_scope)
    if sc_sql:
        clauses.append(sc_sql)
    if record_scope != "effective_only":
        preview_parts.append(f"SCOPE({record_scope})")

    where_expr = str(params_in.get("where_clause") or "").strip()
    if where_expr:
        tokens = tokenize_where(where_expr)
        if tokens:
            parsed_sql, parsed_vals = WhereParser(tokens).parse()
            clauses.append(parsed_sql)
            bind_vals.extend(parsed_vals)
            preview_parts.append(f"({where_expr})")

    if params_in.get("include_system_audit") is False:
        clauses.append("(j.origin_class != 'system_audit' AND j.entry_kind != 'lifecycle_event')")
        preview_parts.append("NO_SYSTEM_AUDIT")

    origin_filter = str(params_in.get("origin_class") or "").strip()
    if origin_filter:
        clauses.append("j.origin_class = ?")
        bind_vals.append(origin_filter)
        preview_parts.append(f"origin = '{origin_filter}'")

    if params_in.get("has_screenshot") is True:
        clauses.append(VIRTUAL_BOOL_SQL["has_screenshot"])
        preview_parts.append("has_screenshot")

    for cf in params_in.get("column_filters") or []:
        if not isinstance(cf, dict):
            continue
        raw_col = str(cf.get("column") or "")
        col = _resolve_col(raw_col)
        op = str(cf.get("op") or "=")
        if col not in COL_SET:
            continue
        col_expr = COL_SQL_EXPR[col]
        val = cf.get("value")
        val2 = cf.get("value2")
        if op == "is_null":
            clauses.append(f"{col_expr} IS NULL")
            preview_parts.append(f"{col} IS NULL")
        elif op == "is_not_null":
            clauses.append(f"{col_expr} IS NOT NULL")
            preview_parts.append(f"{col} IS NOT NULL")
        elif op == "is_empty":
            clauses.append(f"{col_expr} = ''")
            preview_parts.append(f"{col} = ''")
        elif op == "contains":
            escaped = _escape_like_literal(str(val or ""))
            clauses.append(f"LOWER(COALESCE(CAST({col_expr} AS TEXT), '')) LIKE LOWER(?) ESCAPE '\\'")
            bind_vals.append(f"%{escaped}%")
            preview_parts.append(f"{col} ~ '{val}'")
        elif op == "starts_with":
            escaped = _escape_like_literal(str(val or ""))
            clauses.append(f"LOWER(COALESCE(CAST({col_expr} AS TEXT), '')) LIKE LOWER(?) ESCAPE '\\'")
            bind_vals.append(f"{escaped}%")
            preview_parts.append(f"{col} LIKE '{val}%'")
        elif op in ("=", "!=", "<>", "<", "<=", ">", ">="):
            if col == "started_at":
                clauses.append(f"t.occurred_at_us {op} ?")
                bind_vals.append(_safe_parse_ts_us(val, 0))
            else:
                clauses.append(f"{col_expr} {op} ?")
                bind_vals.append(_coerce_for_col(col, val))
            preview_parts.append(f"{col} {op} '{val}'")
        elif op == "between" and val not in (None, "") and val2 not in (None, ""):
            if col == "started_at":
                clauses.append("(t.occurred_at_us >= ? AND t.occurred_at_us <= ?)")
                bind_vals.extend([_safe_parse_ts_us(val, 0), _safe_parse_ts_us(val2, 0)])
            else:
                clauses.append(f"({col_expr} >= ? AND {col_expr} <= ?)")
                bind_vals.extend([_coerce_for_col(col, val), _coerce_for_col(col, val2)])
            preview_parts.append(f"{col} BETWEEN '{val}' AND '{val2}'")

    date_from = str(params_in.get("date_from") or "").strip()
    date_to = str(params_in.get("date_to") or "").strip()
    if date_from:
        op_df = ">" if params_in.get("date_from_exclusive") else ">="
        clauses.append(f"t.occurred_at_us {op_df} ?")
        bind_vals.append(_safe_parse_ts_us(date_from, 0))
        preview_parts.append(f"started_at {op_df} '{date_from}'")
    if date_to:
        op_dt = "<" if params_in.get("date_to_exclusive") else "<="
        clauses.append(f"t.occurred_at_us {op_dt} ?")
        bind_vals.append(_safe_parse_ts_us(date_to, 0))
        preview_parts.append(f"started_at {op_dt} '{date_to}'")

    gsearch = str(params_in.get("global_search") or "").strip()
    sfield_raw = str(params_in.get("search_field") or "all").strip()
    sfield = _resolve_col(sfield_raw)
    if gsearch:
        pat = f"%{_escape_like_literal(gsearch)}%"
        if sfield != "all" and sfield in COL_SET:
            expr = COL_SQL_EXPR[sfield]
            clauses.append(f"LOWER(COALESCE(CAST({expr} AS TEXT), '')) LIKE LOWER(?) ESCAPE '\\'")
            bind_vals.append(pat)
            preview_parts.append(f"{sfield} ~ '{gsearch}'")
        else:
            ors = " OR ".join(
                f"LOWER(COALESCE(CAST({COL_SQL_EXPR[c]} AS TEXT), '')) LIKE LOWER(?) ESCAPE '\\'"
                for c in SEARCHABLE_COLS
            )
            clauses.append(f"({ors})")
            bind_vals.extend([pat] * len(SEARCHABLE_COLS))
            preview_parts.append(f"SEARCH('{gsearch}')")

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    order_parts: list[str] = []
    seen_id = False
    for s in params_in.get("sort_spec") or []:
        if not isinstance(s, dict):
            continue
        col = _resolve_col(str(s.get("col") or ""))
        sdir = "DESC" if str(s.get("dir") or "").lower() == "desc" else "ASC"
        if col in COL_SET:
            db_expr = "t.occurred_at_us" if col == "started_at" else COL_SQL_EXPR[col]
            order_parts.append(f"{db_expr} {sdir}")
            if col == "id":
                seen_id = True
    if not order_parts:
        order_parts.append("t.occurred_at_us DESC")
        order_parts.append("j.seq DESC")
    if not seen_id:
        order_parts.append("j.id ASC")
    order_sql = "ORDER BY " + ", ".join(order_parts)

    preview = " AND ".join(preview_parts) if preview_parts else "<none>"
    return where_sql, bind_vals, order_sql, preview


def _select_projection(cols: list[str] | None = None) -> str:
    chosen = [c for c in (cols or COL_NAMES) if c in COL_SET] or COL_NAMES
    return ", ".join(f"{COL_SQL_EXPR[c]} AS {c}" for c in chosen)


def run_journal_query(conn: sqlite3.Connection, params_in: dict[str, Any]) -> dict[str, Any]:
    """Execute a compiled Journal query against ``journal_entries`` + time index."""
    sync_time_index(conn)
    record_scope = str(params_in.get("record_scope") or "effective_only").strip()
    if record_scope not in RECORD_SCOPES:
        record_scope = "effective_only"
    where_expr = str(params_in.get("where_clause") or "").strip()

    where_sql, bind_vals, order_sql, preview = compile_journal_query(params_in)
    offset = max(0, int(params_in.get("offset") or 0))
    raw_limit = params_in.get("limit")
    if raw_limit is None:
        limit = 500
    else:
        lim_int = int(raw_limit)
        limit = 0 if lim_int <= 0 else min(2000, lim_int)

    needs_time_join = "t." in where_sql or "t." in order_sql
    count_from_sql = FROM_JOIN_SQL if "t." in where_sql else "FROM journal_entries j"

    total_rows = int(conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0])
    if not where_sql:
        filtered_total = total_rows
    elif (
        record_scope == "effective_only"
        and not where_expr
        and not str(params_in.get("global_search") or "").strip()
        and not params_in.get("column_filters")
        and params_in.get("include_system_audit") is not False
        and not str(params_in.get("origin_class") or "").strip()
        and params_in.get("has_screenshot") is not True
        and not str(params_in.get("date_from") or "").strip()
        and not str(params_in.get("date_to") or "").strip()
    ):
        sup_ids = _superseded_id_set(conn)
        non_ret_cnt = int(conn.execute("SELECT COUNT(*) FROM journal_entries WHERE retracted = 0").fetchone()[0])
        sup_non_ret = 0
        if sup_ids:
            sup_list = list(sup_ids)
            for i in range(0, len(sup_list), 500):
                chunk = sup_list[i : i + 500]
                ph = ",".join("?" for _ in chunk)
                sup_non_ret += int(
                    conn.execute(
                        f"SELECT COUNT(*) FROM journal_entries WHERE retracted = 0 AND id IN ({ph})",
                        chunk,
                    ).fetchone()[0]
                )
        filtered_total = max(0, non_ret_cnt - sup_non_ret)
    else:
        filtered_total = int(
            conn.execute(f"SELECT COUNT(*) {count_from_sql} {where_sql}", bind_vals).fetchone()[0]
        )

    proj = _select_projection(COL_NAMES)
    # Drive default physical descending scans from the time index so SQLite stops
    # after LIMIT rows instead of filesorting the full table.
    can_drive_time = (
        limit > 0
        and offset == 0
        and not where_expr
        and not str(params_in.get("global_search") or "").strip()
        and not params_in.get("column_filters")
        and order_sql == "ORDER BY t.occurred_at_us DESC, j.seq DESC, j.id ASC"
    )
    if can_drive_time:
        select_from_sql = "FROM journal_entry_time_index t INDEXED BY idx_journal_time_us_desc_entry JOIN journal_entries j ON j.id = t.entry_id"
        # Single-column index order satisfies LIMIT quickly once we avoid sorting all rows.
        effective_order_sql = "ORDER BY t.occurred_at_us DESC"
    else:
        select_from_sql = FROM_JOIN_SQL if needs_time_join else "FROM journal_entries j"
        effective_order_sql = order_sql

    t0 = time.perf_counter()
    try:
        if limit > 0:
            if can_drive_time:
                raw_rows = conn.execute(
                    f"SELECT {proj} {select_from_sql} {where_sql} {effective_order_sql} LIMIT ? OFFSET ?",
                    [*bind_vals, limit, offset],
                ).fetchall()
                raw_rows.sort(
                    key=lambda r: (
                        parse_iso_to_utc_us(str(r["started_at"] if isinstance(r, sqlite3.Row) else r[26]) or str(r["recorded_at"] if isinstance(r, sqlite3.Row) else r[38])),
                        int(r["seq"] if isinstance(r, sqlite3.Row) else r[0]),
                    ),
                    reverse=True,
                )
            else:
                raw_rows = conn.execute(
                    f"SELECT {proj} {select_from_sql} {where_sql} {effective_order_sql} LIMIT ? OFFSET ?",
                    [*bind_vals, limit, offset],
                ).fetchall()
        else:
            raw_rows = conn.execute(
                f"SELECT {proj} {select_from_sql} {where_sql} {order_sql}",
                bind_vals,
            ).fetchall()
    except sqlite3.OperationalError:
        # Fallback cleanly if a test database has not yet built idx_journal_time_us_desc_entry.
        if limit > 0:
            raw_rows = conn.execute(
                f"SELECT {proj} {FROM_JOIN_SQL} {where_sql} {order_sql} LIMIT ? OFFSET ?",
                [*bind_vals, limit, offset],
            ).fetchall()
        else:
            raw_rows = conn.execute(
                f"SELECT {proj} {FROM_JOIN_SQL} {where_sql} {order_sql}",
                bind_vals,
            ).fetchall()
    col_keys = COL_NAMES
    rows: list[dict[str, Any]] = []
    for r in raw_rows:
        if isinstance(r, sqlite3.Row):
            rows.append(dict(r))
        else:
            rows.append(dict(zip(col_keys, r)))
    query_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return {
        "rows": rows,
        "filtered_total": filtered_total,
        "total_rows": total_rows,
        "preview": preview,
        "query_ms": query_ms,
        "record_scope": record_scope,
        "where_clause": where_expr,
    }
