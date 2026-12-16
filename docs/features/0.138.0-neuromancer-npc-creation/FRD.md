---
feature: neuromancer-npc-creation
target_version: 0.138.0
document_type: frd
status: completed
last_updated: 2026-12-16
---

# Feature Requirements Document (FRD)
## Neuromancer NPC Creation (Campaign GM Talk & Workspace World Cast)

**Status:** Completed (`v0.138.0`)  
**Worktree:** `.worktrees/neuromancer-npc-creation` (`feat/neuromancer-npc-creation`)  
**Companion Docs:** [REVIEW.md](./REVIEW.md) · [PLAN.md](./PLAN.md)

---

## 1. Problem Statement & Scope

During active campaigns, players and GMs frequently improvise memorable secondary NPCs—dock guards, informants, clinic medics, fixers—directly in narrative turns before creating formal character records for them. Today, promoting an improvised NPC mid-campaign requires leaving the conversation, manually authoring a new character in the Character Wizard or World Cast Quick-Edit, and separately running `+ Add Character` (`v0.73.0`) without automated grounding in prior turns or a way to suppress redundant arrival cues for NPCs already in the scene. Meanwhile, **Workspace Neuromancer** (`v0.108.0`–`v0.129.0`) can inspect and edit existing `world_bundled` characters, but cannot propose creating new bundled cast members inside an existing owned World.

This feature closes both gaps while preserving CyberCantina's base-world isolation and Two-Neuromancer architectural boundaries:

1. **Campaign GM Talk ("Neuromancer") — Grounded Mid-Campaign NPC Creation (Create-Only):**
   - Upgrades `search_campaign_turns` (instead of adding a redundant search tool) with word-boundary matching, centered keyword-in-context (KWIC) excerpts, and chronological/first-appearance retrieval so Neuromancer can reliably locate character mentions across long branches.
   - Adds `propose_campaign_npc` (up to **3** proposals per turn, sharing `MAX_GM_PROPOSALS_PER_TURN = 3`) producing editable confirmation cards (`GmCharacterProposalCard`) with inline editing of Quick-Edit, `memory_shards`, and placement fields (`location_id`, `entry_mode`, optional arrival-cue suppression, initial want/plan/objective).
   - Stores created NPCs with `character_scope = 'world_bundled'` and `origin_campaign_id = campaign.id` so they behave **identically to `world_bundled` cast at runtime** (pre-cognition wake-up gate, dormant fast-path, `address_aliases`, `Here`-only discovery, auto-promotion on party/appointment, discovery-gated Codex `"World Cast / Locals"`, remote `@` mentions, `"Copy to Library"`) while remaining **strictly isolated to their originating campaign** until explicitly promoted via **`Save World from Campaign`**.
2. **Workspace Neuromancer — Out-of-Campaign World-Cast Creation:**
   - Adds `propose_world_cast_create` (up to **3** proposals per turn, sharing `MAX_PROPOSALS_PER_TURN = 3`) using the same compact Quick-Edit character schema + `default_starting_location_id` to propose new base `world_bundled` characters (`origin_campaign_id = NULL`) inside an existing owned active World via `WorkspaceGmProposalCard` (`operation = "create"`, `target_scope = "world_bundled"`).

### Non-Goals
- Mid-campaign editing of existing character sheets via Campaign GM Talk (remains strictly create-only to preserve CoW snapshot immutability).
- Creating top-level `library` characters or brand-new Worlds via Workspace Neuromancer.
- Generating portraits/media assets or off-screen `MovementPlan` routines/routes inside the creation proposal tool (use existing `propose_movement_plan` or Inspector afterward).
- Adding a standalone `"Save to World Cast"` button inside the live campaign Codex (promotion to base World Cast happens strictly through `Save World from Campaign`).
- Retroactively mutating historical `turn_nodes` or `character_states` when promoting an already-mentioned NPC.

---

## 2. Core Architectural Invariants

1. **Campaign-Isolated Bundled Cast (`origin_campaign_id`):**
   - Reuse `character_scope = 'world_bundled'` and add nullable `origin_campaign_id TEXT NULL REFERENCES campaigns(id) ON DELETE CASCADE` on `characters` (enforcing `origin_campaign_id IS NULL OR character_scope = 'world_bundled'` in SQLite and Pydantic).
   - **Runtime parity:** `bundled_activation.py`, Phase 1–5 turn execution, `Here`-only visibility, party/appointment auto-promotion, Codex `"World Cast / Locals"`, remote `@` mentions, and `"Copy to Library"` treat `origin_campaign_id IS NOT NULL` identically to base `world_bundled` cast.
   - **Base-world isolation:** All base-world queries and mutations (`list_characters` default `include_campaign_created=False`, `list_world_cast`, `count_active_bundled_cast_conn`, `worlds/read.py` `bundled_cast_count`, `worlds/update.py` default-location/routine queries, `worlds/update_graph.py`, `clone_world_bundled_cast_conn`, `mark_world_cast_pending_deletion_conn`, `db/seed_updates.py`, `world_cast.py` edit/delete guards, `NewCampaignModal`, World Sheet `Cast`, single-world `.zcc` exports, and `workspace_gm/character_lookup.py` + `mentions.py`) strictly filter `origin_campaign_id IS NULL` so campaign-born NPCs never leak into base worlds, future campaigns, or world exports. (`prune_unreferenced_world_bundled_cast_conn` intentionally does **not** filter `origin_campaign_id IS NULL` so any unreferenced `world_bundled` row is cleaned up safely before `DELETE FROM worlds`.)
   - **CoW preservation:** `update_character` and `restore_character_version` (`db/repos/character_versions.py`) preserve `origin_campaign_id` across versions/forks so a campaign-created NPC never loses `origin_campaign_id`.
2. **Promotion Strictly via `Save World from Campaign` (and `"Copy to Library"`):**
   - `Save World from Campaign` exposes an opt-in checkbox **`Include campaign-created cast (N)`** (default **ON** when active-branch campaign-created NPCs exist) that clones active-branch `origin_campaign_id = campaign.id` NPCs onto the saved/updated world (`save_as` **and** `update_existing`) with `origin_campaign_id = NULL`, remapped `default_starting_location_id` and artifact `lore_id`s, copied `character_shard` vectors, and copied media.
   - Live campaign Codex keeps `"Copy to Library"` only (no standalone `"Save to World Cast"` button).
3. **Player Mode & GM Mode Parity + Spoiler Boundary:**
   - Campaign NPC creation works in **both** Player Mode (`!unlock_lore`) and GM Mode (`unlock_lore = True`).
   - In Player Mode, Neuromancer grounds only on visible non-secret context and placement is restricted to `non_secret_reachable_location_ids` (`403 Forbidden` server-side if a secret or unreachable location is submitted). Any proposal staged while GM Mode was ON targeting a secret room has its location redacted when viewed in Player Mode and cannot be confirmed until reassigned to a visible location (`403`).
   - In GM Mode, prompt policy instructs Neuromancer **not** to leak GM-only `<cognition>` or world secrets the NPC would not plausibly know into `core_persona` or `memory_shards`.
4. **Historical Immutability & Epistemic Continuity:**
   - Never mutate historical `turn_nodes` or prior `character_states`.
   - Ground prior campaign encounters (including earlier rooms/stays) into **1–3 concise `memory_shards`** embedded as `character_shard` vectors on confirmation.
   - Same-room placement supports `entry_mode` (`"arrived"` vs. `"present_for_stay"`) plus `suppress_arrival_cue: bool = False` so `join_meta.arrival_cue_pending` can be kept `False` when promoting an already-established local in the current room.
   - Confirming a same-room NPC immediately unions the new `character_id` into `leaf_turn.world_snapshot.met_character_ids`; undoing a same-turn add reconciles `met_character_ids` back to `parent_turn` when the character was not previously met.
5. **Non-Spoiler Duplicate Collision Guard:**
   - Neuromancer checks visible characters with `get_campaign_entity(kind="character", ...)` before proposing.
   - On proposal creation (and reload/edit), the backend checks proposed `name` and `address_aliases` against **all** enrolled campaign characters (including un-met hidden `world_bundled` locals in Player Mode) and attaches a soft non-spoiler `duplicate_name_warning: str | None` banner on the confirmation card (e.g., *"A character with a matching name or alias already exists in this campaign's cast. You can rename or confirm anyway."*), never exposing the hidden NPC's bio, location, or scope details.
6. **Create-Only Campaign Boundary & Clean Lifecycle Pruning:**
   - Campaign GM Talk remains strictly create-only (zero mid-campaign editing of existing characters).
   - Same-turn undo (`DELETE /api/campaigns/{campaign_id}/characters/{character_id}`) and `delete_campaign` cleanly delete unreferenced `origin_campaign_id = campaign_id` characters, their `vector_entries`, and character media directories without leaving orphaned files or rows.
7. **Compact Quick-Edit Schema, Layering & Batch Caps:**
   - Both `propose_campaign_npc` and `propose_world_cast_create` share a pure schema-only normalization/hydration helper (`backend/app/engine/npc_draft_hydration.py` -> `WorldCastCreatePayload`, registered in `backend/tach.toml` with `depends_on = ["app.schemas"]`), hydrated into `CharacterWizardDraft` by `app.db` via `build_character_draft_from_world_cast_payload`.
   - Off-screen routines/routes are excluded from creation proposals (users use `propose_movement_plan` or Inspector afterward).
   - Both surfaces allow up to **3** creation proposals per turn (`MAX_GM_PROPOSALS_PER_TURN = 3` in Campaign GM Talk; `MAX_PROPOSALS_PER_TURN = 3` in Workspace Neuromancer).

---

## 3. Functional Requirements

### FR-1: Schema, Migration (`m0013_neuromancer_npc_creation.py`) & Lifecycle Isolation
- **`characters` table (`schema.sql`, `legacy_pre_ddl.py`, `legacy_columns.py`, & `m0013`):**
  - Add `origin_campaign_id TEXT NULL REFERENCES campaigns(id) ON DELETE CASCADE` inside `_ensure_pre_ddl_characters` (`legacy_pre_ddl.py`) before `schema.sql` runs `CREATE INDEX IF NOT EXISTS idx_characters_origin_campaign ON characters(origin_campaign_id)`.
  - Enforce `CHECK (origin_campaign_id IS NULL OR character_scope = 'world_bundled')` in `schema.sql` plus `INSERT`/`UPDATE` triggers in `m0013` (matching `m0010`).
- **`gm_chat_messages` table (`schema.sql`, `m0013`, `legacy_columns.py`):**
  - Add `character_proposals_json TEXT NOT NULL DEFAULT '[]'`.
- **Character Schemas (`backend/app/schemas/character/records.py`):**
  - Add `origin_campaign_id: str | None = None` to `CharacterRecord`, validator enforcing `character_scope == 'world_bundled'` when set, and include `"origin_campaign_id"` in `CANONICAL_CHARACTER_RECORD_KEYS`.
- **Base-World Filtering (`origin_campaign_id IS NULL`) & CoW Preservation:**
  - `list_characters` (`db/repos/characters.py`) adds `include_campaign_created: bool = False`, filtering `origin_campaign_id IS NULL` by default; `list_world_cast` (`repos/world_cast.py`), `count_active_bundled_cast_conn` / `clone_world_bundled_cast_conn` / `mark_world_cast_pending_deletion_conn` (`repos/worlds/cast_lifecycle.py`), `worlds/read.py`, `worlds/update.py`, `worlds/update_graph.py`, `db/seed_updates.py`, `workspace_gm/character_lookup.py`, and `services/zcc/world_cast_io.py` require `origin_campaign_id IS NULL`.
  - `world_cast.py` (`update_world_bundled_character` / `aupdate_world_bundled_character`) and `routers/world_cast.py` (`DELETE /api/worlds/{world_id}/cast/{character_id}`) reject `orig.origin_campaign_id is not None` with `DomainBadRequestError` / `HTTP 400`.
  - `db/repos/character_versions.py` preserves `origin_campaign_id` on `update_character` and `restore_character_version`.
  - `prune_unreferenced_world_bundled_cast_conn` does **not** filter `origin_campaign_id IS NULL` so any unreferenced `world_bundled` row is cleaned up safely before `DELETE FROM worlds`.
- **Campaign Delete & Same-Turn Undo Cleanup (`backend/app/db/repos/campaign_bundled_helpers.py`):**
  - In `delete_campaign` / `_delete_campaign_rows` (`repos/base.py` & `repos/campaigns.py`), collect `origin_campaign_id = campaign_id` character IDs before deleting the campaign, delete their `vector_entries` (`character_id IN (...)`) and `characters` rows, and unlink their character media directories (`_delete_character_media`).
  - In `remove_leaf_added_character`, reconcile `leaf_turn.world_snapshot.met_character_ids` against `parent_turn` (removing `character_id` when not already met before the leaf turn), and when zero turn references remain for `(campaign_id, character_id)` and `origin_campaign_id == campaign_id`, hard-delete its `characters` row, `vector_entries`, and character media directory cleanly.
- **Campaign `.zcc` Export & Import (`services/zcc/`):**
  - Export campaign-created `world_bundled` characters alongside the campaign bundle with `origin_campaign_id` preserved.
  - On campaign `.zcc` import, preserve `origin_campaign_id` intent across `ingest_personas_characters.py` and stamp `origin_campaign_id = new_camp_id` once `campaign_ingest_structure.py` creates the imported campaign ID; on standalone world/character imports, strip/ignore any stale `origin_campaign_id` (skipping campaign-private NPCs outside campaign `.zcc` imports so they do not silently merge into base worlds).

### FR-2: `search_campaign_turns` Grounding Upgrade
- Upgrade `_tool_search_campaign_turns` (`backend/app/engine/gm_tools/world_and_turns.py`) and its schema in `definitions.py`:
  - Add optional `order: Literal["relevance", "chronological"] = "relevance"` and `exact_phrase: bool = False`, and allow `limit` up to `10` (default `5`).
  - Match query phrases/tokens using Unicode word boundaries instead of naive substring `tok in hay` so `"Sal"` does not match `"salvage"`.
  - Replace head-truncation (`_format_turn_prose_snippet(..., max_chars=550)`) with **centered KWIC (keyword-in-context) excerpt windows** around matched terms (up to 2–3 focused windows per hit within ~650 chars), preserving player prompt + prose attribution and `unlock_lore` cognition gating.
  - When `order == "chronological"`, sort matching turns ascending by `depth_index`; when `order == "relevance"` and total matches exceed `limit`, preserve the earliest matching turn (`first_matching_turn` / reserved slot) so first appearances in long campaigns are not buried by recency.

### FR-3: Shared Compact NPC Draft Hydration & Campaign GM Tool (`propose_campaign_npc`)
- **Pure Schema-Only Hydration Helper (`backend/app/engine/npc_draft_hydration.py`):**
  - Defines the compact Quick-Edit fields shared by Campaign GM Talk and Workspace Neuromancer:
    - `name` (`str`, 1..120)
    - `tagline` (`str`, 1..240)
    - `address_aliases` (`list[str]`, normalized via `normalize_address_aliases`)
    - `species` (`str`, default `"Human"`)
    - `pronouns` (`str`, default `""`)
    - `sex` (`str`, default `""`)
    - `age` (`str`, default `""`)
    - `core_persona` (`str`, min_length=1)
    - `voice_anchors` (`list[VoiceAnchor]`, 1–3 grounded lines, ideally verbatim from prior turns if the NPC already spoke)
    - `temperament_archetype` (`str`, validated against `TEMPERAMENT_ARCHETYPE_OPTIONS` / `coerce_temperament_archetype`)
    - `distinctive_features` (`list[str]`, optional concise appearance cues)
    - `personality_traits` (`list[str]`, optional concise trait tags)
    - `communication_style` (`list[str]`, optional concise style cues)
    - `equipped` (`list[ItemInstance]` / item names, optional concise worn/held items)
    - `memory_shards` (`list[MemoryShard]`, 1–3 grounded memories summarizing prior encounters or world canon)
  - Returns a validated `WorldCastCreatePayload` (pure `app.schemas` dependency only; callers pass it to `repo.create_world_bundled_character` / `build_character_draft_from_world_cast_payload` inside `app.db`).
- **Campaign GM Proposal Schemas (`backend/app/schemas/gm.py`):**
  - `GmCharacterProposalDraft`: embeds the compact Quick-Edit fields plus campaign placement & mind-state:
    - `location_id: str`
    - `location_name: str = ""`
    - `entry_mode: Literal["arrived", "present_for_stay"] = "arrived"`
    - `suppress_arrival_cue: bool = False`
    - `arc_objective_summary: str | None = None`
    - `arc_objective_deadline: str | None = None`
    - `active_want: str | None = None`
    - `active_plan: str | None = None`
    - `source_turns: list[int] = Field(default_factory=list)`
    - `rationale: str = ""`
  - `GmCharacterProposal`: `proposal_id`, `status: Literal["pending", "confirmed", "cancelled"] = "pending"`, `draft: GmCharacterProposalDraft`, `duplicate_name_warning: str | None = None`, `created_character_id: str | None = None`, `resolved_at: str | None = None`.
  - `GmCharacterProposalConfirmRequest`: `{ draft: GmCharacterProposalDraft | None = None }`.
  - Add `character_proposals: list[GmCharacterProposal] = Field(default_factory=list)` to `GmChatMessage`.
- **Tool Execution & Loop (`backend/app/engine/gm_tools/character_tools.py`, `definitions.py`, `loop.py`):**
  - Register `propose_campaign_npc` in `GM_TOOL_DEFINITIONS` with explicit `required` properties on the tool schema so local constrained decoders do not skip core keys.
  - Validate placement (`location_id` resolves to an active branch location; if `!vis.unlock_lore`, must be in `non_secret_reachable_location_ids`; if `location_id != active_location_id`, force `entry_mode = "arrived"` and `suppress_arrival_cue = False`).
  - Run non-spoiler duplicate collision check against *all* enrolled active-branch characters (matching `name` or `address_aliases` case-insensitively) and populate `duplicate_name_warning` when matched.
  - Enforce `MAX_GM_PROPOSALS_PER_TURN = 3` across all proposals emitted in a turn.
  - Persist `character_proposals` on `gm_chat_messages` (`gm_chat.py`) and stream SSE event `character_proposals` (`loop.py`, `gm_routes.py`, `gm_spatial_access_routes.py`).
  - Update `GM_TOOLS_SYSTEM_ADDENDUM`: instruct Neuromancer to inspect turns (`search_campaign_turns`), Codex (`search_world_codex`), and visible entities (`get_campaign_entity`) before proposing; ONLY invoke `propose_campaign_npc` on explicit player request; keep creation strictly create-only; and avoid leaking GM-mode `<cognition>` or secret lore into the NPC's `core_persona` or `memory_shards`.

### FR-4: Campaign GM Character Proposal Routes & Masking (`gm_character_routes.py`)
- **`POST /api/campaigns/{campaign_id}/gm/character-proposals/{proposal_id}/confirm`:**
  - Acquires `owned_campaign_turn_lock(campaign_id, current_user.id)`.
  - Loads active-branch `bundle`, verifies proposal exists on `valid_turn_ids` and `status == "pending"` (`404`/`409`), and verifies `not leaf_turn.telemetry.phase5_pending` (`409`).
  - Validates confirmed/edited `draft`:
    - `location_id` must belong to `bundle` world's active branch locations (`422` if invalid) and, when `!unlock_lore`, must be in `non_secret_reachable_location_ids` (`403 Forbidden`).
    - `entry_mode == "present_for_stay"` requires `location_id == active_location.id` (`422`).
  - Hydrates `WorldCastCreatePayload` -> `CharacterWizardDraft` (`default_starting_location_id = None`, `default_routine = None`, `character_scope = "world_bundled"`, `origin_campaign_id = campaign.id`) and creates the character via `await repo.acreate_character_from_draft(...)` so `memory_shards` are embedded as `character_shard` vectors.
  - Enrolls onto `leaf_turn` via `add_character_to_campaign(..., suppress_arrival_cue=draft.suppress_arrival_cue)` (storing `join_meta.arrival_cue_pending = (draft.entry_mode == "arrived" and draft.location_id == active_location.id and not draft.suppress_arrival_cue)` and unioning `new_char.id` into `leaf_turn.world_snapshot.met_character_ids` when `draft.location_id == active_location.id`).
  - Updates proposal status to `"confirmed"`, records `created_character_id` and `resolved_at`, and returns `{ "proposal": ..., "bundle": <slim CampaignStateBundle> }`.
- **`PATCH /api/campaigns/{campaign_id}/gm/character-proposals/{proposal_id}`** (matching `gm_proposal_routes.py` / `gm_chapter_routes.py` / `gm_spatial_access_routes.py` `GmProposalActionRequest` contract):
  - Accepts `GmProposalActionRequest` (`status="cancelled"` to cancel, or draft edits while `"pending"`, recomputing `duplicate_name_warning` non-spoileringly).
- **Player-Mode Masking (`mask_gm_character_proposals_for_bundle`):**
  - If a proposal was staged while GM Mode was ON targeting a secret/unreachable location and is later fetched in Player Mode (`!unlock_lore`), redact `draft.location_id = ""`, `draft.location_name = "Hidden location (GM Mode required)"` (preserving user-editable fields so they can reassign a visible location or switch GM Mode back ON).

### FR-5: `Save World from Campaign` Promotion (`save_from_campaign*` & `SaveWorldFromCampaignModal.tsx`)
- **Preview (`save_from_campaign_preview.py` & `schemas/world/save_from_campaign.py`):**
  - Count active-branch campaign-created NPCs present in `leaf_turn.character_states` where `origin_campaign_id == campaign.id` and `pending_deletion == 0` and expose `campaign_created_cast_count: int = 0` directly on `CampaignSaveWorldPreviewResponse` alongside `bundled_cast_count: int = 0`.
- **Request & Dual-Mode Materialization (`schemas/world/save_from_campaign.py` & `save_from_campaign.py`):**
  - Add `include_campaign_created_cast: bool = True` to `CampaignSaveWorldRequest`.
  - When `include_campaign_created_cast` is `True`, execute promotion in **both** `mode == "save_as"` (`_persist_save_as_world`) **and** `mode == "update_existing"` (after `self.update_world(...)`, remapping onto `updated_world`'s locations/artifacts and reloading `self.get_world(updated_world.id, base_only=True)` so `bundled_cast_count` reflects the promoted cast):
    - Clone each active-branch campaign-created NPC onto `target_world_id` as base `world_bundled` cast (`origin_campaign_id = None`), setting `default_starting_location_id` to the remapped `location_id` of their `leaf_turn` state (or `join_meta.join_location_id`) if that location exists in `target_world_id` (`None` otherwise), remapping artifact item `lore_id`s, copying `character_shard` vectors, and copying character media (`_reconcile_character_media_for_id`).
- **Frontend (`frontend/src/components/SaveWorldFromCampaignModal.tsx`):**
  - When `preview.campaign_created_cast_count > 0`, show checkbox **`Include campaign-created cast ({N})`** (default **ON**).

### FR-6: Workspace Neuromancer World-Cast Creation
- **Tool Definition (`tool_schemas.py` & `tools.py`):**
  - Add `propose_world_cast_create` to Workspace Neuromancer's tool catalog:
    - Required arguments: `world_id_or_name`, `summary`, plus the shared compact Quick-Edit character fields (`name`, `tagline`, `address_aliases`, `species`, `pronouns`, `sex`, `age`, `core_persona`, `voice_anchors`, `temperament_archetype`, `distinctive_features`, `personality_traits`, `communication_style`, `equipped`, `memory_shards`), optional `default_starting_location_id` (or location name, resolved against active base locations in that world), and `rationale`.
  - Enforce `MAX_PROPOSALS_PER_TURN = 3` (sharing turn budget with existing proposal tools).
- **Proposal Builder & Applier (`backend/app/engine/workspace_gm/world_cast_create_proposals.py`):**
  - Resolves owned active target World (returning curated error if missing/archived or if world CoW-forked/deleted before apply -> `409 Conflict` on `/apply`).
  - Emits a `WorkspaceGmProposal` (`domain="asset"`, `target_kind="character"`, `operation="create"`, `target_id=None`, `target_label=draft.name`, `target_scope="world_bundled"`, `target_world_id=world.id`, `target_world_name=world.name`, `base_snapshot_hash=<active_world_id_hash>`).
  - Builds `WorkspaceGmChangeItem` entries compatible with `WorkspaceGmChangeRow.tsx` and capped to `MAX_CHANGES_PER_PROPOSAL = 15`:
    - Scalar/string-list fields use `value_kind = "string" | "multiline" | "string_list"`.
    - Each `VoiceAnchor`, `MemoryShard`, and `equipped` item is emitted as an individual `WorkspaceGmChangeItem(op="add_item", value_kind="object", ...)` (never a `list[dict]`).
    - Omit empty/default optional fields and bound structured items so total `changes <= 15`.
    - Required core fields (`name`, `tagline`, `core_persona`) cannot be unchecked on the card and are validated server-side on `/apply` (`ProposalValidationError` 400).
  - Notes duplicate cast names in the world softly in `summary` / `change.rationale` without blocking creation.
  - On `/apply`, verifies target world is still active and matches `base_snapshot_hash` (`ProposalConflictError` 409 if soft-deleted or CoW-forked), reconstructs & validates `WorldCastCreatePayload`, validates `default_starting_location_id` against active base locations of `target_world_id`, calls `await repo.acreate_world_bundled_character(...)` (`origin_campaign_id = None`), records `applied_target_id = created.id`, and returns `updated_asset = created.model_dump(mode="json")`.
- **Frontend Sync (`useWorkspaceModalSync.ts`, `workspaceGmProposalHelpers.ts`, `WorkspaceGmProposalCard.tsx`):**
  - `checkOpenModalDirtyConflict` skips `target_id` collision checks when `proposal.operation === "create"`.
  - `WorkspaceGmProposalCard.tsx` prevents unchecking required creation fields (`name`, `tagline`, `core_persona`) when `proposal.operation === "create" && proposal.target_kind === "character"`.
  - On `/apply` success for `operation === "create"` with `target_scope === "world_bundled"`, `useWorkspaceModalSync.ts` refreshes `worlds`, emits `lastBundledCharacterSync`, and bumps `syncRevisions.worldCast` **without** bumping `syncRevisions.bundledCharacter` (so an unrelated open `WorldCastQuickEditor` or `CharacterInspectorModal` is never remounted).

### FR-7: Frontend Campaign Confirmation Card & Drawer (`GmCharacterProposalCard.tsx`)
- **Types, API & Sub-Hook (`frontend/src/types/gm.ts`, `frontend/src/api/gm.ts`, `frontend/src/hooks/useGmCharacterProposals.ts`):**
  - Add `GmCharacterProposalDraft`, `GmCharacterProposal`, `GmCharacterProposalConfirmRequest`, and `character_proposals?: GmCharacterProposal[]` on `GmChatMessage`.
  - Add `confirmCharacterProposal`, `updateCharacterProposal` (`PATCH`) on `gmApi` in `frontend/src/api/gm.ts`.
  - Add dedicated `frontend/src/hooks/useGmCharacterProposals.ts` (matching `useGmMovementProposals.ts` / `useGmSpatialAccessProposals.ts`) and compose it into `useGmTalk.ts` / `gmTalkTypes.ts`.
- **Component (`frontend/src/components/chat/GmCharacterProposalCard.tsx`):**
  - Renders an editable card inside `GmTalkDrawer` for pending `character_proposals`:
    - Displays soft non-spoiler warning banner when `proposal.duplicate_name_warning` is set.
    - Inline-editable Quick-Edit fields: `Name`, `Role / Tagline`, `Address Aliases` (`TagChipsInput`), `Species`, `Pronouns`, `Temperament` (`TEMPERAMENT_ARCHETYPE_OPTIONS` select), `Core Persona` (`textarea`), `Voice Anchors` (add/edit/remove quote rows), `Memory Shards` (add/edit/remove title/content/keywords rows using `TagChipsInput` for keywords), and collapsible details (`Distinctive Features`, `Traits`, `Communication Style`, `Equipped`, `Arc Objective`, `Scene Want`, `Action Plan`).
    - Placement selector populated with `bundle.visible_locations` (highlighting `active_location`); when `location_id === active_location.id`, renders `entry_mode` toggle (`"arrived"` vs. `"present_for_stay"`) plus `"Suppress 'just arrived' cue (already in scene)"` checkbox.
    - Provenance `source_turns` chips (`Turn N`).
    - **Confirm & Add NPC** and **Cancel** buttons; on confirm, updates `activeCampaignBundle` immediately so the new NPC appears in `Here` / `Elsewhere` / `World Cast / Locals` (with existing `v0.73.0` `"Remove (added this turn)"` undo available on `leaf_turn`).
  - Resolved states (`confirmed` / `cancelled`) delegate to `GmProposalResolvedDetails.tsx` with concise summary.
- **Styling (`frontend/src/styles/05h-gm-character-proposals.css`):**
  - Imported in `frontend/src/styles.css` under `@layer features` before `15a/15b` responsive layers, using tokens from `00-tokens.css` and `.ui-*` primitives from `02-primitives.css`, with zero `!important`.

### FR-8: Mechanics Catalog, Architecture Docs & Wiki Documentation
- Update `gm-neuromancer` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and regenerate `backend/app/reference/game_mechanics_catalog.json` (`npm --prefix frontend run mechanics:export`).
- Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`).
- Plan `../cybercantina-wiki/` updates in `PLAN.md` for application at merge time.

---

## 4. Acceptance Criteria

1. **Campaign Isolation & Runtime Parity:** NPCs confirmed via Campaign GM Talk have `character_scope = "world_bundled"` and `origin_campaign_id = campaign.id`, use the pre-cognition wake-up gate, dormant fast-path, `Here`-only discovery, and `"World Cast / Locals"` Codex group, and **do not** appear in base `GET /api/worlds/{id}/cast`, `NewCampaignModal` bundled counts, single-world `.zcc` exports, or Workspace Neuromancer, and cannot be mutated via `world_cast` endpoints (`400`) or lose `origin_campaign_id` on CoW version updates.
2. **Lifecycle Pruning & `.zcc` Round-Trip:** Undoing a same-turn creation (`DELETE /api/campaigns/{id}/characters/{char_id}`) or deleting the campaign (`DELETE /api/campaigns/{id}`) deletes the `origin_campaign_id` character row, `vector_entries`, and media directory cleanly (and reconciles `met_character_ids` on same-turn undo); campaign `.zcc` export/import preserves and remaps `origin_campaign_id`, while standalone imports exclude campaign-private NPCs.
3. **`search_campaign_turns` Grounding:** Word-boundary queries avoid partial-word false positives, return centered KWIC excerpts around matched terms inside long turns, and support chronological / first-appearance retrieval.
4. **Campaign GM Talk Proposals & Permissions:** `propose_campaign_npc` supports up to 3 proposals per turn in both Player Mode and GM Mode; Player Mode rejects secret/unreachable locations (`403`) and masks GM-staged secret locations when toggled back to Player Mode; same-room confirmation supports `suppress_arrival_cue` and unions `met_character_ids`; colliding names show a soft non-spoiler warning banner without leaking hidden cast details.
5. **`Save World from Campaign` Promotion:** When active campaign-created NPCs exist, `SaveWorldFromCampaignModal` displays **`Include campaign-created cast (N)`** (default ON) and clones them onto the saved world with `origin_campaign_id = NULL`, remapped starting locations/artifacts, and copied vectors/media in **both** `save_as` and `update_existing` modes.
6. **Workspace Neuromancer Creation:** `propose_world_cast_create` stages up to 3 `operation="create"` `world_bundled` proposals per turn targeting an owned active World (each `VoiceAnchor`/`MemoryShard`/`equipped` item as its own `add_item` `object` change within `MAX_CHANGES_PER_PROPOSAL = 15`); `/apply` requires core identity fields, creates the bundled cast member (`origin_campaign_id = NULL`), rejects stale/archived worlds (`409`), and auto-refreshes `WorldCastTab` and `bundled_cast_count` without remounting unrelated cast editors.
7. **Verification Gates:** All backend (`ruff`, `pyright`, `tach`, `pytest`), frontend (`eslint`, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, `vitest`), `check_code_budgets.py --check`, and `generate_arch_docs.py --check` checks pass.
