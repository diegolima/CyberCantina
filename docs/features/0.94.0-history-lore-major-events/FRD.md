---
feature: history-lore-major-events
target_version: 0.94.0
document_type: frd
status: completed
last_updated: 2026-12-07
---

# Feature Requirements Document (FRD)
## Link Major Events to History Lore, Temporal Cutoff & Codex Navigation

**Status:** Completed (`0.94.0`)

---

## 1. Problem Statement & Motivation

In `v0.31.0`, CyberCantina introduced Phase 5 Clerk Major Events (`scope="world"` and `scope="location"`), storing world-scoped events as `history` `LoreNode` entries (`is_major_event = 1`) and rendering a chronological **Story -> Major Events** timeline. However, several structural gaps break continuity, Codex clarity, and sequel-world authoring:

1. **Timestamps are baked into titles:** `lore_nodes` has no timestamp column, so `_persist_major_event` prepends `"{date_label} - "` directly into `LoreNode.title`. This pollutes alphabetical Codex lists, consumes part of the 120-char title budget, breaks clean title editing, and leaves standalone `is_major_event` lore nodes without dates (`dateLabel: ""`).
2. **Location Major Events have no `LoreNode`:** `scope="location"` events only write a `campaign_spatial_overrides` description/tag delta plus `turn_nodes.post_turn_json.major_event`. They are invisible in the Location Codex, cannot be recalled as `location_lore` by GraphRAG, and have no Codex entry to link to.
3. **`is_major_event` is hidden in Codex UI & stripped on Save World:** Authors and GMs cannot view or toggle `is_major_event` or edit timestamps in the Codex. Meanwhile, `Save World from Campaign` strips `is_major_event = False` (`save_from_campaign_preview.py`) and has no temporal cutoff against the saved world's `starting_timestamp`, allowing future-dated campaign events to leak into an earlier-clock world while erasing sequel continuity in `Story -> Major Events`.
4. **Verbose Clerk titles & missing Story -> Codex link:** `MajorEventSpec.evocative_title` asks for a *"1-sentence evocative title"* (producing newspaper-length sentences), recalled `history` lore lacks explicit `[event_timestamp]` headers, and `StoryModal` has no **`Open in Codex`** action even though `WorldCodexTab` already supports `CodexFocusRequest`.

---

## 2. Goals & Non-Goals

### Goals
- **G1:** Expand `history` `lore_nodes` across World, Location, and L1 Container scopes with an optional free-text `event_timestamp` field, and surface `is_major_event` on World and Location `history` entries in both World Editor and Campaign GM Mode.
- **G2:** Unify World and Location Major Events so both create branch-safe `history` `LoreNode`s (`is_major_event = True`, `event_timestamp` stamped deterministically by backend), keeping `lore_nodes` as the canonical source of truth.
- **G3:** Tighten the Phase 5 Clerk prompt and `MajorEventSpec` schema for crisp 3–7 word evocative chronicle titles naming concrete entities, while formatting `[event_timestamp]` cleanly into recalled/injected `history` lore for character awareness.
- **G4:** Wire **Story -> Major Events** with **`Prior World History`** vs. **`This Campaign`** chronological grouping and **`Open in Codex`** deep-linking (with a **`Return to Story · Major Events`** back button).
- **G5:** Preserve `is_major_event = True` and `event_timestamp` when saving a sequel world from a campaign, enforce a default `<= target_starting_timestamp` cutoff on dated `history` lore, and provide a manual time-travel / alternate-timeline override in `SaveWorldFromCampaignModal`.
- **G6:** Expose optional `event_timestamp` / `is_major_event` fields on GM Talk's **"Save to Codex"** proposal card when `category === "history"`, and round-trip both fields in `.zcc` world and campaign export/import.

### Non-Goals
- **NG1:** Do **not** loosen the Clerk's ~90%+ `null` Major Event restraint threshold or allow the Clerk to spam non-major `history` entries on routine turns.
- **NG2:** Do **not** modify the World Creation Wizard (`WorldWizard` LLM prompts/schemas) in this feature; wizard-authored `history` defaults to `event_timestamp = None`, `is_major_event = False`.
- **NG3:** Do **not** add `is_major_event` to L1 Containers or non-`history` lore categories (`culture`, `faction`, `figure`, `rumor`, `threat`, `artifact`, `secret`).
- **NG4:** Do **not** inject always-on Major Event lists into Zone 1 or Zone 4 prompts; rely on GraphRAG (`lore` / `location_lore`) and Zone 4 active-location lore selection.
- **NG5:** Do **not** attempt to roll back spatial/map/location edits by timestamp during `Save World from Campaign` (the temporal cutoff governs dated `history` lore; spatial state continues to snapshot the active branch).

---

## 3. Settled Design Decisions

1. **Location Major Events Create Location-Scoped `history` `LoreNode`s:** `scope="location"` events continue applying `campaign_spatial_overrides` description/environmental_tags mutations **and** create a branch-safe Location-scoped `history` `LoreNode` (`location_id = active_location.id`, `is_major_event = True`, `event_timestamp = ctx.new_timestamp`) indexed as `source_type = "location_lore"`.
2. **Free-Text `event_timestamp` + Backfill Migration (`m0003`):** Store `event_timestamp TEXT NULL` (max 64 chars) supporting `YYYY-MM-DD HH:MM`, date-only `YYYY-MM-DD`, and custom/fantasy era strings. The Clerk stamps full `ctx.new_timestamp`; the UI shows a clean date badge in lists/cards and full timestamp in detail/edit inputs. Migration `m0003` strips legacy `"YYYY-MM-DD - "` (and custom date) prefixes from existing Major Event titles into `event_timestamp` and backfills `LoreNode`s for legacy `scope="location"` Major Events.
3. **Strict `category === "history"` & Scope Invariants:** Both `event_timestamp` and `is_major_event` are valid only when `category == "history"`; changing category away from `"history"` clears both. `is_major_event` is permitted on World and Location `history` entries; L1 Containers allow `event_timestamp` on `history` with `is_major_event` forced `False`.
4. **Accordion + Explicit `Open in Codex` + Return Target:** Clicking a Major Event row in `StoryModal` continues expanding/collapsing inline details (`summary`, location diff, `Jump to Turn #N`, inline GM Edit/Delete). Adding a prominent **`Open in Codex`** button (and sibling header quick-open icon button) closes `StoryModal` and opens `WorldInspectorModal -> Codex` focused on the World lore or Location + lore entry, with **`Return to Story · Major Events`**.
5. **`Prior World History` vs. `This Campaign` Timeline:** Inherited `is_major_event` entries (`turnId === ""`) appear under **`Prior World History`** above **`This Campaign`** (headers shown only when both groups are non-empty), sorted chronologically by `event_timestamp` (undated first), badged **`Prior History`**, and edited/deleted in GM Mode via **`Open in Codex`**.
6. **Sequel Continuity + `<=` Clock Cutoff:** `Save World from Campaign` preserves `is_major_event = True` (only gating *campaign-created* Major Events on `include_major_events`, never wiping pre-existing base-world milestones). Dated `history` lore strictly after `target_starting_timestamp` is excluded by default (`allow_future_history = False`). Checking `Include Major Events` auto-checks `Advance starting clock` (still uncheckable), and the manual time-travel override checkbox appears with the exact excluded count whenever future-dated history would be filtered out.

---

## 4. Functional Requirements

### FR-1: Schema, Validation Invariants & SQLite Migration (`m0003`)
- **Database (`backend/app/db/schema.sql` & `legacy_lore.py`):**
  - Add column `event_timestamp TEXT NULL CHECK(event_timestamp IS NULL OR length(trim(event_timestamp)) <= 64)` to `lore_nodes` (single-column CHECK so fresh DDL matches `ALTER TABLE lore_nodes ADD COLUMN` upgrades identically without table rebuilds).
  - Enforce cross-column invariants (`category != 'history' => event_timestamp = None, is_major_event = False` and `container_id is not None => is_major_event = False`) consistently in Pydantic `@model_validator`s, repository write normalization, and frontend state transitions.
- **Pydantic & TypeScript Contracts (`backend/app/schemas/world/entities.py`, `drafts.py`, `frontend/src/types/world.ts`):**
  - Add `event_timestamp: str | None = Field(default=None, max_length=64)` to `BaseLoreNodeInput` and `LoreNode`.
  - Add `is_major_event: bool = False` to `WorldLoreNodeDraft`, `LocationLoreNodeDraft`, and `LoreNode`.
  - Normalize whitespace on `event_timestamp` (`"" -> None`, max 64 chars) and enforce `@model_validator(mode="after")` clearing `event_timestamp = None` and `is_major_event = False` whenever `category != "history"`.
  - Force `is_major_event = False` on L1 Container drafts/nodes (`container_id is not None` or container save endpoints).
- **Append-Only Migration (`backend/app/db/migrations/versions/m0003_lore_event_timestamp.py`):**
  - Idempotently add `event_timestamp TEXT NULL CHECK(event_timestamp IS NULL OR length(trim(event_timestamp)) <= 64)` to `lore_nodes` if missing via `PRAGMA table_info(lore_nodes)`.
  - Run one-time invariant normalization: clear `event_timestamp = NULL, is_major_event = 0` on non-`history` rows and `is_major_event = 0` on container rows.
  - Backfill existing `is_major_event = 1` `lore_nodes` rows (and matching `vector_entries` rows):
    - Using linear `.find(" - ")` splitting (no backtracking regex), strip leading date prefix when it matches `YYYY-MM-DD`, parses as a timestamp, or matches linked `post_turn.major_event.date_label`.
    - Prefer `world_state_snapshots.world_timestamp` for `created_at_turn_id` when available and consistent with the stripped date prefix; otherwise store the stripped date label.
    - Update `lore_nodes.title`, `lore_nodes.event_timestamp`, and matching `vector_entries.title` cleanly using the canonical lore vector title formatter.
  - Scan `turn_nodes.post_turn_json` for non-deleted `major_event` payloads:
    - Strip any matching legacy date prefix from `major_event.title` for both `world` and `location` scopes.
    - For legacy `scope == "location"` events with `lore_node_id IS NULL` whose `location_id` exists in `location_nodes`, backfill a branch-safe Location-scoped `history` `LoreNode` (`is_major_event = 1`, `created_at_turn_id = turn.id`, `event_timestamp = snapshot_ts or date_label`) and record its `lore_node_id` on `post_turn_json.major_event`.

### FR-2: Unified Major Event Persistence & Canonical `LoreNode` Truth
- **Phase 5 Clerk (`backend/app/engine/clerk/stage5_memories_events_indexing.py` & `backend/app/db/repos/campaign_lore_items/lore_entries.py`):**
  - Compute `event_timestamp = ctx.new_timestamp.strip()[:64] or None` and `date_label = extract_world_date_label(ctx.new_timestamp)`.
  - Clean `evocative_title` by stripping any leaked leading `date_label` separator and trailing period; store **without** prepending `date_label - ` onto `title`.
  - **`scope == "world"`:** Insert branch-safe World `history` `LoreNode` (`is_major_event=True`, `event_timestamp=event_timestamp`) and index `vector_entries` (`source_type="lore"`).
  - **`scope == "location"`:** Apply `apply_clerk_location_mutation` (`campaign_spatial_overrides`) **and** insert branch-safe Location `history` `LoreNode` (`location_id=ctx.active_location.id`, `is_major_event=True`, `event_timestamp=event_timestamp`) via `aadd_clerk_location_major_event_lore`, indexed into `vector_entries` (`source_type="location_lore"`), and store `lore_node_id = created_lore.id` on `MajorEventRecord`.
  - Skip redundant `event_{turn.id}` episodic vector indexing whenever `persisted_major_event is not None` (for both `world` and `location` scopes).
- **World, Campaign & GM Mode Persistence Parity:**
  - `backend/app/db/repos/worlds/read.py` (`_canonical_lore_tuples`), `worlds/update_graph.py`, `worlds/update.py`, `worlds/create.py`, `worlds/save_from_campaign.py`, `seed.py`, `seed_updates.py`, `campaign_spatial/hydration.py`: persist and diff `event_timestamp` and `is_major_event` across all World, Location, and Container (`is_major_event = 0`) write/read paths.
  - `backend/app/db/repos/campaign_lore_items/lore.py` (`_reconcile_scoped_lore_rows_conn`): include `event_timestamp` and `is_major_event` in `unchanged` comparison, `UPDATE`, and `INSERT` SQL (forcing `is_major_event = 0` for `scope_kind == "container"` and clearing both if `category != "history"`).
  - `backend/app/db/repos/campaign_lore_items/lore_entries.py`:
    - `aupsert_campaign_world_lore_entry`: preserve `event_timestamp` and `is_major_event` on **both** the newly saved/edited draft AND every `existing` sibling `LoreNode` in `next_drafts`.
    - `CampaignMajorEventUpdateRequest` (`schemas_and_gate.py`) accepts optional `event_timestamp: str | None = Field(default=None, max_length=64)`.
    - `aupdate_campaign_major_event` and `delete_campaign_major_event` resolve, edit/CoW-fork, and delete/tombstone linked `LoreNode`s across **both** World (`_resolve_world_lore_list`) and Location (`_resolve_location_lore_map`) scopes (updating `post_turn_json.major_event` + `vector_entries` and reverting `campaign_spatial_overrides` on Location deletion).

### FR-3: Clerk Prompt & Schema Calibration + Temporal Recall Formatting
- **Clerk Prompt (`backend/app/prompts/defaults.py`) & Schema (`backend/app/schemas/turn/post_turn_world.py`):**
  - Keep the ~90%+ `null` threshold and strict positive/negative `major_event` criteria unchanged.
  - Update `MajorEventSpec.evocative_title` (`max_length=80`) description and prompt instructions to require a **crisp 3–7 word evocative chronicle headline naming at least one concrete person, faction, artifact, or place, with no date prefix and no trailing period** (e.g., *"Fall of Spire Gate"*, *"Assassination of Archon Vane"*).
  - Deterministically strip trailing periods and leading date prefixes in `MajorEventSpec` / `_persist_major_event`.
- **Temporal Recall Formatting (`backend/app/db/repos/base.py`, `backend/app/engine/context/zone4_ephemeral.py`, and all lore vector callers):**
  - Define one canonical display/vector title helper in `backend/app/db/repos/base.py` (e.g., `format_lore_display_title(title, category, event_timestamp)` appending ` [{date_or_timestamp}]` when `category == "history"` and `event_timestamp` is present, paired with `format_lore_vector_fields(...)`), used uniformly across all vector precompute, blob-cache lookup, and upsert callers so Zone 2 GraphRAG `RecalledMemoryItem.title` includes the date without cache misses.
  - Apply `format_lore_display_title` in `backend/app/engine/context/zone4_ephemeral.py` when formatting `<local_lore>` and `<container_lore>` bullets so characters always see *when* a `history` entry occurred without adding extra always-on prompt blocks.

### FR-4: Codex & GM Talk Authoring UI
- **World & Campaign Codex (`CodexLoreEditor.tsx`, `CodexMasterPane.tsx`, `MapLoreSection.tsx`, `CodexLocationDetail.tsx`, `worldInspectorActions.ts`):**
  - Display a clean date badge (derived from `event_timestamp`, full timestamp in detail/tooltip) and a **`Major Event`** amber badge on `history` entries in Codex lists, read-only detail cards, and `MapLoreSection` cards.
  - When editable (World Editor or Campaign GM Mode) and `category === "history"`:
    - Render an **`Event Date / Timestamp`** text input (`maxLength={64}`, placeholder `"e.g. 2094-11-14 21:30 or Year 412, 3rd Frostfall"`).
    - Render a **`Major Event`** checkbox toggle (omitted for L1 Containers).
  - Automatically clear `event_timestamp` and `is_major_event` in client state if the user switches `category` away from `"history"`, and flush/sanitize both fields in `worldInspectorActions.ts` and `MapLoreSection.tsx`.
- **GM Talk "Save to Codex" (`GmCodexProposalCard.tsx`, `backend/app/schemas/gm.py`, `backend/app/routers/campaign_routes/gm_routes.py`, `spatial_routes.py`, `schemas_and_gate.py`):**
  - Extend `GmWorldLoreDraftLLMOutput`, `GmCodexProposal`, `CampaignWorldLoreEntryUpsertRequest`, and frontend `GmCodexProposal` type with optional `event_timestamp: str | None = None` and `is_major_event: bool = False` (defaulting `None` / `False` on LLM draft).
  - In `GmCodexProposalCard.tsx`, when the edited `category === "history"`, render an optional **`Event Date / Timestamp`** input (placeholder showing current `worldTimestamp` if available) and **`Mark as Major Event`** checkbox before confirming save, persisting both via `upsertCampaignWorldLoreEntry` -> `aupsert_campaign_world_lore_entry`.

### FR-5: Story Modal (`Major Events` Tab) & Codex Deep-Link
- **Projection (`frontend/src/components/story/storyMajorEvents.ts`):**
  - Collect:
    1. Active-branch `turn_nodes.post_turn.major_event` records (paired with live World or Location `LoreNode` by `lore_node_id` / `origin_lore_id` / `created_at_turn_id`, preferring live `LoreNode` title/content/keywords/`event_timestamp`, and omitting items whose linked `LoreNode` was tombstoned/deleted or reclassified away from `history`).
    2. Active-branch `is_major_event` `LoreNode`s from both `bundle.world_lore_nodes` and `bundle.visible_locations[*].lore_nodes` not already paired with a `post_turn.major_event`.
  - Group into **`priorHistory`** (`turnId === ""`, i.e., inherited base-world or unanchored milestones, sorted chronologically ascending by `eventTimestamp` with undated entries first and title tie-breaker) and **`thisCampaign`** (`turnDepthIndex > 0`, sorted ascending by `turnDepthIndex`).
- **UI (`StoryModal.tsx` + extracted `StoryMajorEventsTab.tsx`):**
  - Render **`Prior World History`** and **`This Campaign`** section headers only when both groups have at least one item.
  - Display a clean date badge (extracted date label from `eventTimestamp` or `dateLabel`) alongside scope (`World` or `<Location Name>`) and **`Prior History`** (when `turnId === ""`) or **`Turn #N`** badge.
  - Keep click-to-expand/collapse accordion behavior on the header button; place a sibling quick-open **`Open in Codex`** icon button in the flex header row (never nesting `<button>` inside `<button>`) and a prominent **`Open in Codex`** action button in the expanded body.
  - For `Prior History` items in GM Mode, show an **`Edit / Remove in Codex`** action via `Open in Codex` (since they have no `turnId`); for active-campaign items, keep inline GM Edit (adding `Event Date / Timestamp` field) and Delete / Delete & Revert.
- **Deep-Linking & Return Navigation (`appShell.ts`, `mechanics.ts`, `useCampaignShellModals.ts`, `CampaignModalsHost.tsx`, `WorldInspectorModal.tsx`, `useWorldInspectorState.ts`, `useWorldCodexState.ts`, `WorldCodexTab.tsx`, `CodexDetailPane.tsx`, `CodexLocationDetail.tsx`):**
  - Extend `CodexReturnTarget` with `{ kind: "story_major_events"; label: string }`.
  - Extend `CodexFocusRequest` with optional `returnTarget?: CodexReturnTarget | null` on `"lore"` requests and add `{ kind: "location"; locationId: string; loreId?: string; returnTarget?: CodexReturnTarget | null; nonce: number }`.
  - Clicking **`Open in Codex`** closes `StoryModal` and opens `WorldInspectorModal` on the `codex` tab focused on that World `LoreNode` or Location (expanding all ancestor containers of `locationId` in `expandedContainerIds`, selecting `loc:<locationId>`, and scrolling/highlighting `loreId` inside `CodexLocationDetail` -> `MapLoreSection`). Gracefully handle legacy `location` Major Events with `loreNodeId === null` by opening that Location in Codex without requiring `loreId`.
  - Generalize `codexReturnTarget` in `useWorldCodexState.ts` and `WorldCodexTab.tsx` so **`Return to Story · Major Events`** renders regardless of active section (`history_culture` or `locations`), closing `WorldInspectorModal` and reopening `StoryModal` on `major_events`.

### FR-6: Save World from Campaign — Sequel Continuity & Temporal Cutoff
- **Preserve `is_major_event` & `event_timestamp` (`backend/app/db/repos/worlds/save_from_campaign_preview.py` & `save_from_campaign.py`):**
  - `_strip_lore_provenance` preserves `is_major_event` and `event_timestamp` instead of hardcoding `is_major_event = False`.
  - Identify **campaign-created** Major Events via `ln.is_major_event and (ln.campaign_id is not None or ln.created_at_turn_id is not None)` across **both** World lore and Location lore:
    - `include_major_events = False` skips only *campaign-created* Major Events while keeping inherited base-world `is_major_event` milestones intact (subject to the temporal cutoff).
    - `counts.major_events` and preview metrics reflect **spoiler-masked** player-visible entities when `unlock_lore = False` (via `_project_player_visible_preview`) and full entities when `unlock_lore = True`.
- **Temporal Causality Cutoff (`<= target_starting_timestamp`):**
  - Add `allow_future_history: bool = False` to `CampaignSaveWorldRequest`.
  - Compute `target_starting_timestamp = leaf_snap.world_timestamp` if `use_current_clock` else `base_world.global_rules.starting_timestamp`.
  - Filter every `history` `LoreNode` across World, Location, and L1 Container scopes when `not allow_future_history`:
    - If `event_timestamp` is `None`/empty: **keep** (undated lore).
    - If both `event_timestamp` and `target_starting_timestamp` parse canonically (`YYYY-MM-DD HH:MM` or date-only `YYYY-MM-DD`): keep iff `<=` target (for date-only `event_timestamp`, compare `event_date <= target_dt.date()`).
    - If either is an unparseable custom/fantasy calendar: **provenance fallback** — keep exact string matches and base-world entries (`created_at_turn_id is None and campaign_id is None`), exclude campaign-created entries when `use_current_clock = False`.
  - Return exact spoiler-safe preview counts (`future_history_excluded_counts` for the 4 `(include_major_events, use_current_clock)` combinations) so `SaveWorldFromCampaignModal` computes the exact excluded count instantaneously as the user toggles checkboxes.
- **Modal UX (`frontend/src/components/SaveWorldFromCampaignModal.tsx`):**
  - Checking **`Include Major Events`** when **`Advance starting clock`** is unchecked auto-checks **`Advance starting clock`** (remaining user-uncheckable).
  - Whenever `excludedFutureHistoryCount > 0` for the current toggle state, reveal **`Include history dated after starting clock (time-travel / alternate timeline)`** with the exact count (`({count} excluded by {targetClock})`) and, if `Advance starting clock` is off, a subtle hint to enable it.
  - Clarify in the exclusion note that the clock cutoff applies to dated `history` lore while branch map/location state snapshots as-is.

### FR-7: `.zcc` Serialization, In-App Mechanics & Wiki Docs
- **`.zcc` Export/Import (`backend/app/services/zcc/media_and_serialization.py`, `ingest_worlds.py`, `campaign_export.py`, `campaign_ingest_structure.py`):**
  - Serialize and restore `event_timestamp` and `is_major_event` on World, Location, and Container (`is_major_event = 0`) `lore_nodes` in both single-world and campaign `.zcc` bundles (defaulting `None` / `False` on legacy archives). Note that `ingest_worlds.py` must insert **both** `is_major_event` and `event_timestamp`.
- **In-App Game Mechanics (`frontend/src/components/world/mechanics/mechanicsCatalog.ts`):**
  - Update the `timelines-major-events` article to document History Lore linking, Location Major Event `LoreNode`s, `Open in Codex`, `Prior World History` inheritance, and the Save World temporal cutoff / time-travel override.
- **User-Facing Wiki (`../cybercantina-wiki`, applied at merge time):**
  - Document all user-facing changes across the affected guide pages in `PLAN.md`.
