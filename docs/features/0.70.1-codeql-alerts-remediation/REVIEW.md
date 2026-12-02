---
feature: codeql-alerts-remediation
target_version: 0.70.1
document_type: review
status: completed
last_updated: 2026-12-02
---

# Pre-Implementation Review — CodeQL Security Alerts Remediation

## Architectural Risks & Mitigations

### 1. `sanitize_plain_label` Parity & Edge Cases (`py/polynomial-redos`, Alert #60)
- **Trap:** Replacing `_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")` with a naive `.find("<")` / `.find(">")` loop could introduce subtle regressions:
  - Stripping legitimate comparison expressions such as `"Age < 30"` or `"x < y > z"` if the character after `<` (or `</`) is not checked as an ASCII letter.
  - Leaving an unclosed `<script` tail truncated if `find(">")` returning `-1` breaks without appending `text[idx:]`.
  - Accidentally changing whitespace or control-character normalization in `sanitize_plain_label`.
- **Mitigation:** Implement `_strip_html_tags(text: str) -> str` with exact equivalence to `_HTML_TAG_RE.sub("", text)`:
  1. Walk `cursor = 0`; find `lt = text.find("<", cursor)`.
  2. Check `name_idx = lt + 1 + (1 if lt + 1 < n and text[lt + 1] == "/" else 0)`.
  3. Only treat `<` as a tag start if `name_idx < n` and `("a" <= text[name_idx] <= "z" or "A" <= text[name_idx] <= "Z")`. Otherwise append `text[cursor : lt + 1]` and advance `cursor = lt + 1`.
  4. When it is a tag start, search `gt = text.find(">", name_idx)`. If `gt == -1`, append `text[cursor:]` and break (because no `>` exists anywhere after `lt`, no later `<` can form a closed tag either — guaranteed $O(n)$ total). If `gt != -1`, append `text[cursor:lt]` and advance `cursor = gt + 1`.
  5. Verify behavioral parity on `<b>Neon</b>`, `<script>alert(1)</script>Warm\tNotes`, `"Age < 30"`, `"<10>"`, `"</>"`, `"<ä>"`, adjacent/nested tags, and `"<A" * 25000` completing in `< 5 ms`.

### 2. CodeQL `py/stack-trace-exposure` Taint on Caught Exception Attributes (Alerts #58 & #59)
- **Trap:** CodeQL's `py/stack-trace-exposure` query marks the caught exception variable `exc` in `except StrictRoutingUnavailableError as exc:` as a stack-trace/exception-info source. Calling `str(exc)` directly propagates taint into HTTP/SSE responses (`chapter_routes.py:357,366,492` and `turn_streaming.py:1687,1688,1761`, plus sibling `HTTPException(status_code=503, detail=str(exc))` at `chapter_routes.py:108` and `turn_streaming.py:1787,1961`).
- **Nuance & Mitigation:**
  - `StrictRoutingUnavailableError` already carries structured fields (`rule_id`, `rule_name`, `reason`) and will add a closed-set `reason_code: Literal["actor_unavailable", "clerk_unavailable", "provider_unavailable"] = "provider_unavailable"`.
  - Note that `backend/tests/test_model_routing.py:922` currently asserts `assert any(e == "error" and "Strict Rule" in d.get("error", "") for e, d in evs_strict)`.
  - **Primary approach:** Route all 5 handlers through `format_strict_routing_user_message(exc.rule_name, exc.reason_code)` using a static `STRICT_ROUTING_REASON_LABELS` map, never calling `str(exc)` or reading `exc.reason`.
  - **Mandatory Local CodeQL CLI Verification & Fallback:** Because CodeQL sometimes taints attribute accesses on `exc` (`exc.rule_name`) while cleanly clearing dictionary lookups on enum/code keys (as already proven by `_RELAY_ERROR_MESSAGES.get(exc.code, ...)` in both `chapter_routes.py:417` and `turn_streaming.py:1720`), run local CodeQL CLI (`python-security-extended.qls` on isolated `/tmp/codeql_src`) immediately after editing. If `exc.rule_name` still triggers `py/stack-trace-exposure`, switch `format_strict_routing_user_message` to map strictly on `STRICT_ROUTING_REASON_LABELS.get(exc.reason_code, ...)` without interpolating `exc.rule_name` and update `test_model_routing.py:922` to match the generic allowlisted message.

### 3. `StrictRoutingUnavailableError` Backwards Compatibility & Chapter Error Persistence
- **Trap:** Changing `StrictRoutingUnavailableError.__init__` positional arguments could break callers or tests constructing `StrictRoutingUnavailableError(rule_id, rule_name, reason)`. Also, `chapter_routes.py:363` persists `error_message=msg` in SQLite in addition to yielding it over SSE.
- **Mitigation:** Make `reason_code` an optional keyword-only (or defaulted trailing) parameter `reason_code: StrictRoutingReasonCode = "provider_unavailable"`, pass explicit `reason_code` in `resolve_rule_profiles`, and ensure both SSE `error` packets and persisted `error_message` use the sanitized user-safe message.

### 4. Draft Party Key Stability in `NewCampaignModal.tsx` (Alert #61)
- **Trap:** Simply switching from `Math.random()` to `Date.now()` alone could collide if `handleSaveNpcParty` were invoked twice within the same millisecond (e.g., automated tests or rapid double actions), corrupting React keys and `routineSpeedDrafts[`party:${party.id}`]` lookups.
- **Mitigation:** Use a React `useRef(0)` monotonic sequence counter (`draftNpcPartySeqRef.current += 1` combined with `Date.now()`). It stays unique per modal instance across additions/removals, preserves all downstream `routineSpeedDrafts`, `openRoutineKey`, `suggestErrors`, `suggestRationales`, and `toStartingNpcPartyPayload` behavior, and removes `Math.random()` entirely from the dataflow.

### 5. Layer Boundaries & Architecture Docs
- **Check:**
  - `backend/app/schemas/theme.py` remains a leaf schema with zero upward imports.
  - `backend/app/routers/campaign_routes/` already declares `app.engine.model_router` in `backend/tach.toml`.
  - No new modules, routes, or schema tables are introduced; `scripts/generate_arch_docs.py --check`, `tach check`, and `npm --prefix frontend run arch:check` will verify full compliance.
