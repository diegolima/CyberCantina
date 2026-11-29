---
feature: audit-scaling-sse
target_version: 0.57.4
document_type: frd
status: completed
last_updated: 2026-11-29
---

# Feature Requirements Document — Batch 4: Context Safety Ceiling, Vector Index & Slim Incremental SSE (`CC-20`)

## 1. Overview & Scope

This package resolves Batch 4 (`CC-20`) scaling and SSE efficiency findings:

1. **`CC-20a` — `65,536`-Token Safety Ceiling for Unprobed OpenAI-Compat Endpoints:**
   - Update `resolve_actor_context_ceiling` (`backend/app/engine/context/lore_scope.py`) so OpenAI-compatible endpoints (including `openai_compat`, `openrouter`, `nanogpt`, `aihorde`, and `ollama` probed as `openai_compat`) whose `context_length` cannot be resolved return `(DEFAULT_OPENAI_COMPAT_SAFETY_CEILING, reserved_out)` (`65,536`) instead of `(None, 0)`—never clamping to the legacy `12288` Ollama `context_size`, while preserving Zone 2 share-cap and Zone 3 floor overflow protection on long campaigns.

2. **`CC-20b` — `idx_vector_entries_campaign_source` SQLite Index:**
   - Add `CREATE INDEX IF NOT EXISTS idx_vector_entries_campaign_source ON vector_entries(campaign_id, source_type);` in `backend/app/db/schema.sql` and run the matching idempotent creation during database initialization/migration in `backend/app/db/repos/schema_init.py`.

3. **`CC-20c` — Eliminate Duplicate `phase4_complete` / `phase4_*` SSE Emissions & Frontend Double Invocation:**
   - Remove the duplicate `phase4_*` aliases emitted in `_phase5_progress_cb` and remove the duplicate `phase4_complete` full-bundle packet in `backend/app/routers/campaign_routes/turn_streaming.py`.
   - Fix `frontend/src/api/stream.ts` so `phase5_*` SSE events only fall back to legacy `onPhase4*` handlers when the matching `onPhase5*` callback is omitted, preventing double invocation and duplicate `api.getWorld()` fetches.
   - Migrate `frontend/src/hooks/useCampaignTurnActions.ts` to register `onPhase5Start`, `onPhase5AgentStart`, `onPhase5AgentComplete`, `onPhase5AgentError`, `onPhase5ArbitrationStart`, and `onPhase5Complete`.

4. **`CC-20d` — Slim Incremental `CampaignTurnDelta` SSE Payload:**
   - Add `CampaignTurnDelta` (`backend/app/schemas/turn.py` & `frontend/src/types/turn.ts`) and `CantinaRepository.get_campaign_turn_delta` (`backend/app/db/repos/turns.py`) returning all live post-turn campaign state without $O(N)$ `active_branch_turns` or `all_turn_nodes` arrays.
   - Emit `{"turn": ..., "state_delta": ...}` on `phase5_complete`, add `applyPhase5TurnDelta` (`frontend/src/utils/turnDelta.ts`), and patch `CampaignStateBundle` incrementally in `useCampaignTurnActions.ts`.
   - Keep `POST /api/campaigns/{campaign_id}/turns` returning a full `CampaignStateBundle`.
