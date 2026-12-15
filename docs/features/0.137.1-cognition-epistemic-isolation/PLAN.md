---
feature: cognition-epistemic-isolation
target_version: 0.137.1
document_type: plan
status: completed
last_updated: 2026-12-16
---

# Implementation Plan — Phase 3 Cognition Epistemic Isolation & Structured Validation Hardening

---

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/cognition-epistemic-isolation` (`fix/cognition-epistemic-isolation`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Atomic `PriorCognitionCue` Roll Removal, Full Whisper Masking & Heuristic Scoping
*(Apply across `heuristics.py`, `prompt_sections.py`, and `runner.py` as one atomic cutover so intermediate states never hit missing dataclass attributes. Extracting `render_prior_cues_section` frees ~14 lines in `run_character_cognition_agent` before Stage 2 adds parameters, keeping `runner.py <= 1043`, `run_character_cognition_agent <= 555`, and `heuristic_character_cognition <= 224`.)*

- [x] **Update `PriorCognitionCue` & Heuristic Whisper Isolation (`backend/app/engine/cognition/heuristics.py`):**
  - Remove `roll_outcome_tier` and `observable_consequence_hint` from `PriorCognitionCue` (`heuristics.py:50-60`), keeping class name, remaining fields, and re-exports in `cognition/__init__.py` and `phase3_cognition.py` intact.
  - Update `heuristic_character_cognition` (`heuristics.py:201-205`) to emit `f"- Clocked {c.character_name}'s reaction."` without appending any roll outcome tier.
  - Add module-level helper `_resolve_visible_message(user_message, public_message, char_whisper) -> str` returning `public_message` (when not `None`, else `user_message`) joined with `char_whisper.raw_lines` (when present); route both `is_lethal_danger` (`heuristics.py:213-215`) and `_compute_heuristic_travel_intent` (`heuristics.py:118-149`) through this scoped text so heuristic fallback never reacts to another character's `@Name:` whisper (keeping `heuristic_character_cognition <= 224` LOC).
- [x] **Full Whisper Masking & Cue Rendering (`backend/app/engine/cognition/prompt_sections.py`):**
  - In `build_prior_cognition_cue_from_result` (`prompt_sections.py:191-231`):
    - Keep reading `c_roll = pre_turn.character_rolls.get(char.id)` and passing `roll_outcome=c_tier` into `compute_provisional_cognition_preview(...)` so composure-filtered `outward_demeanor` still reflects poise/cracking diegetically.
    - Stop populating `roll_outcome_tier` and `observable_consequence_hint`.
    - Compute `has_private_whisper = bool(char_w and (char_w.sensory_parts or char_w.speech_parts))`; when `True`, mask `feeling_summary="Alert, assessing scene"`, `want_summary="Respond to immediate developments"`, AND `observable_action_hint="Reacting quietly to the moment"` while keeping `travel_intent` intact.
  - Add `render_prior_cues_section(prior_cues: Sequence[PriorCognitionCue] | None) -> str` emitting `Observable Co-Present Character Actions & Postures this turn:` without `[Roll: ...]` or `Fallout: '...'`.
- [x] **Wire `render_prior_cues_section` into `runner.py` (`backend/app/engine/cognition/runner.py`):**
  - Replace the inline 15-line `prior_cues_section` block (`runner.py:245-259`) with `prior_cues_section = render_prior_cues_section(prior_cues)` imported from `app.engine.cognition.prompt_sections`.

---

## Stage 2: Whisper-Aware `subtext_interpretation` Scoping & `used_fallback` Propagation
- [x] **Whisper-Scoped `subtext_interpretation` (`backend/app/engine/cognition/prompt_sections.py`, `runner.py`):**
  - Add `has_other_character_whispers(decomp: DecomposedUserMessage | None, character_id: str) -> bool` in `prompt_sections.py`, returning `True` when any whisper in `(*decomp.whispers, *decomp.remote_whispers)` has `w.character_id != character_id` and non-empty `(w.sensory_parts or w.speech_parts)`.
  - Add `suppress_subtext: bool = False` to `run_character_cognition_agent` (`runner.py`) to omit `- Subtext Interpretation: ...` from `Turn Context:` when `True` (keeping it when `False` and unchanged in Phase 4).
  - Pass `suppress_subtext=has_other_character_whispers(decomp, char.id)` from `run_phase3_multi_cognition` in both `parallel` and `sequential` dispatch modes.
- [x] **Accurate `used_fallback` SSE Propagation (`backend/app/engine/cognition/runner.py`, `remote_comms.py`):**
  - Add optional `_fallback_out: list[bool] | None = None` to `run_character_cognition_agent` (`runner.py`) and `run_remote_character_cognition_agent` (`remote_comms.py:317-429`), keeping both return types strictly `CognitionBlock` and preserving all monkeypatch seams.
  - Populate `_fallback_out` (`False` on LLM success, `True` on heuristic fallback) inside both functions, and read it in `run_phase3_multi_cognition` (parallel + sequential loops) and `execute_remote_cognition_entry` (`remote_comms.py:465-498`) so `Phase3ProgressEvent(event="phase3_agent_complete", used_fallback=...)` is accurate across all Phase 3 channels (keeping `run_character_cognition_agent <= 555` LOC and `run_phase3_multi_cognition <= 339` LOC).

---

## Stage 3: `CognitionBlock` Defensive Validators, Schema & Default Prompt Alignment
- [x] **Defensive `CognitionBlock` Pre-Validators (`backend/app/schemas/character/runtime.py`):**
  - Add `@model_validator(mode="before")` `_normalize_raw_cognition_payload` (active for `Mapping` inputs) to:
    1. unwrap single-key outer wrappers (`{"cognition": {...}}` / `{"cognition_block": {...}}`, case-insensitive) when the value is a `Mapping` containing a `CognitionBlock` or short affective key,
    2. unwrap nested `feeling` `Mapping`s (`text`/`summary`/`description`/`feeling` -> `feeling`, promoting nested affective enum keys when missing or blank on top level),
    3. map short affective alias keys (`tone`, `intensity`, `agency`, `threat`, `coping`) to `feeling_tone`, `feeling_intensity`, `feeling_agency`, `scene_threat`, `scene_coping` when the canonical key is missing or blank (`None` / whitespace), without injecting default categorical keys when neither canonical nor alias keys exist (preserving legacy `valence`/`arousal`-only inputs and `model_fields_set` semantics in `_sync_affective_cognition`),
    4. coerce `list`/`tuple` (including dict items like `{"step": "..."}`) and `None` for `recall`/`plan` into single newline-joined `"- ..."` bullet strings (or `""`),
    5. coerce `list`/`tuple`/`None` for `feeling`/`want` into clean strings,
    6. coerce `None`/string booleans for `skipped` cleanly to `bool` (default `False`).
- [x] **Remove `"skipped"` from Structured Phase 3 JSON Schemas (`backend/app/engine/choices.py`):**
  - Remove `"skipped"` from both `properties` and `required` in `build_directed_cognition_schema` (`choices.py:312-328`) and `build_undirected_cognition_schema` (`choices.py:351-377`). (Verified: `remote_comms.py:379` and `threshold.py:80` delegate to `build_undirected_cognition_schema` and neither references `"skipped"`.)
- [x] **Align `DEFAULT_CHARACTER_COGNITION_SYSTEM` (`backend/app/prompts/defaults.py`):**
  - Document the exact flat JSON keys (`recall`, `feeling`, `feeling_tone`, `feeling_intensity`, `feeling_agency`, `scene_threat`, `scene_coping`, `want`, `plan`), specify single newline-separated bullet strings for `recall`/`plan`, list exact enum values for each categorical affective field, and remove outdated `"(or <cognition> XML block if streaming)"` wording.
  - Preserve all exact substrings asserted by `test_phase3_multi_cognition_and_phase4_prose.py:754-758` and `test_prompts_and_presets.py:280-299` (`"=== 4-STEP COGNITIVE PROTOCOL ==="`, `"Up to 2-3 concise bullet points"`, `"strictly under 12 words per bullet point"`, `"never pad with filler"`, `"=== PHYSICAL ACTION & OBJECT INTERACTION HIERARCHY ==="`, `"1. Equipped & In-Hand"`, `"2. Carried Inventory"`, `"3. Scene Props & Fixtures"`, `"4. Terminal Fallback"`, `"Never manifest or invent unlisted mechanical items"`).

---

## Stage 4: Automated Tests, Verification Gate & Wiki Note
- [x] **Add Comprehensive Regression Tests (`backend/tests/test_cognition_epistemic_isolation.py`):**
  - `AC-1`: Sequential Phase 3 non-leakage — earlier character's `Critical Success` / `Critical Failure` roll never leaks `outcome_tier`, `[Roll: ...]`, `Fallout:`, or `"after Critical Success"` into later co-present characters' LLM prompts or heuristic `recall`, while preserving the rolling character's `CognitionBlock.roll_outcome_tier`, composure-filtered `outward_demeanor`, and `PriorCognitionCue` facade re-exports.
  - `AC-2`: Full whisper isolation — `@Lilly:` with `sensory_parts` OR `speech_parts` masks `PriorCognitionCue` (`feeling_summary`, `want_summary`, `observable_action_hint`), and heuristic `is_lethal_danger` + `_compute_heuristic_travel_intent` inspect only `public_message` (+ own `char_whisper`), never another character's whisper.
  - `AC-3`: Whisper-scoped `subtext_interpretation` — omitted from local Phase 3 prompt when whispers target any other character (local or remote), kept when no other character has whispers (and kept in Phase 4).
  - `AC-4`: `CognitionBlock` defensive validation — outer wrapper dict, `list[str]` + dict-item lists for `recall`/`plan`, short keys (`tone`/`intensity`/`agency`/`threat`/`coping`) including with blank canonical keys, nested `feeling` dict, omitted/`None`/string `skipped`, and legacy `valence`/`arousal`-only float fallback preservation.
  - `AC-5`: Schema `"skipped"` omission — absent from `properties` and `required` in `build_undirected_cognition_schema`, `build_directed_cognition_schema`, and `build_threshold_cognition_schema`.
  - `AC-6`: Default prompt alignment — `DEFAULT_CHARACTER_COGNITION_SYSTEM` documents exact flat keys while existing prompt tests pass unchanged.
  - `AC-7`: `used_fallback=True` SSE propagation — verified on `phase3_agent_complete` in sequential, parallel, AND `remote_comms` when the LLM call fails internally.
- [x] **Run Full Backend & Repo Gates (inside `.worktrees/cognition-epistemic-isolation`, `AC-8`):**
  - `cd .worktrees/cognition-epistemic-isolation/backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check && .venv/bin/pytest tests`
  - `.worktrees/cognition-epistemic-isolation/backend/.venv/bin/python .worktrees/cognition-epistemic-isolation/scripts/check_code_budgets.py --check`
  - `.worktrees/cognition-epistemic-isolation/backend/.venv/bin/python .worktrees/cognition-epistemic-isolation/scripts/generate_arch_docs.py --check`
- [x] **User-Facing Documentation Check (`../cybercantina-wiki`):**
  - This is an internal Phase 3 epistemic isolation bugfix and validation hardening with no new UI or user-facing controls; verified `../cybercantina-wiki/Playing-Directing-and-Mechanics.md` contains no conflicting statements (line 21 already states room privacy and whisper isolation, which this fix restores), so no wiki edits were required.
