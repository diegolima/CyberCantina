---
feature: neuromancer-npc-creation
target_version: TBD
document_type: plan
status: draft
last_updated: 2026-12-16
---

# Implementation Plan
## Neuromancer NPC Creation (Campaign GM Talk & Workspace World Cast)

**Worktree:** `.worktrees/neuromancer-npc-creation` (`feat/neuromancer-npc-creation`)  
**Companion Docs:** [FRD.md](./FRD.md) · [REVIEW.md](./REVIEW.md)

---

## Stage 0: Feature Package & Approval Gate
- [x] Create isolated worktree `.worktrees/neuromancer-npc-creation` (`feat/neuromancer-npc-creation`)
- [x] Author & adversarially audit `FRD.md`
- [x] Author & adversarially audit `REVIEW.md`
- [x] Author & adversarially audit `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Phase 1: Schema, Migration `m0013` & Campaign-Isolated Cast Lifecycle
- [x] Update `backend/app/db/migrations/legacy_pre_ddl.py` (`_ensure_pre_ddl_characters` adding `origin_campaign_id TEXT NULL` before `schema.sql` creates indexes), `backend/app/db/schema.sql`, `backend/app/db/migrations/legacy_columns.py`, and add `backend/app/db/migrations/versions/m0013_neuromancer_npc_creation.py` (registering in `migrations/versions/__init__.py`):
  - `characters.origin_campaign_id TEXT NULL REFERENCES campaigns(id) ON DELETE CASCADE` + `idx_characters_origin_campaign` + `CHECK`/`INSERT`/`UPDATE` triggers enforcing `origin_campaign_id IS NULL OR character_scope = 'world_bundled'`
  - `gm_chat_messages.character_proposals_json TEXT NOT NULL DEFAULT '[]'`
- [x] Update `backend/app/schemas/character/records.py`: add `origin_campaign_id: str | None = None` to `CharacterRecord`, validator enforcing `character_scope == 'world_bundled'` when set, and include `"origin_campaign_id"` in `CANONICAL_CHARACTER_RECORD_KEYS`.
- [x] Update `backend/app/db/repos/character_clone_helpers.py` (`parse_character_row_record`, `insert_character_row_conn`), `backend/app/db/repos/characters.py` (`create_character_from_draft`, `acreate_character_from_draft`, `list_characters` adding `include_campaign_created: bool = False` defaulting to `origin_campaign_id IS NULL`), and `backend/app/db/repos/character_versions.py` (preserving `origin_campaign_id` across `update_character` & `restore_character_version` CoW forks).
- [x] Enforce `origin_campaign_id IS NULL` across all base-world cast sites while keeping `prune_unreferenced_world_bundled_cast_conn` unfiltered:
  - `backend/app/db/repos/world_cast.py` (`list_world_cast` + `update_world_bundled_character`/`aupdate_world_bundled_character` rejecting `orig.origin_campaign_id is not None` with `DomainBadRequestError`) and `backend/app/routers/world_cast.py` (`DELETE` rejecting `origin_campaign_id is not None` with `400`)
  - `backend/app/db/repos/worlds/cast_lifecycle.py` (`count_active_bundled_cast_conn`, `clone_world_bundled_cast_conn`, `mark_world_cast_pending_deletion_conn`), `worlds/read.py` (`bundled_cast_count`), `worlds/update.py` (`char_default_locs` / `char_default_routines`), `worlds/update_graph.py`, and `backend/app/db/seed_updates.py`
  - `backend/app/engine/workspace_gm/character_lookup.py` (`list_accessible_characters`, `_load_full`) and `backend/app/services/zcc/world_cast_io.py`
- [x] Create `backend/app/db/repos/campaign_bundled_helpers.py` (keeping ratcheted `campaigns.py` within budget) and wire into `repos/base.py` & `repos/campaigns.py`:
  - `prune_campaign_origin_characters_conn`: used by `_delete_campaign_rows` / `delete_campaign` and `remove_leaf_added_character` to delete `origin_campaign_id = campaign_id` characters, `vector_entries`, and character media directories
  - `reconcile_leaf_met_character_ids_conn`: union `character_id` into `leaf_turn.world_snapshot.met_character_ids` on same-room `add_character_to_campaign`, and remove `character_id` from `leaf_turn.world_snapshot.met_character_ids` when absent from `parent_turn` during `remove_leaf_added_character`
  - Add `suppress_arrival_cue: bool = False` to `add_character_to_campaign` controlling `join_meta.arrival_cue_pending`
- [x] Update `.zcc` export/import (`services/zcc/exporter.py`, `campaign_export.py`, `ingest_personas_characters.py`, `campaign_ingest_structure.py`) to export campaign-created NPCs with `origin_campaign_id`, insert with `origin_campaign_id = NULL` + remap to `new_camp_id` after `INSERT INTO campaigns`, and skip/exclude campaign-private NPCs on standalone non-campaign imports.
- [x] Add Phase 1 backend tests and run checkpoint: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/pytest tests/test_world_bundled_characters.py` + `backend/.venv/bin/python scripts/check_code_budgets.py --check`.

---

## Phase 2: `search_campaign_turns` Grounding Upgrade & Shared NPC Draft Hydration
- [x] Upgrade `_tool_search_campaign_turns` (`backend/app/engine/gm_tools/world_and_turns.py`) and tool schema (`backend/app/engine/gm_tools/definitions.py`):
  - Word-boundary Unicode token/phrase matching + optional `exact_phrase: bool = False`
  - Optional `order: Literal["relevance", "chronological"] = "relevance"` and `limit` up to `10`
  - Centered KWIC excerpt windows (~650 chars across up to 2–3 match windows) replacing head-truncation, plus earliest-hit preservation when total hits exceed `limit`
- [x] Create pure schema-only `backend/app/engine/npc_draft_hydration.py` (`hydrate_quick_edit_world_cast_payload` returning a validated `WorldCastCreatePayload`, depending strictly on `app.schemas`), register `[[modules]] path = "app.engine.npc_draft_hydration"` in `backend/tach.toml`, and add it to `depends_on` of `app.engine.gm_tools`, `app.engine.workspace_gm`, and `app.routers`.
- [x] Add Phase 2 unit tests verifying KWIC centering on late-turn mentions, word-boundary filtering, chronological order, earliest-hit retention, and deterministic draft hydration; run `cd backend && .venv/bin/tach check` and targeted `pytest`.

---

## Phase 3: Campaign GM Talk Tool (`propose_campaign_npc`), Loop & Routes
*(Wire strictly in dependency order: schemas -> DB -> tool & loop -> routes.)*
- [x] Extend `backend/app/schemas/gm.py` with `GmCharacterProposalDraft`, `GmCharacterProposal`, `GmCharacterProposalConfirmRequest`, and `character_proposals: list[GmCharacterProposal] = Field(default_factory=list)` on `GmChatMessage`.
- [x] Update `backend/app/db/subrepos/gm_chat.py` (factoring shared proposal lookup/update helpers to stay well under `800` LOC) to persist, fetch, and update `character_proposals_json`.
- [x] Create `backend/app/engine/gm_tools/character_tools.py` implementing `_tool_propose_campaign_npc`:
  - Validates location reachability (`!vis.unlock_lore` -> reachable non-secret only), normalizes off-room `entry_mode` / `suppress_arrival_cue`, performs non-spoiler duplicate name/alias check across all enrolled branch cast, enforces `MAX_GM_PROPOSALS_PER_TURN = 3`, and builds `GmCharacterProposal`.
- [x] Register `propose_campaign_npc` in `backend/app/engine/gm_tools/definitions.py` (explicit `required` keys and updated `GM_TOOLS_SYSTEM_ADDENDUM` covering grounding, create-only policy, and no GM-mode secret bleed) and wire execution + `character_proposals` SSE event in `backend/app/engine/gm_tools/loop.py`.
- [x] Create `backend/app/routers/campaign_routes/gm_character_routes.py` (`POST /api/campaigns/{campaign_id}/gm/character-proposals/{proposal_id}/confirm`, `PATCH /api/campaigns/{campaign_id}/gm/character-proposals/{proposal_id}` using `GmProposalActionRequest`, and `mask_gm_character_proposals_for_bundle`) and wire SSE persistence/masking in `gm_routes.py`, `gm_spatial_access_routes.py`, and `campaign_routes/__init__.py`.
- [x] Add Phase 3 tests covering Player Mode vs. GM Mode location gating (`403`), GM->Player toggle masking, non-spoiler duplicate collision banner, 3-proposal cap, `suppress_arrival_cue`, `met_character_ids` update, `phase5_pending` `409`, and curated error hygiene (zero `str(exc)` leakage); run checkpoint: `ruff check`, `pyright`, `tach check`, targeted `pytest`, and `scripts/check_code_budgets.py --check`.

---

## Phase 4: `Save World from Campaign` Promotion
- [x] Extend `backend/app/schemas/world/save_from_campaign.py` with `campaign_created_cast_count: int = 0` on `CampaignSaveWorldPreviewResponse` (beside `bundled_cast_count`) and `include_campaign_created_cast: bool = True` on `CampaignSaveWorldRequest`.
- [x] Update `backend/app/db/repos/worlds/save_from_campaign_preview.py` to count active-branch `origin_campaign_id == campaign.id` NPCs (`pending_deletion == 0`) on `leaf_turn.character_states`.
- [x] Update `backend/app/db/repos/worlds/save_from_campaign.py` (extracting cast-promotion helper if needed to stay under `800` LOC) so **both** `mode == "save_as"` (`_persist_save_as_world`) **and** `mode == "update_existing"` (after `self.update_world(...)`, reloading `self.get_world(...)` afterward) clone active-branch campaign-created NPCs onto `target_world_id` as base `world_bundled` cast (`origin_campaign_id = None`), remapping `default_starting_location_id` and artifact `lore_id`s and copying vectors/media when `include_campaign_created_cast=True`.
- [x] Update `frontend/src/types/world.ts`, `frontend/src/components/world/saveWorldFromCampaignHelpers.ts`, and `frontend/src/components/SaveWorldFromCampaignModal.tsx` to display **`Include campaign-created cast (N)`** checkbox (default ON when `campaign_created_cast_count > 0`).
- [x] Add Phase 4 backend & Vitest tests (`saveWorldFromCampaign.test.tsx`) covering promotion ON vs. OFF in both `save_as` and `update_existing`, starting-location remap from improvised rooms, media/vector cloning, and modal checkbox state.

---

## Phase 5: Workspace Neuromancer World-Cast Creation
- [x] Create `backend/app/engine/workspace_gm/world_cast_create_proposals.py`:
  - `build_world_cast_create_proposal(...)` targeting an owned active World (`target_scope="world_bundled"`, `operation="create"`, `target_id=None`, `target_world_id`, `target_world_name`, `base_snapshot_hash`), emitting each `VoiceAnchor`, `MemoryShard`, and `equipped` entry as an individual `WorkspaceGmChangeItem(op="add_item", value_kind="object", ...)` within `MAX_CHANGES_PER_PROPOSAL = 15`, enforcing `MAX_PROPOSALS_PER_TURN = 3`, soft duplicate-name notice, and base-location validation for `default_starting_location_id`.
  - `apply_world_cast_create_proposal(...)` verifying parent world is still active and matches `base_snapshot_hash` (`ProposalConflictError` 409 if deleted/CoW-forked), enforcing required fields (`name`, `tagline`, `core_persona` -> `ProposalValidationError` 400), hydrating `WorldCastCreatePayload`, calling `await repo.acreate_world_bundled_character(...)` (`origin_campaign_id = None`), and returning `updated_asset` + `applied_target_id`.
- [x] Update `backend/app/engine/workspace_gm/tool_schemas.py`, `tools.py` (keeping under `800` LOC by delegating cleanly), `asset_proposals.py`, and `routers/workspace_gm.py` to expose `propose_world_cast_create` and apply `operation="create"` character proposals.
- [x] Update `frontend/src/components/workspaceGm/WorkspaceGmProposalCard.tsx` (locking required creation checkboxes `name`, `tagline`, `core_persona`), `frontend/src/utils/workspaceGmProposalHelpers.ts` (skipping `target_id` conflict checks when `operation === "create"`), and `frontend/src/hooks/useWorkspaceModalSync.ts` (when `operation === "create"` and `isBundled`, refresh `worlds`, emit `lastBundledCharacterSync`, and bump `syncRevisions.worldCast` **without** bumping `syncRevisions.bundledCharacter`).
- [x] Add Phase 5 backend & Vitest tests covering 3-proposal turn cap, `value_kind="object"` items within 15-change cap, required-field enforcement, archived/forked world `409`, `default_starting_location_id` validation, and `WorldCastTab` sync without remounting unrelated cast editors; run checkpoint: `ruff check`, `pyright`, `tach check`, targeted `pytest`, `npm --prefix frontend test`, and `scripts/check_code_budgets.py --check`.

---

## Phase 6: Frontend Campaign GM Character Proposal Card & Drawer Wiring
- [x] Update `frontend/src/types/gm.ts` and `frontend/src/api/gm.ts` (`gmApi`) for `GmCharacterProposalDraft`, `GmCharacterProposal`, `character_proposals`, `confirmCharacterProposal`, and `updateCharacterProposal` (`PATCH`).
- [x] Create `frontend/src/hooks/useGmCharacterProposals.ts` (matching `useGmMovementProposals.ts` / `useGmSpatialAccessProposals.ts`) and compose it into `frontend/src/hooks/useGmTalk.ts` and `frontend/src/hooks/gmTalkTypes.ts` (keeping `useGmTalk.ts` within ratchet budget).
- [x] Create `frontend/src/components/chat/GmCharacterProposalCard.tsx` with inline editing for Quick-Edit fields (`TagChipsInput` for `address_aliases`, `TEMPERAMENT_ARCHETYPE_OPTIONS` select, `VoiceAnchor` & `MemoryShard` editors with `TagChipsInput` for keywords, collapsible initial state), `location_id` selector, same-room `entry_mode` + `"Suppress 'just arrived' cue"` toggle, `source_turns` chips, non-spoiler `duplicate_name_warning` banner, and Confirm/Cancel actions.
- [x] Create `frontend/src/styles/05h-gm-character-proposals.css` and register it in `frontend/src/styles.css` inside `@layer features`.
- [x] Wire `character_proposals` SSE streaming, proposal state updates, `GmCharacterProposalCard`, and `GmProposalResolvedDetails.tsx` inside `frontend/src/components/chat/GmTalkDrawer.tsx` (keeping `GmTalkDrawer.tsx <= 800` LOC).
- [x] Add Phase 6 Vitest tests verifying SSR rendering, `TagChipsInput` usage, duplicate warning banner, same-room arrival-cue toggle, and CSS audit compliance; run checkpoint: `css:audit`, clean-room `tsc`, `eslint`, `vitest`, and `scripts/check_code_budgets.py --check`.

---

## Phase 7: Mechanics Catalog, Architecture Docs, Planned Wiki Updates & Full Verification
- [x] Update `gm-neuromancer` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and regenerate `backend/app/reference/game_mechanics_catalog.json` (`npm --prefix frontend run mechanics:export`).
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`).
- [ ] **Planned `../cybercantina-wiki` updates (defer edits until merge step per `AGENTS.md`):**
  - `Playing-Directing-and-Mechanics.md`: document Campaign GM Talk NPC creation (`propose_campaign_npc`), `search_campaign_turns` mention grounding, campaign-isolated cast scope, same-room arrival-cue suppression, `Save World from Campaign` cast promotion toggle, and duplicate collision warnings.
  - `Authoring-Worlds-Characters-and-Personas.md`: document Workspace Neuromancer `world_bundled` cast creation (`propose_world_cast_create`, up to 3 proposals/turn, `WorldCastTab` live refresh).
  - `Live-Inspector-Map-and-Timeline.md` & `Importing-and-Exporting.md`: note campaign-created NPC visibility (`World Cast / Locals`), same-turn undo cleanup, and `.zcc` campaign round-trip vs. single-world isolation.
  - Inspect `_Sidebar.md` / `Home.md` (no new page required; existing pages cover both Neuromancer and World Cast).
- [x] Run full verification suite inside `.worktrees/neuromancer-npc-creation`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`
  - `backend/.venv/bin/python scripts/generate_arch_docs.py --check`
