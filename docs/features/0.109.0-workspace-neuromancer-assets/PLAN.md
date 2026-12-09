---
feature: workspace-neuromancer-assets
target_version: 0.109.0
epic: workspace-neuromancer
github_issue: 24
document_type: plan
status: completed
last_updated: 2026-12-09
---

# Implementation Plan
## Asset Authoring Change Proposals: Worlds, Characters, Personas & Notes (Phase 2)

**Epic:** [workspace-neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#24](https://github.com/diegolima/CyberCantina/issues/24)  
**Depends On:** Phase 1 ([#23](https://github.com/diegolima/CyberCantina/issues/23))

---

## Stage 0: Feature Package & Branch Prerequisite Gate
- [x] Create isolated worktree `.worktrees/workspace-neuromancer-assets` (`feat/workspace-neuromancer-assets`)
- [x] Author `FRD.md`
- [x] Author `ARCHITECTURE.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Obtain explicit user approval before writing production code
- [x] Prerequisite before editing code: once Phase 1 (`#23`) merges to `main`, rebase `feat/workspace-neuromancer-assets` onto latest `main` so Phase 1 modules are present on the base branch

---

## Stage 1: Backend Proposal Schemas, Persistence & Shared Snapshot Utilities
- [x] Extend `backend/app/schemas/workspace_gm.py` with strongly typed `WorkspaceGmProposal`, `WorkspaceGmChangeItem`, `WorkspaceGmProposalApplyRequest`, `WorkspaceGmProposalApplyResponse`, `WorkspaceGmProposalActionResponse`, and `MAX_PROPOSALS_PER_TURN` / `MAX_CHANGES_PER_PROPOSAL` caps
- [x] Add public CoW campaign-usage helpers `count_campaigns_using_world` (`backend/app/db/repos/worlds/read.py`) and `count_campaigns_using_character` (`backend/app/db/repos/characters.py`)
- [x] Update `backend/app/db/subrepos/workspace_gm.py` & `backend/app/db/subrepos/facade.py` to persist `assistant_proposals` in `append_workspace_gm_message_pair` and expose `get_workspace_gm_message` and `update_workspace_gm_message_proposals` (reusing existing `proposals_json` column; zero DB migration needed)
- [x] Implement `backend/app/engine/workspace_gm/proposals_common.py` with canonical SHA-256 `compute_asset_snapshot_hash`, CoW lookup delegation, diff normalization/no-op pruning, and allowlisted `edited_values` merge & sanitization helpers
- [x] Add unit tests in `backend/tests/test_workspace_gm_proposals_repo.py` covering proposal round-tripping in `proposals_json`, message ownership isolation, CoW counts, and snapshot hash determinism/sensitivity, and re-run Phase 1 `tests/test_workspace_gm_repo.py` + `tests/test_workspace_gm_router.py`

---

## Stage 2: Backend Asset & Note Sparse-Patch Builders and Atomic Appliers
- [x] Implement `backend/app/engine/workspace_gm/asset_proposals.py`:
  - **World patcher:** `name`, `global_rules`, world `lore_nodes` (`entity_tags`, no `is_secret` or `category="secret"`), existing `locations[id]` metadata/lore, existing Level-1 (`depth === 1`) `containers[id]` metadata/lore; hard-block topology additions/deletions, `edges`, `props`, `media`, coordinates, and `depth > 1` container lore; atomic commit via `repo.aupdate_world(...)`
  - **Character patcher:** allowlisted scalar/list fields, `build_and_height` metric check, `equipped`/`inventory` (by `id`), `voice_anchors` (`va_<idx>` + exact `before` match), `memory_shards` (`shard.id or f"shard_idx_{idx}"`), exact `BaselinePsyche` coupled subfields (`mood_label`/`valence`/`arousal`, `temperament.archetype`, `initial_worldview`, `core_drive`, `core_fear`, `default_want`, `default_plan`, `default_objective`); exclude `portraits`/`gallery`/`world_id`/`unsupported_fields`; validate `ItemInstance.lore_id`; atomic commit via `repo.aupdate_character(...)` (CoW fork + `_reconcile_character_media_for_id`)
  - **Persona patcher:** allowlisted scalar/list/gear/lore fields (`age_is_secret` included); reject `is_default_persona_id(persona_id)`; atomic commit via `repo.update_persona(...)`
- [x] Implement `backend/app/engine/workspace_gm/note_proposals.py`:
  - Note `create` and `update` proposals against `user_notes`
  - Hard-reject `char_note_*` virtual notes with curated guidance pointing to `propose_asset_changes(kind="character")`
- [x] Add thorough unit tests in `backend/tests/test_workspace_gm_asset_proposals.py` verifying CoW fork + media reconciliation, `va_<idx>`/`shard_idx_<idx>` round-trips, World topology & `LoreNode` scope invariance (`depth > 1`, empty `entity_tags`, world `"secret"`), partial selection + inline text/chip edits, tampered `edited_values` structural-key stripping & HTML sanitization, stale snapshot `409` rejection, default persona rejection, `char_note_*` rejection, and double-apply `409` prevention

---

## Stage 3: Backend Tool Registration, Context IDs & SSE/REST Routes
- [x] Update `backend/app/engine/workspace_gm/context_builder.py` to expose editable child IDs (`ItemInstance.id`, `va_<idx>`, `shard_idx_<idx>`, `LoreNode.id`, `LocationNode.id`, Level-1 `LocationContainer.id`) in `get_asset` payloads and update `_WORKSPACE_GM_SYSTEM_PROMPT` for proposal-only asset/note editing (keeping settings explain-only until Phase 3)
- [x] Update `backend/app/engine/workspace_gm/tools.py` & `__init__.py` to register `propose_asset_changes` and `propose_note_change` (6 tools total with explicit `required` keys), emit `("proposal", ...)` events with `"proposal_staged"` feedback + duplicate `(target_kind, target_id)` guard + `MAX_PROPOSALS_PER_TURN = 3` cap while retaining the bounded `compute_tool_round_max_tokens` floor, and update `WORKSPACE_GM_TOOLS_ADDENDUM`
- [x] Update `backend/app/routers/workspace_gm.py` to stream `event: proposal`, persist `assistant_proposals` in `done`, and add `POST /api/workspace/gm/proposals/{message_id}/{proposal_id}/apply` and `/dismiss` with ownership checks, `sanitize_log_value`, and curated error messages (zero raw `str(exc)` leakage)
- [x] Extend `backend/tests/test_workspace_gm_router.py` covering SSE `proposal` events, persisted proposals, `compute_tool_round_max_tokens` floor (`>= 2048` clamped to `context_size`) during `propose_asset_changes` rounds, duplicate-proposal/cap guards, `/apply` (including CoW fork + inline edits + partial apply), `/dismiss`, `HTTP 409` stale conflicts, and negative leak assertions

---

## Stage 4: Frontend Types, API Client, Pure Helpers & Proposal Hooks
- [x] Update `frontend/src/types/workspaceGm.ts` and `frontend/src/api/workspaceGm.ts` with proposal DTOs, SSE `onProposal` in `streamWorkspaceGmChat`, `applyWorkspaceGmProposal`, and `dismissWorkspaceGmProposal`
- [x] Create `frontend/src/utils/workspaceGmProposalHelpers.ts` (selection/inline-edit state, diff helpers, `checkOpenModalDirtyConflict` covering dirty modals, `viewingHistory`, and blocking any `note` proposal when `NotesModal` is open & `isDirty`)
- [x] Create `frontend/src/hooks/useWorkspaceGmProposals.ts` and `frontend/src/hooks/useWorkspaceModalSync.ts`, and integrate `onProposal` + persisted proposals into `frontend/src/hooks/useWorkspaceGm.ts` (keeping `useWorkspaceGm.ts <= 800` LOC)
- [x] Add Vitest unit tests in `frontend/src/utils/__tests__/workspaceGmProposalHelpers.test.ts`

---

## Stage 5: Batched Checklist UI, Styles & Dirty/Clean Modal Sync
- [x] In one atomic step: create `frontend/src/components/workspaceGm/{WorkspaceGmProposalCard,WorkspaceGmChangeRow}.tsx` (Before → After diff, per-item checkboxes, Select all/Clear, `TagChipsInput` inline list editing, text/multiline inline editors, CoW fork banner, Apply Selected & Dismiss actions, exporting via `index.ts`), create `frontend/src/styles/05f-workspace-gm-proposals.css` (`@layer features`), import in `frontend/src/styles.css`, and update `frontend/src/components/__tests__/modalsCodexAndStylesDecomposition.test.tsx` (so `css:audit` passes immediately)
- [x] Render `WorkspaceGmProposalCard` inside `WorkspaceGmDrawer.tsx` for both streamed and persisted message proposals
- [x] Wire `onDirtyChange` (`isDirty || viewingHistory` on `CharacterInspectorModal`, `isDirty` on `WorldInspectorModal`/`PersonaEditorModal`/`NotesModal`), `workspaceGmSyncRevision` clean-modal auto-sync (refreshing both `worlds` and `characters` after World applies), and CoW `activeContext` remapping via `useWorkspaceModalSync` across `App.tsx` (extracting `AppAuthenticatedWorkspace.tsx` if needed to stay `< 800` LOC), `CampaignModalsHost.tsx`, `AppModals.tsx`, `WorldInspectorModal.tsx`, `CharacterInspectorModal.tsx`, `PersonaEditorModal.tsx`, and `NotesDrawer.tsx` (preserving grandfathered LOC baselines; run `scripts/check_code_budgets.py --check` right after)
- [x] Add Vitest SSR render tests in `frontend/src/components/__tests__/workspaceGmProposalsUi.test.tsx` (Before/After diff rendering, inline `string_list` rendering with `TagChipsInput` chips instead of comma-joined input, CoW warning, applied/partial/dismissed states, dirty-modal conflict notice)

---

## Stage 6: Mechanics Catalog, Architecture Docs & Full Verification Suite
- [x] Update `gm-neuromancer` in `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and run `npm --prefix frontend run mechanics:export` (`backend/app/reference/game_mechanics_catalog.json`)
- [x] Regenerate `docs/architecture/` (`backend/.venv/bin/python scripts/generate_arch_docs.py`)
- [x] Run backend verification: `cd backend && .venv/bin/ruff check app tests && .venv/bin/pyright --pythonpath .venv/bin/python && .venv/bin/tach check && .venv/bin/pytest tests`
- [x] Run frontend verification: `npm --prefix frontend run lint && (cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
- [x] Run code-size budget gate: `backend/.venv/bin/python scripts/check_code_budgets.py --check`
- [x] Verify architecture docs freshness: `backend/.venv/bin/python scripts/generate_arch_docs.py --check`

---

## Planned Sibling Wiki Updates (Deferred Until Merge Time)
To avoid cross-worktree collisions in `../cybercantina-wiki`, apply and commit these updates on `master` at merge time:
- **`Authoring-Worlds-Characters-and-Personas.md`:** Document proposing multi-field refinements for Worlds, Characters, Personas, and Notes via Workspace Neuromancer (`propose_asset_changes` / `propose_note_change`), reviewing Before → After diffs on the Batched Checklist Proposal Card, inline editing before **Apply Selected**, CoW library fork notices, and the dirty-modal guard / clean-modal auto-sync behavior (noting map topology, media, default `'User'` persona, and `char_note_*` boundaries).
- **`Playing-Directing-and-Mechanics.md`:** Update Workspace Neuromancer mechanics summary to include asset & note checklist proposals alongside Read-Only Advisory mode.
- **`First-Campaign-and-Interface-Tour.md`:** Mention reviewing and applying checklist proposals inside the docked Workspace Neuromancer drawer alongside open sheets.
