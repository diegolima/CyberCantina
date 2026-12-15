---
feature: cognition-epistemic-isolation
target_version: 0.137.1
document_type: review
status: completed
last_updated: 2026-12-16
---

# Pre-Implementation Architectural Review
## Phase 3 Cognition Epistemic Isolation & Structured Validation Hardening

---

## Traps, Edge Cases & Planned Mitigations

### 1. Code-Size Budget Ratchets (`scripts/code_budget_baseline.json`)
- **Trap:** Exact measured LOC vs CI ratchets show **zero headroom** on two target functions:
  - `backend/app/engine/cognition/runner.py`: `1038 / 1043` LOC (5 lines headroom).
  - `runner.py::run_character_cognition_agent`: **`555 / 555` LOC (0 lines headroom)**.
  - `runner.py::run_phase3_multi_cognition`: **`332 / 339` LOC (7 lines headroom)**.
  - `backend/app/engine/cognition/heuristics.py::heuristic_character_cognition`: **`224 / 224` LOC (0 lines headroom)**.
  Adding inline helpers or multi-line fallback plumbing inside `run_character_cognition_agent`, `run_phase3_multi_cognition`, or `heuristic_character_cognition` will immediately break `scripts/check_code_budgets.py --check`.
- **Mitigation:**
  - Replace the 15-line inline `prior_cues_section` block (`runner.py:245-259`) with `prior_cues_section = render_prior_cues_section(prior_cues)` placed in `prompt_sections.py` (`231` LOC), freeing ~14 lines in `run_character_cognition_agent` before adding `suppress_subtext` and `_fallback_out`.
  - Keep `run_phase3_multi_cognition` strictly `<= 339` LOC by keeping `fb_flags: list[bool] = []` + `suppress_subtext=has_other_character_whispers(decomp, char.id)` compact (at most +2 lines net in each dispatch branch, or extract the per-entry dispatch helper if needed).
  - Place `_resolve_visible_message(...)` as a module-level helper in `heuristics.py` so `heuristic_character_cognition` stays at or below `223` LOC (below its 224 ratchet).
  - Verify via `backend/.venv/bin/python scripts/check_code_budgets.py --check`.

### 2. `CognitionBlock.roll_outcome_tier` vs `PriorCognitionCue.roll_outcome_tier`
- **Trap:** Both `PriorCognitionCue` and `CognitionBlock` have a `roll_outcome_tier` field. Removing `roll_outcome_tier` from `CognitionBlock` or omitting `roll_outcome` from `compute_provisional_cognition_preview` would break Zone 4 `<character_active_cognition roll_outcome="...">` attributes and SSE `roll_outcome_tier` telemetry for the rolling character itself (tested in `backend/tests/test_phase3_multi_cognition_and_phase4_prose.py:573-705`).
- **Mitigation:**
  - Remove `roll_outcome_tier` and `observable_consequence_hint` **only** from `PriorCognitionCue`.
  - Keep `CognitionBlock.roll_outcome_tier` untouched, and keep `build_prior_cognition_cue_from_result` passing `roll_outcome=c_tier` into `compute_provisional_cognition_preview(...)` so the rolling character's composure-filtered `outward_demeanor` continues to reflect physical/composure tells diegetically.

### 3. Existing Non-Whisper Sequential Mode Tests & Facade Re-Exports
- **Trap:**
  - `app.engine.cognition` (`cognition/__init__.py`) and `app.engine.phase3_cognition` re-export `PriorCognitionCue`.
  - `test_phase3_multi_cognition_and_phase4_prose.py:320-327` asserts that on non-whisper sequential turns, the second character receives `"Observable Co-Present Character Actions & Postures this turn:"`, `"Outwardly"`, and Kira's `want` while keeping Kira's private `feeling` and `recall` isolated.
  - `test_narrative_routines.py:572-618` constructs `PriorCognitionCue(..., travel_intent="excuse_self")` and asserts `"excusing themselves"` appears in the follower's prompt.
- **Mitigation:**
  - Preserve `PriorCognitionCue`'s class name, re-exports, and remaining fields (`character_id`, `character_name`, `feeling_summary`, `want_summary`, `observable_action_hint`, `travel_intent`).
  - Only strip `roll_outcome_tier` / `observable_consequence_hint` and enforce full whisper masking (`has_private_whisper`) when `char_w` has `sensory_parts` or `speech_parts`.

### 4. `CognitionBlock` `model_fields_set` & `_sync_affective_cognition` Interaction
- **Trap:**
  - `CognitionBlock._sync_affective_cognition` (`backend/app/schemas/character/runtime.py:220-288`) inspects `self.model_fields_set & {"feeling_tone", "feeling_intensity", "feeling_agency", "scene_threat", "scene_coping"}` vs `{"valence", "arousal"}` to decide whether to compute `valence`/`arousal`/`feeling_impulse` from categorical fields or vice versa. If a validator mutates the instance *after* validation instead of normalizing the raw dict *before* field validation, `model_fields_set` would miss mapped alias keys like `tone` -> `feeling_tone`. Conversely, if a legacy caller passes `{"valence": -0.65, "arousal": 0.82}` without categorical keys, `_normalize_raw_cognition_payload` must NOT inject default categorical keys.
  - Real LLM failures under `response_format={"type": "json_object"}` also include outer wrapper dicts (`{"cognition": {...}}`), nested `feeling` dicts (`{"feeling": {"text": "...", "tone": "warm"}}`), dict items inside `recall`/`plan` lists, and blank canonical strings (`"feeling_tone": ""` alongside `"tone": "warm"`).
- **Mitigation:**
  - Implement `_normalize_raw_cognition_payload` as a `@model_validator(mode="before")` operating on a shallow copy of the raw `Mapping` and returning the normalized `dict` before Pydantic populates `model_fields_set`.
  - Unwrap single-key `cognition`/`cognition_block` wrapper dicts, unwrap nested `feeling` dicts, treat empty/whitespace canonical affective keys as missing when short aliases exist, coerce list/dict items for `recall`/`plan`/`feeling`/`want`, coerce `skipped` safely, and never inject default categorical keys when neither canonical nor alias keys were provided (preserving `test_affective_context_and_cognition.py:340-346`).

### 5. Custom Prompt Overrides & Saved Presets
- **Trap:** Existing campaigns or users with saved `system_prompt_overrides` or custom prompt presets referencing `character_cognition_system` will still send their saved prompt text rather than the updated `DEFAULT_CHARACTER_COGNITION_SYSTEM`.
- **Mitigation:**
  - Never rely solely on the prompt update; pair `DEFAULT_CHARACTER_COGNITION_SYSTEM` alignment with the defensive `CognitionBlock` `@model_validator(mode="before")` and removal of `"skipped"` from the structured JSON schemas (`choices.py`) so both default and custom prompts validate reliably.

### 6. Monkeypatch Seams & Public Signature Stability
- **Trap:**
  - `test_phase3_multi_cognition_and_phase4_prose.py` and other tests monkeypatch `app.engine.phase3_cognition.llm_client.complete_structured` or call `run_character_cognition_agent(...)` directly expecting a `CognitionBlock` return value.
  - Verified codebase check: zero tests monkeypatch `run_character_cognition_agent` or `run_remote_character_cognition_agent` with a fixed signature.
- **Mitigation:**
  - Keep `run_character_cognition_agent` and `run_remote_character_cognition_agent` returning `CognitionBlock`, preserve `sys.modules.get("app.engine.phase3_actor")` / `llm_client` resolution, add new parameters (`suppress_subtext: bool = False`, `_fallback_out: list[bool] | None = None`) strictly as optional keyword defaults, and clear/append `_fallback_out` only when provided by `run_phase3_multi_cognition` / `execute_remote_cognition_entry`.

### 7. Shared Schema Consumers (`remote_comms.py`, `threshold.py`) & `tach check`
- **Trap:** `cognition/remote_comms.py:379` and `cognition/threshold.py:80` both call `build_undirected_cognition_schema(travel_intent_enum=[], include_party_invite=False)` (with `threshold.py` adding `door_decision` and updating `required`). Removing `"skipped"` from `build_undirected_cognition_schema` affects all three Phase 3 channels (`local`, `remote_comms`, `threshold`).
- **Mitigation:**
  - Verified in codebase: neither `remote_comms.py` nor `threshold.py` assumes `"skipped"` is in `schema["properties"]` or `schema["required"]`, and both pass responses through `post_process_cognition_block` which sets `cog.skipped = False`.
  - Keep imports strictly within `backend/tach.toml` rules (`cognition` -> `prompts`, `schemas`, `engine.mentions`, `engine.parties`, `engine.phase2_context`, etc.; zero upward or circular imports) and run `.venv/bin/tach check`.

### 8. Exact Substring Assertions in Existing Prompt Contract Tests
- **Trap:** Two existing tests assert exact literal substrings inside `DEFAULT_CHARACTER_COGNITION_SYSTEM` and `CognitionBlock` schema descriptions:
  - `backend/tests/test_phase3_multi_cognition_and_phase4_prose.py:738-758`: asserts `"=== 4-STEP COGNITIVE PROTOCOL ==="`, `"Up to 2-3 concise bullet points"`, `"strictly under 12 words per bullet point"`, `"never pad with filler"`, `"=== PHYSICAL ACTION & OBJECT INTERACTION HIERARCHY ==="`, and `"under 20 words"` / `"under 15 words"`.
  - `backend/tests/test_prompts_and_presets.py:280-299`: asserts `"=== PHYSICAL ACTION & OBJECT INTERACTION HIERARCHY ==="`, `"1. Equipped & In-Hand"`, `"2. Carried Inventory"`, `"3. Scene Props & Fixtures"`, `"4. Terminal Fallback"`, and `"Never manifest or invent unlisted mechanical items"`.
- **Mitigation:**
  - Preserve every single one of those exact substrings verbatim when updating `DEFAULT_CHARACTER_COGNITION_SYSTEM` in `backend/app/prompts/defaults.py`, and re-run both tests as part of the verification gate.

### 9. Raw `user_message` Whisper Leakage in `heuristic_character_cognition` & `_compute_heuristic_travel_intent`
- **Trap:** `heuristic_character_cognition` (`heuristics.py:213-215`) computes `is_lethal_danger` against raw `user_message.lower()`, and `_compute_heuristic_travel_intent` (`heuristics.py:118-149`) evaluates `alone_cue` and `told_stay` against raw `user_message.lower()` (and falls back to `user_message` if `public_message` is `None`). If the player writes `@Lilly: I pull a concealed gun` or `@Lilly: stay behind`, a co-present character falling back to heuristics reacts to Lilly's private whisper!
- **Mitigation:**
  - Add `_resolve_visible_message(user_message, public_message, char_whisper)` in `heuristics.py` and route both `is_lethal_danger` and `_compute_heuristic_travel_intent` through that scoped string.

### 10. `remote_comms.py` Hardcoded `used_fallback=False` & Dual Fallback Paths
- **Trap:** Like `runner.py:781, 925`, `execute_remote_cognition_entry` (`remote_comms.py:493`) hardcodes `used_fallback=False` because `run_remote_character_cognition_agent` catches `Exception` internally (`remote_comms.py:416-429`) and returns `heuristic_remote_cognition(...)` without reporting it. (In contrast, `threshold.py:410-469` already tracks `used_fallback` accurately.)
- **Mitigation:**
  - Pass `_fallback_out: list[bool] | None = None` to both `run_character_cognition_agent` (`runner.py` parallel + sequential loops) and `run_remote_character_cognition_agent` (`remote_comms.py:465-498`), ensuring `Phase3ProgressEvent(event="phase3_agent_complete", used_fallback=...)` is accurate across all three channels.

### 11. Atomic Multi-File Cutover for `PriorCognitionCue` Field Removal
- **Trap:** `PriorCognitionCue` is defined in `heuristics.py`, constructed in `prompt_sections.py:222`, and consumed in `runner.py:248-254` + `heuristics.py:201-205`. Deleting `roll_outcome_tier` / `observable_consequence_hint` from `PriorCognitionCue` before updating `prompt_sections.py` and `runner.py` creates a broken intermediate state (`AttributeError` / `pyright` error).
- **Mitigation:**
  - Apply the Stage 1 changes across `heuristics.py`, `prompt_sections.py`, and `runner.py` as one atomic step before moving to Stage 2.
