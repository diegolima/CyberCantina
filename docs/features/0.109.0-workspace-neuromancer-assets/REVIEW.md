---
feature: workspace-neuromancer-assets
target_version: 0.109.0
epic: workspace-neuromancer
github_issue: 24
document_type: review
status: completed
last_updated: 2026-12-09
---

# Pre-Implementation Review: Traps, Risks & Mitigations
## Asset Authoring Change Proposals (Phase 2)

**Epic:** [workspace-neuromancer](../../epics/workspace-neuromancer.md)  
**GitHub Issue:** [#24](https://github.com/diegolima/CyberCantina/issues/24)

---

### Trap 1: `worlds` and `characters` Tables Have No `updated_at` Column
- **Reality in codebase:** `backend/app/db/schema.sql` and `WorldRecord`/`CharacterRecord` store `created_at` (and `version` on Characters), whereas `personas` and `user_notes` have `updated_at`. Assuming `.updated_at` exists on `WorldRecord` or `CharacterRecord` crashes at runtime or weakens concurrency detection.
- **Mitigation:** Compute a deterministic SHA-256 `base_snapshot_hash` over the canonical serialized record state at proposal creation (`proposals_common.compute_asset_snapshot_hash`) paired with `base_version` (`CharacterRecord.version`), `base_updated_at` (`PersonaRecord`/`UserNoteRecord`), and `pending_deletion == False` checks. `/apply` rejects mismatches with `HTTP 409 Conflict`.
- **Verification:** Tests modifying a World, Character, Persona, or Note between proposal creation and `/apply` assert `HTTP 409` without mutating SQLite.

### Trap 2: Virtual Character Creator Notes (`char_note_*`) Bypass Character CoW & Versioning
- **Reality in codebase:** `NotesRepo.get_user_note` and `update_user_note` (`backend/app/db/subrepos/notes.py`) synthesize virtual `char_note_<char_id>` entries directly against `characters.creator_notes` — updating them via SQL `UPDATE characters SET creator_notes = ...` **without** checking `campaigns_using`, creating a CoW fork, or bumping `character_versions`!
- **Mitigation:** Hard-reject any `char_note_*` ID in both `propose_note_change` and `/apply`, returning a curated error instructing Neuromancer/the user to edit `creator_notes` through `propose_asset_changes(kind="character")` so CoW & versioning are always respected.
- **Verification:** Unit/router test passing `char_note_<id>` to `propose_note_change` and `/apply` asserts rejection and zero DB mutation.

### Trap 3: Default `'User'` Persona Is Immutable
- **Reality in codebase:** `PersonasMixin.update_persona` raises `DomainBadRequestError` for `is_default_persona_id(persona_id)`.
- **Mitigation:** Check `is_default_persona_id(persona.id)` in `propose_asset_changes(kind="persona")` and `/apply`, returning a curated explanation telling the user to clone/create a custom persona instead of emitting an un-applicable checklist card.
- **Verification:** Test proposing/applying changes against `persona_default_<user_id>` asserts rejection.

### Trap 4: Character CoW Media Orphaning, `VoiceAnchor`/`MemoryShard` Missing IDs & World CoW Character Cascades
- **Reality in codebase:** When `update_character` forks a Character (`campaigns_using > 0`), `_reconcile_character_media_for_id` copies/remaps media URLs ONLY when `portraits`/`gallery` are carried or omitted from `model_fields_set`. Meanwhile, `VoiceAnchor` has no `id` field (`context`, `snippet` only), library `MemoryShard.id` is often `None`, `BaselinePsyche` uses `{mood_label, valence, arousal, temperament, initial_worldview, default_objective}`, and Phase 1's `serialize_character_detail` omits `voice_anchors`/`memory_shards`/`creator` and flattens items to names without IDs. Finally, a **World** CoW fork (`update_world` -> `aupdate_world`) repoints characters' `world_id` and artifact `lore_id`s in `update_graph.py`.
- **Mitigation:**
  - Always commit Characters via `await repo.aupdate_character(...)` omitting `portraits`/`gallery` from `model_fields_set` and keeping `world_id` read-only (`ItemInstance.lore_id` validated against `orig.world_id`).
  - Address `voice_anchors` via deterministic `va_<idx>` (0-based index + exact `before` match) and `memory_shards` via `shard.id or f"shard_idx_{idx}"`; enrich `context_builder.py` `get_asset` serializers with structured item/anchor/shard/lore IDs.
  - After any World `/apply`, refresh **both** `worlds` and `characters` in frontend state (`useWorkspaceModalSync`).
- **Verification:** Tests cover Character CoW media reconciliation, `va_<idx>` / `shard_idx_<idx>` round-trips, World CoW character repointing, and invalid `ItemInstance.lore_id` rejection.

### Trap 5: World Map Topology, `LoreNode` Scope Rules & Deep Container Lore Corruption
- **Reality in codebase:** `WorldUpdatePayload` validates container hierarchy (`depth <= 4`) and graph reachability (`validate_world_reachability`). `LoreNode` has no `is_secret` boolean field (unlike `PersonaLoreEntry`), requires non-empty `entity_tags` (`1..20`), and `_enforce_scope_invariants` forbids `category == "secret"` on world-level lore and forbids `artifact|figure|threat` on location/container lore. Container lore is strictly allowed only on `depth === 1`.
- **Mitigation:** Never allow `propose_asset_changes(kind="world")` to add/remove/reparent locations or containers, alter `edges` or `props`, or edit container lore for `depth > 1`. Enforce exact `LoreNode` scope rules (`entity_tags`, category per scope, `event_timestamp` cleared when `category != "history"`). `apply_world_proposal` clones `orig.containers`, `orig.locations`, and `orig.edges` verbatim, merging only approved prose/metadata/lore patches.
- **Verification:** Tests assert `edges`, `containers` count/IDs, `locations` count/IDs, and coordinates remain identical; `depth == 2` container lore, world-level `"secret"` lore, and empty `entity_tags` fail validation.

### Trap 6: Indirect Prompt Injection & Inline-Edited `object` Key Smuggling
- **Reality in codebase:** Malicious bios/creator_notes could instruct Neuromancer to emit harmful changes or forge "Before" claims, and a crafted `/apply` `edited_values` payload on an `object` change item could attempt to overwrite protected structural keys (`id`, `location_id`, `container_id`, `lore_id`, `depth`) or inject HTML/XSS.
- **Mitigation:** Retain `<untrusted_asset_data>` fencing in context/read outputs, compute `before` strictly from SQLite inside the tool executor, restrict `edited_values[change_id]` on `object` items strictly to allowlisted editable text/chip subfields (`title`, `content`, `entity_tags`, `name`, `note`, `keywords`, `context`, `snippet`, `summary`, `deadline_cue`) merged onto the server-validated `after` object, re-run full Pydantic validators & markup sanitizers (`sanitize_character_markup`, `WorldLoreNodeDraft`, etc.), and never persist any change without explicit user click on `/apply`.
- **Verification:** Tests confirm HTML/XSS and smuggled structural keys (`id`, `lore_id`, `depth`) in proposed or `edited_values` payloads are stripped/rejected while `before` matches SQLite truth.

### Trap 7: Double-Fork Hazard on Re-Applying Partially Applied Cards
- **Reality in codebase:** If a proposal targets a CoW asset used by an active campaign, the first partial apply forks `char_A -> char_B` and marks `char_A.pending_deletion = 1`. Re-applying the same card later against `char_A` would fail or fork again.
- **Mitigation:** Each Batched Checklist Card executes as a **single one-shot atomic transaction**, transitioning `status` from `"pending"` to `"applied"` or `"partially_applied"` (with `applied_change_ids` and unselected items marked `"skipped"`). Subsequent `/apply` calls on non-`pending` proposals return `HTTP 409`.
- **Verification:** Partial-apply test asserts card becomes `partially_applied` and a second `/apply` on the same `proposal_id` returns `HTTP 409`.

### Trap 8: Clean-Modal Auto-Sync vs. Dirty-Modal Data Loss, `NotesModal` Effect Reset & `viewingHistory`
- **Reality in codebase:** `WorldInspectorModal`, `CharacterInspectorModal`, `PersonaEditorModal`, and `NotesModal` hold local React state (`useState`) initialized on mount, `CharacterInspectorModal` also has `viewingHistory` (read-only past version inspection), and `NotesModal` has `useEffect(..., [selectedNoteId, isCreatingNew, notes])` (`NotesDrawer.tsx:495-509`), which overwrites `formTitle`/`formContent`/`formTags`/`formStarred` whenever the `notes` prop changes — even if creating a new note or editing a different note!
- **Mitigation:**
  - Report `(isDirty || viewingHistory)` for Characters and `isDirty` for Worlds/Personas/Notes via `onDirtyChange` callbacks into `useWorkspaceModalSync`.
  - `checkOpenModalDirtyConflict` blocks apply for the matching open World/Character/Persona when dirty (or `viewingHistory`), and blocks **any** `note` proposal (`create` OR `update`) whenever `NotesModal` is open and `isDirty === true` so refreshing `notes` never clobbers an active draft.
  - When open & clean, update `inspectingWorld`/`inspectingCharacter`/`editingPersona`/`notes` (plus both `worlds` and `characters` after World applies), bump per-modal `workspaceGmSyncRevision` key, and update `workspaceGm.activeContext` when `applied_target_id !== target_id`.
- **Verification:** Pure unit tests for `checkOpenModalDirtyConflict` (all 4 modal types, dirty/clean/`viewingHistory`, and `NotesModal` blocking both `create` and different-note `update` while `isDirty`) plus modal state sync helpers.

### Trap 9: Small-Model JSON Truncation, Empty-Field Omission & Loop Re-Calling
- **Reality in codebase:** Local 8B–12B models under low `gm_max_tokens` (128–1024) or Pydantic schemas with defaulted fields drop JSON keys, truncate multi-field tool calls, or re-call proposal tools multiple times in a loop.
- **Mitigation:** Use `compute_tool_round_max_tokens` (`min(max(gm_max_tokens, 2048), 4096)` clamped to `context_size`), require explicit `required` keys in `propose_asset_changes` and `propose_note_change` JSON schemas, use compact sparse patch objects, return explicit `"proposal_staged"` feedback with instruction not to re-call for that target, cap `MAX_PROPOSALS_PER_TURN = 3`, and reject duplicate `(target_kind, target_id)` proposals within one turn.
- **Verification:** Tool loop tests verify `complete_with_tools` receives floored `max_tokens >= 2048` clamped to `context_size` on `propose_asset_changes`, and duplicate/over-cap tool calls in a single turn are cleanly guarded.

### Trap 10: Code-Size Budgets & Grandfathered Modal LOC Ceilings
- **Reality in codebase:** `scripts/check_code_budgets.py --check` enforces `<= 800` LOC on regular files (`useWorkspaceGm.ts` is already `746/800`, `App.tsx` is `778/800`, `AppModals.tsx` is `755/800`) and grandfathered ceilings (`HomeScreen.tsx <= 946`, `NotesDrawer.tsx <= 974` — currently `974/974`, `PersonaEditorModal.tsx <= 1426`, `CharacterInspectorModal.tsx <= 1047`).
- **Mitigation:** Put proposal state & sync logic into dedicated new modules (`proposals_common.py`, `asset_proposals.py`, `note_proposals.py`, `useWorkspaceGmProposals.ts`, `useWorkspaceModalSync.ts`, `workspaceGmProposalHelpers.ts`, `WorkspaceGmProposalCard.tsx`, `WorkspaceGmChangeRow.tsx`, `05f-workspace-gm-proposals.css`; extract `AppAuthenticatedWorkspace.tsx` if `App.tsx` approaches 790 LOC). When adding `onDirtyChange` / sync hooks to grandfathered modals (`NotesDrawer.tsx`, `CharacterInspectorModal.tsx`, `PersonaEditorModal.tsx`), trim equal comment/blank lines so LOC stays strictly `<=` baseline, and run `check_code_budgets.py --check` immediately after edits.

### Trap 11: Error Leakage, Log Injection, Repo Encapsulation & Controlled Delimiter Inputs
- **Reality in codebase:** Endpoints must avoid raw `str(exc)` (`py/stack-trace-exposure`), sanitize dynamic IDs (`sanitize_log_value`), avoid private `repo._connect()` queries outside `db/repos`, and use `TagChipsInput` instead of `<input value={tags.join(", ")}>` when inline-editing `string_list` fields.
- **Mitigation:** Wire explicit curated exception handling on `/apply` & `/dismiss` with negative leak tests asserting raw internal error messages never appear in HTTP JSON, sanitize logged IDs, expose `count_campaigns_using_world` / `count_campaigns_using_character` publicly on the repository, and mount `TagChipsInput` inside `WorkspaceGmChangeRow` for `string_list` inline edits.
