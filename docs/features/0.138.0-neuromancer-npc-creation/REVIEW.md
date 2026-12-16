---
feature: neuromancer-npc-creation
target_version: 0.138.0
document_type: review
status: completed
last_updated: 2026-12-16
---

# Pre-Implementation Review: Traps, Risks & Mitigations
## Neuromancer NPC Creation (Campaign GM Talk & Workspace World Cast)

**Worktree:** `.worktrees/neuromancer-npc-creation` (`feat/neuromancer-npc-creation`)

---

### Trap 1: Base-World Contamination, Missed Query Sites & `legacy_pre_ddl.py` Startup Crash
- **Reality in codebase:** `characters` currently has no `origin_campaign_id`. Base-world queries span **10+ distinct sites**: `list_characters` (`db/repos/characters.py`), `list_world_cast` (`db/repos/world_cast.py`), `count_active_bundled_cast_conn` / `clone_world_bundled_cast_conn` / `mark_world_cast_pending_deletion_conn` (`db/repos/worlds/cast_lifecycle.py`), `worlds/read.py:680` (`bundled_cast_count`), `worlds/update.py:68-83` (`char_default_locs` / `char_default_routines`), `worlds/update_graph.py`, `db/seed_updates.py`, `world_cast.py` / `routers/world_cast.py`, `character_versions.py`, `workspace_gm/character_lookup.py`, and `services/zcc/world_cast_io.py`. Additionally, `schema.sql` executes `CREATE INDEX IF NOT EXISTS ...` **before** versioned `m0013` migrations run, so adding `idx_characters_origin_campaign` without updating `_ensure_pre_ddl_characters` in `db/migrations/legacy_pre_ddl.py` would crash startup on existing databases! Conversely, `prune_unreferenced_world_bundled_cast_conn` (`cast_lifecycle.py`) **must NOT** filter `origin_campaign_id IS NULL` or deleting a world would fire `ON DELETE SET NULL` against `trg_characters_world_bundled_update`.
- **Mitigation:**
  - Add `origin_campaign_id TEXT NULL` in `_ensure_pre_ddl_characters` (`legacy_pre_ddl.py`), `schema.sql`, `legacy_columns.py`, and `m0013_neuromancer_npc_creation.py`.
  - Require `origin_campaign_id IS NULL` across all base-world query/edit/export/lookup sites above (`list_characters(..., include_campaign_created=False)` by default), reject `orig.origin_campaign_id is not None` in `world_cast` update/delete (`400`), preserve `origin_campaign_id` across `character_versions.py` CoW forks/restores, and leave `prune_unreferenced_world_bundled_cast_conn` unfiltered so all unreferenced bundled rows are safely deleted prior to `DELETE FROM worlds`.
- **Verification:** Tests cover legacy DB startup pre-DDL + `m0013`, campaign-created NPC runtime visibility vs. absence from `list_world_cast` / `bundled_cast_count` / `NewCampaignModal` / Workspace Neuromancer / single-world `.zcc` export, `400` on `world_cast` mutation, CoW `character_versions` preservation, and safe world pruning.

### Trap 2: Media & Vector Leakage on Campaign Delete or Same-Turn Undo + `met_character_ids` Dangling IDs
- **Reality in codebase:** Relying on `ON DELETE CASCADE` on `characters.origin_campaign_id -> campaigns(id)` would delete `characters` rows when a campaign is deleted while **orphaning** `character_shard` rows in `vector_entries` and media directories on disk. Likewise, `remove_leaf_added_character` (`db/repos/campaigns.py`) currently does not delete `origin_campaign_id` characters or reconcile `leaf_turn.world_snapshot.met_character_ids` (which Phase 3/4 unions on same-room creation).
- **Mitigation:** Create `backend/app/db/repos/campaign_bundled_helpers.py` (`prune_campaign_origin_characters_conn`, `reconcile_leaf_met_character_ids_conn`) invoked by `_delete_campaign_rows` / `delete_campaign` and `remove_leaf_added_character`: collect `origin_campaign_id = campaign_id` character IDs, delete their `vector_entries` + `characters` rows, unlink character media directories, and reconcile `leaf_turn.world_snapshot.met_character_ids` against `parent_turn` on same-turn undo.
- **Verification:** Tests confirm `delete_campaign` and same-turn `DELETE /api/campaigns/{id}/characters/{char_id}` remove `characters`, `vector_entries`, and media dirs, and restore `met_character_ids` to `parent_turn`.

### Trap 3: Campaign `.zcc` Import Ordering (`origin_campaign_id` Remap)
- **Reality in codebase:** During `.zcc` import, `ingest_personas_characters.py` inserts characters **before** `campaign_ingest_structure.py` generates `new_camp_id` and inserts `campaigns`. Inserting an unmapped `origin_campaign_id` would fail the `REFERENCES campaigns(id)` FK, and omitting `"origin_campaign_id"` from `CANONICAL_CHARACTER_RECORD_KEYS` (`schemas/character/records.py`) would misclassify it into `unsupported_fields`.
- **Mitigation:** Add `"origin_campaign_id"` to `CANONICAL_CHARACTER_RECORD_KEYS`. On campaign `.zcc` import, insert imported campaign-created characters initially with `origin_campaign_id = NULL` while recording `pending_origin_campaign_remaps[new_char_id] = old_origin_campaign_id`, then `UPDATE characters SET origin_campaign_id = ? WHERE id = ?` inside `campaign_ingest_structure.py` right after `INSERT INTO campaigns`; on standalone non-campaign imports, skip/exclude any entry carrying non-null `origin_campaign_id`.
- **Verification:** Campaign `.zcc` round-trip test exports a campaign with a Neuromancer-created NPC, re-imports into a clean DB, and asserts `origin_campaign_id == imported_campaign.id`, plus standalone `.zcc` exclusion test.

### Trap 4: `default_starting_location_id` Rejection on Improvised Rooms & `update_existing` Promotion Drop
- **Reality in codebase:** `_validate_world_character_starting_location_id` (`db/repos/character_clone_helpers.py:39-83`) rejects `location_nodes` with `created_at_turn_id IS NOT NULL`. Also, `save_from_campaign.py` has two branches: `_persist_save_as_world` (`mode == "save_as"`) and `self.update_world(...)` (`mode == "update_existing"`). Wiring promotion only into `_persist_save_as_world` would silently drop campaign-created NPCs during `Update Existing World`.
- **Mitigation:** Campaign-created NPCs always store `default_starting_location_id = None` on `characters` and place via `character_states`. In `save_from_campaign.py`, clone active-branch campaign-created NPCs onto `target_world_id` (`origin_campaign_id = None`, remapped `default_starting_location_id`, artifacts, vectors, and media) in **both** `save_as` and `update_existing` (reloading `self.get_world(updated_world.id, base_only=True)` afterward so `bundled_cast_count` reflects promoted cast). Expose `campaign_created_cast_count` on `CampaignSaveWorldPreviewResponse` directly beside `bundled_cast_count`.
- **Verification:** Tests create a campaign NPC in an improvised room (`created_at_turn_id IS NOT NULL`) and verify both `save_as` and `update_existing` promote the NPC onto the target world with remapped `default_starting_location_id` and updated `bundled_cast_count`.

### Trap 5: Same-Room Arrival Cue & `met_character_ids` Sync
- **Reality in codebase:** `add_character_to_campaign` (`db/repos/campaigns.py:504+`) forces `arrival_cue_pending = (entry_mode == "arrived" and target_loc_id == active_location_id)` and does not update `world_snapshot.met_character_ids`.
- **Mitigation:** Add `suppress_arrival_cue: bool = False` to `add_character_to_campaign` so `arrival_cue_pending = (entry_mode == "arrived" and target_loc_id == active_location_id and not suppress_arrival_cue)`, and union `character_id` into `leaf_turn.world_snapshot.met_character_ids` whenever `target_loc_id == active_location_id` (via `campaign_bundled_helpers.py`).
- **Verification:** Tests verify `suppress_arrival_cue=True` sets `arrival_cue_pending=False` on `join_meta`, skips `_safe_recent_arrivals_cue`, and immediately adds the NPC to `met_character_ids`.

### Trap 6: Player-Mode Spoiler Leakage Across Mode Toggles & Hidden Duplicate Collisions
- **Reality in codebase:** A proposal staged while GM Mode (`unlock_lore = True`) was ON targeting a secret room would leak or bypass Player Mode if `unlock_lore` is turned OFF before viewing or confirming. Conversely, in Player Mode, un-met off-site `world_bundled` NPCs are hidden from Neuromancer (`0.129.0`).
- **Mitigation:**
  - Add `mask_gm_character_proposals_for_bundle` (matching `gm_proposal_routes.py` / `gm_spatial_access_routes.py`) to redact secret `location_id` / `location_name` when `!unlock_lore`, and enforce `403` on confirm unless reassigned to a reachable non-secret room.
  - Check duplicates server-side against *all* enrolled active-branch cast, emitting only a static non-spoiler `duplicate_name_warning`.
  - Instruct Neuromancer in `GM_TOOLS_SYSTEM_ADDENDUM` not to leak GM-mode `<cognition>` or world secrets into `core_persona` / `memory_shards`.
- **Verification:** Tests cover Player-Mode `403` on secret placement, GM->Player toggle masking on GET/PATCH/confirm, and non-spoiler `duplicate_name_warning` against a hidden un-met `world_bundled` local.

### Trap 7: Local LLM Tool-Call Schema Completeness, `WorkspaceGmChangeRow` Rendering & `MAX_CHANGES_PER_PROPOSAL`
- **Reality in codebase:**
  1. Pydantic v2 omits defaulted fields from JSON Schema `required`.
  2. `_tool_search_campaign_turns` (`world_and_turns.py:163-205`) uses naive `tok in hay` substring checks and 550-char head-truncation.
  3. `WorkspaceGmChangeRow.tsx` renders array values via `val.map((v) => String(v))`—passing `list[dict]` for `voice_anchors`, `memory_shards`, or `equipped` renders `[object Object]`! And `MAX_CHANGES_PER_PROPOSAL = 15` (`schemas/workspace_gm.py`) rejects proposals with `> 15` items.
- **Mitigation:**
  - Supply explicit `required` arrays on `propose_campaign_npc` and `propose_world_cast_create`.
  - Upgrade `search_campaign_turns` with Unicode word boundaries, centered KWIC windows (~650 chars across 2–3 windows), and chronological/earliest-hit coverage.
  - In `world_cast_create_proposals.py`, emit each `VoiceAnchor`, `MemoryShard`, and `equipped` entry as its own `WorkspaceGmChangeItem(op="add_item", value_kind="object", ...)`, omit empty/default optional fields, cap structured items so total `changes <= 15`, lock required creation checkboxes (`name`, `tagline`, `core_persona`) in `WorkspaceGmProposalCard.tsx`, and validate them server-side on `/apply`.
- **Verification:** Tests verify KWIC centering, word-boundary exclusion, `changes <= 15` with `value_kind="object"` items, and `400` if required creation fields are omitted on `/apply`.

### Trap 8: `backend/tach.toml` Layering & Code-Size Budgets (`<= 800` LOC / Ratchet)
- **Reality in codebase:**
  1. `backend/tach.toml` enforces strict module dependencies—an unregistered `app.engine.npc_draft_hydration` module or importing `app.db` from `app.engine.npc_draft_hydration` fails `tach check`.
  2. `scripts/check_code_budgets.py --check` enforces `<= 800` LOC per file and `<= 150` LOC per Python function (while `campaigns.py` is 1,012 LOC and `useGmTalk.ts` is 914 LOC—both over 800/ratcheted—and `GmTalkDrawer.tsx` is 772, `gm_routes.py` 746, `WorkspaceGmDrawer.tsx` 746, `workspace_gm/tools.py` 711, `save_from_campaign.py` 675, `gm_chat.py` 656).
- **Mitigation:**
  - Keep `backend/app/engine/npc_draft_hydration.py` pure (`depends_on = ["app.schemas"]`), register it in `backend/tach.toml`, and add it to `depends_on` of `app.engine.gm_tools`, `app.engine.workspace_gm`, and `app.routers`.
  - Isolate new logic in dedicated modules: `db/repos/campaign_bundled_helpers.py`, `gm_tools/character_tools.py`, `campaign_routes/gm_character_routes.py`, `workspace_gm/world_cast_create_proposals.py`, `frontend/src/hooks/useGmCharacterProposals.ts`, `GmCharacterProposalCard.tsx`, and `05h-gm-character-proposals.css`. Factor shared helpers in `gm_chat.py` to stay well under `800` LOC, and run `check_code_budgets.py --check` at the end of Phases 1, 3, 5, 6, and 7.
- **Verification:** `tach check` and `check_code_budgets.py --check` pass at every checkpoint.

### Trap 9: Workspace `operation = "create"` Dirty Guards, `base_snapshot_hash` & Remount Safety
- **Reality in codebase:** `checkOpenModalDirtyConflict` (`workspaceGmProposalHelpers.ts`) matches `proposal.target_id`, and `useWorkspaceModalSync.ts:251-263` bumps `syncRevisions.bundledCharacter` on every `character_scope === "world_bundled"` apply—which would remount an unrelated open `WorldCastQuickEditor` or `CharacterInspectorModal` when creating a **new** cast member!
- **Mitigation:**
  - Compute `base_snapshot_hash` for `operation = "create"` against the parent world's active state (`ProposalConflictError` 409 if the parent world was soft-deleted or CoW-forked before apply).
  - Skip `target_id` conflict checks in `checkOpenModalDirtyConflict` when `proposal.operation === "create"`.
  - Guard `useWorkspaceModalSync.ts` so `resp.proposal.operation === "create"` bumps `syncRevisions.worldCast` and calls `refreshWorlds()` **without** bumping `syncRevisions.bundledCharacter`.
- **Verification:** Vitest tests in `workspaceGmProposalHelpers.test.ts` and `workspaceGmCreateCastUi.test.tsx` plus backend `409` test on forked/deleted parent world.

### Trap 10: Legacy Compatibility, Correct Frontend/Route Conventions & Security Hygiene
- **Reality in codebase:** Existing `gm_chat_messages` rows lack `character_proposals_json`, existing Campaign GM proposal routes strictly use `POST .../confirm` + `PATCH .../{proposal_id}` (`GmProposalActionRequest`), Campaign GM Talk API calls live in `frontend/src/api/gm.ts` (`gmApi`), `SaveWorldFromCampaignModal.tsx` lives at `frontend/src/components/SaveWorldFromCampaignModal.tsx`, and `TagChipsInput` is required for chip arrays.
- **Mitigation:** Default `character_proposals_json = '[]'` and `character_proposals = []`; align `gm_character_routes.py` strictly to `POST .../confirm` and `PATCH .../{proposal_id}`; wire `frontend/src/api/gm.ts` + `useGmCharacterProposals.ts`; use `sanitize_log_value`, curated static HTTP error messages (zero `str(exc)`), and `TagChipsInput`.
- **Verification:** Legacy deserialization tests, negative error-leak tests, and React SSR/helper tests.
