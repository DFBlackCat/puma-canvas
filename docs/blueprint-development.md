# Blueprint development

Blueprints are versioned, reusable, parameterised multi-step workflow templates stored in `blueprints/*.yaml` and the SQLite `blueprint_books`, `blueprints`, and `blueprint_revisions` tables (`blueprints.py`, `puma_canvas/engine/blueprint_compiler.py`, `puma_canvas/engine/blueprint_readiness.py`).

## File format and schema

All bundled blueprints are stored as strict JSON-subset YAML parsed with `json.loads()` (`blueprints.py:685`). Do not use YAML-only features (anchors, unquoted keys, comments, or block scalars) in bundled blueprint files.

Key fields:

| Field | Required | Purpose |
| --- | --- | --- |
| `id` | Yes | Stable identifier (for example `bp-builtin-device-settings`) |
| `name` | Yes | Human-readable blueprint title |
| `version` | Yes | Blueprint version string (for example `"1.0"`) |
| `book_id` / `category` | Yes | Organising book and category label |
| `roles` | Yes | Abstract phone role definitions (`id`, platform, optional capabilities such as `network`, `location`, `storage`) |
| `parameters` | No | Exposed parameter declarations, types, defaults, and help text |
| `steps` | Yes | Ordered action definitions referencing `app`, `action`, `role`, and literal or `{{param}}` inputs |
| `edges` | Yes | Directed transitions (`from`, `to`, optional condition `always`, `on_success`, or `on_failure`) |
| `builtin` | Built-ins only | Marks bundled read-only templates |

Blueprints omit local hardware serials, execution modes, and `write_authorized` authority grants when exported for reuse.

## Bundled blueprints (12 files)

| File | ID | Book | Name (version) | Roles | Steps / edges | Seeding rule on NFI PUMA `7.1.0` |
| --- | --- | --- | --- | --- | --- | --- |
| `chrome-browser.yaml` | `bp-builtin-browser-activity` | `book-browser` | Browser activity (Chrome) (`1.0`) | 1 (`browser`) | 2 / 1 | Seeded (when `firefox` absent) |
| `firefox-browser.yaml` | `bp-builtin-browser-activity` | `book-browser` | Browser activity (`1.0`) | 1 (`browser`) | 3 / 2 | Not seeded (`firefox` absent in `7.1.0`) |
| `whatsapp-send-check.yaml` | `bp-builtin-message-lifecycle` | `book-multi-device` | WhatsApp message send and check (`1.1`) | 1 (`sender`) | 2 / 1 | Seeded (when `discord` absent) |
| `discord-message-lifecycle.yaml` | `bp-builtin-message-lifecycle` | `book-multi-device` | Message lifecycle (`1.0`) | 2 (`sender`, `recipient`) | 2 / 1 | Not seeded (`discord` absent in `7.1.0`) |
| `display-brightness.yaml` | `bp-builtin-device-settings` | `book-validation` | Display brightness check and set (`1.0`) | 1 (`phone`) | 2 / 1 | Seeded |
| `files-lifecycle.yaml` | `bp-builtin-file-lifecycle` | `book-files` | File lifecycle (`1.0`) | 1 (`device`) | 2 / 1 | Not seeded (`files_by_google` absent in `7.1.0`) |
| `gmail-compose-send.yaml` | `bp-builtin-gmail-compose-and-send` | `book-mail` | Compose and send Gmail draft (`1.0`) | 1 (`mailbox`) | 2 / 1 | Not seeded (`gmail` absent in `7.1.0`) |
| `maps-route.yaml` | `bp-builtin-maps-route` | `book-location` | Google Maps search and route (`1.0`) | 1 (`navigator`) | 2 / 1 | Seeded (collides with `maps-calculated-route.yaml`; see note) |
| `maps-calculated-route.yaml` | `bp-builtin-maps-route` | `book-location` | Google Maps route calculation (`1.0`) | 1 (`navigator`) | 2 / 1 | Collision bug in `blueprints.py:702-720` |
| `operation_wear_native.yaml` | `bp-demo-operation-wear-native` | `book-multi-device` | Operation Wear (Alice & Bob — PUMA 7.1.0) (`1.0`) | 2 (`alice`, `bob`) | 9 / 9 | Seeded (uses `whatsapp`, `open_camera`, `google_chrome`, `google_maps`, `settings`, `manual_checkpoint`) |
| `operation_wear_demo.yaml` | `bp-demo-operation-wear` | `book-multi-device` | Operation Wear demo (Alice & Bob) (`1.0`) | 2 (`alice`, `bob`) | 9 / 9 | Not seeded (`discord`, `files_by_google` absent in `7.1.0`) |
| `two-phone-multi-app-workflow.yaml` | `bp-builtin-two-phone-multi-app-workflow` | `book-multi-device` | Two-phone multi-app workflow (18 stages) (`1.0`) | 2 (`phone_a`, `phone_b`) | 25 / 28 | Seeded (`snapchat`, `google_chrome`, `google_maps`, `open_camera`) |

> **Note:** On pinned NFI PUMA `7.1.0`, `ensure_builtin_books_and_blueprints()` loads six active blueprints (`chrome-browser`, `display-brightness`, `maps-route`, `operation_wear_native`, `two-phone-multi-app-workflow`, and `whatsapp-send-check`). Because `blueprints.py:702-720` checks `"google_maps" in defs` without checking for `calculate_route`, `maps-calculated-route.yaml` also emits ID `bp-builtin-maps-route`. See [Known limitations](../KNOWN_LIMITATIONS.md).

## Authoring and managing blueprints

- **Extract from a scenario:** Build a working scenario in **Build**, select **Blueprints** > **Save as blueprint**, choose the target book, promote step inputs to blueprint parameters, and save.
- **Edit and version:** Updating a blueprint creates a new revision in `blueprint_revisions`. Existing scenario copies retain their pinned revision until explicitly upgraded via **Upgrade blueprint** (or detached via **Unlink blueprint**).
- **Compare versions:** Use `POST /api/blueprints/<id>/diff` (`compare_blueprint_versions()`) to inspect step, parameter, and edge changes between revisions.
- **Preservation of overrides:** `blueprint_compiler.py` preserves explicit non-default step `on_failure` overrides and unrecognised parameter values without silent loss.
- **Custom artwork:** Import optional PNG glyph artwork via `ui/modules/blueprint-glyph.js`.

## Sharing, portability, and campaign contracts

- **Single blueprint export/import:** Export as JSON or compact `PUMABP1:` encoded text from the **Blueprints** tab (`GET /api/blueprints/<id>/export`, `POST /api/blueprints/import`).
- **Blueprint book export/import:** Bundle an entire book of blueprints (`GET /api/blueprint-books/<id>/export`, `POST /api/blueprint-books/import`).
- **Campaign contracts:** `blueprint_campaign_contract()`, `preview_blueprint_campaign()`, and `expand_campaign_row()` (`GET /api/blueprints/<id>/campaign-contract`, `POST /api/campaigns/preview-rows`, `POST /api/scenarios/expand-campaign-row`) validate tabular campaign inputs and expand parameterised rows into concrete scenario instances.
- **Portability:** Imported blueprints clear local device assignments. Recipients use **Auto-assign connected phones** or **Swap phones** in **Build** to bind local handsets.

## Testing a new blueprint

1. Validate the file is strict JSON (`python -m json.tool blueprints/<file>.yaml`).
2. Confirm every referenced `app` and `action` exists in `docs/puma_app_capabilities.json` (and note any `executable_on_host: false` items).
3. Ensure no handset serials, private LAN IPs, real credentials, or personal data appear in defaults.
4. Register the new file in this table so `tests/test_docs_integrity.py` passes.
5. Run `python -m unittest tests/test_blueprints.py tests/test_docs_integrity.py`.
