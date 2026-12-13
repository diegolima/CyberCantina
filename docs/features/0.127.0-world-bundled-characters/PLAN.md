---
feature: world-bundled-characters
target_version: 0.127.0
document_type: plan
status: completed
last_updated: 2026-12-13
---

# Implementation Plan — World-Bundled Secondary Characters

**Worktree:** `.worktrees/world-bundled-characters` · **Branch:** `feat/world-bundled-characters`  
**Specs:** [FRD.md](./FRD.md) · [REVIEW.md](./REVIEW.md)

---

## Phase 0 — Zero-Headroom Extractions (No Behavior Change)
Grandfathered files in `scripts/code_budget_baseline.json` and near-cap files sit at zero or minimal LOC headroom. Extract cohesive helpers *first* so Phases A–E keep every file within its CI budget:
- [x] **Backend Repo & Router Headroom:**
  - Extract character clone + media copy helpers out of `backend/app/db/repos/characters.py` (`736/800`) / `character_versions.py` (`1101/1101`) into `backend/app/db/repos/character_clone_helpers.py` (`>= 20` LOC headroom).
  - Extract campaign setup/voice/default-location helpers out of `backend/app/db/repos/campaigns.py::create_campaign` (`387/387`, file `1016/1016`) and `backend/app/routers/campaign_routes/crud_and_state.py::create_campaign` (`201/201`, file `1165/1165`) into `backend/app/db/repos/campaign_defaults.py` (`>= 20` LOC headroom).
- [x] **Turn Execution & Context/Cognition Headroom:**
  - Extract participant/primary-anchor loading helpers out of `backend/app/routers/campaign_routes/turn_exec/context_setup.py` (`766/800`) and Phase 3 prep helpers out of `phase1_to_3.py` (`735/800`) into `turn_exec/context_helpers.py`.
  - Extract Zone 4 co-present/local-background formatting helpers out of `backend/app/engine/context/zone4_ephemeral.py` (`793/800`) into `backend/app/engine/context/prompt_blocks.py`.
  - Extract cognition roster/dispatch prep helpers out of `backend/app/engine/cognition/runner.py` (`1069/1069`) into `backend/app/engine/cognition/prompt_sections.py`.
- [x] **Frontend Headroom (Pre-Phase E Prep):**
  - Extract pure character entry / detail helpers out of `frontend/src/components/world/codexHelpers.ts` (`1045/1045`) and `CodexCharacterDetail.tsx` (`1063/1063`), quick-action helpers out of `CharacterInspectorModal.tsx` (`973/973`), campaign-card label helpers out of `HomeScreen.tsx` (`943/943`), preview row helpers out of `ImportPreviewModal.tsx` (`1072/1072`), and `Here`/`Elsewhere` partitioning out of `LiveInspector.tsx` (`763/800`) so every grandfathered file stays `<=` baseline LOC and `LiveInspector.tsx` stays `< 800` LOC.
- [x] **Phase 0 Gate:** Run `backend/.venv/bin/python scripts/check_code_budgets.py --check`, `cd backend && .venv/bin/tach check`, and existing backend/frontend test suites to confirm zero behavior change and regained headroom.

## Phase A — Backend Schema, Migration `m0010`, Core Repos & Null-Lead Safety
*(Keep Phase A strictly backend so frontend `tsc` stays green across Phases A–D; frontend nullable TS updates land atomically in Phase E.1.)*
- [x] **Schema & Migration (`backend/app/db/schema.sql`, `backend/app/db/migrations/versions/m0010_world_bundled_characters.py`):**
  - Add `character_scope TEXT NOT NULL DEFAULT 'library' CHECK (character_scope IN ('library', 'world_bundled'))`, `address_aliases_json TEXT NOT NULL DEFAULT '[]'`, and `CHECK (character_scope != 'world_bundled' OR world_id IS NOT NULL)` to `characters`.
  - Add `met_character_ids_json TEXT NOT NULL DEFAULT '[]'` to `world_state_snapshots`.
  - In `m0010` (`transactional=False` per `registry.py:153-163`): guard idempotently via `PRAGMA table_info(campaigns)`, then inside `try/finally` disable `PRAGMA foreign_keys = OFF`, `BEGIN IMMEDIATE`, rebuild `campaigns` with `character_id TEXT NULL REFERENCES characters(id) ON DELETE RESTRICT`, `COMMIT`, run `PRAGMA foreign_key_check`, and re-enable `PRAGMA foreign_keys = ON`.
- [x] **Backend Pydantic Contracts (`backend/app/schemas/{character,world,turn,import_export}/`):**
  - `schemas/character/records.py`: add `CharacterScope = Literal["library", "world_bundled"]`, `character_scope`, sanitized/bounded `address_aliases: list[str]`, `CHECK`-matching world-ID invariant, and add `"character_scope"` + `"address_aliases"` to `CANONICAL_CHARACTER_RECORD_KEYS`. Add `WorldCastCreatePayload`, `WorldCastImportFromLibraryRequest`, and `CopyToLibraryRequest`.
  - `schemas/world/records.py` & `save_from_campaign.py`: add `bundled_cast_count: int = 0` to `WorldRecord` and `CampaignSaveWorldPreviewResponse`.
  - `schemas/import_export.py`: add `bundled_cast_count: int = 0` to `EntitySummary`.
  - `routers/campaign_routes/schemas_and_gate.py`: add `include_world_cast: bool = True` to `CampaignCreateRequest`.
  - `schemas/turn/{pre_turn,records_and_requests}.py`: add `met_character_ids: list[str] = Field(default_factory=list)` to `WorldStateSnapshot`; make `CampaignRecord.character_id: str | None = None` and `CampaignStateBundle.current_character_state: CharacterStateSnapshot | None = None`.
- [x] **Repository Read/Write Filtering & Null-Lead Guards:**
  - `db/repos/base.py`: relax `_validate_world_character_starting_location_id` / `_sanitize_world_character_starting_location_id` when `character_scope == "world_bundled"` to accept any active base location of `world_id` (preserving `is_character_starting_location = 1 AND is_starting_location = 0` for `'library'`).
  - `db/repos/characters.py` & `character_clone_helpers.py`: filter `list_characters` to `character_scope = 'library'` by default; add `list_world_cast`, `create_world_bundled_character`, `copy_character_to_library`, and `copy_library_character_to_world_cast` (using `media_path.py` + `_reconcile_character_media_for_id`).
  - `db/repos/worlds/read.py`: populate `bundled_cast_count` on `WorldRecord`.
  - `db/repos/turns/{props_and_hydration,slim_bundle,save_turn,post_clerk,episodes_and_rollback,bundles,subtree_delete}.py`:
    - Convert the 4 `INNER JOIN character_states` queries (`props_and_hydration.py` ×3, `slim_bundle.py` ×1) to `LEFT JOIN character_states cs ...` so narrator/solo/arrival turns load cleanly when `campaigns.character_id IS NULL`.
    - Persist/carry forward/hydrate `met_character_ids_json` in `save_turn.py`, `post_clerk.py`, `props_and_hydration.py`, and `slim_bundle.py`.
    - Guard `episodes_and_rollback.py:406` & `subtree_delete.py` with `(? IS NULL OR character_id != ?)`; make `save_turn(..., character_state: CharacterStateSnapshot | None = None, ...)` tolerate `None`.
    - Update `bundles.py`, `slim_bundle.py`, `campaigns.py`, `campaign_spatial/`, `campaign_lore_items/`, `turn_exec/context_setup.py`, `turn_exec/phase4_stream.py`, `turn_exec/phase5_dispatch.py`, and `routers/enrich.py` for `campaign.character_id is None`.
- [x] **Phase A Gate:** Run `ruff`, `pyright`, `tach`, `check_code_budgets.py --check`, and migration (fresh + legacy DB) + null-lead repository/hydration unit tests.

## Phase B — World Cast Endpoints, World Lifecycle & `.zcc` Portability
- [x] **World Cast Router (`backend/app/routers/world_cast.py`, registered in `main.py`):**
  - `GET /api/worlds/{world_id}/cast`
  - `POST /api/worlds/{world_id}/cast`
  - `PUT /api/worlds/{world_id}/cast/{character_id}`
  - `DELETE /api/worlds/{world_id}/cast/{character_id}`
  - `POST /api/worlds/{world_id}/cast/import-from-library` (under `get_user_media_lock` + quota checks)
  - `POST /api/characters/{character_id}/copy-to-library` (under `get_user_media_lock` + quota checks)
- [x] **World Lifecycle (`backend/app/db/repos/worlds/cast_lifecycle.py` + `update.py`, `update_graph.py`, `save_from_campaign*.py`, `seed_updates.py`, `routers/worlds.py`):**
  - `get_world_delete_impact`: include `bundled_cast_count`.
  - `mark_world_pending_deletion`: mark `pending_deletion = 1` on `worlds` and `world_bundled` characters of `world_id`.
  - `prune_pending_deletion_worlds`: keep a world unpruned while any campaign references it or any of its `world_bundled` characters; explicitly delete unreferenced `world_bundled` rows + their `character_shard` vectors + their character media dirs (`media_path.py`) **before** `DELETE FROM worlds WHERE id = ?`.
  - CoW fork (`update_world` / `_replace_world_edges_and_repoint_chars_conn`): keep existing `world_bundled` rows on `source_world_id`, clone them onto `target_world_id` with remapped locations (accepting any base location for bundled cast), routines, artifact `lore_id`s, `character_shard` vectors, and copied media (`_reconcile_character_media_for_id`); repoint only `'library'` characters.
  - `Save World from Campaign`: carry forward/clone bundled cast onto the saved/updated world and surface `bundled_cast_count` in `save-world-preview`.
  - Built-in seed updates (`seed_updates.py`): sync bundled characters keyed by `(world_id, seed_key)` across in-place, CoW, and preserve-custom-copy modes (without requiring `is_character_starting_location = 1` for bundled cast).
- [x] **`.zcc` Export/Import (`backend/app/services/zcc/{world_cast_io,exporter,inspector,ingest_worlds,ingest_personas_characters,campaign_export,campaign_ingest_structure,campaign_ingest_state,campaign_remap_turns}.py`):**
  - Automatically include non-deleted `world_bundled` cast for every `exported_world_ids` in single-world and bundle exports.
  - Nest `bundled_cast_count` under parent world `EntitySummary` in `inspector.py`; restore `character_scope = 'world_bundled'` with remapped world/location/lore IDs on import (skipping orphan bundled entries without an imported parent world, and accepting any base world location for bundled `default_starting_location_id`).
  - Preserve nullable `campaigns.character_id`, `character_scope`, `address_aliases`, and remap `world_snapshot.met_character_ids` across campaign `.zcc` export/import.
- [x] **Phase B Gate:** Verify world CRUD, CoW fork + media isolation, FK-safe delete/prune, Save World from Campaign, seed updates, quota/lock enforcement, and `.zcc` round-trip tests.

## Phase C — Campaign Creation & Secret-Location Defaults
- [x] **Backend (`backend/app/routers/campaign_routes/crud_and_state.py`, `backend/app/db/repos/campaigns.py`, `backend/app/db/repos/campaign_routine_helpers.py`):**
  - Accept `include_world_cast: bool = True` and allow 0 selected library characters when `include_world_cast` is true and the world has `>= 1` bundled character.
  - Pass `len(selected_library_ids)` (not total cast including bundled characters) to `resolve_default_narrative_voice` so 1-lead + `start_focus = "character"` remains `first_person`, while 0-library + `start_focus = "world"` resolves to `storyteller`.
  - Auto-include non-deleted `world_bundled` characters using `default_starting_location_id` (fallback `start_loc.id`) and `default_routine`.
  - Exempt `character_scope == "world_bundled"` authored defaults from the player-facing `403` `ForbiddenMovementPlanError` check in `validate_campaign_starting_routines` while still validating location IDs.
  - Keep `start_focus = "character"` greetings isolated to the chosen lead while spawning bundled characters at their defaults; seed Turn-0 `met_character_ids` with co-located starting characters.
- [x] **Phase C Gate:** Test 0-main campaign creation (`character_id = NULL`), 1-lead `first_person` voice preservation with bundled cast, secret-location bundled defaults, and `start_focus = "character"` Turn-0 opening.

## Phase D — Pre-Cognition Wake-Up Gate & Dormant Phase 3/4/5 Fast-Path
- [x] **Layering & Deterministic Wake-Up Gate (`backend/tach.toml`, `backend/app/engine/bundled_activation.py`):**
  - Register `app.engine.bundled_activation` in `backend/tach.toml` (`depends_on = ["app.engine.mentions", "app.schemas"]`) and grant access to `app.routers` / `app.engine.clerk`.
  - Implement linear-time word-boundary & length-gated Damerau-Levenshtein matching over `decomposed.public_text` (`name`, name tokens `>= 3` chars, `address_aliases`, stopword filter, strict length gating `<5` / `5..7` / `>=8`).
  - Implement 1-turn conversational stickiness (`actor_id`, `speaker_order`, non-skipped `cognitions`, `whispers` on `parent_turn`) with explicit-redirect cancellation.
  - Implement safety net: wake co-present bundled characters when 0 `library` characters are present OR when raw Phase 1 `PreTurnLLMOutput` selects them.
- [x] **Pipeline Integration (`phase1_to_3.py`, `phase1_pre/analysis.py`, `cognition/runner.py`, `context/{assembler,zone4_ephemeral,prompt_blocks}.py`, `phase4_prose.py`, `clerk/{context,stage0_dispatch,stage5_memories_events_indexing}.py`, `campaign_spatial/overrides.py`):**
  - Pass co-present bundled candidates separately to Phase 1 as compact 1-line stubs (`id`, `name`, `tagline`, `address_aliases`); record `phase1_selected_bundled_ids` from raw `PreTurnLLMOutput` **before** `_normalize_phase1_speakers` pads `fallback_order`, and exclude non-selected bundled characters from `fallback_order` padding (unless zero library characters are present).
  - Pass `awake_present_characters` as `present_characters` into `run_phase3_multi_cognition` and `assemble_four_zone_messages` (zero Zone 1 full-sheet leakage; safe `character: CharacterRecord | None` handling when `eff_is_solo` or `is_narrator`), and pass `dormant_bundled_characters` separately to Zone 4 (`<background_locals_present>` 1-line stubs).
  - In Phase 5 (`stage0_dispatch.py` & `clerk/context.py`), keep all co-present characters in `ctx.scene_characters` with `dormant_bundled_character_ids: set[str]`, fast-path dormant bundled characters (`should_fast_path_passive_bystander` ⇒ `True`, zero character-agent LLM calls) while running deterministic CARE decay + off-screen movement, and update `met_character_ids` after Stage 4B arrivals in Stage 5 / `post_clerk.py` and in `campaign_spatial/overrides.py`.
  - Enforce discovery gating on off-site `remote_comms` targeting in `phase1_to_3.py` / `mentions.py`: off-site `world_bundled` characters cannot be targeted by `@Name:` unless `cid in met_character_ids` (or GM Mode / promoted).
- [x] **Phase D Gate:** Unit & integration tests covering `@mention`, exact/fuzzy alias matching, whisper non-leakage (`@Other: "bartender"`), 1-turn stickiness + redirect, no-library safety net, Phase 1 raw-selection vs. `fallback_order` padding, Zone 1/Zone 4 dormant isolation, Phase 5 CARE decay + `met_character_ids` on Stage 4B arrivals & location overrides, and remote-comms discovery gating (`test_prompt_governance.py` green).

## Phase E — Frontend Contracts, Authoring, Campaign Toggle, Visibility & Discovery UI
- [x] **E.1 — Atomic Nullable TS Contracts & Null-Lead Guards:**
  - Update `frontend/src/types/{character,world,turn,importExport,appShell}.ts` (`character_scope`, `address_aliases`, `bundled_cast_count`, `met_character_ids`, `WorldTab += "cast"`, `EntitySummary.bundled_cast_count`, `CampaignRecord.character_id: string | null`, `CampaignStateBundle.current_character_state: CharacterStateSnapshot | null`, `DeleteTarget.world.bundledCastCount`).
  - Update all null-lead consumers atomically (`useAppAuthAndBootstrap.ts`, `HomeScreen.tsx`, `LiveInspector.tsx`, `WorldCodexTab.tsx`, `codexHelpers.ts`, `mapPresence.ts`, `appShellHelpers.ts`, `CampaignModalsHost.tsx`, `midCampaignCharacter.ts`, plus existing test fixtures) and verify `npx tsc --typeRoots ./node_modules/@types --noEmit` immediately!
- [x] **E.2 — World Editor `Cast` Tab & Lifecycle Modals:**
  - Add `frontend/src/api/worldCast.ts`; wire `"cast"` tab in `WorldInspectorModal.tsx` / `WorldInspectorChrome.tsx` strictly in `mode === "inspector"` using `WorldMediaTab`'s `isDirty` + `onWorldMutated` pattern.
  - Implement `WorldCastTab.tsx` + `WorldCastQuickEditor.tsx` (with `TagChipsInput` for `address_aliases`, `TEMPERAMENT_ARCHETYPE_OPTIONS`, all base world `locations` including start/secret rooms, default routine editor, optional portrait upload, `"Open Full Character Sheet"`, `"Copy to Library"`, and `"Copy from Library"`), plus `address_aliases` editing in `CharacterInspectorModal.tsx`.
  - Surface `bundled_cast_count` in `DeleteConfirmationModal.tsx`, `SaveWorldFromCampaignModal.tsx`, and `ImportPreviewModal.tsx` (without showing `world_bundled` rows in `ExportBundleModal.tsx`).
- [x] **E.3 — New Campaign Toggle & Zero-Main Support:**
  - Update `NewCampaignModal`, `NewCampaignSetupSteps`, `NewCampaignReviewStep`, `useNewCampaignState`, `newCampaignInitializers`, and `api/campaigns.ts` with **`Include world cast (N characters)`** (default ON when `N > 0`, hidden when `0`) and 0-library-character support (`start_focus = "world"`).
- [x] **E.4 — Unified Visibility, Codex & Remote Comms UI:**
  - Implement leaf `frontend/src/utils/bundledCastVisibility.ts` (handling `USER_PARTY_MEMBER_ID` parties and `pending`/`ongoing_partial`/`ongoing` appointments inside `movement_plan.appointments`) and wire into `mapPresence.ts`, `LiveInspector.tsx` (`Here`-only in Player Mode), `codexHelpers.ts`, `CodexMasterPane.tsx` (`"World Cast / Locals"` sub-group), `CodexCharacterDetail.tsx` (**"Copy to Library"** button), and `frontend/src/components/chat/hooks/useComposerSlashAndMentions.ts` (`@` picker).
  - Verify `mask_movement_plan_for_player` keeps secret routine stops hidden in Codex Schedule when `!unlock_lore`.
  - Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and run `npm --prefix frontend run mechanics:export`.
- [x] **Phase E Gate:** Full frontend lint, clean-room `tsc`, `mechanics:check`, `arch:check`, `css:audit`, `build`, and Vitest suites (including SSR + helper tests for every new/updated flow).

## Phase F — Full Verification Matrix & Architecture Docs
- [x] Regenerate & verify architecture docs:
  ```bash
  backend/.venv/bin/python scripts/generate_arch_docs.py
  backend/.venv/bin/python scripts/generate_arch_docs.py --check
  ```
- [x] Run full CI verification suite inside `.worktrees/world-bundled-characters/`:
  ```bash
  backend/.venv/bin/python scripts/check_code_budgets.py --check
  cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check
  backend/.venv/bin/pytest backend/tests
  npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) \
    && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check \
    && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test
  ```

---

## Planned Wiki Updates (`../cybercantina-wiki`, Applied at Merge)

Per `AGENTS.md`, `../cybercantina-wiki` edits are deferred until merge time so parallel worktrees never collide:

1. `../cybercantina-wiki/Authoring-Worlds-Characters-and-Personas.md` — Document the World Editor **Cast** tab, Quick-Edit vs. Full Sheet authoring, `Address Aliases`, secret/world-start location defaults, and **Copy to Library** / **Copy from Library** workflows.
2. `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md` — Document the **`Include world cast (N characters)`** toggle during New Campaign setup and starting a solo-protagonist campaign with 0 library characters.
3. `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md` — Document `Here`-only visibility for world-bundled locals, map/`Elsewhere` omission vs. party/appointment auto-promotion, GM Mode reveal, and discovery-gated `"World Cast / Locals"` in the World Codex.
4. `../cybercantina-wiki/Playing-Directing-and-Mechanics.md` — Document addressing bundled locals naturally (`@Name:`, name, role/alias tags), 1-turn conversational continuity, discovery-gated remote `@mentions`, and promoting met locals to the Character Library.
5. `../cybercantina-wiki/Importing-and-Exporting.md` — Explain that single-world `.zcc` exports automatically bundle world cast (without cluttering the Characters library) and how world cast appears during `.zcc` import preview.
6. `../cybercantina-wiki/Architecture-Turn-Pipeline.md` — Document `character_scope`, the deterministic pre-cognition wake-up gate (`bundled_activation.py`), and the Phase 3/4/5 dormant fast-path.
