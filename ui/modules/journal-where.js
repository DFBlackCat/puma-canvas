// Journal WHERE query presets, client-side validator, local persistence, and API sync.
// Plain ES module — zero eval / zero new Function. Mirrors backend journal_query.py.

export const SAVED_FILTERS_KEY = "puma.journal.wherePresets.v1";
const LEGACY_SAVED_FILTERS_KEY = "puma_journal_saved_filters";
const RECENT_QUERIES_KEY = "puma.journal.whereRecent.v1";
const MAX_RECENT_QUERIES = 10;
const CLOCK_SKEW_SENTINEL = "__clock_skew__";

export const WHERE_PRESETS = Object.freeze([
  Object.freeze({ id: "has_shot", label: "Has Screenshot", expr: "has_screenshot = true", tone: "info" }),
  Object.freeze({ id: "manual", label: "Manual only", expr: "manual = true", tone: "group" }),
  Object.freeze({ id: "unreviewed", label: "Unreviewed", expr: "review = 'unreviewed'", tone: "warn" }),
  Object.freeze({ id: "failed", label: "Failed", expr: "outcome = 'failed' OR review = 'failed'", tone: "bad" }),
  Object.freeze({ id: "confirmed", label: "Confirmed", expr: "review = 'confirmed'", tone: "good" }),
  Object.freeze({ id: "retracted", label: "Retracted", expr: "retracted = true", tone: "muted" }),
  Object.freeze({ id: "clock_skew", label: "Clock Skew", expr: CLOCK_SKEW_SENTINEL, tone: "warn" }),
  Object.freeze({ id: "chrome", label: "Chrome", expr: "app CONTAINS 'Chrome'", tone: "info" }),
]);

export const WHERE_FIELDS = Object.freeze([
  "app",
  "device",
  "review",
  "outcome",
  "state",
  "session",
  "run",
  "origin",
  "note",
  "activity",
  "direction",
  "truth_domain",
  "expected_artifact",
  "media",
  "retracted",
  "has_screenshot",
  "manual",
  "id",
  "seq",
  "occurred_at",
  "timestamp",
  "entry_kind",
]);

const VIRTUAL_BOOL_FIELDS = new Set(["has_screenshot", "manual"]);

const ALIAS_TO_COL = Object.freeze({
  app: "app_name",
  device: "device_label",
  review: "practitioner_outcome",
  outcome: "run_outcome",
  state: "run_outcome",
  session: "session_name",
  run: "scenario_run_id",
  origin: "origin_class",
  note: "practitioner_note",
  activity: "intended_activity",
  occurred_at: "started_at",
  timestamp: "started_at",
  direction: "data_direction",
  retracted: "retracted",
  expected_artifact: "expected_artifact",
  media: "media_descriptor",
  truth_domain: "truth_domain",
  id: "id",
  seq: "seq",
  entry_kind: "entry_kind",
});

const BACKEND_COLUMNS = new Set([
  "seq", "id", "entry_kind", "device_id", "device_label", "device_epoch_id",
  "scenario_id", "scenario_name", "scenario_revision", "scenario_run_id",
  "run_id", "node_id", "attempt_index", "session_id", "session_name",
  "app_id", "app_name", "app_package", "app_version", "action_id",
  "action_label", "intended_activity", "parameters_json", "data_direction",
  "counterparty_device_id", "counterparty_device_label", "started_at",
  "finished_at", "duration_ms", "run_outcome", "exit_code",
  "practitioner_outcome", "practitioner_note", "practitioner_reviewed_at",
  "evidence_refs_json", "amends_entry_id", "amendment_reason", "source_key",
  "recorded_at", "ledger_hash", "root_entry_id", "supersedes_entry_id",
  "revision_n", "truth_domain", "origin_class", "expected_artifact",
  "media_descriptor", "relations_json", "retracted", "retraction_reason",
  "record_status",
]);

const KEYWORDS = new Set([
  "AND", "OR", "NOT", "IS", "NULL", "IN", "LIKE", "ILIKE", "CONTAINS", "BETWEEN",
]);

const MULTI_OPS = new Set(["!=", "<>", "<=", ">=", "!~"]);
const SINGLE_OPS = new Set(["=", "<", ">", "~"]);

const ISO_TS_RE = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|z|[+-]\d{2}:\d{2})?)?$/;

class WhereSyntaxError extends Error {
  constructor(message, position = 0, hint = "") {
    super(message);
    this.position = position;
    this.hint = hint;
  }
}

function isWhitespace(ch) {
  return ch === " " || ch === "\t" || ch === "\n" || ch === "\r" || ch === "\f" || ch === "\v";
}

function tokenizeWhere(expr) {
  const tokens = [];
  let i = 0;
  const n = expr.length;
  while (i < n) {
    const ch = expr[i];
    if (isWhitespace(ch)) {
      i += 1;
      continue;
    }
    if (ch === "(") {
      tokens.push({ kind: "LPAREN", value: "(", pos: i });
      i += 1;
      continue;
    }
    if (ch === ")") {
      tokens.push({ kind: "RPAREN", value: ")", pos: i });
      i += 1;
      continue;
    }
    if (ch === ",") {
      tokens.push({ kind: "COMMA", value: ",", pos: i });
      i += 1;
      continue;
    }
    if (expr.slice(i, i + 3) === "===") {
      throw new WhereSyntaxError(
        "Unexpected operator '==='; use '=' for SQL equality.",
        i,
        "Replace '===' with '='."
      );
    }
    if (expr.slice(i, i + 2) === "==") {
      throw new WhereSyntaxError(
        "Unexpected operator '=='; use '=' for SQL equality.",
        i,
        "Replace '==' with '='."
      );
    }
    const two = expr.slice(i, i + 2);
    if (MULTI_OPS.has(two)) {
      tokens.push({ kind: "OP", value: two, pos: i });
      i += 2;
      continue;
    }
    if (SINGLE_OPS.has(ch)) {
      tokens.push({ kind: "OP", value: ch, pos: i });
      i += 1;
      continue;
    }
    if (ch === "'" || ch === '"') {
      const quote = ch;
      const start = i;
      i += 1;
      let buf = "";
      let closed = false;
      while (i < n) {
        const c = expr[i];
        if (c === "\\" && i + 1 < n) {
          buf += expr[i + 1];
          i += 2;
          continue;
        }
        if (c === quote) {
          if (i + 1 < n && expr[i + 1] === quote) {
            buf += quote;
            i += 2;
            continue;
          }
          closed = true;
          i += 1;
          break;
        }
        buf += c;
        i += 1;
      }
      if (!closed) {
        throw new WhereSyntaxError(
          `Unterminated string literal starting at position ${start}.`,
          start,
          "Close the quoted string."
        );
      }
      tokens.push({ kind: "STR", value: buf, pos: start });
      continue;
    }
    const numMatch = /^-?\d+(?:\.\d+)?/.exec(expr.slice(i));
    if (numMatch) {
      tokens.push({ kind: "NUM", value: numMatch[0], pos: i });
      i += numMatch[0].length;
      continue;
    }
    const identMatch = /^[A-Za-z_][A-Za-z0-9_]*/.exec(expr.slice(i));
    if (identMatch) {
      const word = identMatch[0];
      const upper = word.toUpperCase();
      if (upper === "TRUE" || upper === "FALSE") {
        tokens.push({ kind: "BOOL", value: upper === "TRUE" ? "1" : "0", pos: i });
      } else if (KEYWORDS.has(upper)) {
        tokens.push({ kind: "KEYWORD", value: upper, pos: i });
      } else {
        tokens.push({ kind: "IDENT", value: word, pos: i });
      }
      i += word.length;
      continue;
    }
    throw new WhereSyntaxError(
      `Unexpected character '${ch}' at position ${i}.`,
      i,
      "Check syntax near operator or identifier."
    );
  }
  return tokens;
}

function resolveCol(raw) {
  const low = String(raw || "").toLowerCase();
  if (VIRTUAL_BOOL_FIELDS.has(low)) return low;
  if (Object.prototype.hasOwnProperty.call(ALIAS_TO_COL, low)) return ALIAS_TO_COL[low];
  if (BACKEND_COLUMNS.has(raw)) return raw;
  if (BACKEND_COLUMNS.has(low)) return low;
  return raw;
}

function assertValidTimestamp(value, pos) {
  const raw = String(value ?? "").trim();
  if (!ISO_TS_RE.test(raw)) {
    throw new WhereSyntaxError(
      `Invalid ISO-8601 timestamp '${raw}'.`,
      pos,
      "Use YYYY-MM-DDTHH:MM:SS[.ffffff][Z|+HH:MM]."
    );
  }
  const normalized = raw.includes(" ") ? raw.replace(" ", "T") : raw;
  const parsed = Date.parse(normalized);
  if (!Number.isFinite(parsed)) {
    throw new WhereSyntaxError(
      `Invalid ISO-8601 timestamp '${raw}'.`,
      pos,
      "Use YYYY-MM-DDTHH:MM:SS[.ffffff][Z|+HH:MM]."
    );
  }
}

class ClientWhereParser {
  constructor(tokens) {
    this.tokens = tokens;
    this.idx = 0;
  }

  peek() {
    return this.idx < this.tokens.length ? this.tokens[this.idx] : null;
  }

  consume() {
    const tok = this.tokens[this.idx];
    this.idx += 1;
    return tok;
  }

  parse() {
    this.parseOr();
    if (this.idx < this.tokens.length) {
      const tok = this.tokens[this.idx];
      throw new WhereSyntaxError(
        `Unexpected token '${tok.value}' at position ${tok.pos}.`,
        tok.pos,
        "Combine multiple predicates with AND or OR."
      );
    }
  }

  parseOr() {
    this.parseAnd();
    while (true) {
      const tok = this.peek();
      if (!tok || tok.kind !== "KEYWORD" || tok.value !== "OR") break;
      this.consume();
      this.parseAnd();
    }
  }

  parseAnd() {
    this.parseNot();
    while (true) {
      const tok = this.peek();
      if (!tok || tok.kind !== "KEYWORD" || tok.value !== "AND") break;
      this.consume();
      this.parseNot();
    }
  }

  parseNot() {
    const tok = this.peek();
    if (tok && tok.kind === "KEYWORD" && tok.value === "NOT") {
      this.consume();
      this.parseNot();
      return;
    }
    this.parsePrimary();
  }

  parseLiteral() {
    const tok = this.peek();
    if (!tok) {
      throw new WhereSyntaxError(
        "Expected literal value at end of WHERE expression.",
        0,
        "Provide a string, boolean, or numeric literal."
      );
    }
    if (tok.kind === "STR") {
      this.consume();
      return { kind: "STR", value: tok.value };
    }
    if (tok.kind === "BOOL") {
      this.consume();
      return { kind: "BOOL", value: Number(tok.value) };
    }
    if (tok.kind === "NUM") {
      this.consume();
      return { kind: "NUM", value: tok.value.includes(".") ? parseFloat(tok.value) : parseInt(tok.value, 10) };
    }
    throw new WhereSyntaxError(
      `Expected literal value instead of '${tok.value}' at position ${tok.pos}.`,
      tok.pos,
      "Wrap string literals in single quotes, e.g. app = 'Chrome'."
    );
  }

  parseVirtualBool(col, colTok) {
    const nxt = this.peek();
    if (!nxt || nxt.kind === "RPAREN" || (nxt.kind === "KEYWORD" && (nxt.value === "AND" || nxt.value === "OR"))) {
      return;
    }
    if (nxt.kind === "OP" && (nxt.value === "=" || nxt.value === "!=" || nxt.value === "<>")) {
      this.consume();
      const lit = this.parseLiteral();
      if (lit.kind === "STR") {
        const low = lit.value.trim().toLowerCase();
        if (!["true", "false", "1", "0", "yes", "no"].includes(low)) {
          throw new WhereSyntaxError(
            `Expected boolean value for '${col}', got '${lit.value}'.`,
            nxt.pos,
            "Use true/false or 1/0."
          );
        }
      }
      return;
    }
    throw new WhereSyntaxError(
      `Unsupported operator '${nxt.value}' after boolean filter '${colTok.value}'.`,
      nxt.pos,
      `Use '${colTok.value} = true', '${colTok.value} = false', or standalone '${colTok.value}'.`
    );
  }

  parsePrimary() {
    const tok = this.peek();
    if (!tok) {
      throw new WhereSyntaxError(
        "Unexpected end of WHERE expression.",
        0,
        "Complete the condition or remove trailing logical operator."
      );
    }
    if (tok.kind === "LPAREN") {
      this.consume();
      this.parseOr();
      const close = this.peek();
      if (!close || close.kind !== "RPAREN") {
        throw new WhereSyntaxError(
          `Missing closing ')' for parenthesis opened at position ${tok.pos}.`,
          tok.pos,
          "Add a matching ')'."
        );
      }
      this.consume();
      return;
    }
    if (tok.kind !== "IDENT") {
      throw new WhereSyntaxError(
        `Expected column identifier instead of '${tok.value}' at position ${tok.pos}.`,
        tok.pos,
        `Try fields: ${WHERE_FIELDS.slice(0, 8).join(", ")}`
      );
    }

    const colTok = this.consume();
    const col = resolveCol(colTok.value);
    if (VIRTUAL_BOOL_FIELDS.has(col)) {
      this.parseVirtualBool(col, colTok);
      return;
    }
    if (!BACKEND_COLUMNS.has(col)) {
      throw new WhereSyntaxError(
        `Unknown column '${colTok.value}' at position ${colTok.pos}.`,
        colTok.pos,
        `Try fields: ${WHERE_FIELDS.join(", ")}`
      );
    }
    const isTsCol = col === "started_at";

    let nxt = this.peek();
    if (!nxt) {
      throw new WhereSyntaxError(
        `Expected operator after column '${colTok.value}'.`,
        colTok.pos,
        "Use '=', 'CONTAINS', 'IN (...)', 'BETWEEN ... AND ...', or 'IS NULL'."
      );
    }

    if (nxt.kind === "KEYWORD" && nxt.value === "IS") {
      this.consume();
      const maybeNot = this.peek();
      if (maybeNot && maybeNot.kind === "KEYWORD" && maybeNot.value === "NOT") {
        this.consume();
      }
      const nullTok = this.peek();
      if (!nullTok || nullTok.kind !== "KEYWORD" || nullTok.value !== "NULL") {
        throw new WhereSyntaxError(
          "Expected 'NULL' after 'IS'.",
          nullTok ? nullTok.pos : colTok.pos,
          "Use 'IS NULL' or 'IS NOT NULL'."
        );
      }
      this.consume();
      return;
    }

    let negOp = false;
    if (nxt.kind === "KEYWORD" && nxt.value === "NOT") {
      negOp = true;
      this.consume();
      nxt = this.peek();
      if (!nxt) {
        throw new WhereSyntaxError(
          `Expected LIKE, ILIKE, CONTAINS, or IN after '${colTok.value} NOT'.`,
          colTok.pos,
          `Try ${colTok.value} NOT CONTAINS '...'`
        );
      }
    }

    if (nxt.kind === "KEYWORD" && (nxt.value === "LIKE" || nxt.value === "ILIKE" || nxt.value === "CONTAINS")) {
      this.consume();
      this.parseLiteral();
      return;
    }

    if (nxt.kind === "KEYWORD" && nxt.value === "IN") {
      this.consume();
      const lp = this.peek();
      if (!lp || lp.kind !== "LPAREN") {
        throw new WhereSyntaxError("Expected '(' after IN.", nxt.pos, "Example: review IN ('confirmed', 'partial')");
      }
      this.consume();
      this.parseLiteral();
      while (true) {
        const comma = this.peek();
        if (!comma || comma.kind !== "COMMA") break;
        this.consume();
        this.parseLiteral();
      }
      const rp = this.peek();
      if (!rp || rp.kind !== "RPAREN") {
        throw new WhereSyntaxError("Missing ')' at end of IN (...) list.", lp.pos, "Close the IN (...) value list.");
      }
      this.consume();
      return;
    }

    if (nxt.kind === "KEYWORD" && nxt.value === "BETWEEN") {
      if (negOp) {
        throw new WhereSyntaxError(
          "Use parentheses with NOT (... BETWEEN ...).",
          nxt.pos,
          `Example: NOT (${colTok.value} BETWEEN ... AND ...)`
        );
      }
      this.consume();
      const v1 = this.parseLiteral();
      const kwAnd = this.peek();
      if (!kwAnd || kwAnd.kind !== "KEYWORD" || kwAnd.value !== "AND") {
        throw new WhereSyntaxError(
          "Expected 'AND' inside BETWEEN expression.",
          nxt.pos,
          "Example: seq BETWEEN 1 AND 50"
        );
      }
      this.consume();
      const v2 = this.parseLiteral();
      if (isTsCol) {
        assertValidTimestamp(v1.value, nxt.pos);
        assertValidTimestamp(v2.value, nxt.pos);
      }
      return;
    }

    if (negOp) {
      throw new WhereSyntaxError(
        `Unexpected 'NOT' before '${nxt.value}'.`,
        nxt.pos,
        "Use NOT before LIKE, ILIKE, CONTAINS, IN, or the whole predicate."
      );
    }

    if (nxt.kind === "OP") {
      const opTok = this.consume();
      const lit = this.parseLiteral();
      if (isTsCol && opTok.value !== "~" && opTok.value !== "!~") {
        assertValidTimestamp(lit.value, opTok.pos);
      }
      return;
    }

    throw new WhereSyntaxError(
      `Unsupported operator '${nxt.value}' after column '${colTok.value}'.`,
      nxt.pos,
      "Use '=', '!=', 'CONTAINS', 'LIKE', 'IN (...)', 'BETWEEN ... AND ...', or 'IS NULL'."
    );
  }
}

export function parseWhereClient(expr) {
  const raw = String(expr ?? "").trim();
  if (!raw || raw === CLOCK_SKEW_SENTINEL) {
    return { ok: true };
  }
  try {
    const tokens = tokenizeWhere(raw);
    if (!tokens.length) return { ok: true };
    new ClientWhereParser(tokens).parse();
    return { ok: true };
  } catch (err) {
    if (err instanceof WhereSyntaxError) {
      return {
        ok: false,
        error: err.message,
        position: err.position,
        hint: err.hint || "",
      };
    }
    return {
      ok: false,
      error: err?.message || "Invalid WHERE expression.",
      position: 0,
      hint: "",
    };
  }
}

function getStorage() {
  try {
    if (typeof globalThis !== "undefined" && globalThis.localStorage) {
      return globalThis.localStorage;
    }
  } catch {
    return null;
  }
  return null;
}

function readJsonArray(key) {
  const storage = getStorage();
  if (!storage) return [];
  try {
    const raw = storage.getItem(key);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeJsonArray(key, arr) {
  const storage = getStorage();
  if (!storage) return false;
  try {
    storage.setItem(key, JSON.stringify(arr));
    return true;
  } catch {
    return false;
  }
}

function normaliseFilter(item) {
  if (!item || typeof item !== "object") return null;
  const whereClause = String(item.where_clause ?? item.expr ?? "");
  const name = String(item.name ?? item.label ?? "").trim() || "Saved Filter";
  const id = String(item.id || "").trim() || `jf-local-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
  const recordScope = String(item.record_scope || "effective_only").trim() || "effective_only";
  const sortSpec = Array.isArray(item.sort_spec) ? item.sort_spec : [];
  const createdAt = String(item.created_at || new Date().toISOString());
  return {
    id,
    name,
    where_clause: whereClause,
    record_scope: recordScope,
    sort_spec: sortSpec,
    created_at: createdAt,
  };
}

export function loadSavedFiltersLocal() {
  const storage = getStorage();
  if (storage) {
    try {
      const canonicalRaw = storage.getItem(SAVED_FILTERS_KEY);
      if (canonicalRaw === null) {
        const legacyRaw = storage.getItem(LEGACY_SAVED_FILTERS_KEY);
        if (legacyRaw !== null) {
          const parsed = JSON.parse(legacyRaw);
          if (Array.isArray(parsed)) {
            const migrated = parsed.map(normaliseFilter).filter(Boolean);
            writeJsonArray(SAVED_FILTERS_KEY, migrated);
            try { storage.removeItem(LEGACY_SAVED_FILTERS_KEY); } catch { /* ignore */ }
            return migrated;
          }
        }
      }
    } catch { /* ignore */ }
  }
  return readJsonArray(SAVED_FILTERS_KEY)
    .map(normaliseFilter)
    .filter(Boolean);
}

export function saveFilterLocal(filter) {
  const item = normaliseFilter(filter);
  if (!item) return null;
  const existing = loadSavedFiltersLocal().filter((f) => f.id !== item.id);
  const next = [item, ...existing];
  writeJsonArray(SAVED_FILTERS_KEY, next);
  return item;
}

export function deleteFilterLocal(id) {
  const cleanId = String(id ?? "").trim();
  const next = loadSavedFiltersLocal().filter((f) => f.id !== cleanId);
  writeJsonArray(SAVED_FILTERS_KEY, next);
  return next;
}

export function loadRecentQueriesLocal() {
  const seen = new Set();
  const out = [];
  for (const raw of readJsonArray(RECENT_QUERIES_KEY)) {
    const s = String(raw ?? "").trim();
    if (!s || seen.has(s)) continue;
    seen.add(s);
    out.push(s);
    if (out.length >= MAX_RECENT_QUERIES) break;
  }
  return out;
}

export function pushRecentQueryLocal(expr) {
  const clean = String(expr ?? "").trim();
  const current = loadRecentQueriesLocal();
  if (!clean) return current;
  const next = [clean, ...current.filter((item) => item !== clean)].slice(0, MAX_RECENT_QUERIES);
  writeJsonArray(RECENT_QUERIES_KEY, next);
  return next;
}

async function callGet(api, route) {
  if (typeof api === "function") return api(route);
  if (api && typeof api.get === "function") return api.get(route);
  throw new Error("API client unavailable");
}

async function callPost(api, route, body) {
  if (typeof api === "function") return api(route, body);
  if (api && typeof api.post === "function") return api.post(route, body);
  throw new Error("API client unavailable");
}

export async function syncSavedFilters(api) {
  try {
    const data = await callGet(api, "journal/saved-filters");
    const list = Array.isArray(data?.saved_filters)
      ? data.saved_filters
      : (Array.isArray(data) ? data : null);
    if (!list) return loadSavedFiltersLocal();
    const normalised = list.map(normaliseFilter).filter(Boolean);
    writeJsonArray(SAVED_FILTERS_KEY, normalised);
    return normalised;
  } catch {
    return loadSavedFiltersLocal();
  }
}

export async function persistSavedFilter(api, { name, where_clause, record_scope = "effective_only", sort_spec = [] } = {}) {
  const payload = {
    name: String(name || "").trim() || "Saved Filter",
    where_clause: String(where_clause || ""),
    record_scope: String(record_scope || "effective_only").trim() || "effective_only",
    sort_spec: Array.isArray(sort_spec) ? sort_spec : [],
  };
  try {
    const saved = await callPost(api, "journal/saved-filters", payload);
    const normalised = normaliseFilter(saved && typeof saved === "object" ? saved : payload);
    if (normalised) saveFilterLocal(normalised);
    return normalised;
  } catch {
    return saveFilterLocal(payload);
  }
}

export async function removeSavedFilter(api, id, { token = "" } = {}) {
  const cleanId = String(id ?? "").trim();
  if (!cleanId) return loadSavedFiltersLocal();
  const encId = encodeURIComponent(cleanId);
  let remote = null;
  const hasRemote = Boolean(api && (typeof api.delete === "function" || typeof api.request === "function" || typeof fetch === "function"));
  if (api && typeof api.delete === "function") {
    remote = await api.delete(`journal/saved-filters/${encId}`);
  } else if (api && typeof api.request === "function") {
    remote = await api.request(`journal/saved-filters/${encId}`, { method: "DELETE" });
  } else if (typeof fetch === "function" && hasRemote && (token || !api)) {
    const headers = token ? { "X-PUMA-Token": String(token) } : {};
    const resp = await fetch(`/api/journal/saved-filters/${encId}`, {
      method: "DELETE",
      headers,
    });
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      throw new Error(body.error || `Request failed (${resp.status})`);
    }
    remote = await resp.json().catch(() => ({}));
  }
  const localAfter = deleteFilterLocal(cleanId);
  if (remote && Array.isArray(remote.saved_filters)) {
    const normalised = remote.saved_filters.map(normaliseFilter).filter(Boolean);
    writeJsonArray(SAVED_FILTERS_KEY, normalised);
    return normalised;
  }
  return localAfter;
}

export async function syncQueryHistory(api, limit = 20) {
  const safeLimit = Math.max(1, Math.min(200, Math.trunc(Number(limit) || 20)));
  try {
    const data = await callGet(api, `journal/history?limit=${safeLimit}`);
    return Array.isArray(data?.history) ? data.history : [];
  } catch {
    return [];
  }
}
