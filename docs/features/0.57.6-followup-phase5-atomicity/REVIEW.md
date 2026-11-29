---
feature: followup-phase5-atomicity
target_version: 0.57.6
document_type: review
status: completed
last_updated: 2026-11-29
---

# Architecture & Risk Review — Follow-Up Batch B (`CC-F4a`–`CC-F4e`)

## 1. Risk Assessment & Edge Cases

### `CC-F4a` Gradual Bond Consolidation & `"you"` Alias
- **Post-Gottman Delta Gate:** Measuring `abs(updated_edge.warmth - prior_edge.warmth) > 1e-4 or abs(updated_edge.trust - prior_edge.trust) > 1e-4` guarantees zero consolidation drift whenever Gottman Negative Sentiment Override zeroed the step, with no false suppression on real gentle gains (`balanced` `mild_pos` gives `+0.0135 >> 1e-4`).
- **`"you"` Alias Safety:** Adding `"you"` only to `_build_target_aliases("user", ...)` uses word boundaries (`\byou\b`), preventing substring false matches and leaving NPC targets strictly separated.

### `CC-F4b` `.zcc` `emotional_weight` Preservation
- Pure additive key on `exported_vectors` using safe `"emotional_weight" in vr.keys()` check (`sqlite3.Row`); matches the existing import reader in `zcc_campaign_io.py`.

### `CC-F4c` `phase5_pending` Guards (`409`), Telemetry Merge & Reload UI Banner
- **Streaming `409` Semantics:** Performing `_assert_parent_turn_finalized` both before returning `StreamingResponse` in `stream_campaign_turn` (for fast `409 Conflict` HTTP responses) and inside `_execute_turn_stream_events_unlocked` under `campaign_turn_gate` (to eliminate TOCTOU races and protect `POST /turns`) ensures complete consistency.
- **SSE Pre-flight Note:** Existing `HTTPException` catch inside `_sse_generator()` previously masked `exc.detail` with `"Invalid turn or party command request."`; surfacing `exc.detail` when `exc.status_code == 409` ensures informative SSE fallback if a race occurs after stream open.
- **Non-Dismissible Persisted Banner:** Keeping the Dismiss button hidden when `isPersistedPending` is true guarantees users don't accidentally dismiss the recovery action while follow-up turns are blocked with `409`.
- **Telemetry Totals:** `TurnTelemetry` stores per-call `prompt_tokens`, `completion_tokens`, and `usage_source` inside `PhaseTelemetrySummary.calls`, so recomputing totals across `merged_phases.values()` is exact without changing the schema.

### `CC-F4d` Fallback Social Roll Polarity
- Scoping `_infer_fallback_check_role` away from `/party` commands avoids any interference with `/party invite` (`_normalize_party_invite_rolls`), while targeting unambiguous social coercion/persuasion/deception terms leaves physical or stealth actions untouched (`"active_attempt"`).

### `CC-F4e` Gossip Attribution & Numeric Age False Positives
- Careful distinction between `'"Watch out," warned Bob.'` (inverted verb + subject -> `Bob` IS the speaker!) and `'"Watch out," he warned Bob.'` / `'"Secret," he told Alice.'` (`subject + transitive verb + object` -> object `Bob`/`Alice` is NOT the speaker!): checking `prefix` before `pat.finditer(clause)` for `\b\w+\s+(?:told|tells|...)\s*$` (and `\b(?:told|tells)\s*$`) cleanly preserves inverted `warned Bob` / `asked Alice` while excluding transitive recipients!
- Replacing wildcard `set(present_char_ids)` on unattributed Narrator prose (`speaker_id=None`) avoids false unlocks on ambiguous narration while keeping explicit speech tags (`'"..." Alice said'`), pre-quote subjects (`'Alice leaned in. "..."'`), paragraph-prefix subjects when `speaker_id` is omitted in legacy tests (`'Soren leaned across... "Keep your voice down"... "I saw..."'`), and `speaker_id` fallback intact unless an explicit non-NPC subject (`you said`, `the bartender said`) appears.
