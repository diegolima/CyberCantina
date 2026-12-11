---
feature: prose-auto-precision-and-default
target_version: 0.123.0
document_type: frd
status: completed
last_updated: 2026-12-11
---

# Feature Requirements Document (FRD)
## Prose Variety Auto Mode Precision, Scoping & Default-On (`gentle`)

**Status:** Completed (`0.123.0`)  
**Scope:**
- **Backend:**
  - `backend/app/schemas/prose_diagnostics.py`
  - `backend/app/services/{prose_diagnostics_core,prose_diagnostics_scoping,prose_auto_guidance,prose_diagnostics,prose_diagnostics_impact}.py`
  - `backend/app/routers/campaign_routes/prose_diagnostics_routes.py`
  - `backend/app/routers/campaign_routes/turn_exec/{context_setup,phase1_to_3}.py`
  - `backend/app/db/repos/campaigns.py`
  - `backend/app/reference/game_mechanics_catalog.json` (regenerated via `npm --prefix frontend run mechanics:export`)
- **Frontend:**
  - `frontend/src/types/{proseDiagnostics,turn}.ts`
  - `frontend/src/utils/proseGuidance.ts`
  - `frontend/src/components/chat/hooks/useProseGuidanceState.ts`
  - `frontend/src/components/chat/ProseVarietyPill.tsx`
  - `frontend/src/styles/04d-prose-diagnostics.css`
  - `frontend/src/components/world/mechanics/mechanicsCatalog.ts`

---

## 1. Problem Statement & Empirical Baseline

Automatic Prose Guidance (`0.115.0`) and Turn-1 positive craft steering (`0.116.0`) currently ship with `prose_auto_guidance_enabled = False` by default because uncalibrated triggers and global branch-wide injection risked adding noise on new campaigns.

An empirical evaluation of *Secrets of St. Jude’s Academy* (`camp_1838ea76c6`, 81 active branch turns, 79 generated prose turns `D01–D80`, `prose_auto_guidance_enabled = True`, `prose_auto_sensitivity = "balanced"` active across `D12–D80`) established the exact baseline behavior and why `balanced` default-on is premature without precision and scoping fixes.

### 1.1 Baseline Campaign Profile (`camp_1838ea76c6`)
- **Active branch turns:** 81 total (`D00` greeting, `D61` arrival, 79 generated prose turns `D01–D80`).
- **Phase 4 Actor models:**
  - `openrouter:google/gemini-4-neon`: `D01–D09` (9 turns, avg 181 words, Auto Off)
  - `openrouter:moonshotai/kimi-k3`: `D10–D65`, `D74–D80` (62 turns, avg 455 words, 49 auto-guided turns)
  - `ollama:hf.co/mradermacher/Rocinante-XL-16B-v1-GGUF:Q4_K_M`: `D66–D73` (8 turns, avg 467 words, 7 auto-guided turns)

### 1.2 Baseline Metrics (`D12–D80`, 68 Turns Under `balanced` Auto Mode)

| Metric | Baseline Measurement (`camp_1838ea76c6`) |
| :--- | :--- |
| Auto-guided turns | **56 / 68 (82.4%)** |
| Avg `prose_guidance` payload | **270 chars** (~70 tokens, `< 1%` of 7,736-token avg Phase 4 prompt; 0 Zone 1–3 cache breaks) |
| Total auto-hint applications | **152** across **49 unique `hint_id`s** (`89` `phrase`, `63` `opener`, **`0` `mannerism`**) |
| Headline `avoided_on_turn` | **139 / 152 (91.4%)** (`still_appeared`: **13 / 152 (8.6%)**) |
| Same-actor vs. diff-actor compliance (`kimi-k3`) | Same-actor: **47/52 (90.4%)** · Diff-actor: **77/79 (97.5%)** |
| Same-actor vs. diff-actor compliance (`Rocinante-XL-16B`) | Same-actor: **12/18 (66.7%)** · Diff-actor: **3/3 (100.0%)** |
| Combined same-actor vs. diff-actor compliance | Same-actor: **59/70 (84.3%)** · Diff-actor: **80/82 (97.6%)** |
| Actor-mismatched auto injections | **82 / 152 (53.9%)** |
| Location-mismatched auto injections | **68 / 152 (44.7%)** |
| Post-release rebound (70 completed episodes, `>= 2` trailing turns) | **53/70 (75.7%)** ever · **37/70 (52.9%)** within 10 turns · **35/64 (54.7%)** within 5 same-actor turns |
| Semantic/stem dodge ("whack-a-mole") on tracked same-actor `avoided=True` turns | **15 / 22 (68.2%)** |
| Circuit breaker cooldown triggers | **0** across `D12–D80` |
| Rolling 20-turn `overall_status` (`D10–D80`) | **`elevated` on 100% of turns** (`high` findings grew from 9–10 at `D10–D12` to 18 at `D80`, 10,173 words / 730 sentences; MATTR 0.827–0.859) |

### 1.3 Semantic Composition of the 152 Auto-Hint Applications
- **Genuine prose/character tics:** **55 / 152 (36.2%)** (`opener:she_doesn't`, `opener:her_gaze`, `opener:her_fingers`, `opener:she_shifts`, `phrase:pass_beneath_your_feet`, `opener:her_voice`, `phrase:clicks_against_the_roof`, `opener:she_pauses`, etc.)
- **Setting / location / lighting nouns:** **43 / 152 (28.3%)** (`bulletin board`, `afternoon light`, `checkered marble`, `stained glass`, `french doors`, `grandfather clock`, `serving line`, `walnut paneling`, `old paper`, etc.)
- **Zone 1 character-card traits & equipment:** **35 / 152 (23.0%)** (`tote bag`, `cardigan sleeve`, `adjusts her glasses`, `middle finger`, `mechanical pencil`, `hazel eyes`, etc.)
- **Generic 2-word English / artifact openers:** **19 / 152 (12.5%)** (`the air`, `the door`, `the clock`, `the room` at 1.2% share, `a small` at 1.6% share, `at 09` timestamp artifact)

### 1.4 Five Root Causes Identified
1. **Vacuous Cross-Actor & Cross-Location Compliance (`53.9%` actor mismatch):** `evaluate_auto_prose_guidance` evaluates patterns globally across the branch regardless of which actor produced them or who speaks next (e.g., injecting Lilly's `middle_finger` or `tote_bag` into `__solo__`, `__narrator__`, or Zoe turns). Switching actors or rooms for 2 turns also falsely satisfies `release_clean_streak = 2` and resets the 4-turn circuit breaker.
2. **High Post-Release Rebound (`75.7%`):** Premature releases caused top tics to cycle repeatedly (e.g., `opener:she_doesn't` triggered 17 times across 5 separate episodes; `phrase:middle_finger` triggered 8 times across 4 episodes).
3. **Exact-N-Gram Whack-a-Mole (`68.2%` semantic dodge rate):** Exact token-tuple matching allowed `"cardigan sleeves"` on `D70` to pass as `avoided=True` for `phrase:cardigan_sleeve`, `"two fingers"` to dodge `middle_finger`, and `"says quietly"` to dodge `says_softly`.
4. **Fighting Zone 1 Character Cards & Location Props (`51.3%` of auto hints):** Location nouns (`bulletin board`, `grandfather clock`) and character-card traits/equipment (`tote bag`, `cardigan sleeve`, `hazel eyes`) consumed over half of all Auto Mode budget.
5. **Unnormalized Count Thresholds on Longer Turns:** On 450–650 word turns (~10,173 words / 730 sentences per 20-turn window), `total >= 7` marked 1.2%-share openers (`the room`) as `high`, and `count >= 6` marked low-density phrases as `high`, saturating the 3-hint Auto cap with low-signal noise.

### 1.5 Target Replay Benchmark Improvements (Acceptance Bar)
On offline deterministic replay of `camp_1838ea76c6` (`D12–D80`) with the new rules:
- Cross-actor mismatched auto-hint injections drop from **53.9% → 0%** (for actor-scoped hints gated at Phase 1→4).
- Location-description/prop noun auto-hint injections drop from **28.3% → 0%** (exempt from Auto Mode while preserved in manual diagnostics).
- Numeric/timestamp opener detections (`at 09`) drop to **0**.
- Low-share generic openers (`< 5.0%` share when below sustained high-count floor, e.g., `the room` 1.2%, `a small` 1.6%) no longer trigger `high` severity or saturate Auto slots.
- Plural/inflection variants (`cardigan sleeve` / `cardigan sleeves`, `adjusts` / `adjusting`, `pauses` / `pausing`) unify into single findings with stable canonical `hint_id`s and cannot bypass `avoided_on_turn`.
- Under new-campaign default **`gentle`**, overall auto-guided turn rate drops substantially below the 82.4% baseline so Auto stays quiet except on persistent genuine tics.

### 1.6 Post-Implementation Offline Replay Results (`camp_1838ea76c6`, `D12–D80`)
Replaying the 68 turns (`D12–D80`) deterministically against historical `raw_prose` with the new rules and Phase 1→4 actor gating:

| Metric | Baseline (`balanced`) | Replay (`balanced`) | Replay (`gentle` default) |
| :--- | :---: | :---: | :---: |
| Auto-guided turns | 56 / 68 (82.4%) | **39 / 68 (57.4%)** | **37 / 68 (54.4%)** |
| Total auto-hint applications | 152 (49 unique) | **75 (26 unique)** | **74 (22 unique)** |
| Scoped actor-mismatched Phase 1→4 injections | 82 / 152 (53.9%) | **0 / 75 (0.0%)** | **0 / 74 (0.0%)** |
| Visited-location / prop phrase injections | 43 / 152 (28.3% setting/prop) | **0 / 75 (0.0%)** | **0 / 74 (0.0%)** |
| Numeric/timestamp opener injections | 2 / 152 (`at 09`) | **0 / 75 (0.0%)** | **0 / 74 (0.0%)** |
| Character-card softer rest nudges | 0 / 152 (fought Zone 1) | **15 / 75** | **15 / 74** |
| `D80` diagnostics (20-turn window) | 10 phrases, 8 openers, **18 high** | 10 phrases, **1 opener**, **2 high** | 10 phrases, **1 opener**, **2 high** |

*(Note: Replay runs against frozen historical prose where LLM-invented phrases like `'bulletin board'` and `'morning light'` were not dynamically suppressed turn-by-turn; in live play, those remaining non-location phrases resolve once guided.)*

---

## 2. Goals & Non-Goals

### Goals
1. **Core Diagnostics Precision (`prose_diagnostics_core.py`, `prose_diagnostics_scoping.py`):**
   - Apply rate-normalized thresholds to `extract_sentence_openers` and `extract_repeated_phrases` so longer turns do not inflate raw counts into `high` severity.
   - Add lightweight, deterministic, ReDoS-free token stemming (`stem_token`) for singular/plural and basic regular verb inflections (`-s/-es/-ies/-ed/-ing` + silent `-e` normalization) across phrase aggregation, subsumption, and `count_pattern_hits_in_sentences`, keeping the most frequent observed surface form as the canonical display phrase while anchoring `phrase:*` `hint_id`s to stable stemmed canonical IDs (`canonical_phrase_hint_id` / `normalize_prose_hint_id`).
   - Exclude digit/timestamp-containing sentence openers (e.g., `at 09`, `by 10`, `in 1998`) from `extract_sentence_openers`.
2. **Hybrid Actor & Location Scoping (`prose_auto_guidance.py`, `prose_diagnostics.py`, `prose_diagnostics_impact.py`, `prose_diagnostics_routes.py`, `turn_exec/context_setup.py`, `turn_exec/phase1_to_3.py`):**
   - Attribute each candidate pattern to its originating actor IDs from turns in the window where it hit.
   - For actor-scoped patterns (`scoped_actor_ids` non-empty), filter branch turns down to `relevant_turns = [t for t in turns if t.actor_id in scoped_actor_ids]` first, and evaluate `window_hits`, `hit_streak`, `clean_streak` (`release_clean_streak`), `was_active_parent`, `_evaluate_hint_breaker_and_streak`, and cooldowns strictly over `relevant_turns`—so interleaved `__solo__`, `__narrator__`, or other-character turns neither leak hints nor prematurely release/reset hysteresis and the 4-turn circuit breaker.
   - Scope `prose_variety_summary.active_auto_hints` (Composer preview) to the active scene's `present_character_ids` (plus `__solo__`/`__narrator__` when applicable or for unscoped scene-wide patterns) and attach `scoped_actor_ids` metadata on `AutoStagedProseHint` and `AppliedProseHintRecord`. When `analyze_campaign_prose` inspects a historical `leaf_turn_id != active_leaf_turn_id`, omit live-room `present_character_ids` pruning and resolve `active_location` from the historical leaf snapshot.
   - Enforce a **server-side Phase 1 → Phase 4 gate** in `phase1_to_3.py` immediately after Phase 1 resolves `ctx.actor_id`: drop any `source == "auto"` hint whose non-empty `scoped_actor_ids` does not include `ctx.actor_id`, and synchronize **both** `ctx.effective_applied_prose_hints` and `ctx.effective_prose_guidance` (stripping only the dropped auto lines while preserving all manual/freeform `@narrator:` lines intact) prior to persisting onto `ctx.pre_turn`.
   - Scope Before → After impact evaluation in `prose_diagnostics_impact.py` over actor-relevant turn indices for actor-scoped hints and canonicalize `phrase:*` IDs across active/resolved/cooldown/snooze lookups.
3. **Location-Prop Exemption & Character-Card Trait Handling:**
   - **Location descriptions & visible props:** Extract normalized stemmed phrases from visited locations in the analyzed window (`loc.name`, `loc.summary`, `loc.description`, `loc.environmental_tags`, unhidden/revealed `LocationNode.props`, and `world_snapshot.spawned_props`, plus `active_location` when provided); **exempt** matching `category == "phrase"` candidates from Auto Mode selection while keeping them visible in manual Context Health diagnostics.
   - **Character-card traits & equipment:** Extract normalized stemmed phrases from characters' `distinctive_features`, `quirks_flaws`, `equipped` (name + note), and `inventory` (name + note). Keep matching candidates **eligible** in Auto Mode, but require a **stricter activation bar** (`min_hits + 1` and `min_streak + 1` over the active sensitivity preset, within `window + 1`) and emit **softer, non-contradictory phrasing** instead of fighting Zone 1.
4. **Concise, Positive-First Auto Hint Phrasing:**
   - Keep `MANNERISM_FAMILIES` (`prose_diagnostics_lexicon.py`) unchanged.
   - Refine generated phrase and opener hint templates to lead with the desired constructive alternative before briefly naming the rested phrase/opener, reducing Pink-Elephant priming on local 8B–16B models while respecting `MAX_HINT_CHARS = 160` and `AUTO_GUIDANCE_MAX_CHARS = 400`.
5. **Default-On (`gentle`) for New Campaigns Only:**
   - Initialize newly created campaigns in `backend/app/db/repos/campaigns.py` (`create_campaign`) with `prose_auto_guidance_enabled=True` and `prose_auto_sensitivity="gentle"`.
   - Preserve `CampaignWorldSettings` Pydantic defaults (`prose_auto_guidance_enabled: bool = False`, `prose_auto_sensitivity: ProseAutoSensitivity = "balanced"`) in `backend/app/schemas/turn/pre_turn.py` so existing/legacy campaigns without explicit JSON overrides are never retroactively altered.
6. **Quiet-When-Idle UI & No Extra Settings Chrome:**
   - Update `frontend/src/components/chat/ProseVarietyPill.tsx` to stay hidden during `insufficient_data` or `clean` turns whenever `active_auto_hints.length === 0` (even when `auto_mode_enabled === true`), surfacing `Auto · N` when Auto stages hints and `N tic(s)` / `Low variety` (never overwritten by `"Auto"`) when `mild`/`elevated` with `0` active Auto hints.
   - Keep Auto Mode controls exclusively in **Context Health → Prose Variety** and the **Prose Guidance Drawer** (zero new toggles in New Campaign or World Settings).
   - Clear `scopedActorIds` whenever an Auto entry is promoted to Manual (`useProseGuidanceState.ts`) so edited hints are never dropped by the Phase 1→4 actor gate.
   - Sync `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`directing-prose-diagnostics`), regenerate `backend/app/reference/game_mechanics_catalog.json`, and record planned `../cybercantina-wiki` updates.

### Non-Goals
- Database schema migrations or new SQLite tables.
- Modifying `MANNERISM_FAMILIES` lexicon or adding single-word/cadence diagnostic categories.
- Adding Auto Prose Guidance controls to New Campaign or World Inspector Settings.
- Retroactively enabling Auto Mode on existing campaigns.

---

## 3. Detailed Technical Specifications

### 3.1 Lightweight Stemming, Stable Canonical IDs & Numeric Opener Filtering (`prose_diagnostics_core.py`)
1. **`stem_token(token: str) -> str`:**
   - Pure linear, stdlib-only, ReDoS-free normalization applied to lowercase alphanumeric/apostrophe tokens:
     1. Strip trailing possessive `'s` / `’s`.
     2. Check `if base in STOPWORDS: return base` **before** any suffix stripping so `"his"`, `"this"`, `"was"`, `"has"`, `"does"`, `"its"` are never mutated.
     3. Regular plurals:
        - If `len(tok) >= 5` and `tok.endswith("ies")`: `tok[:-3] + "y"`.
        - Else if `len(tok) >= 5` and `tok.endswith(("ches", "shes", "xes", "zes", "sses"))`: `tok[:-2]`.
        - Else if `len(tok) >= 4` and `tok.endswith("s")` and not `tok.endswith(("ss", "us", "is"))`: `tok[:-1]`.
     4. Regular verb forms (`len(tok) >= 6` after plural check):
        - Strip `-ing` (if remaining stem `>= 3` chars; collapse trailing double consonant like `tapping -> tapp -> tap` when `stem[-1] == stem[-2]` and not `stem.endswith(("ss", "ll", "ff", "zz"))`).
        - Else strip `-ed` (if remaining stem `>= 3` chars; collapse trailing double consonant under the same guard).
     5. Silent trailing `-e` unification: if `len(tok) >= 5` and `tok.endswith("e")` and not `tok.endswith(("ee", "ie", "ye", "oe"))`: `tok[:-1]` (so `"pause"` / `"pauses"` / `"pausing"` -> `"paus"`, `"smile"` / `"smiles"` / `"smiling"` -> `"smil"`, `"sleeve"` / `"sleeves"` -> `"sleev"`, while `"eye"`, `"tote"`, `"gaze"`, `"face"` stay untouched).
2. **Canonical Phrase `hint_id` Stability (`canonical_phrase_hint_id` & `normalize_prose_hint_id`):**
   - `canonical_phrase_hint_id(phrase_or_tokens)` computes `f"phrase:{'_'.join(stem_token(t) for t in tokens)}"` (e.g., both `"cardigan sleeve"` and `"cardigan sleeves"` map to `"phrase:cardigan_sleev"`).
   - `normalize_prose_hint_id(hint_id)` canonicalizes any `"phrase:*"` ID through `canonical_phrase_hint_id` (leaving `"mannerism:*"`, `"opener:*"`, and `"diversity:*"` unchanged) so snoozes, `parent_auto_ids`, breaker lookups, and Impact Ledger records always correlate across stemmed variants and legacy `"phrase:*"` records.
   - `extract_repeated_phrases` indexes n-grams by `tuple(stem_token(t) for t in gram)` while tracking surface-form counts so `RepeatedPhraseItem.phrase` displays the most frequent observed surface phrase (tie-breaking by shortest length, then lexicographically).
   - `build_corrective_hints`, `_collect_auto_candidates`, and `build_turn_trend_and_impacts` all key phrase items by `canonical_phrase_hint_id(p.phrase)`.
   - `count_pattern_hits_in_sentences` for `category == "phrase"` compares stemmed token tuples so `"cardigan sleeves"` matches `"cardigan sleeve"` and `"adjusting her glasses"` matches `"adjusts her glasses"`.
3. **Numeric/Timestamp Opener Exclusion:**
   - In `extract_sentence_openers` and `count_pattern_hits_in_sentences(..., category="opener")`, skip any opener where `any(ch.isdigit() for ch in tokens[0]) or any(ch.isdigit() for ch in tokens[1])` (e.g., `"at 09"`, `"by 10"`, `"in 1998"`).

### 3.2 Rate-Normalized Thresholds (`prose_diagnostics_core.py`)
1. **`extract_sentence_openers`:**
   - Eligibility: `t_count >= 2` and `total >= 3` and (`share >= 5.0` or (`total >= 6 and t_count >= 4 and share >= 2.0`)).
   - Severity:
     - `high`: `share >= 12.0` or (`share >= 4.0 and total >= 10`)
     - `medium`: `share >= 7.0` or (`share >= 2.5 and total >= 6`)
     - `low`: otherwise.
   - On a 730-sentence window (like St. Jude's `D80`), 1.2% (`the room`) and 1.6% (`a small`) are filtered out entirely, while 2.3% across 7 turns (`she doesn't`, 13x) scores `low` rather than saturating `high`. On short 5-turn windows (~60–100 sentences), `>= 12%` remains `high`.
2. **`extract_repeated_phrases(..., total_words: int | None = None)`:**
   - Compute `effective_words = total_words if total_words is not None else sum(len(toks) for _, entries in sentences_by_turn for _, toks in entries)` and `rate_per_1k = (total / max(1, effective_words)) * 1000.0`.
   - Eligibility:
     - 3–4-grams: `t_count >= 2 and total >= 3 and (effective_words < 2500 or rate_per_1k >= 0.45)`.
     - 2-grams: `(t_count >= 3 or (t_count >= 2 and total >= 4)) and (effective_words < 2500 or rate_per_1k >= 0.65 or t_count >= 5)`.
   - Severity:
     - `high`: `(effective_words < 2500 and (t_count >= 4 or total >= 6))` or `(t_count >= 5 and rate_per_1k >= 0.80)` or `(total >= 8 and rate_per_1k >= 1.0)`.
     - `medium`: `(effective_words < 2500 and (t_count >= 3 or total >= 4))` or `(t_count >= 3 and rate_per_1k >= 0.50)` or `(total >= 5 and rate_per_1k >= 0.60)`.
     - `low`: otherwise.
   - Preserves existing short-window unit test behavior (`effective_words < 2500`) while normalizing 10k-word windows.

### 3.3 Positive-First Hint Phrasing (`prose_diagnostics_core.py`)
- **Phrase (`build_phrase_hint_text`):** `"Lead with fresh sensory details or varied action instead of repeating '<phrase>'."`
- **Character-card phrase (`build_character_card_hint_text`):** `"Give '<phrase>' a rest on this beat—convey the moment through dialogue, pacing, or a fresh action."`
- **Opener (`build_opener_hint_text`):** `"Open lines with dialogue, direct action, or setting shifts instead of starting with '<opener>'."`
- All templates remain clamped to `MAX_HINT_CHARS = 160` and keep `MANNERISM_FAMILIES` unchanged.

### 3.4 Hybrid Actor Scoping, Location-Prop Exemption, Character-Card Matrix & Impact Scoping
1. **Leaf Schema Additions (`backend/app/schemas/prose_diagnostics.py`, `frontend/src/types/proseDiagnostics.ts`, `frontend/src/types/turn.ts`):**
   - `AutoStagedProseHint`: add `scoped_actor_ids: list[str] = Field(default_factory=list)` and `is_character_card_term: bool = False`.
   - `AppliedProseHintRecord`: add `scoped_actor_ids: list[str] = Field(default_factory=list, max_length=12)`.
   - `ProseGuidanceEntry` (`frontend/src/types/turn.ts:440-449`): add optional `scopedActorIds?: string[]` and `isCharacterCardTerm?: boolean`.
   - Backward-compatible defaults (`[]` and `False`) ensure all previously persisted `TurnNodeRecord` JSON rows load cleanly.
2. **Actor Attribution, Relevant-Turn Hysteresis/Breaker & Carry-Over (`prose_diagnostics_scoping.py`, `prose_auto_guidance.py`):**
   - For each candidate `hint_id`, count hits per `turn.actor_id` across the analyzed `turns`.
   - If a single `actor_id` owns `>= 70%` of the pattern's hits (or `<= 2` distinct actors own `>= 85%` together), set `scoped_actor_ids` to those originating actor IDs (`sorted`); otherwise `scoped_actor_ids = []` (unscoped cross-cutting pattern).
   - For carry-over candidates in `_collect_auto_candidates`, scan the most recent turn per distinct `actor_id` present in `turns` (not only `turns[-1]`), preserving persisted `h.scoped_actor_ids` so an interleaved turn from another actor never drops an active actor's carry-over state.
   - For any candidate with non-empty `scoped_actor_ids`, slice `relevant_turns = [t for t in turns if t.actor_id in scoped_actor_ids]` **first** (else `relevant_turns = turns`), and evaluate **all** of:
     - `turn_hits`, `recent_slice`, `window_hits`, `hit_streak`, `clean_streak` (`release_clean_streak`),
     - `was_active_parent` against `relevant_turns[-1].pre_turn.applied_prose_hints` (matching normalized `hint_id`),
     - `_evaluate_hint_breaker_and_streak` and `AUTO_BREAKER_COOLDOWN_TURNS` (5 actor-relevant turns).
   - When `present_character_ids` is provided (`CampaignStateBundle` on active leaf or `CampaignTurnDelta`), `evaluate_auto_prose_guidance` filters `active_auto_hints` for the Composer preview so a hint with non-empty `scoped_actor_ids` is staged only if `set(scoped_actor_ids) & set(present_character_ids)` is non-empty or `"__narrator__"` / `"__solo__"` is in `scoped_actor_ids`.
   - In `analyze_campaign_prose(bundle, ..., leaf_turn_id=...)`: pass `present_character_ids=bundle.present_character_ids` and `active_location=bundle.active_location` **only** when `leaf_turn_id is None or leaf_turn_id == bundle.campaign.active_leaf_turn_id`; when inspecting a historical `leaf_turn_id`, resolve `active_location` from `turns[-1].world_snapshot.active_location_id` (if found in `visible_locations`) and pass `present_character_ids=None` (disabling live-room preview pruning).
3. **Location-Prop Exemption & Character-Card Activation Matrix (`prose_diagnostics_scoping.py`):**
   - **`build_location_prop_ngrams(visible_locations, turns, active_location=None)`:**
     - Scope strictly to locations visited in `turns` (`{t.world_snapshot.active_location_id for t in turns}`) plus `active_location` (if provided).
     - Extract stemmed content tokens/n-grams from `loc.name`, `loc.summary`, `loc.description`, `loc.environmental_tags`, visible `loc.props` (`not prop.is_hidden or prop.id in revealed_prop_ids` from `turns[-1].world_snapshot.revealed_prop_ids`), and `turn.world_snapshot.spawned_props` (`prop.name`, `prop.note`).
     - Any `category == "phrase"` candidate whose stemmed token sequence appears as a contiguous slice inside those location/prop texts (or whose non-stopword stemmed tokens are all covered by a single location/prop entry) is **exempt from Auto Mode** (still kept in `repeated_phrases` and `corrective_hints`).
   - **`build_character_card_ngrams(character_records, actor_ids)`:**
     - Extract stemmed content n-grams from `distinctive_features`, `quirks_flaws`, `equipped` (`name` + `note`), and `inventory` (`name` + `note`) for the pattern's `scoped_actor_ids` (or all characters in `character_records` if unscoped).
     - Matching Auto candidates require the stricter character-card thresholds below, set `is_character_card_term = True`, and use `build_character_card_hint_text`:

| Sensitivity | Standard `(window / min_hits / min_streak)` | Character-Card `(window / min_hits / min_streak)` | Release `(clean_streak / max_window_hits)` |
| :--- | :---: | :---: | :---: |
| `gentle` | `6 / 4 / 4` | `7 / 5 / 5` | `2 / 1` |
| `balanced` | `5 / 3 / 3` | `6 / 4 / 4` | `2 / 1` |
| `strict` | `4 / 2 / 2` | `5 / 3 / 3` | `3 / 1` |

4. **Server-Side Phase 1 → Phase 4 Gate & Frontend Manual Promotion (`context_setup.py`, `phase1_to_3.py`, `proseGuidance.ts`, `useProseGuidanceState.ts`):**
   - `_sanitize_applied_prose_hints` (`context_setup.py`) preserves sanitized `scoped_actor_ids` (non-empty strings, capped at 12) while forcing `avoided_on_turn = None`.
   - `filter_auto_hints_for_resolved_turn(resolved_actor_id=ctx.actor_id, prose_guidance=ctx.effective_prose_guidance, applied_hints=ctx.effective_applied_prose_hints)` runs in `phase1_to_3.py` immediately after `ctx.actor_id` is finalized (`L418`) and updates **both** `ctx.effective_prose_guidance` (setting `None` if no lines remain) and `ctx.effective_applied_prose_hints` before `L419–422` persist them onto `ctx.pre_turn` (and before `phase4_stream.py:83, 287` reads them):
     - Keeps every hint where `hint.source != "auto"` OR `not hint.scoped_actor_ids` OR `resolved_actor_id in hint.scoped_actor_ids`.
     - For each dropped `auto` hint, removes at most one matching line from `ctx.effective_prose_guidance` using normalized text (`" ".join(line.split()).lower()`, with 200-char prefix fallback mirroring `proseGuidanceEntriesFromSavedTurn`) while keeping all manual and freeform `@narrator:` lines intact.
   - Frontend `useProseGuidanceState.ts:227-231` explicitly sets `scopedActorIds: undefined` when promoting an Auto entry (`source: "auto" -> "manual"`), and `extractAppliedProseHintsForSend` (`proseGuidance.ts`) emits `scoped_actor_ids: entry.source === "auto" ? (entry.scopedActorIds ?? []) : []`.
5. **Impact Ledger Actor Scoping (`prose_diagnostics_impact.py`):**
   - Canonicalize `phrase:*` `hint_id`s via `normalize_prose_hint_id` across `finding_ids`, `active_auto_ids`, `snoozed_ids`, `cooldown_remaining_by_hint`, and historical `applied_prose_hints`.
   - Collect `scoped_actor_ids` per tracked hint (from `active_auto_hints` or `applied_prose_hints`); when non-empty, compute `before_indices` and `after_indices` in `build_turn_trend_and_impacts` strictly over actor-relevant turn indices (`turns[i].actor_id in scoped_actor_ids`), anchoring `first_idx` to the first guided actor-relevant index so Before → After rates are not diluted by other-actor turns.

### 3.5 Default-On (`gentle`) & Quiet-When-Idle Pill
1. **New Campaign Default (`backend/app/db/repos/campaigns.py`):**
   - In `create_campaign`, construct `CampaignWorldSettings` with `prose_auto_guidance_enabled=True, prose_auto_sensitivity="gentle"` (staying within existing file/function LOC budgets).
   - Leave `CampaignWorldSettings` class defaults in `backend/app/schemas/turn/pre_turn.py` at `prose_auto_guidance_enabled: bool = False` and `prose_auto_sensitivity: ProseAutoSensitivity = "balanced"`.
2. **Quiet-When-Idle `ProseVarietyPill` (`frontend/src/components/chat/ProseVarietyPill.tsx`):**
   - Exact branch logic:
     1. If `(status === "clean" || status === "insufficient_data") && autoCount === 0`: `return null` (even when `autoEnabled === true`).
     2. Else if `autoEnabled && autoCount > 0`: `variantClass = "prose-variety-pill--auto-active"`, `labelText = "Auto · " + autoCount`.
     3. Else (`status === "mild" || status === "elevated"` with `autoCount === 0`): `variantClass = "prose-variety-pill--alert"`, `labelText = finding_count > 0 ? "${finding_count} tic(s)" : "Low variety"` (never overwritten by `"Auto"`), with tooltip noting `Auto (${sensitivity} watching)` when `autoEnabled` is `true`.
