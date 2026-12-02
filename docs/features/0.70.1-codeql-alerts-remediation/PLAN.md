---
feature: codeql-alerts-remediation
target_version: 0.70.1
document_type: plan
status: completed
last_updated: 2026-12-02
---

# Implementation Plan — CodeQL Security Alerts Remediation

## Step 1: Feature Spec Package
- [x] Create isolated worktree `.worktrees/codeql-alerts-remediation` on branch `fix/codeql-alerts-remediation`
- [x] Author `FRD.md` (`docs/features/TBD-codeql-alerts-remediation/FRD.md`)
- [x] Author `REVIEW.md` (`docs/features/TBD-codeql-alerts-remediation/REVIEW.md`)
- [x] Author `PLAN.md` (`docs/features/TBD-codeql-alerts-remediation/PLAN.md`)
- [x] Obtain explicit user approval before writing production code

## Step 2: Backend Security Fixes
- [x] Update `backend/app/schemas/theme.py`:
  - Replace `_HTML_TAG_RE` with $O(n)$ `.find()` helper `_strip_html_tags(text: str) -> str`
  - Route `sanitize_plain_label` through `_strip_html_tags` while preserving existing control-character and whitespace normalization
- [x] Update `backend/app/engine/model_router.py`:
  - Add `StrictRoutingReasonCode` and optional `reason_code` attribute on `StrictRoutingUnavailableError` (`"actor_unavailable"` / `"clerk_unavailable"` / `"provider_unavailable"`)
  - Pass explicit `reason_code` at both `resolve_rule_profiles` raise sites
  - Add static allowlist `STRICT_ROUTING_REASON_LABELS` and `format_strict_routing_user_message(...)`
- [x] Update `backend/app/routers/campaign_routes/chapter_routes.py` and `backend/app/routers/campaign_routes/turn_streaming.py`:
  - Replace `str(exc)` in all 5 `except StrictRoutingUnavailableError as exc:` handlers (`chapter_routes.py:107,351` and `turn_streaming.py:1681,1786,1960`) with `format_strict_routing_user_message(...)` and sanitized server-side logging (`sanitize_log_value`)

## Step 3: Frontend Hygiene Fix
- [x] Update `frontend/src/components/newCampaignHelpers.ts` and `frontend/src/components/NewCampaignModal.tsx`:
  - Add `createDraftNpcPartyId` helper in `newCampaignHelpers.ts` with positive integer `seq` and finite `nowMs` guards
  - Add `draftNpcPartySeqRef = useRef(0)` in `NewCampaignModal.tsx` and replace `Math.random().toString(36).slice(2, 6)` with `createDraftNpcPartyId(draftNpcPartySeqRef.current)` after incrementing `draftNpcPartySeqRef.current`

## Step 4: Regression Tests
- [x] Extend `backend/tests/test_security_alerts_regression.py` (and verify `backend/tests/test_themes.py` / `backend/tests/test_model_routing.py`):
  - Verify `sanitize_plain_label` parity (`<b>Neon</b>`, `<script>alert(1)</script>`, `"Age < 30"`, non-ASCII `<ä>`, unclosed `<A` tags)
  - Verify 50 KB adversarial ReDoS payload (`"<A" * 25000`) completes in `< 50 ms`
  - Verify `StrictRoutingUnavailableError` SSE and HTTP 503 handlers return safe formatted messages without leaking raw `exc.reason` / internal exception text
- [x] Add/verify frontend Vitest coverage for `NewCampaignModal` / `newCampaignHelpers` confirming deterministic non-empty draft NPC party IDs without `Math.random`

## Step 5: Verification Gates
- [x] Backend checks:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
- [x] Frontend checks:
  - `npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Architecture docs check:
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] Local CodeQL CLI SARIF verification (per `github-security-triage` skill):
  - Copy tracked/non-ignored worktree files into `/tmp/codeql_src`
  - Run `codeql/python-queries:codeql-suites/python-security-extended.qls` and `codeql/javascript-queries:codeql-suites/javascript-security-extended.qls`
  - Confirm `0` alerts in `theme.py`, `chapter_routes.py`, `turn_streaming.py`, `RoutineStopsEditor.tsx`, and `NewCampaignModal.tsx`
  - Clean up `/tmp/codeql_*` afterward

## Step 6: Planned Wiki Updates
- **None required:** All changes are internal security hardening and hygiene fixes with zero user-facing workflow, UI, control, or setup changes.
