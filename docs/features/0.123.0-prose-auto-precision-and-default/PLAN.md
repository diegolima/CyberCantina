---
feature: prose-auto-precision-and-default
target_version: 0.123.0
document_type: plan
status: completed
last_updated: 2026-12-11
---

# Implementation Plan
## Prose Variety Auto Mode Precision, Scoping & Default-On (`gentle`)

**Related Specs:** [FRD.md](FRD.md), [REVIEW.md](REVIEW.md)

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/prose-auto-precision-and-default` (`feat/prose-auto-precision-and-default`)
- [x] Author `FRD.md` (including *Secrets of St. Jude’s Academy* `camp_1838ea76c6` baseline benchmark)
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Core Diagnostics Precision (Stemming, Canonical IDs, Rate Normalization & Positive Phrasing)
*(Keep `prose_diagnostics_lexicon.py` `MANNERISM_FAMILIES` unchanged; keep stemming strictly linear and ReDoS-free.)*

- [x] Update `backend/app/services/prose_diagnostics_core.py`:
  - Add pure linear `stem_token(token: str) -> str` checking `STOPWORDS` **before** any suffix stripping (after possessive `'s` removal), normalizing regular plurals (`-ies -> -y`, `-ches/-shes/-xes/-zes/-sses -> [:-2]`, `-s -> [:-1]`), regular `-ing`/`-ed` forms (`len >= 6` with consonant-dedupe guard), and silent trailing `-e` (`len >= 5`, excluding `ee/ie/ye/oe`).
  - Add `canonical_phrase_hint_id(phrase_or_tokens)` (`f"phrase:{'_'.join(stem_token(t) for t in tokens)}"`) and `normalize_prose_hint_id(hint_id)` (canonicalizing `"phrase:*"` IDs while preserving `mannerism:*`/`opener:*`/`diversity:*`).
  - Update `extract_repeated_phrases(..., total_words: int | None = None)` to aggregate by stemmed tuple `tuple(stem_token(t) for t in gram)` while displaying the most frequent observed surface phrase, and apply word-volume-normalized `rate_per_1k` thresholds for `effective_words >= 2500` while preserving short-window thresholds.
  - Update `extract_sentence_openers` to skip digit/timestamp-containing openers (`at 09`, `by 10`) and enforce sentence-share-normalized eligibility/severity thresholds.
  - Update `count_pattern_hits_in_sentences` to match stemmed token tuples for `"phrase"` and skip digit-containing openers for `"opener"`.
  - Update `build_corrective_hints` to emit `canonical_phrase_hint_id(p.phrase)` for phrase hints; refine phrase and opener hint templates to be concise and positive-first (`<= 160` chars), and add `build_character_card_hint_text(phrase)` for softer character-card habit/prop nudges.
- [x] Add unit tests in `backend/tests/test_prose_diagnostics.py` covering `stem_token` + `STOPWORDS` preservation (`his`/`this`/`was`), `canonical_phrase_hint_id` stability when `"cardigan sleeves"` outnumbers `"cardigan sleeve"`, numeric opener exclusion (`at 09`), and rate-normalized opener/phrase thresholds on 10k-word windows vs. short windows.

---

## Stage 2: Hybrid Actor Scoping, Location-Prop Exemption, Character-Card Bar & Impact Scoping
*(Keep `schemas/prose_diagnostics.py` leaf-scoped for `tach check`; keep `prose_auto_guidance.py` functions `<= 150` LOC via `prose_diagnostics_scoping.py`.)*

- [x] Update `backend/app/schemas/prose_diagnostics.py`:
  - Add backward-compatible defaults `scoped_actor_ids: list[str] = Field(default_factory=list)` and `is_character_card_term: bool = False` to `AutoStagedProseHint`, and `scoped_actor_ids: list[str] = Field(default_factory=list, max_length=12)` to `AppliedProseHintRecord`.
- [x] Create `backend/app/services/prose_diagnostics_scoping.py`:
  - Implement `resolve_candidate_actor_scope` (attributing `>= 70%` single-actor or `<= 2`-actor `>= 85%` patterns to `scoped_actor_ids`), `filter_turns_for_actor_scope`, `build_location_prop_ngrams(visible_locations, turns, active_location=None)` (strictly scoped to visited locations in `turns` + `active_location`, reading `name`, `summary`, `description`, `environmental_tags`, unhidden/revealed `LocationNode.props`, and `world_snapshot.spawned_props`), `build_character_card_ngrams(character_records, actor_ids)` (reading `distinctive_features`, `quirks_flaws`, `equipped`, `inventory`), and `filter_auto_hints_for_resolved_turn(resolved_actor_id, prose_guidance, applied_hints)`.
- [x] Update `backend/app/services/prose_auto_guidance.py`, `backend/app/services/prose_diagnostics.py`, and `backend/app/routers/campaign_routes/prose_diagnostics_routes.py`:
  - Thread `present_character_ids: Sequence[str] | None = None` and `active_location: LocationNode | None = None` into `evaluate_auto_prose_guidance` and `build_prose_variety_summary_from_turns` from both `build_prose_variety_summary` (`CampaignStateBundle`) and `attach_delta_prose_variety_summary` (`CampaignTurnDelta`).
  - In `analyze_campaign_prose(bundle, ..., leaf_turn_id=...)`, pass `bundle.present_character_ids` and `bundle.active_location` **only** when `leaf_turn_id is None or leaf_turn_id == bundle.campaign.active_leaf_turn_id`; for historical leaves, resolve `active_location` from `turns[-1].world_snapshot.active_location_id` and pass `present_character_ids=None`.
  - Normalize `phrase:*` IDs via `normalize_prose_hint_id` across `_collect_auto_candidates`, snooze checks, `parent_auto_ids`, and `_evaluate_hint_breaker_and_streak`; scan the latest turn per distinct actor in `turns` for carry-over (preserving persisted `h.scoped_actor_ids`); slice `relevant_turns` per actor-scoped candidate before computing `window_hits`, `hit_streak`, `clean_streak`, `was_active_parent`, and circuit breaker cooldowns.
  - Exempt location-description/prop `category == "phrase"` candidates from Auto Mode (preserving them in manual diagnostics), apply the stricter character-card thresholds (`gentle` `5/7`, `balanced` `4/6`, `strict` `3/5`) + `build_character_card_hint_text`, and prune `active_auto_hints` preview to currently present actors when `present_character_ids` is provided.
- [x] Update `backend/app/services/prose_diagnostics_impact.py`:
  - Canonicalize `phrase:*` IDs via `normalize_prose_hint_id` across `finding_ids`, `active_auto_ids`, `snoozed_ids`, `cooldown_remaining_by_hint`, and `applied_prose_hints`.
  - Scope `before_indices` and `after_indices` in `build_turn_trend_and_impacts` over actor-relevant turn indices when `scoped_actor_ids` is non-empty.
- [x] Update `backend/app/routers/campaign_routes/turn_exec/context_setup.py` and `phase1_to_3.py`:
  - Preserve sanitized `scoped_actor_ids` (non-empty strings, max 12) in `_sanitize_applied_prose_hints` while forcing `avoided_on_turn = None`.
  - Call `filter_auto_hints_for_resolved_turn(resolved_actor_id=ctx.actor_id, prose_guidance=ctx.effective_prose_guidance, applied_hints=ctx.effective_applied_prose_hints)` in `phase1_to_3.py` immediately after `ctx.actor_id` is finalized (`L418`) and assign **both** `ctx.effective_prose_guidance` and `ctx.effective_applied_prose_hints` before `L419–422` copy them to `ctx.pre_turn` (stripping at most one normalized line per dropped auto record, preserving all manual/freeform `@narrator:` lines intact).
- [x] Add unit & integration tests in `backend/tests/test_prose_auto_guidance.py` and `backend/tests/test_narrator_prose_guidance.py` covering interleaved-actor hysteresis/breaker isolation, carry-over preservation across other-actor turns, visited-location prop Auto exemption (without over-exempting unvisited rooms), character-card stricter bar & soft wording, actor-scoped Impact Ledger rates, historical `leaf_turn_id` scoping, and Phase 1→4 server-side filtering across `char_*`, `__solo__`, and `__narrator__` (verifying manual hints pass through untouched).

---

## Stage 3: Default-On (`gentle`) for New Campaigns Only
*(Respect `0` LOC headroom in `backend/app/db/repos/campaigns.py` (`1,021` LOC) and `create_campaign` (`392` LOC).)*

- [x] Update `backend/app/db/repos/campaigns.py` (`create_campaign`):
  - Initialize `CampaignWorldSettings` with `prose_auto_guidance_enabled=True, prose_auto_sensitivity="gentle"` while compacting existing argument lines so neither file LOC (`<= 1,021`) nor `create_campaign` LOC (`<= 392`) increases.
  - Keep `CampaignWorldSettings` Pydantic field defaults (`False` / `"balanced"`) unchanged in `backend/app/schemas/turn/pre_turn.py` so existing/legacy campaigns are unaffected.
- [x] Update `backend/tests/test_campaign_lore_gm_and_major_events.py` (`L214-215, L233-234`) and add regression tests verifying new campaigns default to `prose_auto_guidance_enabled=True, prose_auto_sensitivity="gentle"` while `CampaignWorldSettings()` preserves legacy `False / "balanced"` defaults.

---

## Stage 4: Frontend Types, Scoped Metadata Threading & Quiet-When-Idle `ProseVarietyPill`
*(Keep `ProseVarietyPill` hidden on `insufficient_data`/`clean` when `active_auto_hints.length === 0`; never overwrite `mild`/`elevated` `"N tics"` with `"Auto"`.)*

- [x] Update `frontend/src/types/proseDiagnostics.ts` and `frontend/src/types/turn.ts` (`ProseGuidanceEntry` at `L440-449`):
  - Add optional `scoped_actor_ids?: string[]` and `is_character_card_term?: boolean` on `AutoStagedProseHint`, optional `scoped_actor_ids?: string[]` on `AppliedProseHintRecord`, and optional `scopedActorIds?: string[]` and `isCharacterCardTerm?: boolean` on `ProseGuidanceEntry`.
- [x] Update `frontend/src/utils/proseGuidance.ts` and `frontend/src/components/chat/hooks/useProseGuidanceState.ts` (`L227-231`):
  - Thread `scopedActorIds` and `isCharacterCardTerm` from `AutoStagedProseHint` -> `buildAutoProseGuidanceEntries` -> `extractAppliedProseHintsForSend` (`scoped_actor_ids: entry.source === "auto" ? (entry.scopedActorIds ?? []) : []`).
  - In `useProseGuidanceState.ts` (`updateEntry` Auto → Manual promotion), explicitly clear `scopedActorIds: undefined, isCharacterCardTerm: undefined` on the promoted manual entry so edited Auto rows are never filtered by the Phase 1→4 actor gate.
- [x] Update `frontend/src/components/chat/ProseVarietyPill.tsx` (and remove orphaned `.prose-variety-pill--auto-quiet` rules in `frontend/src/styles/04d-prose-diagnostics.css`):
  - Return `null` when `(status === "clean" || status === "insufficient_data") && autoCount === 0` (even when `autoEnabled === true`).
  - Render `prose-variety-pill--auto-active` (`Auto · <N>`) when `autoEnabled && autoCount > 0`.
  - Render `prose-variety-pill--alert` (`<N> tic(s)` / `"Low variety"`) when `mild` or `elevated` with `autoCount === 0` (removing the `else if (autoEnabled)` `"Auto"` label branch, while noting `Auto · <sensitivity> watching` in the tooltip when `autoEnabled` is `true`).
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`directing-prose-diagnostics`) and regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.
- [x] Update/add tests in `frontend/src/components/chat/__tests__/proseDiagnostics.test.tsx` (updating `quietAutoPill` to assert `""` on `clean` + `0` hints and asserting `mild` + `autoEnabled` + `0` hints renders `"2 tics"`), `frontend/src/utils/__tests__/proseGuidance.test.ts` (scoped `scoped_actor_ids` emission & manual clearing), and `frontend/src/components/chat/__tests__/proseGuidanceDrawer.test.tsx` (confirming `updateEntry` promotion drops `scopedActorIds`).

---

## Stage 5: Offline Replay Benchmark (*Secrets of St. Jude’s Academy*) & Full Verification Suite
- [x] Run an offline replay benchmark script against *Secrets of St. Jude’s Academy* (`camp_1838ea76c6`, `D12–D80`) comparing pre-change baseline vs. post-change metrics (verifying 0% actor-mismatched Phase 1→4 injections, 0% location-prop Auto injections, 0 numeric openers, normalized severity counts, stemmed canonical ID matching, and reduced `gentle` firing rate), and record the measured results in `FRD.md`.
- [x] Run full verification suite inside `.worktrees/prose-auto-precision-and-default`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Stage 6: Planned Sibling Wiki Updates (Deferred Until Merge Time)
*(Per `AGENTS.md`, apply and verify in `../cybercantina-wiki` on `master` only when merging `feat/prose-auto-precision-and-default` to `main`.)*

- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Document that new campaigns default to **Gentle** Auto Mode, the header pill stays hidden while prose is clean/idle, Auto hints scope to the active actor/scene, location descriptions/props are exempt from Auto steering, and character-card traits use gentler rest phrasing.
- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: Document rate-normalized Prose Variety thresholds, singular/plural stem matching, and actor-scoped Impact Ledger tracking & release behavior.
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: Note the quiet-by-default Prose Variety indicator behavior on new campaigns.
- [x] Verify `../cybercantina-wiki/_Sidebar.md` and `Home.md` remain accurate.
