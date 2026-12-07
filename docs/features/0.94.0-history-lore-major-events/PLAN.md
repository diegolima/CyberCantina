---
feature: history-lore-major-events
target_version: 0.94.0
document_type: plan
status: completed
last_updated: 2026-12-07
---

# Implementation Plan — Link Major Events to History Lore, Temporal Cutoff & Codex Navigation

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/history-lore-major-events` (`feat/history-lore-major-events`)
- [x] Author `FRD.md` (updated after pre-implementation adversarial audit)
- [x] Author `REVIEW.md` (updated after pre-implementation adversarial audit)
- [x] Author `PLAN.md` (updated after pre-implementation adversarial audit)
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Schema, Validation Invariants, Shared Formatter & Migration (`m0003`)
*(Keep all `.py` files `<= 800 LOC`, every function `<= 150 LOC`, compliant with `tach check` and CodeQL linear-time hygiene.)*

- [x] Update `backend/app/db/schema.sql`:
  - Add single-column `event_timestamp TEXT NULL CHECK(event_timestamp IS NULL OR length(trim(event_timestamp)) <= 64)` to `lore_nodes` (no cross-column table CHECK so `ALTER TABLE ADD COLUMN` matches fresh DDL).
- [x] Update `backend/app/db/migrations/legacy_lore.py`:
  - Include `event_timestamp TEXT NULL CHECK(event_timestamp IS NULL OR length(trim(event_timestamp)) <= 64)` in `_create_lore_nodes_migrated_table` and copy/normalize existing rows.
- [x] Update Pydantic world, GM, and route schemas:
  - `backend/app/schemas/world/entities.py` (`LoreNode`) & `backend/app/schemas/world/drafts.py` (`BaseLoreNodeInput`, `WorldLoreNodeDraft`, `LocationLoreNodeDraft`): add `event_timestamp: str | None = Field(default=None, max_length=64)` and `is_major_event: bool = False`, normalize blank strings to `None`, and enforce `@model_validator(mode="after")` clearing both when `category != "history"`.
  - `backend/app/schemas/gm.py` (`GmWorldLoreDraftLLMOutput`, `GmCodexProposal`): add optional `event_timestamp: str | None = Field(default=None, max_length=64)` and `is_major_event: bool = False` (cleared when `category != "history"`).
  - `backend/app/routers/campaign_routes/schemas_and_gate.py`: add optional `event_timestamp: str | None = Field(default=None, max_length=64)` and `is_major_event: bool = False` to `CampaignWorldLoreEntryUpsertRequest`, and `event_timestamp: str | None = Field(default=None, max_length=64)` to `CampaignMajorEventUpdateRequest`.
- [x] Add canonical lore formatting helpers in `backend/app/db/repos/base.py`:
  - `format_lore_display_title(title: str, category: str, event_timestamp: str | None) -> str` (appends ` [{date_or_ts}]` for `history` entries with `event_timestamp`).
  - `format_lore_vector_fields(scope_kind: Literal["world", "location", "container"], scope_name: str, title: str, category: str, event_timestamp: str | None, entity_tags: list[str]) -> tuple[str, list[str]]` (reusing `_location_lore_vector_fields` for `location`/`container` and `format_lore_display_title` uniformly so precompute, blob-cache lookup, and upsert never diverge).
- [x] Create append-only migration `backend/app/db/migrations/versions/m0003_lore_event_timestamp.py` (`version="0003_lore_event_timestamp"`, `transactional=True`):
  - Check `PRAGMA table_info(lore_nodes)`; if `event_timestamp` is missing, execute `ALTER TABLE lore_nodes ADD COLUMN event_timestamp TEXT NULL CHECK(event_timestamp IS NULL OR length(trim(event_timestamp)) <= 64)`.
  - Normalize invariants: clear `event_timestamp = NULL, is_major_event = 0` where `category != 'history'`, and `is_major_event = 0` where `container_id IS NOT NULL`.
  - Backfill `is_major_event = 1` rows in `lore_nodes` and matching `vector_entries` rows using strictly linear `.find(" - ")` prefix inspection (preferring `world_state_snapshots.world_timestamp` for `created_at_turn_id` when its date matches the stripped date prefix).
  - Scan `turn_nodes.post_turn_json` for non-deleted `major_event` payloads: strip legacy date prefix from `major_event.title` on both scopes, and for legacy `scope == "location"` events with `lore_node_id IS NULL` whose `location_id` exists in `location_nodes`, insert a branch-safe Location `history` `LoreNode` (`is_major_event = 1`, `created_at_turn_id = turn.id`) and set `major_event.lore_node_id`.

---

## Stage 2: Backend Persistence Parity, Clerk Prompting & Temporal Recall
- [x] Update Clerk schema & prompt:
  - `backend/app/schemas/turn/post_turn_world.py` (`MajorEventSpec`): tighten `evocative_title` (`max_length=80`) to a crisp 3–7 word evocative chronicle headline naming a concrete person, faction, artifact, or place (no date prefix, no trailing period), and strip trailing periods / leaked date prefixes deterministically.
  - `backend/app/prompts/defaults.py` (`DEFAULT_CLERK_POST_TURN_SYSTEM`): refine `major_event.evocative_title` guidance with crisp 3–7 word examples while preserving the ~90%+ `null` threshold and negative rules.
- [x] Update all World & Seed read/write paths for `event_timestamp` + `is_major_event` parity:
  - `backend/app/db/repos/campaign_spatial/hydration.py` (`_row_to_lore_node`): hydrate `event_timestamp`.
  - `backend/app/db/repos/worlds/read.py` (`_canonical_lore_tuples`): include `ln.event_timestamp` and `bool(ln.is_major_event)` so metadata-only edits trigger saves.
  - `backend/app/db/repos/worlds/create.py`, `worlds/update.py`, `worlds/update_graph.py` (all 3 `INSERT INTO lore_nodes` statements at lines 381, 502, 578), `backend/app/db/seed.py`, `backend/app/db/seed_updates.py`: persist `event_timestamp` and `is_major_event` (forcing `0` for containers / non-`history`) and use `format_lore_vector_fields` for precomputation, blob-cache lookup, and upsert.
- [x] Update Campaign Lore, GM Codex, and Major Event CRUD:
  - `backend/app/db/repos/campaign_lore_items/lore.py` (`_reconcile_scoped_lore_rows_conn` and `_upsert_scoped_lore_vector_conn`): include `event_timestamp` and `is_major_event` in `unchanged` comparison, `UPDATE`, and `INSERT` SQL (forcing `is_major_event = 0` for `scope_kind == "container"` and clearing both if `category != "history"`), and use `format_lore_vector_fields`.
  - `backend/app/db/repos/campaign_lore_items/lore_entries.py`:
    - Fix `aupsert_campaign_world_lore_entry` (`next_drafts` loop lines 63–96) to carry `event_timestamp` and `is_major_event` on **both** `draft` and every `existing` sibling `WorldLoreNodeDraft`.
    - Extract shared `_insert_clerk_major_event_lore_conn` helper used by `aadd_clerk_world_major_event_lore` (`location_id=None`, `source_type="lore"`) and new `aadd_clerk_location_major_event_lore` (`location_id=location_id`, `source_type="location_lore"`), both indexing via `format_lore_vector_fields`.
    - Update `aupdate_campaign_major_event` and `delete_campaign_major_event` to accept optional `event_timestamp`, resolve/CoW-fork/tombstone linked `LoreNode`s across **both** World (`_resolve_world_lore_list`) and Location (`_resolve_location_lore_map`) scopes, and sync `vector_entries` + `post_turn_json`.
  - `backend/app/routers/campaign_routes/spatial_routes.py` (`upsert_campaign_world_lore_entry`, `update_campaign_major_event`) and `gm_routes.py` (`draft_campaign_gm_codex_entry`, `update_campaign_gm_proposal`): wire `event_timestamp` and `is_major_event` cleanly.
- [x] Update Phase 5 Clerk & Zone 4 formatting:
  - `backend/app/engine/clerk/stage5_memories_events_indexing.py`: stamp `event_timestamp = ctx.new_timestamp`, store clean `title` without date prefix, call `aadd_clerk_location_major_event_lore` on `scope == "location"` and store `lore_node_id` on `MajorEventRecord`, and skip redundant `event_{turn.id}` episodic vector when `persisted_major_event is not None`.
  - `backend/app/engine/context/zone4_ephemeral.py:617-621,648-652`: format `<local_lore>` and `<container_lore>` entries with `format_lore_display_title(ln.title, ln.category, ln.event_timestamp)`.

---

## Stage 3: Save World from Campaign & `.zcc` Round-Tripping
- [x] Create `backend/app/db/repos/worlds/history_clock_filter.py`:
  - Pure `is_history_lore_within_starting_clock(lore: LoreNode, target_starting_timestamp: str, *, use_current_clock: bool) -> bool` implementing `<=` canonical timestamp comparison, date-only `YYYY-MM-DD <= target_dt.date()` handling, undated retention, and custom-calendar provenance fallback.
- [x] Update `backend/app/schemas/world/save_from_campaign.py`:
  - Add `allow_future_history: bool = False` to `CampaignSaveWorldRequest`.
  - Add `CampaignSaveWorldFutureHistoryCounts` (excluded counts for all 4 `(include_major_events, use_current_clock)` states) to `CampaignSaveWorldPreviewResponse`.
- [x] Update `backend/app/db/repos/worlds/save_from_campaign_preview.py` & `save_from_campaign.py`:
  - Preserve `is_major_event` and `event_timestamp` in `_strip_lore_provenance`.
  - Gate `include_major_events` strictly on campaign-created Major Events (`ln.is_major_event and (ln.campaign_id is not None or ln.created_at_turn_id is not None)`) across **both** `branch_world.lore_nodes` and `branch_world.locations[*].lore_nodes`.
  - Apply `is_history_lore_within_starting_clock` to all World, Location, and Container `history` entries when `not allow_future_history`.
  - Compute `counts.major_events` and the 4-state `future_history_excluded_counts` matrix over `_project_player_visible_preview` when `unlock_lore = False` (spoiler-safe!) and over the full materialized world when `unlock_lore = True`.
  - Update all 3 `INSERT INTO lore_nodes` statements + `_collect_non_secret_lore_items_to_embed` in `save_from_campaign.py` to persist `event_timestamp`, `is_major_event`, and `format_lore_vector_fields`.
- [x] Update `.zcc` export & import:
  - `backend/app/services/zcc/media_and_serialization.py` (`_serialize_world_for_zcc`): verify `event_timestamp` and `is_major_event` serialize cleanly via `world.model_dump()`.
  - `backend/app/services/zcc/ingest_worlds.py` (lines 199, 314, 369): insert **both** `is_major_event` and `event_timestamp` (forcing `0` for containers and clearing on non-`history`) and vectorize via `format_lore_vector_fields`.
  - `backend/app/services/zcc/campaign_export.py` & `campaign_ingest_structure.py` (line 601): round-trip `event_timestamp` and `is_major_event`, and use `format_lore_vector_fields` in `campaign_ingest_state.py` / `campaign_remap_core.py`.

---

## Stage 4: Frontend Types, Codex Editors, Extracted `StoryMajorEventsTab` & Save World Modal
*(Keep all `.ts`/`.tsx` files `<= 800 LOC`, clean-room `tsc` passing, CSS in modular partials under `frontend/src/styles/`, and no nested `<button>` elements.)*

- [x] Update TypeScript types & API clients:
  - `frontend/src/types/world.ts`: add `event_timestamp?: string | null` to `LoreNode`, `WorldLoreNodeDraft`, `LocationLoreNodeDraft`, and `is_major_event?: boolean` to drafts; add `allow_future_history: boolean` and `future_history_excluded_counts` to Save World types.
  - `frontend/src/types/mechanics.ts` & `frontend/src/types/appShell.ts`: extend `CodexReturnTarget` with `{ kind: "story_major_events"; label: string }`, add optional `returnTarget?: CodexReturnTarget | null` on `"lore"` focus requests, and add `{ kind: "location"; locationId: string; loreId?: string; returnTarget?: CodexReturnTarget | null; nonce: number }`.
  - `frontend/src/types/turn.ts`, `frontend/src/types/gm.ts` (or matching GM type module), `frontend/src/api/campaigns.ts`, `frontend/src/api/gm.ts`: pass `event_timestamp` and `is_major_event` on Major Event updates & GM Codex upserts.
- [x] Update Codex & Location Lore editors (`CodexMasterPane.tsx`, `CodexLoreEditor.tsx`, `MapLoreSection.tsx`, `CodexLocationDetail.tsx`, `worldInspectorActions.ts`):
  - Add clean date-badge formatter helper (`extractLoreDisplayDateLabel`) and render date badge + amber **`Major Event`** badge on `history` entries.
  - When editable and `category === "history"`, render **`Event Date / Timestamp`** (`maxLength={64}`) and **`Major Event`** checkbox (omitted on L1 Containers); clear both immediately when `category` changes away from `"history"`.
  - Update `worldInspectorActions.ts` (`flushedCampaignLore`, `flushedWorldLore`, `sanitizedLocations`, `sanitizedContainers`) and `MapLoreSection.tsx` save payloads to preserve and sanitize `event_timestamp` and `is_major_event`.
- [x] Update `GmCodexProposalCard.tsx`:
  - Expose optional **`Event Date / Timestamp`** input (placeholder with `worldTimestamp`) and **`Mark as Major Event`** checkbox when `category === "history"`, forwarding them in `onConfirm`.
- [x] Wire Codex deep-linking & return navigation (`useCampaignShellModals.ts`, `CampaignModalsHost.tsx`, `WorldInspectorModal.tsx`, `useWorldInspectorState.ts`, `useWorldCodexState.ts`, `WorldCodexTab.tsx`, `CodexDetailPane.tsx`, `CodexLocationDetail.tsx`, `MapLoreSection.tsx`):
  - Generalize `mechanicsReturnTarget` -> `codexReturnTarget` so **`Return to Story · Major Events`** works from both `history_culture` and `locations`.
  - Handle `{ kind: "location", locationId, loreId }` in `useWorldCodexState.ts` by expanding all ancestor containers (`container_id` -> `parent_container_id`) in `expandedContainerIds`, selecting `location:<locationId>`, and passing `highlightedLoreId` to scroll/highlight the matching entry in `MapLoreSection`.
- [x] Extract `frontend/src/components/story/StoryMajorEventsTab.tsx` out of `StoryModal.tsx` & update `storyMajorEvents.ts`:
  - Merge World + Location `is_major_event` `LoreNode`s as canonical source of truth; group into `priorHistory` (`turnId === ""`, sorted chronologically by `eventTimestamp` with undated first) and `thisCampaign` (`turnDepthIndex > 0`, sorted by `turnDepthIndex`).
  - Render `Prior World History` / `This Campaign` section headers only when both groups exist, **`Prior History`** vs. **`Turn #N`** badges, date badges, sibling quick-open Codex icon button in `.story-major-event-header-row` + expanded **`Open in Codex`** button, **`Edit / Remove in Codex`** routing for inherited items, and inline `event_timestamp` input for active-campaign GM edits.
- [x] Update `frontend/src/components/SaveWorldFromCampaignModal.tsx`:
  - Auto-check `Advance starting clock` when checking `Include Major Events` (still uncheckable).
  - Compute `excludedFutureHistoryCount` from `preview.future_history_excluded_counts` and display **`Include history dated after starting clock (time-travel / alternate timeline)`** with exact count whenever `> 0`.
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`timelines-major-events`) and modular CSS under `frontend/src/styles/`.

---

## Stage 5: Tests, Architecture Docs & Verification
- [x] Add/update backend pytest suites:
  - Migration `m0003`: column creation, invariant cleanup, linear prefix stripping, snapshot timestamp backfill, legacy `location` Major Event `LoreNode` creation, `vector_entries` sync, and idempotency.
  - Validation invariants (`LoreNode`, `WorldLoreNodeDraft`, `LocationLoreNodeDraft`, container `is_major_event=False`, non-`history` clearing).
  - Phase 5 Clerk `world` + `location` Major Event `LoreNode` creation, 3–7 word headline sanitization, `[event_timestamp]` GraphRAG + Zone 4 formatting, and GM Mode World/Location edit/delete/revert sync.
  - World Editor `event_timestamp`/`is_major_event`-only diff detection (`_world_payload_differs`) + `update_world` persistence, and `aupsert_campaign_world_lore_entry` preserving sibling Major Events.
  - `Save World from Campaign`: `is_major_event` preservation, base-world Major Event retention when `include_major_events=False`, `<=` boundary check, date-only vs `HH:MM`, undated retention, custom-calendar fallback, `allow_future_history` override, and spoiler-safe `unlock_lore=False` preview counts.
  - `.zcc` world & campaign export/import round-tripping.
- [x] Add/update frontend Vitest suites:
  - `storyMajorEvents.ts` grouping (`Prior World History` vs. `This Campaign`), chronological sorting, and live Location/World `LoreNode` sync.
  - `StoryMajorEventsTab` / `StoryModal` rendering, sibling `Open in Codex` button (no nested `<button>`), and `CodexFocusRequest` (including collapsed container expansion) + `Return to Story · Major Events` round-trip.
  - `CodexLoreEditor`, `MapLoreSection`, `worldInspectorActions`, and `GmCodexProposalCard` `event_timestamp` / `is_major_event` controls and category-change clearing.
  - `SaveWorldFromCampaignModal` auto-coupling and conditional time-travel override counter.
- [x] Regenerate & verify architecture docs:
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] Run full verification suite inside `.worktrees/history-lore-major-events/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 6: Planned Wiki Updates (Applied at Merge Time to `../cybercantina-wiki`)
*(Deferred until merge to `main` so parallel worktrees do not collide.)*

- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: Document **`Prior World History`** vs. **`This Campaign`** sections in **Story -> Major Events**, **`Open in Codex`** / **`Return to Story · Major Events`** navigation, Location Major Event `LoreNode`s, and `event_timestamp` / `is_major_event` badges & GM editing in the Codex.
- [x] `../cybercantina-wiki/Authoring-Worlds-Characters-and-Personas.md`: Document authoring `Event Date / Timestamp` and `Major Event` flags on World and Location `history` Codex entries (and `Event Date / Timestamp` on L1 Container `history` entries), plus **Save World from Campaign** sequel continuity, the `<= starting_timestamp` history cutoff, and the time-travel override checkbox.
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Update the Major Events mechanics section for unified World/Location `history` lore recall with `[event_timestamp]` headers, GM Talk **"Save to Codex"** `history` timestamp/Major Event fields, and sequel-world inheritance.
- [x] `../cybercantina-wiki/Importing-and-Exporting.md`: Note `.zcc` round-tripping of `event_timestamp` and `is_major_event` on World and Campaign archives.
