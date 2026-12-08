---
feature: campaign-slop-diagnostics
target_version: 0.99.0
epic: prose-anti-slop-and-samplers
github_issue: 14
document_type: frd
status: completed
last_updated: 2026-12-08
---

# Feature Requirements Document (FRD)
## Campaign Slop & Repetition Diagnostics

**Status:** Completed (`0.99.0`)  
**Epic:** [prose-anti-slop-and-samplers](../../epics/prose-anti-slop-and-samplers.md)  
**GitHub Issue:** [#14](https://github.com/diegolima/CyberCantina/issues/14)  
**Scope:**
- **Backend:** `backend/app/schemas/prose_diagnostics.py`, `backend/app/services/prose_diagnostics.py`, `backend/app/routers/campaign_routes/{prose_diagnostics_routes,__init__}.py`, `backend/app/routers/campaigns.py`, `backend/app/reference/game_mechanics_catalog.json`
- **Frontend:** `frontend/src/types/{proseDiagnostics,mechanics,index}.ts`, `frontend/src/api/campaigns.ts`, `frontend/src/utils/mentions.ts`, `frontend/src/components/chat/proseDiagnosticsHelpers.ts`, `frontend/src/components/chat/{ContextHealthProseTab,ContextHealthModal}.tsx`, `frontend/src/components/ChatStage.tsx`, `frontend/src/components/world/mechanics/mechanicsCatalog.ts`, `frontend/src/styles.css`, `frontend/src/styles/04d-prose-diagnostics.css`

---

## 1. Problem Statement

Increment 1 (`0.98.0`, *Actor Prose Samplers & Anti-Repetition Presets*) improved prose diversity at decode time via engine-native samplers (`DRY`, `XTC`, `min_p`, repetition/frequency/presence penalties). However:
1. Closed cloud APIs (Claude, GPT, Gemini via OpenRouter/OpenAI-compat) and constrained runtimes (`WebGPU`) do not support extended anti-slop samplers such as `DRY` or `XTC`.
2. Even with tuned samplers, LLMs across all 7 providers can develop campaign-specific tics—reusing multi-word stock phrases, cycling the same body-language mannerisms (`"jaw tightened"`, `"let out a breath"`, `"gaze flickered"`), or opening consecutive narrative sentences identically (`"She felt"`, `"The room"`, `"A moment"`).
3. Players currently have no objective diagnostic view showing *what* is repeating in their active story branch, nor a frictionless way to apply targeted corrective guidance into CyberCantina's existing ephemeral `@narrator:` prose-guidance channel (`v0.72.0`).

---

## 2. Goals & Non-Goals

### Goals
1. **Clean-Room, Zero-ML Statistical Analyzer:** Implement a pure-Python diagnostic service (`backend/app/services/prose_diagnostics.py`) over persisted turn prose (`TurnNodeRecord.raw_prose`) with zero external NLP/ML dependencies (`nltk`, `spacy`, `torch`, `numpy`), zero extra LLM calls, zero DB schema migrations, and zero code copied from non-OSI external repositories.
2. **All-Provider Compatibility & KV-Cache Neutrality:** Operate purely out-of-band on saved narrative text across every provider type. Corrective hints route strictly into the player's ephemeral `@narrator:` composer lines (`PreTurnAnalysis.prose_guidance`), never injecting static negative-prompt ban lists into Zone 1–3 prefixes.
3. **High-Signal, Low-False-Positive Diagnostics:** Surface three actionable signals plus lexical diversity across the active branch's recent turns:
   - **Repeated Phrases (`repeated_phrases`):** Sentence-bounded 2/3/4-grams with stopword/proper-noun filtering and `>= 80%` subsumption deduplication.
   - **Mannerism & Tic Families (`mannerism_hits`):** Curated roleplay cliché/body-tic phrase families with frequency gating and speaker attribution.
   - **Sentence Openers (`sentence_openers`):** Overused narrative sentence starters (excluding quoted dialogue starters).
   - **Lexical Diversity (`lexical_diversity_mattr`):** Moving-Average Type-Token Ratio (`MATTR`, 50-word sliding window).
4. **Actionable Diagnostics UX inside `ContextHealthModal`:** Add a **`Prose Variety`** tab alongside `Telemetry` / `Scene & Recall` / `Episodic Memory` / `Lore Index` (/ `Routing`), featuring adjustable lookback window (`Last 10` / `Last 20` / `Last 35`), one-click **`+ @narrator:`** per-finding hint insertion, bulk **"Add Top Hints"**, **`Return to Composer`** focus jump, and a quick link to **`Actor Samplers`** (`0.98.0`) in Settings.

### Non-Goals
- Automatic background LLM rewriting or silent mutation of submitted user prompts.
- Persistent per-campaign "auto-banned words" stored in DB or injected into Zone 1 system prompts.
- Modifying `TurnNodeRecord` schema or adding SQLite tables.
- Cross-branch aggregation across pruned/inactive timeline branches.

---

## 3. Data Model & API Contract

### 3.1 Leaf Schemas (`backend/app/schemas/prose_diagnostics.py`)
```python
ProseDiagnosticSeverity = Literal["low", "medium", "high"]
ProseDiagnosticsStatus = Literal["insufficient_data", "clean", "mild", "elevated"]
DiagnosticCategory = Literal["phrase", "mannerism", "opener", "diversity"]
```

Models (all JSON-safe, zero upward imports beyond stdlib/Pydantic):
1. `RepeatedPhraseItem`:
   - `phrase: str` (normalized lowercase n-gram)
   - `ngram_size: int` (`2`, `3`, or `4`)
   - `count: int` (total matches in window)
   - `turn_count: int` (distinct turns containing the phrase)
   - `turn_depths: list[int]` (sorted unique `depth_index` values)
   - `sample_snippet: str` (trimmed single-sentence excerpt `<= 140` chars)
   - `severity: ProseDiagnosticSeverity`
   - `hint_text: str` (constructive single-line `@narrator:` body `<= 160` chars, no `@narrator:` prefix)
2. `MannerismHitItem`:
   - `family_id: str` (stable slug, e.g. `"breath_exhale"`)
   - `family_label: str` (e.g. `"Breath & Sigh Tics"`)
   - `matched_variants: list[str]` (exact observed surface forms, sorted)
   - `count: int`
   - `turn_count: int`
   - `turn_depths: list[int]`
   - `speaker_names: list[str]` (resolved character names or `"Narrator"` for matched turns)
   - `severity: ProseDiagnosticSeverity`
   - `hint_text: str` (constructive single-line `@narrator:` body `<= 160` chars, no `@narrator:` prefix)
3. `SentenceOpenerItem`:
   - `opener: str` (2-word lowercase normalized starter, e.g. `"she felt"`, `"the air"`)
   - `count: int`
   - `turn_count: int`
   - `share_pct: float` (percentage of eligible narrative sentences in window, rounded to 1 decimal)
   - `turn_depths: list[int]`
   - `severity: ProseDiagnosticSeverity`
   - `hint_text: str` (constructive single-line `@narrator:` body `<= 160` chars, no `@narrator:` prefix)
4. `CorrectiveHintItem`:
   - `id: str` (deterministic slug, e.g. `"phrase:flicker_of_emotion"`, `"mannerism:breath_exhale"`)
   - `category: DiagnosticCategory`
   - `label: str` (short UI summary label)
   - `hint_text: str` (constructive single-line `@narrator:` body `<= 160` chars, no `@narrator:` prefix)
   - `severity: ProseDiagnosticSeverity`
   - `target_term: str`
5. `ProseDiagnosticsResponse`:
   - `campaign_id: str`
   - `leaf_turn_id: str | None`
   - `window_requested: int`
   - `analyzed_turn_count: int`
   - `total_words: int`
   - `total_sentences: int`
   - `lexical_diversity_mattr: float` (`0.0 .. 1.0`, rounded to 3 decimals)
   - `overall_status: ProseDiagnosticsStatus`
   - `repeated_phrases: list[RepeatedPhraseItem]`
   - `mannerism_hits: list[MannerismHitItem]`
   - `sentence_openers: list[SentenceOpenerItem]`
   - `corrective_hints: list[CorrectiveHintItem]`

### 3.2 REST Endpoint (`backend/app/routers/campaign_routes/prose_diagnostics_routes.py`)
- Route: `GET /api/campaigns/{campaign_id}/prose-diagnostics` (`response_model=ProseDiagnosticsResponse`)
- Query parameters:
  - `window: int = Query(default=20, ge=5, le=50)`
  - `leaf_turn_id: str | None = Query(default=None)`
- Security & scoping:
  - Requires `current_user: UserProfile = Depends(get_current_user)`.
  - Loads campaign bundle via `_resolve_facade_attr("get_repo", get_repo)().get_campaign_state_bundle(campaign_id, owner_id=current_user.id)` (`KeyError` returns HTTP `404` on missing or foreign-owned campaign; `RuntimeError` when a campaign has no root/active leaf turn returns a clean `insufficient_data` `ProseDiagnosticsResponse` rather than HTTP `500`).
  - If `leaf_turn_id` is provided and not present in `bundle.all_turn_nodes`, returns HTTP `404` (`Turn not found in campaign.`).

---

## 4. Clean-Room Analyzer Specification (`backend/app/services/prose_diagnostics.py`)

### 4.1 Branch Window Selection & Normalization
1. **Branch Resolution & Turn Filtering:**
   - When `leaf_turn_id` is omitted, start from `bundle.active_branch_turns`.
   - When `leaf_turn_id` is provided, walk ancestors via `parent_turn_id` in `{t.id: t for t in bundle.all_turn_nodes}` with a visited-ID guard (preventing cycles) and reverse into chronological order.
   - Exclude the opening author seed turn (`t.depth_index == 0`) and keep only generated turns where `t.depth_index > 0 and t.raw_prose.strip()`, then take the last `window` turns (`[-window:]`). Never analyze `t.user_message`.
   - If `< 3` eligible generated prose turns exist, return `overall_status = "insufficient_data"` with empty finding lists and accurate counts.
2. **Linear Text Preprocessing (ReDoS-Safe):**
   - Normalize curly double/single quotes (`“”` -> `"`, `‘’` -> `'`), collapse Markdown bold/italic markers (`*`, `_`) and whitespace via linear scans/single character-class regexes (zero nested quantifiers).
   - Cap analyzed prose per turn at `20_000` characters before tokenization to guarantee bounded linear latency even on unusually huge turns.
   - Split narrative sentences linearly at terminal punctuation (`.`, `!`, `?`, `...`) while skipping common English abbreviations (`mr.`, `mrs.`, `ms.`, `dr.`, `prof.`, `sr.`, `jr.`, `st.`, `vs.`, `etc.`, `e.g.`, `i.e.`) and decimal numbers.
3. **Campaign Proper-Noun Stopset & Speaker Map:**
   - Collect normalized tokens (`>= 2` chars) from every character's `name` in `bundle.character_records.values()`, any historical display names in `turn.cognition_character_names`, every location's `name` in `bundle.visible_locations`, and `bundle.campaign.persona_snapshot.name` (when present), plus possessive `'s` forms. Any n-gram whose non-stopword tokens fall wholly inside the proper-noun stopset is excluded from `repeated_phrases`.

### 4.2 Diagnostic Signals & Calibration
1. **Signal 1 — Repeated N-Grams (`repeated_phrases`, max `10` items):**
   - Extract sentence-bounded `2`-grams, `3`-grams, and `4`-grams of alphanumeric/apostrophe word tokens.
   - Reject n-grams that consist solely of English function stopwords/pronouns or campaign proper-noun tokens, or where edge tokens are trivial connective stopwords for `3`/`4`-grams unless meaningful (2-grams require **both** tokens non-stopword/non-proper-noun).
   - Thresholds:
     - `3`/`4`-grams: `turn_count >= 2` and `count >= 3`
     - `2`-grams: `turn_count >= 3` or (`turn_count >= 2` and `count >= 4`)
   - Deduplicate shorter n-grams that are contiguous token substrings of a kept longer n-gram whenever `shorter.count <= longer.count * 1.25` (i.e., `>= 80%` subsumed by the longer phrase).
   - Severity: `"high"` if `turn_count >= 4` or `count >= 6`, `"medium"` if `turn_count >= 3` or `count >= 4`, else `"low"`.
2. **Signal 2 — Roleplay Mannerism & Body-Tic Families (`mannerism_hits`, max `8` items):**
   - Clean-room curated lexicon of ~12 common AI roleplay tic families, each defined as exact normalized **word-token sequence** tuples matched linearly over each sentence's token slice (O(N), zero regex backtracking, zero partial-word substring false positives like `"low murmur"` matching `"below murmur"`):
     - `breath_exhale` (*let out a breath*, *released a breath*, *breath he didn't know*, *breath hitched*)
     - `gaze_eyes` (*eyes widened*, *eyes narrowed*, *gaze lingered*, *gaze flickered*, *held their gaze*, *met his/her/their gaze*)
     - `jaw_tension` (*jaw tightened*, *clenched jaw*, *knuckles whitened*, *shoulders tensed*, *fists clenched*)
     - `voice_hush` (*voice barely above a whisper*, *barely a whisper*, *low murmur*, *murmured softly*, *dropped to a whisper*)
     - `beat_silence` (*silence stretched*, *heavy silence*, *beat of silence*, *for a long moment*, *for a fraction of a second*)
     - `shiver_spine` (*shiver ran down*, *chill ran down*, *cold knot*, *stomach dropped*)
     - `half_smile` (*quirk of lips*, *ghost of a smile*, *faint smile*, *smirk tugged*, *corner of lips*)
     - `electricity_air` (*air crackled*, *tension hung*, *palpable tension*, *charged silence*)
     - `nod_slow` (*slow nod*, *gave a curt nod*, *offered a small nod*)
     - `voice_rough` (*voice rough*, *throat tight*, *swallowed hard*, *tongue clicked*)
   - Flag a family only when `turn_count >= 2` and `count >= 2`, OR `count >= 3`.
   - Resolve `speaker_names` from `turn.actor_id` (`"Narrator"` when `__narrator__`, otherwise `bundle.character_records[actor_id].name`, falling back to `turn.cognition_character_names` or `"Character"`).
   - Severity: `"high"` if `turn_count >= 4` or `count >= 5`, `"medium"` if `turn_count >= 3` or `count >= 3`, else `"low"`.
3. **Signal 3 — Narrative Sentence Openers (`sentence_openers`, max `8` items):**
   - Inspect only non-dialogue narrative sentences (skip sentences whose trimmed text begins with `"` or `'`).
   - Take the first 2 normalized words (must contain at least 2 word tokens).
   - Flag opener when `turn_count >= 2` AND ((`count >= 3` and `share_pct >= 8.0`) OR `count >= 5`).
   - Severity: `"high"` if `share_pct >= 18.0` or `count >= 7`, `"medium"` if `share_pct >= 12.0` or `count >= 5`, else `"low"`.
4. **Signal 4 — Lexical Diversity (`lexical_diversity_mattr`) & Overall Status:**
   - Compute 50-word window Moving-Average Type-Token Ratio (`MATTR`) across concatenated window tokens (falling back to unique/total if `< 50` tokens).
   - `overall_status`:
     - `"insufficient_data"` if `analyzed_turn_count < 3`
     - `"elevated"` if `>= 2` `"high"` findings OR `total_findings >= 5`
     - `"mild"` if `>= 1` finding OR (`total_words >= 120` and `lexical_diversity_mattr < 0.56`)
     - `"clean"` otherwise
5. **Corrective Hints (`corrective_hints` & Per-Finding `hint_text`, max `6` summary items):**
   - Deterministically stamp `hint_text` (`<= 160` chars) on every `RepeatedPhraseItem`, `MannerismHitItem`, and `SentenceOpenerItem`, and promote top findings (high/medium first across mannerisms, repeated phrases, openers, and low MATTR) into short, constructive, positive `@narrator:` guidance items in `corrective_hints`:
     - Phrase hint: `"Vary imagery instead of reusing '<phrase>' (seen Nx); ground reactions in fresh sensory or physical details."`
     - Mannerism hint: `"Vary emotional beats rather than repeating <family_label> cues; convey attitude through dialogue subtext, posture, or action."`
     - Opener hint: `"Vary sentence openings instead of starting lines with '<opener>'; mix dialogue, action, and environment leads."`
     - Low-MATTR hint: `"Use crisper, more specific verbs and concrete details rather than recycling generic descriptors."`

---

## 5. Frontend UX & Ephemeral `@narrator:` Integration

### 5.1 Composer Guidance Helpers (`frontend/src/utils/mentions.ts`)
- Export `hasNarratorGuidanceHint(rawText: string, hintText: string): boolean` using `extractClientNarratorGuidance` (case-insensitive normalized line comparison so clicking an already-added hint is idempotent).
- Export `appendNarratorGuidanceHint(rawText: string, hintText: string): { nextText: string; status: "added" | "duplicate" | "limit_reached" }`:
  - Checks if adding `@narrator: <hint>` would push `extractClientNarratorGuidance(candidate).proseGuidance.length > PROSE_GUIDANCE_MAX_CHARS` (`1000`); if so, returns `{ nextText: rawText, status: "limit_reached" }` without truncating or corrupting user text.
  - Preserves existing action text, `@Character:` whispers, active `/` commands, and prior `@narrator:` lines cleanly on their own line (`rawText + "\n@narrator: " + hint` or `@narrator: ` directly when empty).
  - Never submits the turn automatically.

### 5.2 `ContextHealthProseTab` & `ContextHealthModal` (`frontend/src/components/chat/`)
- Add `"prose_variety"` to `ContextHealthTab` (`Telemetry` | `Scene & Recall` | `Episodic Memory` | `Lore Index` | `Prose Variety` *(gated on `showProseVarietyTab = Boolean(bundle)`)* | conditional `Routing`), resetting `activeTab` to `"telemetry"` if `activeTab === "prose_variety" && !showProseVarietyTab` so `bundle={null}` callers remain unchanged.
- Derive `campaignId = bundle?.campaign.id ?? null` and `leafTurnId = inspectedTurn?.id ?? bundle?.campaign.active_leaf_turn_id ?? null` directly inside `ContextHealthModal` rather than passing a redundant `campaignId` prop.
- Extract the entire tab body into `ContextHealthProseTab.tsx` (and pure status/formatting helpers into `proseDiagnosticsHelpers.ts`) so `ContextHealthModal.tsx` stays well within `<= 1,049` LOC (`scripts/check_code_budgets.py`).
- Place dedicated styles in `frontend/src/styles/04d-prose-diagnostics.css` (imported right after `04c-whispers-telemetry-and-routing.css` in `frontend/src/styles.css`, keeping `15-responsive.css` last).
- Guard async `campaignsApi.getProseDiagnostics` requests in `ContextHealthProseTab` with a cancelled flag / monotonic request sequence keyed on `(campaignId, leafTurnId, window, refreshSeq)` so rapid window or turn switches never render stale responses; support optional `initialDiagnostics` / `initialDiagnosticsError` props for deterministic SSR testing.
- Inside `ContextHealthProseTab`:
  - Header controls: lookback window pills (`10` / `20` / `35` turns), manual **Refresh** button, **`Actor Samplers`** button (`onOpenSettings` when provided), and `<MechanicsHelpButton topicId="directing-prose-diagnostics" />`.
  - Summary banner: `Clean` / `Mild Repetition` / `Elevated Repetition` / `Need 3+ Generated Turns` badge, `analyzed_turn_count` turns, `total_words` words, `lexical_diversity_mattr` score.
  - Corrective Hints quick-apply section: **`Add Top Hints to @narrator:`** bulk button (applying hints sequentially via `appendNarratorGuidanceHint`, supporting partial fits and reporting inline when the `1000`-char limit is reached), per-hint cards with `+ @narrator:` / `✓ Added` toggle, inline warning if `PROSE_GUIDANCE_MAX_CHARS` (`1000`) limit is reached, and **`Return to Composer`** button (closes modal and focuses `textareaRef`).
  - Three structured signal sections (`Mannerisms & Body Tics`, `Repeated Phrases`, `Sentence Openers`), each showing frequency badge (`Nx across M turns`), turn depths, speaker names (for mannerisms) or bounded snippet (for phrases), and direct per-finding `+ @narrator:` / `✓ Added` button bound to each item's `hint_text`.
- Pass `composerInputText={inputText}`, `onInsertNarratorHint`, and `onFocusComposer` cleanly into `ContextHealthModal` from `ChatStage.tsx`.

### 5.3 In-App Game Mechanics Codex Sync
- Add `MechanicsTopicId`: `"directing-prose-diagnostics"` under `"directing"` in `frontend/src/types/mechanics.ts` and `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (keeping `MECHANICS_SUBCATEGORIES` at 7; articles `26` -> `27`).
- Regenerate `backend/app/reference/game_mechanics_catalog.json` via `npm --prefix frontend run mechanics:export`.

---

## 6. Acceptance Criteria

1. `GET /api/campaigns/{campaign_id}/prose-diagnostics?window=20&leaf_turn_id=...` enforces user ownership (`404` on foreign/missing campaign or unknown `leaf_turn_id`, `insufficient_data` if no active root turn), performs zero LLM calls and zero DB mutations, and walks strictly along the requested branch (`leaf_turn_id` ancestor chain or `active_branch_turns`).
2. Author seed Turn `#0` (`depth_index == 0`) and player `user_message` text are excluded from analysis; campaigns with `< 3` non-empty generated turns (`depth_index > 0`) return `overall_status = "insufficient_data"` with empty finding lists and accurate turn/word counts.
3. Campaigns containing recurring clichés (*"let out a breath"*, *"eyes widened"*, etc.), repeated 2/3/4-grams, or repetitive narrative sentence openers report accurate counts, distinct `turn_depths`, speaker names, subsumption-deduplicated n-grams, and MATTR score—while never flagging character names, location names, persona names, stopwords, or quoted dialogue starters as slop.
4. Well-varied prose returns `overall_status = "clean"` with zero false-positive findings.
5. Clicking `+ @narrator:` or `Add Top Hints` in `ContextHealthModal` → `Prose Variety` inserts valid `@narrator:` lines into the composer draft idempotently without disturbing slash commands or `@Character:` whispers, enforces the `1000`-char `PROSE_GUIDANCE_MAX_CHARS` limit cleanly, and never auto-sends.
6. All backend checks (`ruff`, `tach check`, `pytest`), frontend checks (clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check` pass.
