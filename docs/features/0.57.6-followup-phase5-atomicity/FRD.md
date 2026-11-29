---
feature: followup-phase5-atomicity
target_version: 0.57.6
document_type: frd
status: completed
last_updated: 2026-11-29
---

# Feature Requirements Document — Follow-Up Batch B: Residual Polish & Phase 5 Atomicity (`CC-F4a`–`CC-F4e`)

## 1. Overview & Scope

This package resolves all 5 remaining follow-up edge-case defects (`CC-F4a`–`CC-F4e`):

1. **`CC-F4a` (`CC-14`) — Post-Gottman Gradual Consolidation Gate & `"you"` User Alias (`backend/app/engine/affective/post_turn.py`):**
   - Gate the 10% gradual anchor consolidation in `resolve_post_turn_care_state` on actual post-Gottman deltas (`abs(updated_edge.warmth - prior_edge.warmth) > 1e-4 or abs(updated_edge.trust - prior_edge.trust) > 1e-4`) instead of raw input stimulus (`abs(u_w)` / `abs(u_t)`), preventing Gottman-blocked flattery from shifting `consolidated_warmth` or `consolidated_trust`.
   - Include `"you"` in `_build_target_aliases("user", ...)` so 1st-person memories (`"You shielded me"`) credit `"user"` on multi-target turns rather than falling back to 10%.

2. **`CC-F4b` (`CC-18`) — Preserve `emotional_weight` in `.zcc` Campaign Export (`backend/app/services/zcc_campaign_io.py`):**
   - Include `"emotional_weight": vr["emotional_weight"] if "emotional_weight" in vr.keys() else None` in `exported_vectors` during `export_campaigns` so `.zcc` export/import round-trips retain `character_shard` salience ranking weights.

3. **`CC-F4c` (`CC-01`) — Strict `phase5_pending` Guards (`409`), Telemetry Merge & Persisted UI Banner:**
   - Add `TurnTelemetryCollector.merge_retry_into(prior, phase5_pending=...)` (`backend/app/engine/telemetry.py`) so Phase 5 retries update only `phase5_clerk` metrics and recompute aggregate totals/status while preserving original Phase 1–4 telemetry.
   - Add `_assert_parent_turn_finalized` (`backend/app/routers/campaign_routes/turn_streaming.py`) returning HTTP `409` if `parent_turn.telemetry.phase5_pending` is `True` (on both `POST /turns/stream` pre-flight + SSE validation and `POST /turns`), and enforce active-leaf-only `409` guard in `retry_turn_phase5` alongside `merge_retry_into`.
   - Add `resolveEffectiveTurnError` (`frontend/src/components/chat/chatHelpers.tsx`) and wire it into `frontend/src/components/ChatStage.tsx` so reloading the page when `active_leaf_turn.telemetry.phase5_pending === true` surfaces a non-dismissible **Retry State Sync** banner.

4. **`CC-F4d` (`CC-19`) — Fallback `mechanics_check` Social Roll Polarity (`backend/app/engine/phase1_pre.py`):**
   - Add `_infer_fallback_check_role(user_message, fallback_trigger)` so fallback `mechanics_check` synthesis outside `/party` commands infers `check_role="contested_reaction"` on unambiguous player-directed persuasion/deception/intimidation/negotiation cues (instead of hardcoding `"active_attempt"`), and preserves explicit `spec.check_role` in forced mode.

5. **`CC-F4e` (`CC-11`) — Gossip Attribution & Numeric Age Hygiene (`backend/app/engine/clerk/gossip.py`):**
   - Remove ambiguous `only|just|almost|barely` from `_AGE_PREFIX_WORDS` and add `_NON_AGE_UNIT_FOLLOW_RE` negative lookahead rejecting non-age unit nouns (`credits`, `meters`, `days`, `%`, etc.).
   - Filter recipient names after transitive speech verbs (`told|tells` and subject + transitive verb clauses like `he told Alice`, `she warned Bob`) in `_find_clause_speakers` while preserving inverted tags like `'"Watch out," warned Bob.'`.
   - Detect explicit player/unlisted-speaker post-quote/pre-quote attributions (`'"...", you said'`, `'"...", the bartender said'`) to return empty attribution instead of falling back to `speaker_id`, and stop wildcarding `set(present_char_ids)` on unattributed Narrator prose.
