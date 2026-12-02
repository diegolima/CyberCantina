---
feature: codeql-alerts-remediation
target_version: 0.70.1
document_type: frd
status: completed
last_updated: 2026-12-02
---

# Feature Requirements Document — CodeQL Security Alerts Remediation

## 1. Overview & Triage Summary

This document captures the triage of all **4 open GitHub CodeQL code-scanning alerts** on `main` (commit `8476bea2`, across Python analysis `2300010702`, JavaScript/TypeScript analysis `2300010904`, and Actions analysis `2300004644` which reported `0` alerts).

| Alert | Rule | Severity | Location | Triage Verdict | Action |
|---|---|---|---|---|---|
| **CodeQL #60** | `py/polynomial-redos` | High / Warning | `backend/app/schemas/theme.py:49,67` (`sanitize_plain_label`) | **Valid (True Positive)** | **Fix Required** (FR-1) |
| **CodeQL #58 & #59** | `py/stack-trace-exposure` | Medium / Error | `backend/app/routers/campaign_routes/chapter_routes.py:351,357,366,492` & `turn_streaming.py:1681,1687,1688,1761` (+ 3 sibling HTTP 503 handlers) | **Valid (Defense-in-Depth / CWE-209 Policy Violation)** | **Fix Required** (FR-2) |
| **CodeQL #61** | `js/insecure-randomness` | High / Warning | `frontend/src/components/party/RoutineStopsEditor.tsx:61` (originating at `frontend/src/components/NewCampaignModal.tsx:621`) | **False Positive on Security Impact** (ephemeral React draft list/UI state key) | **Clean Hygiene Fix Recommended** (FR-3) |

### Detailed Triage Findings

1. **CodeQL #60 (`py/polynomial-redos` in `backend/app/schemas/theme.py`) — Valid (True Positive)**
   - Line 49 defines `_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")` and applies it at line 67 inside `sanitize_plain_label(value: str) -> str`.
   - SARIF codeflows trace user-controlled `req.name` and `req.description` from `POST /api/themes` (`backend/app/routers/themes.py:75,83,84`) and `PUT /api/themes/{theme_id}` (`themes.py:126,135,136`) through `ThemesMixin` (`backend/app/db/repos/themes.py:226,229,288,326,331`) and Pydantic `@field_validator(..., mode="before")` hooks (`ThemeCreateRequest`, `ThemeUpdateRequest`, `ThemeDuplicateRequest`, `ThemeLabels`) **before** `max_length` constraints run (also reachable via `.zcc` theme imports in `backend/app/services/import_export_service.py`).
   - Because `</?[a-zA-Z][^>]*>` scans up to the end of the string looking for `>` whenever `<` is followed by an ASCII letter and no closing `>` exists, repeated `"<A"` sequences trigger $O(n^2)$ backtracking.
   - **Empirical verification (`backend/.venv/bin/python`):** Evaluating `_HTML_TAG_RE.sub("", "<A" * n)` took `11.3 ms` at `n=5000` (10 KB), `100.8 ms` at `n=15000` (30 KB), and `280.0 ms` at `n=25000` (50 KB), meaning a ~500 KB payload stalls a worker for ~28 s prior to Pydantic length validation.

2. **CodeQL #58 & #59 (`py/stack-trace-exposure` in `chapter_routes.py` and `turn_streaming.py`) — Valid (Defense-in-Depth / CWE-209)**
   - **#58:** `generate_campaign_chapter` (`backend/app/routers/campaign_routes/chapter_routes.py:351 -> 357 -> 366 -> 492`) catches `StrictRoutingUnavailableError as exc`, sets `msg = str(exc)`, persists `error_message=msg`, and yields `_sse_packet("error", {"detail": msg})` over SSE.
   - **#59:** `stream_campaign_turn` (`backend/app/routers/campaign_routes/turn_streaming.py:1681 -> 1687 -> 1688 -> 1761`) catches `StrictRoutingUnavailableError as exc` and yields `json.dumps({"error": str(exc)})` over SSE.
   - **Sibling non-SSE handlers:** Three synchronous/retry endpoints in the same two files also raise `HTTPException(status_code=503, detail=str(exc))` from `StrictRoutingUnavailableError`: `chapter_routes.py:107-108` (`estimate_campaign_chapter`), `turn_streaming.py:1786-1787` (`submit_campaign_turn_sync`), and `turn_streaming.py:1960-1961` (`retry_phase5_for_turn`).
   - Currently `StrictRoutingUnavailableError.__init__` (`backend/app/engine/model_router.py:36-45,242,266`) only formats `rule_name` and two hardcoded reason strings, so no raw stack trace or filesystem path leaks today. However, returning `str(exc)` directly to external HTTP/SSE clients violates CyberCantina's CWE-209 hygiene rule and triggers Error-level CodeQL alerts.

3. **CodeQL #61 (`js/insecure-randomness` in `RoutineStopsEditor.tsx` / `NewCampaignModal.tsx`) — False Positive on Security Impact**
   - `NewCampaignModal.tsx:621` generates an ephemeral draft NPC party identifier:
     `id: \`draft_npc_${Date.now()}_${Math.random().toString(36).slice(2, 6)}\``.
   - CodeQL's taint tracker propagates `Math.random()` from `party.id` -> `draftNpcParties` -> `pKey = \`party:${party.id}\`` -> `routineSpeedDrafts[pKey]` -> `<RoutineStopsEditor speedInput={...} />` (`frontend/src/components/party/RoutineStopsEditor.tsx:61`).
   - `party.id` is strictly a client-side React list/UI draft-state key; `toStartingNpcPartyPayload` (`frontend/src/components/newCampaignHelpers.ts:312-327`) strips `id` before posting to the backend. There is zero authentication, session, CSRF, or cryptographic use. Replacing `Math.random()` with a monotonic `useRef(0)` counter eliminates the taint source and prevents same-millisecond ID collisions.

---

## 2. Functional Requirements

### FR-1: Linear-Time HTML Tag Stripping in `sanitize_plain_label` (Closes CodeQL #60)
1. Replace `_HTML_TAG_RE` in `backend/app/schemas/theme.py` with a deterministic $O(n)$ `.find()` scanner helper `_strip_html_tags(text: str) -> str` (zero regular expressions).
2. **Exact Behavioral Parity Invariants:**
   - Match openings `<` optionally followed by `/` and immediately followed by an ASCII letter (`"a" <= ch <= "z"` or `"A" <= ch <= "Z"`).
   - Search forward from `idx + 1` with `text.find(">", idx + 1)`:
     - When `>` is found, skip the tag slice `[idx : close_idx + 1]` and continue from `close_idx + 1`.
     - When `>` is not found (`close_idx == -1`), append the remainder `text[idx:]` and break immediately in $O(1)$ remaining work (mathematically equivalent to `_HTML_TAG_RE.sub("", text)` because no subsequent `<` can match a closing `>` either).
   - Preserve non-tag `<` operators (e.g., `"Age < 30"`, `"1 < 2"`, `"<10"`), preserve non-ASCII characters after `<`, strip HTML tags (`<b>Neon</b>`, `<script>alert(1)</script>`), collapse ASCII control characters and whitespace identically to the current `sanitize_plain_label`.
3. **Performance Guarantee:** Processing a 50 KB adversarial payload (`"<A" * 25000`) through `sanitize_plain_label` completes in `< 5 ms`.

### FR-2: Structured User-Safe Strict Routing Error Formatting (Closes CodeQL #58 & #59)
1. Update `StrictRoutingUnavailableError` in `backend/app/engine/model_router.py`:
   - Add an explicit closed-set `StrictRoutingReasonCode = Literal["actor_unavailable", "clerk_unavailable", "provider_unavailable"]` parameter `reason_code: StrictRoutingReasonCode = "provider_unavailable"` to `StrictRoutingUnavailableError.__init__` (stored as `self.reason_code`, keeping existing 3-argument positional calls backwards-compatible).
   - Pass `reason_code="actor_unavailable"` at line 242 and `reason_code="clerk_unavailable"` at line 266 in `resolve_rule_profiles`.
   - Define a static allowlist `STRICT_ROUTING_REASON_LABELS: dict[str, str]` and helper `format_strict_routing_user_message(rule_name: str, reason_code: str) -> str` that normalizes/clamps `rule_name` (up to 80 chars, stripping control characters/whitespace) and looks up the user-facing reason in `STRICT_ROUTING_REASON_LABELS` without ever calling `str(exc)` or reading `exc.reason` / `exc.args`.
2. Update all 5 `except StrictRoutingUnavailableError as exc:` handlers in `backend/app/routers/campaign_routes/chapter_routes.py` (lines 107 and 351) and `backend/app/routers/campaign_routes/turn_streaming.py` (lines 1681, 1786, and 1960):
   - Use `format_strict_routing_user_message(exc.rule_name, exc.reason_code)` instead of `str(exc)` for both SSE payloads, persisted `chapter.error_message`, and `HTTPException(status_code=503, detail=...)`.
   - Log `sanitize_log_value(exc.rule_id)` and `sanitize_log_value(exc.reason_code)` server-side where warnings are emitted.
3. Preserve the existing test expectation in `backend/tests/test_model_routing.py:922` (`"Strict Rule" in d.get("error", "")`).
   - *Contingency:* If local CodeQL CLI verification (`python-security-extended.qls`) still propagates exception taint through `exc.rule_name`, drop `rule_name` from the client message, map strictly on `exc.reason_code` via `STRICT_ROUTING_REASON_LABELS` (matching `_RELAY_ERROR_MESSAGES.get(exc.code, ...)` in both routers), and update `test_model_routing.py:922` accordingly.

### FR-3: Deterministic Monotonic Draft NPC Party IDs (Closes CodeQL #61)
1. Add `createDraftNpcPartyId(seq: number, nowMs: number = Date.now()): string` in `frontend/src/components/newCampaignHelpers.ts` (validating positive integer `seq` and finite `nowMs`, formatting `` `draft_npc_${safeNow}_${safeSeq}` ``).
2. In `frontend/src/components/NewCampaignModal.tsx`:
   - Introduce `const draftNpcPartySeqRef = useRef(0);` inside `NewCampaignModal`.
   - Replace `Math.random().toString(36).slice(2, 6)` inside `handleSaveNpcParty` with `createDraftNpcPartyId(draftNpcPartySeqRef.current)` after incrementing `draftNpcPartySeqRef.current += 1`.
3. Keep `DraftStartingNpcParty`, `routineSpeedDrafts` keying (`party:${party.id}`), `openRoutineKey`, and `toStartingNpcPartyPayload` behavior unchanged.

---

## 3. Non-Goals

- Modifying unrelated regexes in `backend/app/schemas/character.py`, `backend/app/routers/enrich.py`, or `backend/app/engine/cognition/runner.py` (none flagged by CodeQL).
- Modifying non-flagged `Math.random()` uses elsewhere in `frontend/src/` (e.g., `client.ts`, `PersonaEditorModal.tsx`, `worldDraftMappers.ts`).
- Adding inline CodeQL suppression comments (`# nosec`, `// lgtm`, etc.) or weakening CI queries.
- Altering theme schema field limits, model routing fallback logic, or `toStartingNpcPartyPayload` API contracts.
- Updating `../cybercantina-wiki` (all changes are internal security hardening and hygiene with zero user-facing workflow, control, or setup changes).
