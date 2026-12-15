---
feature: cognition-epistemic-isolation
target_version: 0.137.1
document_type: frd
status: completed
last_updated: 2026-12-16
---

# Feature Requirements Document (FRD)
## Phase 3 Cognition Epistemic Isolation & Structured Validation Hardening

**Status:** Completed (`0.137.1`)

---

## 1. Problem Statement & Evidence (`camp_f77d73f8ff`, Turn 97 / `turn_f438b3f58c`)

Investigation of campaign `camp_f77d73f8ff` turn 97 (`turn_f438b3f58c`), surrounding turns (depths 80–97), and a codebase-wide Phase 3 audit surfaced six interconnected bugs:

1. **Dice-Roll Leak in Sequential Phase 3 (`PriorCognitionCue`):**
   - `build_prior_cognition_cue_from_result` (`backend/app/engine/cognition/prompt_sections.py:191-231`) copies `c_roll.outcome_tier` into `PriorCognitionCue.roll_outcome_tier` and copies `cog.plan` bullet 2 into `PriorCognitionCue.observable_consequence_hint`.
   - `runner.py:245-259` injects `[Roll: Critical Success]` and `Fallout: '...'` directly into later co-present characters' LLM cognition prompts under `Observable Co-Present Character Actions & Postures this turn:`.
   - `heuristic_character_cognition` (`backend/app/engine/cognition/heuristics.py:201-205`) appends `f"- Clocked {c.character_name}'s reaction{conseq_str}."`, producing the exact leaked recall observed on Zoe Ashworth at turn 97: `"- Clocked Lilly Shepherd's reaction after Critical Success."`.
2. **Incomplete Whisper Masking in `PriorCognitionCue`:**
   - `has_secret_whisper` in `build_prior_cognition_cue_from_result` checks only `char_w.sensory_parts`, missing `char_w.speech_parts` even though `runner.py` and `filter_user_message_for_character` isolate all local `@Name:` whispers from co-present bystanders.
   - Even when `has_secret_whisper` is `True`, `observable_action_hint` (`cog.plan` bullet 1) is NOT masked. On turn 97, Lilly fell back to heuristic cognition, whose `plan[0]` quoted `char_roll.action_description` mentioning the private sensory whisper (*"being privately asked how she feels after five glasses of wine"*), leaking the whisper's content into Zoe's prompt via `Action: '...'`.
3. **Raw `user_message` Whisper Scanning in Heuristic Cognition (`heuristics.py`):**
   - `heuristic_character_cognition` (`backend/app/engine/cognition/heuristics.py:213-215`) scans raw `user_message` (which includes other characters' `@Name:` whispers) for lethal danger keywords (`gun|shoot|kill|...`), and `_compute_heuristic_travel_intent` (`heuristics.py:118-149`) scans raw `user_message` for `alone`/`follow`/`stay here` cues even though `public_message` and `char_whisper` are already passed in.
4. **Unscoped `pre_turn.subtext_interpretation` in Phase 3:**
   - `runner.py:477` injects turn-wide `pre_turn.subtext_interpretation` verbatim into every locally present character's Phase 3 prompt (`Turn Context:`).
   - On turn 97, Phase 1's `subtext_interpretation` summarized the whispered wine aside (`"while the whispered aside probes how she's feeling after drinking five glasses of wine..."`) and exposed it verbatim to Zoe.
5. **Phase 3 `CognitionBlock` Validation Failures:**
   - Across depths 80–97 of `camp_f77d73f8ff` (using `z-ai/glm-5.3-flash` via OpenRouter), 17/17 non-skipped Phase 3 calls failed Call 1 (forcing retries) and 13/17 failed Call 2 and silently fell back to `heuristic_character_cognition()`.
   - Root causes:
     - (a) `openai_compat.py:331-332` sends `response_format: {"type": "json_object"}` rather than `json_schema`, so models rely heavily on the system prompt and schema retry message.
     - (b) `DEFAULT_CHARACTER_COGNITION_SYSTEM` (`backend/app/prompts/defaults.py:160-203`) asks for "bullet points" without clarifying JSON string format, lists short affective names (`tone`/`intensity`/`agency`/`threat`/`coping`) instead of the flat schema keys (`feeling_tone`, `feeling_intensity`, `feeling_agency`, `scene_threat`, `scene_coping`), and omits `skipped` even though `build_undirected_cognition_schema` and `build_directed_cognition_schema` mark `skipped` as `required`.
     - (c) `CognitionBlock` (`backend/app/schemas/character/runtime.py`) lacks defensive pre-validators to coerce `list[str]` (or dict-item lists) for `recall`/`plan`, short affective alias keys, nested `feeling` objects, outer wrapper dicts (`{"cognition": ...}`), or `None` values.
6. **Silent `used_fallback=False` on Phase 3 SSE Events (`runner.py` & `remote_comms.py`):**
   - `run_character_cognition_agent` catches `Exception` internally (`runner.py:636`) and returns `heuristic_character_cognition(...)` without signaling the caller, so `run_phase3_multi_cognition` (`runner.py:781, 925`) always emits `used_fallback=False` on SSE even when fallback ran.
   - `run_remote_character_cognition_agent` (`backend/app/engine/cognition/remote_comms.py:416-429`) and `execute_remote_cognition_entry` (`remote_comms.py:493`) have the exact same silent `used_fallback=False` bug (whereas `threshold.py:410-469` already tracks `used_fallback` accurately).

---

## 2. Scope & Explicit Non-Goals

- **In Scope:**
  - Removing meta dice-roll tiers and secondary fallout from `PriorCognitionCue` and its LLM/heuristic consumers.
  - Enforcing full local whisper masking (`sensory_parts` OR `speech_parts`) on `PriorCognitionCue` (including `observable_action_hint`) and scoping heuristic lethal-danger / travel-intent detection strictly to the character's visible message (`public_message` + own `char_whisper`).
  - Suppressing `pre_turn.subtext_interpretation` in Phase 3 local character prompts whenever the turn contains whispers directed at any other character.
  - Adding defensive `@model_validator(mode="before")` normalization on `CognitionBlock`, removing `skipped` from structured JSON schemas, and aligning `DEFAULT_CHARACTER_COGNITION_SYSTEM` with flat JSON keys while preserving all existing prompt-contract test assertions.
  - Propagating accurate `used_fallback` status from both `run_character_cognition_agent` and `run_remote_character_cognition_agent` to `Phase3ProgressEvent`.
  - Unit and integration tests covering all leaks, masking, validation coercions, schema changes, and fallback propagation.
- **Explicit Non-Goals:**
  - **No SQLite schema migration:** `CognitionBlock.recall` and `CognitionBlock.plan` remain `str` on storage and wire for 100% backward compatibility with persisted `turn_nodes`.
  - **No `openai_compat.py` `response_format` changes:** Retain `{"type": "json_object"}` across OpenRouter/OpenAI-compatible providers.
  - **No changes to Phase 4 or Phase 5 roll visibility:** Phase 4 prose intentionally receives all present characters' rolls for the omniscient narrator (`prompt_blocks.py:514-541`), and Phase 5 character agents already scope rolls strictly per character via `resolve_roll_for_character` (`inventory.py:499-508`).
  - **No frontend UI changes.**

---

## 3. Detailed Functional & Technical Requirements

### 3.1 Remove Dice Roll Metadata from `PriorCognitionCue`
- Remove `roll_outcome_tier` and `observable_consequence_hint` fields from `PriorCognitionCue` (`backend/app/engine/cognition/heuristics.py`).
- Inside `build_prior_cognition_cue_from_result` (`backend/app/engine/cognition/prompt_sections.py`), continue reading `c_roll = pre_turn.character_rolls.get(char.id)` and passing `roll_outcome=c_tier` into `compute_provisional_cognition_preview(...)` so composure-filtered `outward_demeanor` still reflects visible poise or cracking diegetically without exposing raw roll tiers or `plan[1]` fallout to co-present characters.
- Move prior-cue prompt formatting into a helper `render_prior_cues_section(prior_cues)` in `prompt_sections.py` that omits `[Roll: ...]` and `Fallout: '...'`.
- Update `heuristic_character_cognition` (`heuristics.py:201-205`) to emit `f"- Clocked {c.character_name}'s reaction."` with no roll outcome suffix.

### 3.2 Full Whisper Masking on `PriorCognitionCue` & Heuristic Whisper Scoping
- In `build_prior_cognition_cue_from_result`, compute `has_private_whisper = bool(char_w and (char_w.sensory_parts or char_w.speech_parts))` so both sensory and spoken local `@Name:` whispers are isolated from co-present bystanders (matching `runner.py` and `filter_user_message_for_character`).
- When `has_private_whisper` is `True`, mask:
  - `feeling_summary = "Alert, assessing scene"`
  - `want_summary = "Respond to immediate developments"`
  - `observable_action_hint = "Reacting quietly to the moment"` (never `cog.plan[0]`).
- Preserve `travel_intent` on `PriorCognitionCue` so party departure coordination (`excuse_self` -> `stay_behind`) continues working normally.
- In `backend/app/engine/cognition/heuristics.py`, add a module-level helper `_resolve_visible_message(user_message, public_message, char_whisper) -> str` returning `public_message` (when not `None`, else `user_message`) joined with `char_whisper.raw_lines` (when present). Route both `is_lethal_danger` (`heuristic_character_cognition`) and `_compute_heuristic_travel_intent` through that scoped text so heuristic fallback never reacts to another character's `@Name:` whisper.

### 3.3 Whisper-Aware `subtext_interpretation` Scoping in Phase 3
- Add `has_other_character_whispers(decomp: DecomposedUserMessage | None, character_id: str) -> bool` in `backend/app/engine/cognition/prompt_sections.py`. Note that `decomp.remote_whispers` is a subset of `decomp.whispers` in `decompose_user_message` (`mentions.py:332-345`), while hand-constructed fixtures may populate either list; return `True` when any whisper in `(*decomp.whispers, *decomp.remote_whispers)` has `w.character_id != character_id` and non-empty `(w.sensory_parts or w.speech_parts)`.
- Add `suppress_subtext: bool = False` to `run_character_cognition_agent` (`backend/app/engine/cognition/runner.py`).
- In `run_phase3_multi_cognition` (both `parallel` and `sequential` dispatch modes), pass `suppress_subtext=has_other_character_whispers(decomp, char.id)`.
- When `suppress_subtext` is `True`, omit `- Subtext Interpretation: ...` from `Turn Context:` in `run_character_cognition_agent`; keep it when `False` and keep Phase 4's `<subtext_cue>` unchanged.

### 3.4 Defensive `CognitionBlock` Validators, Schema & Default Prompt Alignment
- **`CognitionBlock` (`backend/app/schemas/character/runtime.py`):** Add a `@model_validator(mode="before")` `_normalize_raw_cognition_payload` (active when input is a `Mapping`) that:
  1. Unwraps single-key outer wrappers (`{"cognition": {...}}` or `{"cognition_block": {...}}`, case-insensitive) when the inner value is a `Mapping` containing at least one `CognitionBlock` or short affective key.
  2. Unwraps nested `feeling` objects (`Mapping`): extracts text from `text`, `summary`, `description`, or `feeling` into `feeling`, and promotes nested affective enum keys (`feeling_tone`/`tone`, `feeling_intensity`/`intensity`, `feeling_agency`/`agency`, `scene_threat`/`threat`, `scene_coping`/`coping`) when missing or blank on the top-level dict.
  3. Maps short affective alias keys (`tone` -> `feeling_tone`, `intensity` -> `feeling_intensity`, `agency` -> `feeling_agency`, `threat` -> `scene_threat`, `coping` -> `scene_coping`) when the canonical key is absent or blank (`None` or whitespace-only string), while never injecting default categorical keys when neither canonical nor alias keys were supplied (preserving legacy `valence`/`arousal`-only inputs).
  4. Coerces `list`/`tuple` values for `recall` and `plan` (including dict items like `{"step": "..."}` by extracting non-empty string fields) into a single newline-joined bullet string (`"- ..."`, stripping redundant leading bullet markers before normalizing) and coerces `None` to `""`.
  5. Coerces `list`/`tuple`/`None` values for `feeling` and `want` into clean `str` values (`None` -> `""`).
  6. Coerces `None` or string booleans (`"true"`, `"false"`, `"1"`, `"0"`, `"yes"`, `"no"`) for `skipped` cleanly to `bool` (default `False`).
- **Structured JSON Schemas (`backend/app/engine/choices.py`):**
  - Remove `"skipped"` from both `properties` and `required` in `build_directed_cognition_schema` and `build_undirected_cognition_schema`. Verified in codebase: `cognition/remote_comms.py:379` and `cognition/threshold.py:80` both delegate directly to `build_undirected_cognition_schema`, so this covers all three Phase 3 channels (`local`, `remote_comms`, `threshold`). `post_process_cognition_block` already enforces `cog.skipped = False` on every structured Phase 3 response.
- **Default Prompt Alignment (`backend/app/prompts/defaults.py`):**
  - Update `DEFAULT_CHARACTER_COGNITION_SYSTEM` to specify the exact flat JSON keys (`recall`, `feeling`, `feeling_tone`, `feeling_intensity`, `feeling_agency`, `scene_threat`, `scene_coping`, `want`, `plan`), specify single newline-separated bullet strings for `recall` and `plan`, list the exact allowed enum values for each categorical affective key, and remove outdated `"(or <cognition> XML block if streaming)"` wording.
  - **Mandatory Test-Contract Preservation:** Retain exact substrings asserted by `test_phase3_multi_cognition_and_phase4_prose.py:754-758` and `test_prompts_and_presets.py:280-299`: `"=== 4-STEP COGNITIVE PROTOCOL ==="`, `"Up to 2-3 concise bullet points"`, `"strictly under 12 words per bullet point"`, `"never pad with filler"`, `"=== PHYSICAL ACTION & OBJECT INTERACTION HIERARCHY ==="`, `"1. Equipped & In-Hand"`, `"2. Carried Inventory"`, `"3. Scene Props & Fixtures"`, `"4. Terminal Fallback"`, and `"Never manifest or invent unlisted mechanical items"`.

### 3.5 Accurate `used_fallback` Propagation on Phase 3 SSE Events
- Propagate fallback status accurately from `run_character_cognition_agent` (`runner.py`) AND `run_remote_character_cognition_agent` (`remote_comms.py`) via an optional keyword parameter `_fallback_out: list[bool] | None = None` while keeping both functions' return types strictly `CognitionBlock`.
- Ensure `Phase3ProgressEvent(event="phase3_agent_complete", used_fallback=used_fallback, ...)` reports `True` across sequential, parallel, and `remote_comms` execution whenever the agent falls back to heuristics (matching `threshold.py`, which already tracks `used_fallback`).

---

## 4. Acceptance Criteria

- **AC-1 (No Dice Roll Leakage in Sequential Phase 3):** On a sequential Phase 3 turn where character A rolls `Critical Success` (or any roll tier), character B's LLM prompt contains no `[Roll: ...]` or `Fallout: '...'` cue, and character B's heuristic `recall` emits `"- Clocked <Name>'s reaction."` without `"after Critical Success"`. Character A's `CognitionBlock.roll_outcome_tier` and composure-filtered `outward_demeanor` still reflect A's roll.
- **AC-2 (Full Local Whisper Isolation):** When the player sends `@A: ...` (either `sensory_parts` or `speech_parts`, or both), co-present character B's `PriorCognitionCue` masks `feeling_summary`, `want_summary`, and `observable_action_hint`, and B's heuristic `is_lethal_danger` / `travel_intent` inspects only `public_message` (+ B's own whisper), never A's private whisper text.
- **AC-3 (Whisper-Scoped `subtext_interpretation`):** `pre_turn.subtext_interpretation` is omitted from a local character's Phase 3 prompt whenever any non-empty local or remote whisper targets another character, and retained when no other character has whispers (and always retained in Phase 4).
- **AC-4 (`CognitionBlock` Defensive Validation):** `CognitionBlock.model_validate` accepts: (a) `list[str]` and dict-item lists for `recall`/`plan`, (b) short keys (`tone`/`intensity`/`agency`/`threat`/`coping`) including when canonical keys are blank `""`, (c) nested `feeling` dicts, (d) outer `{"cognition": {...}}` wrappers, and (e) omitted/`None`/string `skipped`, while preserving legacy `valence`/`arousal`-only float fallback behavior.
- **AC-5 (Schema `"skipped"` Removal):** `"skipped"` is absent from `properties` and `required` in `build_undirected_cognition_schema`, `build_directed_cognition_schema`, and `build_threshold_cognition_schema`.
- **AC-6 (Default Prompt Alignment & Contract Stability):** `DEFAULT_CHARACTER_COGNITION_SYSTEM` documents exact flat JSON keys and newline-bullet string expectations while passing existing schema/prompt contract tests (`test_cognition_block_schema_and_prompt_relevance_constraints`, `test_character_cognition_prompt_affordance_hierarchy`).
- **AC-7 (Accurate `used_fallback` Telemetry):** `phase3_agent_complete` emits `used_fallback=True` whenever `run_character_cognition_agent` (sequential or parallel) or `run_remote_character_cognition_agent` catches an internal exception and returns a heuristic fallback.
- **AC-8 (Repository CI Verification):** `ruff check app tests`, `pyright --pythonpath .venv/bin/python`, `tach check`, `pytest tests`, `scripts/check_code_budgets.py --check`, and `scripts/generate_arch_docs.py --check` all pass inside `.worktrees/cognition-epistemic-isolation`.
