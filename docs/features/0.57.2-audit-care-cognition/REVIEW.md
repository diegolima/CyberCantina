---
feature: audit-care-cognition
target_version: 0.57.2
document_type: review
status: completed
last_updated: 2026-11-29
---

# Pre-Implementation Architectural Review — Batch 2 (`CC-06`, `CC-07`, `CC-08`, `CC-10`, `CC-19`)

## Architectural Traps & Mitigations

### 1. Eliminating the 3.4× `allow_stranger_thaw` Inflation Without Breaking `paranoiac` Stranger Thaw (`CC-06`)
- **Trap:** `max(u - theta_pos, u * clamp(1 - theta_pos, 0.25, 1.0))` evaluates to the second term for *every* `0 < u < 1` whenever `theta_pos > 0`—even for `balanced` (`mild_pos = 0.20` yielded `0.17` instead of `0.05`) and even on already-positive friendships (`rapport >= 0.15`). Meanwhile, `test_paranoiac_stranger_thaws_slowly_while_grievance_reengages_dead_zone` intentionally expects un-aggrieved `paranoiac` strangers (`grievance=0.0`) to thaw at `0.015–0.045/turn` on `mild_pos` and lock completely once `grievance >= 0.15`.
- **Mitigation:** Check `if u > theta_pos: return s_pos * (u - theta_pos)` first; only apply bounded stranger thaw `s_pos * (u * _clamp(1.0 - theta_pos, 0.25, 0.70))` when `u <= theta_pos` and `allow_stranger_thaw` (`edge.grievance < 0.15 and -0.35 < rapport < 0.15`) holds.

### 2. Symmetric Corroboration Without Blocking Legitimate Heroic Reconciliation (`CC-07`)
- **Trap:** `_corroborate_relational_event_severity` returned early when `not has_severe_neg`, leaving `reconciled` (`+0.72`) and `strong_pos` (`+0.78`) ungated against agreeable Clerk hallucinations during calm apologies. Conversely, gating too narrowly could break unit tests (`test_negative_sentiment_override_blocks_cheap_flattery_until_costly_proof`, `test_paranoiac_stranger_thaws_slowly...`) whose `RelationalEventSpec.note` carries heroic sacrifice/restitution cues (`"Took a blaster bolt to shield me..."`, `"Took the hit to pull me clear."`).
- **Mitigation:** Do not return early after negative checks; accept optional `prior_edge` and `signals` so existing direct callers remain compatible, and corroborate `reconciled` / distrusted `strong_pos` via `bonding`/`vow` memories, `items_obtained`, `obligation_shift == "strong_pos"`, `Clean Success`/`Critical Success` rolls, or `_SEVERE_RECONCILIATION_NOTE_KEYWORDS`.

### 3. Zero-Float Invariant & Custom Template Safety (`CC-08`, `CC-19`)
- **Trap:** `test_phase5_character_agent_prompt_zero_floats_and_whisper_scoping` asserts zero raw float substrings in Phase 5 Character Agent prompts, and users may have custom system prompt overrides lacking new template variables.
- **Mitigation:** Inject `temperament.archetype`, `personality_traits`, `moral_code`, `quirks_flaws`, and Phase 1 CARE disposition (`Trust=...`, `Grievance=Mild|Moderate|High`) purely in rendered `user_prompt` blocks using categorical/lexical labels only—never raw floats and never adding new required `{placeholder}` keys to system templates.

### 4. `PreTurnLLMOutput` `required` vs. Subclass `PreTurnAnalysis` (`CC-10`)
- **Trap:** `PreTurnAnalysis` subclasses `PreTurnLLMOutput` and adds server-populated fields (`dice_mode`, `character_rolls`, etc.) instantiated with defaults in tests (`PreTurnAnalysis()`). Using a schema-wide `list(schema["properties"].keys())` callable on `PreTurnLLMOutput` would inherit onto `PreTurnAnalysis` if `model_config` isn't scoped to the 11 LLM fields.
- **Mitigation:** Pin `PreTurnLLMOutput`'s `json_schema_extra` `required` tuple explicitly to the 11 LLM output keys present in `schema["properties"]`, and pass `required_properties=list(PreTurnLLMOutput.model_fields.keys())` in `phase1_pre.py`.

### 5. `tach.toml` Layering & Architecture Docs (`CC-19`)
- **Mitigation:** `app.engine.phase1_pre` adding `app.engine.affective_engine` is strictly downward (`affective_engine` depends only on `affective` and `schemas`). Add `"app.engine.affective_engine"` to `app.engine.phase1_pre` in `backend/tach.toml`, validate with `tach check`, and regenerate `docs/architecture/`.
