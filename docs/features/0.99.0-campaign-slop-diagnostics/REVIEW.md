---
feature: campaign-slop-diagnostics
target_version: 0.99.0
epic: prose-anti-slop-and-samplers
github_issue: 14
document_type: review
status: completed
last_updated: 2026-12-08
---

# Pre-Implementation Architectural Review
## Campaign Slop & Repetition Diagnostics

**Status:** Completed (`0.99.0`)  
**Epic:** [prose-anti-slop-and-samplers](../../epics/prose-anti-slop-and-samplers.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Proper-Noun, Stopword & Dialogue False Positives
- **Trap:** Naive n-gram or sentence-opener counters in roleplay campaigns frequently flag:
  - Character full names or compound place names (`"Afterlife Bar"`, `"Detective Reyes"`),
  - Everyday function pairs (`"in the"`, `"of the"`, `"to the"`),
  - Shorter n-grams completely contained inside an already-reported longer phrase (`"breath he didn't"` inside `"let out a breath he didn't know he was holding"`),
  - Dialogue lines starting with repeated character speech openings (`"\"I don't know"`, `"\"Wait a"`).
- **Mitigation:**
  - Build a per-campaign lowercase proper-noun token stopset from `bundle.character_records`, historical `turn.cognition_character_names`, `bundle.visible_locations`, and `bundle.campaign.persona_snapshot.name` (filtering out generic single-letter tokens).
  - Require non-stopword/non-proper-noun content tokens in all kept `repeated_phrases`, and deduplicate shorter substrings subsumed `>= 80%` by a higher-order n-gram.
  - Skip Turn `#0` (`depth_index == 0` opening author seed prose) and `turn.user_message` entirely, and skip sentences whose trimmed text begins with quotation marks (`"` or `'`) before extracting `sentence_openers`.
  - Match mannerism family variants strictly as exact contiguous normalized word-token sequences over each sentence's token slice (zero regex backtracking and zero partial-word substring false positives).

### 2. ReDoS (`py/polynomial-redos`), CPU Latency & Unbounded Turn Size
- **Trap:** Complex regexes with overlapping quantifiers (e.g., `\s*(.*?)` or `(\w+\s+){2,}`) over untrusted/long campaign text can trigger polynomial backtracking (CodeQL `py/polynomial-redos`) and spike CPU latency inside FastAPI worker threads.
- **Mitigation:**
  - Restrict `window` strictly to `ge=5, le=50` on the API route and cap inspected characters per turn (`20_000` chars) before tokenizing.
  - Use strictly linear character scans / single non-overlapping token regexes (`re.compile(r"[a-z0-9]+(?:'[a-z]+)?")`) and explicit phrase sets—zero adjacent/nested quantifiers.

### 3. Branch-Safe History, `leaf_turn_id` Ownership & Cycle Guards
- **Trap:** `bundle.all_turn_nodes` contains turns from *all* branches of a campaign (including aborted swipes or alternate timelines). Scanning `all_turn_nodes` directly would blame the player's current branch for clichés on pruned branches; conversely, only inspecting `active_branch_turns` misses users inspecting an earlier turn inside `ContextHealthModal` (`inspectedTurn`).
- **Mitigation:**
  - Walk `parent_turn_id` backwards from the requested `leaf_turn_id` across `bundle.all_turn_nodes` using a `visited: set[str]` cycle guard (returning HTTP `404` if `leaf_turn_id` is absent from the campaign), or read `bundle.active_branch_turns` when `leaf_turn_id` is omitted.
  - Route through `repo.get_campaign_state_bundle(campaign_id, owner_id=current_user.id)` inside `campaign_routes` so missing or foreign-owned campaigns consistently return `404`, and catch `RuntimeError` (campaign with no root turn yet) cleanly as `overall_status = "insufficient_data"`.

### 4. `@narrator:` Composer Append Edge Cases & `1000`-Char Cap
- **Trap:** Users may invoke `+ @narrator:` while their composer already contains:
  - Leading slash commands (`/narrate ...`), `@Character:` whispers, or existing `@narrator:` lines;
  - Identical guidance already added (double-click);
  - Draft guidance already approaching `PROSE_GUIDANCE_MAX_CHARS = 1000` (`frontend/src/utils/mentions.ts:8`). Truncating `@narrator:` lines silently or mutating `@` mentions/commands would corrupt the turn, and auto-sending would violate user agency.
- **Mitigation:**
  - Implement pure helpers `hasNarratorGuidanceHint` and `appendNarratorGuidanceHint` in `frontend/src/utils/mentions.ts` using `extractClientNarratorGuidance` for normalization and duplicate detection, and apply sequential partial-fit semantics in bulk **"Add Top Hints"**.
  - Stamp `hint_text` directly onto every backend finding item so UI cards never rely on brittle string matching to link hints.
  - Preserve existing lines intact and append `@narrator: <hint>` on a clean new line only when combined extracted guidance fits within `PROSE_GUIDANCE_MAX_CHARS` (`1000`); otherwise return `status: "limit_reached"` and display a concise inline notice without modifying the draft. Never auto-submit.

### 5. `tach.toml`, `dependency-cruiser` & Tight Code-Size Budgets
- **Trap:**
  - `ContextHealthModal.tsx` sits at `931 / 1,049` LOC (`code_budget_baseline.json`), `ChatStage.tsx` at `689 / 800` LOC, `crud_and_state.py` at `1,233 / 1,252` LOC, and `04c-whispers-telemetry-and-routing.css` at `998 / 1,200` LOC. Adding inline tab code/CSS to those files risks breaching CI budgets (`scripts/check_code_budgets.py --check`).
  - `backend/tach.toml` lets `app.routers` depend on `app.services` and `app.schemas`, while `app.services` must NOT depend on `app.routers` or `app.engine.*`.
- **Mitigation:**
  - Place schemas in leaf `backend/app/schemas/prose_diagnostics.py`, analyzer in `backend/app/services/prose_diagnostics.py` (imports only `app.schemas`), and HTTP handler in a new sub-router `backend/app/routers/campaign_routes/prose_diagnostics_routes.py` (leaving `crud_and_state.py` untouched).
  - Extract tab UI into `frontend/src/components/chat/ContextHealthProseTab.tsx`, pure helpers into `frontend/src/components/chat/proseDiagnosticsHelpers.ts`, and styles into `frontend/src/styles/04d-prose-diagnostics.css` (imported in `frontend/src/styles.css` after `04c-whispers-telemetry-and-routing.css`, keeping `15-responsive.css` last). Derive `campaignId` and `leafTurnId` from existing `bundle` / `inspectedTurn` props in `ContextHealthModal.tsx` (gating `Prose Variety` on `Boolean(bundle)`), guard async fetches against stale window/turn switches, keep `ContextHealthModal.tsx` additions minimal (`<= 45` LOC net), and keep `ChatStage.tsx` edits minimal (`<= 25` LOC).

### 6. Existing Modal Tab, Style Decomposition & Codex Article Count Tests, plus Node-Only SSR
- **Trap:** `contextHealth.test.tsx:222` tests tab rendering in `ContextHealthModal`, `modalsCodexAndStylesDecomposition.test.tsx:445-477` asserts the exact `expectedOrder` list of `styles.css` partials, and `codexGameMechanics.test.tsx` + `backend/tests/test_gm_mechanics.py` assert exact `MECHANICS_ARTICLES` count (`26`). Additionally, Vitest runs in a Node-only environment where `renderToStaticMarkup` does not execute `useEffect` data fetches.
- **Mitigation:**
  - Update `modalsCodexAndStylesDecomposition.test.tsx` (`expectedOrder`: insert `"04d-prose-diagnostics.css"` after `"04c-whispers-telemetry-and-routing.css"`), `codexGameMechanics.test.tsx` (`26` -> `27`), and `backend/tests/test_gm_mechanics.py` (`assert len(catalog.articles) == 27`) alongside `npm --prefix frontend run mechanics:export`.
  - Gate `Prose Variety` tab visibility on `showProseVarietyTab = Boolean(bundle)` (safe for `bundle={null}` callers) and expose optional `initialDiagnostics` / `initialDiagnosticsError` props on `ContextHealthProseTab` / `ContextHealthModal` so Node-only SSR tests deterministically cover every state without DOM/fetch mocks.

### 7. Clean-Room AGPL-3.0 Licensing Hygiene
- **Trap:** External repositories (`auto-antislop`, `antislop-vllm`) carry no OSI license on GitHub; copying code or wordlists from them would violate CyberCantina's clean-room licensing policy (`docs/epics/prose-anti-slop-and-samplers.md` §2.7).
- **Mitigation:** Author 100% original clean-room Python statistical algorithms (`MATTR`, n-gram subsumption, opener/tic family tables) written directly inside `backend/app/services/prose_diagnostics.py`.
