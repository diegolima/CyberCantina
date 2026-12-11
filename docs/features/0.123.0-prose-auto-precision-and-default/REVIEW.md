---
feature: prose-auto-precision-and-default
target_version: 0.123.0
document_type: review
status: completed
last_updated: 2026-12-11
---

# Pre-Implementation Architectural Review
## Prose Variety Auto Mode Precision, Scoping & Default-On (`gentle`)

**Status:** Completed (`0.123.0`)  
**Related Specs:** [FRD.md](FRD.md), [PLAN.md](PLAN.md)

---

## Traps, Edge Cases & Planned Mitigations

### 1. Zero-Headroom CI Code-Size Budgets (`scripts/code_budget_baseline.json`)
- **Trap:** Several files touched by this feature are at or near strict CI caps (`<= 800` LOC `.py`/`.ts`/`.tsx`, `<= 150` LOC Python function, and baseline overrides in `scripts/code_budget_baseline.json`):
  - `backend/app/db/repos/campaigns.py`: **`1,021 / 1,021` LOC (`0` headroom)** and `CampaignsMixin.create_campaign`: **`392 / 392` LOC (`0` headroom)**. Even adding 2 lines to `CampaignWorldSettings(...)` inside `create_campaign` will fail `scripts/check_code_budgets.py --check`.
  - `backend/app/services/prose_auto_guidance.py`: `evaluate_auto_prose_guidance` is ~142 / 150 LOC (`~8` LOC headroom). Adding actor attribution, location-prop exemption, and character-card logic inline will exceed the 150-LOC function cap.
  - `backend/app/services/prose_diagnostics_core.py` (598 / 800 LOC), `backend/app/routers/campaign_routes/turn_exec/context_setup.py` (735 / 800 LOC), and `phase1_to_3.py` (709 / 800 LOC) have moderate headroom but should stay lean.
- **Mitigation:**
  - In `backend/app/db/repos/campaigns.py`, pass `prose_auto_guidance_enabled=True, prose_auto_sensitivity="gentle"` on the existing `CampaignWorldSettings(...)` call by compacting existing argument lines so **both** file LOC (`<= 1,021`) and `create_campaign` function LOC (`<= 392`) stay at or below baseline.
  - Extract actor-attribution, relevant-turn filtering, character-card/location-prop n-gram indexing, and Phase 1→4 hint filtering into a clean new service module `backend/app/services/prose_diagnostics_scoping.py` (keeping all functions `<= 150` LOC and file `<= 800` LOC), and invoke it from `prose_auto_guidance.py` and `phase1_to_3.py` in `<= 10` LOC.

### 2. Unstable `hint_id` Mutation Under Stemmed Phrase Aggregation
- **Trap:** Aggregating phrases by stemmed tuple while setting `RepeatedPhraseItem.phrase` to the most frequent observed surface form causes `f"phrase:{p.phrase.replace(' ', '_')}"` to mutate mid-campaign whenever a variant (e.g., `"cardigan sleeves"`) overtakes `"cardigan sleeve"`. That silently breaks active `prose_auto_snoozes`, `parent_auto_ids`, `_evaluate_hint_breaker_and_streak` streaks, and splits `ProseFindingImpactItem` rows.
- **Trap (Stopword Over-Stemming):** Applying `-s` stripping before checking `STOPWORDS` would corrupt `"his"`, `"this"`, `"was"`, `"has"`, `"does"`, and `"its"`.
- **Mitigation:**
  - In `stem_token(token)` (`prose_diagnostics_core.py`), check `base in STOPWORDS` **first** (immediately after stripping possessive `'s`) before any suffix rule runs.
  - Add `canonical_phrase_hint_id(phrase_or_tokens)` (`f"phrase:{'_'.join(stem_token(t) for t in tokens)}"`) and `normalize_prose_hint_id(hint_id)` in `prose_diagnostics_core.py`, and use them uniformly in `build_corrective_hints`, `_collect_auto_candidates`, `_evaluate_hint_breaker_and_streak`, snooze lookups, `parent_auto_ids`, and `prose_diagnostics_impact.py` (`build_turn_trend_and_impacts` / `_collect_impact_metadata`) while keeping human-readable surface `RepeatedPhraseItem.phrase` for display and hint text.

### 3. Hysteresis, Carry-Over & Circuit Breaker Reset Across Interleaved Actor Turns
- **Trap:** In `prose_auto_guidance.py`, `parent_auto_ids` inspects only `turns[-1]`, `_collect_auto_candidates` carry-over inspects only `turns[-1]`, and `_evaluate_hint_breaker_and_streak` iterates every turn in `turns` (resetting `guided_block = []` whenever `auto_entry is None`). Once the Phase 1→4 gate drops Lilly's auto hint on an interleaved `__solo__` or Zoe turn, a single non-Lilly turn would falsely break Lilly's hysteresis (`was_active_parent = False`), drop carry-over candidates, and reset Lilly's 4-turn circuit breaker.
- **Mitigation:**
  - In `_collect_auto_candidates`, scan the most recent turn per distinct `actor_id` present in `turns` (not only `turns[-1]`), preserving persisted `h.scoped_actor_ids` on carry-over candidates.
  - For every candidate with non-empty `scoped_actor_ids`, slice `relevant_turns = [t for t in turns if t.actor_id in scoped_actor_ids]` first, and evaluate `turn_hits`, `recent_slice`, `window_hits`, `hit_streak`, `clean_streak`, `was_active_parent` (`relevant_turns[-1]`), and `_evaluate_hint_breaker_and_streak` strictly over `relevant_turns`.
  - Apply the same `relevant_turns` actor-scoped index filtering in `prose_diagnostics_impact.py` (`build_turn_trend_and_impacts`) so Before → After hit rates aren't diluted by unrelated actors.

### 4. `LocationProp` Schema Seam, Unvisited-Room Over-Exemption & Historical `leaf_turn_id` Parity
- **Trap:**
  - `CampaignStateBundle` and `CampaignTurnDelta` (`backend/app/schemas/turn/records_and_requests.py:101-146`) have **no** `visible_location_props` field—static props live on `LocationNode.props: list[LocationProp]` (`backend/app/schemas/world/entities.py:333-450`, with `.name`, `.note`, `.is_hidden`) and dynamic `/search` props live on `turn.world_snapshot.spawned_props`.
  - Scanning all `visible_locations` across an entire 30-room world would over-exempt everyday words from unvisited locations.
  - Passing `bundle.present_character_ids` and `bundle.active_location` unconditionally when `analyze_campaign_prose(..., leaf_turn_id=...)` inspects a historical turn would mis-scope the historical report to the current live room.
- **Mitigation:**
  - Implement `build_location_prop_ngrams(visible_locations, turns, active_location=None)` scoped strictly to locations visited in `turns` (`{t.world_snapshot.active_location_id for t in turns}`) plus `active_location` (if provided), reading `loc.name`, `loc.summary`, `loc.description`, `loc.environmental_tags`, unhidden/revealed `loc.props` (checking `turns[-1].world_snapshot.revealed_prop_ids`), and `turn.world_snapshot.spawned_props`. Restrict exemption strictly to `category == "phrase"`.
  - Thread `present_character_ids` and `active_location` identically in `build_prose_variety_summary` and `attach_delta_prose_variety_summary` (`prose_diagnostics_routes.py`).
  - In `analyze_campaign_prose(bundle, ..., leaf_turn_id=...)`, pass `present_character_ids=bundle.present_character_ids` and `active_location=bundle.active_location` **only** when `leaf_turn_id is None or leaf_turn_id == bundle.campaign.active_leaf_turn_id`; for historical leaves, resolve `active_location` from `turns[-1].world_snapshot.active_location_id` and pass `present_character_ids=None`.

### 5. Existing Tests Asserting Old Defaults, Thresholds, and `ProseVarietyPill` Chrome
- **Trap:** Existing tests assert pre-change behavior that intentionally changes in this feature:
  - `backend/tests/test_campaign_lore_gm_and_major_events.py:214-215, 233-234` asserts `create_campaign` produces `"prose_auto_guidance_enabled": False` and `"prose_auto_sensitivity": "balanced"` in `world_settings`.
  - `frontend/src/components/chat/__tests__/proseDiagnostics.test.tsx:391-407` (`quietAutoPill`) asserts that `ProseVarietyPill` renders `"Auto"` when `overall_status === "clean"`, `auto_mode_enabled === true`, and `active_auto_hints === []`.
  - Updating only the line-20 early return in `ProseVarietyPill.tsx` would leave `else if (autoEnabled)` at `L33-36` overwriting `"N tics"` with `"Auto"` on `mild`/`elevated` turns when `autoCount === 0`.
- **Mitigation:**
  - Preserve `CampaignWorldSettings()` Pydantic defaults (`prose_auto_guidance_enabled = False`, `prose_auto_sensitivity = "balanced"`) in `backend/app/schemas/turn/pre_turn.py`, and update `test_campaign_lore_gm_and_major_events.py` to assert new campaigns created via `create_campaign` default to `True` / `"gentle"`.
  - Rewrite `ProseVarietyPill.tsx` (`L20-49`) cleanly: return `null` when `(status === "clean" || status === "insufficient_data") && autoCount === 0`; show `Auto · <N>` when `autoEnabled && autoCount > 0`; otherwise show `<N> tic(s)` / `"Low variety"` (`prose-variety-pill--alert`, removing the stale `else if (autoEnabled)` `"Auto"` label overwrite) with tooltip noting Auto watching when `autoEnabled`. Update `proseDiagnostics.test.tsx` (`quietAutoPill` and add a `mild` + `autoEnabled` + `0` hints assertion).
  - Keep `extract_repeated_phrases(..., total_words: int | None = None)` preserving existing short-window (`effective_words < 2500`) thresholds so short synthetic unit tests keep stable expectations.

### 6. Phase 1 → Phase 4 Dual-State Gate & Manual-Promotion Spread Leak
- **Trap:**
  - `frontend/src/components/chat/hooks/useProseGuidanceState.ts:227-231` promotes an Auto entry via `{ ...target, text: clamped, source: "manual" }`, which would leak `scopedActorIds` onto the manual entry unless explicitly cleared.
  - `phase4_stream.py:83` reads `ctx.effective_prose_guidance` while `phase4_stream.py:287-291` evaluates `ctx.pre_turn.applied_prose_hints`. Filtering only one field or mutating `ctx.pre_turn` without updating `ctx.effective_prose_guidance` leaves prompt text and attribution out of sync.
- **Mitigation:**
  - In `useProseGuidanceState.ts:227-231`, explicitly set `scopedActorIds: undefined, isCharacterCardTerm: undefined` when promoting Auto → Manual, and in `proseGuidance.ts` emit `scoped_actor_ids: entry.source === "auto" ? (entry.scopedActorIds ?? []) : []`.
  - In `context_setup.py` (`_sanitize_applied_prose_hints`), sanitize `scoped_actor_ids` (non-empty strings, capped at 12) while forcing `avoided_on_turn = None`.
  - In `phase1_to_3.py` immediately after `ctx.actor_id` is finalized (`L418`) and before `L419–422` populate `ctx.pre_turn`, call `filter_auto_hints_for_resolved_turn(...)` and assign **both** `ctx.effective_prose_guidance` (setting `None` if empty) and `ctx.effective_applied_prose_hints`. Remove at most one matching normalized line (exact or 200-char prefix fallback) per dropped auto record, leaving all manual/freeform `@narrator:` lines intact.
  - Legacy `TurnNodeRecord` rows without `scoped_actor_ids` default to `[]` (unscoped) and deserialize cleanly.

### 7. Layering, ReDoS Safety, Clean-Room `tsc` & Node-Only Vitest
- **Trap:** Importing engine/repo modules in `backend/app/schemas/prose_diagnostics.py` violates `backend/tach.toml`; nested regex quantifiers risk `py/polynomial-redos`; `frontend/tsconfig.json` includes tests without `@types/node` or `jsdom`.
- **Mitigation:**
  - Keep `backend/app/schemas/prose_diagnostics.py` and `frontend/src/types/{proseDiagnostics,turn}.ts` strictly leaf-scoped (`tach check`, `npm --prefix frontend run arch:check`).
  - Keep `stem_token` and location/character-card n-gram extraction strictly linear (`.endswith()`, slicing, `WORD_TOKEN_RE.findall(...)`) with zero nested regex quantifiers.
  - Verify frontend changes with `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit)` and Node-only Vitest.

### 8. Mechanics Catalog & Sibling Wiki Sync
- **Trap:** Changing Auto Mode default behavior (Gentle on new campaigns), quiet-when-idle `ProseVarietyPill` visibility, actor scoping, and character-card vs. location-prop handling leaves `directing-prose-diagnostics` in `mechanicsCatalog.ts` and `../cybercantina-wiki` out of sync.
- **Mitigation:**
  - Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`directing-prose-diagnostics`) and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export` (`mechanics:check`).
  - Defer `../cybercantina-wiki` edits until merge time per `AGENTS.md`, tracked in `PLAN.md` Stage 6.
