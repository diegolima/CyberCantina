---
feature: audit-scaling-sse
target_version: 0.57.4
document_type: review
status: completed
last_updated: 2026-11-29
---

# Architecture & Engineering Review — Batch 4 (`CC-20`)

## 1. Scaling & Bottleneck Analysis

### Unprobed OpenAI-Compat Overflow Protection (`CC-20a`)
- Previously, OpenAI-compatible endpoints whose `context_length` was absent from OpenRouter catalog, live probe cache, and persisted `cached_models` returned `(None, 0)` from `resolve_actor_context_ceiling`, bypassing Zone 2's 45% share cap and Zone 3's floor compaction completely on long multi-hundred-turn campaigns.
- Returning `(65536, reserved_out)` preserves full cloud/high-context headroom without ever inheriting Ollama's legacy `12288` slider value, while bounding prompt growth before Zone 1 or latency degrades.

### SQLite Vector Indexing (`CC-20b`)
- Both `VectorStore.search_memories`, `search_memories_for_characters`, and campaign shard lookups filter directly on `(campaign_id, source_type)` (for `episodic_chunk`, `turn_verbatim`, and campaign `character_shard` scans), whereas existing indexes only keyed on `(world_id, character_id, campaign_id)` or `(world_id, location_id/container_id, campaign_id)`.
- Adding `idx_vector_entries_campaign_source` avoids full table scans as campaign vector counts grow.

### SSE Payload & Client State Patching (`CC-20c`, `CC-20d`)
- Previously, every turn serialized and transmitted `CampaignStateBundle` (`active_branch_turns` + `all_turn_nodes`) **twice** across `phase5_complete` and `phase4_complete`, causing quadratic $O(N^2)$ cumulative bandwidth over long sessions AND triggering `onPhase4Complete` twice (firing redundant `api.getWorld()` HTTP fetches and double React state resets).
- Replacing the stream completion payload with `CampaignTurnDelta` (`state_delta`) reduces per-turn wire size to $O(1)$ live state while `applyPhase5TurnDelta` deterministically patches `active_branch_turns` and `all_turn_nodes` in memory (supporting both normal sequential turns appended by `onTurnSaved` and swipe/branch divergence chain reconstruction).
- Keeping `streamCampaignTurn` fallback (`onPhase5* ?? onPhase4*` without invoking both on `phase5_*`) and `Phase5CompletePayload.state_bundle?: CampaignStateBundle` maintains graceful backward compatibility without double firing.
