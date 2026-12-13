---
feature: world-bundled-characters
target_version: 0.127.0
document_type: review
status: completed
last_updated: 2026-12-13
---

# Pre-Implementation Architectural Review
## World-Bundled Secondary Characters

**Companion Docs:** [FRD.md](./FRD.md) · [PLAN.md](./PLAN.md)

---

## Settled Decisions (from `/grill-me` Design Interview, 2026-12-13)

| # | Decision | Settled Outcome |
|---|---|---|
| D1 | **Storage & Ownership** | Single `characters` table with `character_scope IN ('library', 'world_bundled')` (`world_bundled` ⇒ `world_id IS NOT NULL`) and dedicated `address_aliases_json`. `GET /api/characters` returns `'library'` by default. |
| D2 | **Campaign Creation Toggle & 0-Main** | Spoiler-free toggle **`Include world cast (N characters)`** (default **ON** when `N > 0`, hidden when `0`). Allows starting with **0 library characters** (`start_focus = "world"`, `campaigns.character_id = NULL`). |
| D3 | **Secret Defaults & Turn 0** | World-authored bundled defaults may start in any base world location (including secret rooms, world start room, or non-`is_character_starting_location` rooms) and route through secret edges (exempt from player-facing `403`). On Turn 0, bundled characters spawn at their defaults even under `start_focus = "character"` without altering the lead's greeting or `first_person` voice. |
| D4 | **Pre-Cognition Wake-Up Gate** | Non-LLM matcher (`@Name:`, word-boundary + length-gated fuzzy match on name/`address_aliases` over `public_text` only) + 1-turn conversational stickiness + safety net (no library chars in room OR raw Phase 1 `PreTurnLLMOutput` selects them). |
| D5 | **Dormant Phase 4 & 5 Fast-Path** | Dormant bundled characters skip Zone 1 full sheets and Phase 3 cognition, pass only a 1-line ambiance stub to Zone 4, and skip Phase 5 character-agent LLM calls (deterministic CARE decay + movement only). |
| D6 | **Map & `Elsewhere` Visibility** | Hidden on **both** minimap & full map and omitted from `Elsewhere` in Player Mode (`Here`-only), **except** auto-promoted if in the player's party or holding an active appointment with the player; GM Mode (`unlock_lore`) reveals them on full map & inspector. |
| D7 | **Discovery-Gated Codex & Remote Comms** | Hidden in World Codex and excluded from off-site remote `@mentions` until met in-scene (`met_character_ids`); once met, shown in `"World Cast / Locals"` Codex section and reachable via remote `@mentions` (GM Mode always shows all). |
| D8 | **Authoring & Copy/Promote** | New **Cast** tab in World Editor (`mode === "inspector"`) with streamlined Quick-Edit form + `"Open Full Character Sheet"`, plus non-destructive **"Copy to Character Library"** (World Editor & met Codex dossier) and **"Copy from Library"**. |
| D9 | **World Lifecycle** | Full world ownership: included in single-world `.zcc` exports, cascade/soft-archived on world delete (FK-safe pruning), cloned (with media reconciliation) on CoW world forks & `Save World from Campaign`, and synced on built-in seed updates. |
| D10 | **v1 Deferrals** | Defer AI World Wizard cast generation, Workspace GM cast tools, populating built-in seed worlds, and world-bundled default NPC parties to follow-up increments. |

---

## Architectural Traps, Edge Cases & Planned Mitigations

### Trap 1 — Zero-Headroom Code-Size Budgets & Layer Boundaries (`tach.toml`, `.dependency-cruiser.cjs`)
- **Trap:** Key files across this feature are grandfathered at **0 net LOC headroom** in `scripts/code_budget_baseline.json`:
  - Backend: `campaigns.py` (`1016`), `character_versions.py` (`1101`), `crud_and_state.py` (`1165`), `characters.py` (`912`), `cognition/runner.py` (`1069`), `context/assembler.py` (`847`), `context/lore_scope.py` (`808`).
  - Near-800 non-grandfathered backend files: `db/repos/characters.py` (`736`), `routers/worlds.py` (`695`), `db/repos/worlds/update_graph.py` (`686`), `turn_exec/phase1_to_3.py` (`735`), `turn_exec/context_setup.py` (`766`), `engine/context/zone4_ephemeral.py` (`793`).
  - Frontend: `codexHelpers.ts` (`1045`), `CodexCharacterDetail.tsx` (`1063`), `CampaignCharacterStateTab.tsx` (`1028`), `CharacterInspectorModal.tsx` (`973`), `HomeScreen.tsx` (`943`), `ExportBundleModal.tsx` (`1184`), `ImportPreviewModal.tsx` (`1072`), `InspectorLocationCard.tsx` (`849`), `topologyProjection.ts` (`1762`), `LiveInspector.tsx` (`763`).
- **Mitigation:**
  - Execute **Phase 0 headroom extractions** before feature edits (`character_clone_helpers.py` out of `db/repos/characters.py`, `campaign_defaults.py` out of `campaigns.py` & `crud_and_state.py`, `turn_exec` helpers out of `context_setup.py` & `phase1_to_3.py`, Zone 4 helper out of `zone4_ephemeral.py`, cognition helper out of `cognition/runner.py`, and frontend UI helpers out of `codexHelpers.ts`, `CodexCharacterDetail.tsx`, `CharacterInspectorModal.tsx`, `HomeScreen.tsx`, `ImportPreviewModal.tsx`, and `LiveInspector.tsx`).
  - Place new logic in dedicated modules: `engine/bundled_activation.py`, `routers/world_cast.py`, `db/repos/worlds/cast_lifecycle.py`, `services/zcc/world_cast_io.py`, `frontend/src/utils/bundledCastVisibility.ts`, `frontend/src/components/world/WorldCastTab.tsx`, `WorldCastQuickEditor.tsx`.
  - Update `backend/tach.toml` in Phase D when creating `app.engine.bundled_activation` (`depends_on = ["app.engine.mentions", "app.schemas"]`, and add it to `app.routers` / `app.engine.clerk` as needed).
  - Verify `backend/.venv/bin/python scripts/check_code_budgets.py --check` after Phase 0 and every subsequent phase.

### Trap 2 — Nullable `campaigns.character_id` SQLite `INNER JOIN`, Save/Rollback & Frontend Blast Radius
- **Trap:** Today `campaigns.character_id` (`TEXT NOT NULL`) and `CampaignStateBundle.current_character_state` (`CharacterStateSnapshot`) are assumed non-null at runtime and in SQL:
  - **SQL `INNER JOIN` turn-drop bug:** `db/repos/turns/props_and_hydration.py` (lines 275–278, 360–363, 415–418) and `db/repos/turns/slim_bundle.py` (lines 85–88) use `JOIN character_states cs ON cs.turn_id = t.id AND cs.character_id = (CASE WHEN t.actor_id IN ('__narrator__', '__arrival__', '__solo__') THEN (SELECT character_id FROM campaigns WHERE id = t.campaign_id) ELSE t.actor_id END)`. When `campaigns.character_id` is `NULL`, `cs.character_id = NULL` evaluates unknown/false, silently dropping **every narrator/solo/arrival turn (including Turn 0)**!
  - **SQL rollback & delete bugs:** `db/repos/turns/episodes_and_rollback.py:406-413` executes `AND character_id != ?` (falsy when `campaign_character_id` is `None`); `subtree_delete.py:545` passes `campaign.character_id`.
  - **Save-turn & Phase 4/5 non-null assumptions:** `db/repos/turns/save_turn.py:185-192` assumes `character_state` is non-null (`states_by_char = {character_state.character_id: character_state}`), while `turn_exec/context_setup.py:108-130`, `turn_exec/phase4_stream.py:155-260`, `turn_exec/phase5_dispatch.py:229-260`, `db/repos/turns/bundles.py:105-115, 184`, `db/repos/turns/slim_bundle.py:393`, `db/repos/campaign_spatial/overrides.py:96`, `db/repos/campaign_spatial/parties_and_plans.py:407`, `db/repos/campaign_lore_items/items.py:340-342`, `routers/enrich.py:157`, `routers/campaign_routes/crud_and_state.py:960-961, 1094`, `db/repos/campaigns.py`, and `zcc/campaign_ingest_structure.py` all assume `campaign.character_id` is a `str`.
  - **Frontend & intermediate `tsc` build breakage:** `useAppAuthAndBootstrap.ts:143` unconditionally calls `api.getCharacter(stateBundle.campaign.character_id)`, and `HomeScreen.tsx`, `codexHelpers.ts`, `mapPresence.ts`, `appShellHelpers.ts`, `CampaignModalsHost.tsx`, and `midCampaignCharacter.ts` assume `character_id: string` / `current_character_state: CharacterStateSnapshot`. Changing TS types in Phase A before updating consumers in Phase E would break `tsc` across intermediate phases.
- **Mitigation:**
  - Convert the 4 turn hydration queries (`props_and_hydration.py` ×3, `slim_bundle.py` ×1) to `LEFT JOIN character_states cs ...` (returning `character_state=None` when `cs_character_id IS NULL`).
  - Guard `episodes_and_rollback.py:406` & `subtree_delete.py` with `(? IS NULL OR character_id != ?)`; make `save_turn(..., character_state: CharacterStateSnapshot | None = None, ...)` and `_build_primary_participant_snapshots` tolerate `None` (saving all participants via `extra_character_states`).
  - Keep Phase A backend-only; execute the `frontend/src/types/*.ts` nullable transition together with all TS consumer null guards atomically in Phase E.1 and verify with `npx tsc --typeRoots ./node_modules/@types --noEmit`.

### Trap 3 — SQLite Table Rebuild (`m0010`) & `ON DELETE SET NULL` vs. `CHECK` IntegrityError
- **Trap:**
  1. SQLite cannot `ALTER COLUMN` to drop `NOT NULL` on `campaigns.character_id`, and rebuilding `campaigns` while `PRAGMA foreign_keys = ON` triggers cascading deletes or FK errors across child tables.
  2. `characters.world_id` is `REFERENCES worlds(id) ON DELETE SET NULL` (`schema.sql:243`). Executing `DELETE FROM worlds WHERE id = ?` in `prune_pending_deletion_worlds` (`worlds/update.py:286`) while *any* `world_bundled` row still points to that world triggers `SET world_id = NULL`, violating `CHECK (character_scope != 'world_bundled' OR world_id IS NOT NULL)` with `sqlite3.IntegrityError`! Furthermore, `worlds/update.py:283` detaches `character_shard` vector entries (`SET world_id = NULL`) rather than deleting shards owned by pruned `world_bundled` characters.
- **Mitigation:**
  - In `m0010_world_bundled_characters.py` (`transactional=False`, per `backend/app/db/migrations/registry.py:153-163`), guard idempotently via `PRAGMA table_info(campaigns)`, then inside `try/finally`: `PRAGMA foreign_keys = OFF`, `BEGIN IMMEDIATE`, create `campaigns_new`, copy rows, `DROP TABLE campaigns`, `ALTER TABLE campaigns_new RENAME TO campaigns`, `COMMIT`, run `PRAGMA foreign_key_check`, and restore `PRAGMA foreign_keys = ON`.
  - In `prune_pending_deletion_worlds`, keep a world unpruned while any campaign references it **or** any of its `world_bundled` characters (`campaigns.character_id`, `campaign_characters`, or `character_states`), and explicitly delete unreferenced `world_bundled` character rows + their `character_shard` vectors + their character media dirs (`media_path.py`) **before** `DELETE FROM worlds WHERE id = ?`.

### Trap 4 — `is_character_starting_location = 1` Validation Rejects/Wipes Bundled Starting Locations
- **Trap:** `_validate_world_character_starting_location_id` (`db/repos/base.py:201-235`), `_replace_world_edges_and_repoint_chars_conn` (`worlds/update_graph.py:357-374`), and `seed_updates.py:150` all enforce `is_starting_location = 0 AND is_character_starting_location = 1`. That rejects or wipes valid bundled NPC spawns placed in the world's starting room or any room not marked `is_character_starting_location = 1`.
- **Mitigation:** Scope the `is_character_starting_location = 1 AND is_starting_location = 0` requirement strictly to `character_scope = 'library'`; for `character_scope = 'world_bundled'`, validate only that `location_id` is an active base location (`created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL`) of `world_id` across `base.py`, `worlds/update_graph.py`, `seed_updates.py`, and `zcc/ingest_personas_characters.py`.

### Trap 5 — `resolve_default_narrative_voice` Flips 1-Lead Campaigns to `storyteller`
- **Trap:** `campaigns.py:265` calls `resolve_default_narrative_voice(len(all_char_ids), effective_start_focus)`. When a user picks 1 library lead (`start_focus = "character"`) on a world with `include_world_cast = True`, `len(all_char_ids) > 1` silently switches the campaign default from `first_person` to `storyteller`.
- **Mitigation:** Pass `len(selected_library_ids)` (the user-selected library character count, excluding auto-enrolled bundled cast) to `resolve_default_narrative_voice` so 1 library lead stays `first_person` while 0 library leads (`start_focus = "world"`) resolves to `storyteller`.

### Trap 6 — Zone 1 Full-Sheet Leakage, Phase 1 `fallback_order` Auto-Wake & Dormant Phase 5 Isolation
- **Trap:**
  1. **Zone 1 leakage:** `assemble_four_zone_messages` (`engine/context/assembler.py:473-492`) renders full static sheets (`_format_cast_character_entry` in `zone1_static.py`) for every entry in `present_characters` directly into **Zone 1**, not only Zone 4! Also `assembler.py:464, 500, 508` assumes `character` is non-null.
  2. **Phase 1 100% false-positive wake-up:** `_normalize_phase1_speakers` (`phase1_pre/analysis.py:240-250`) unconditionally pads `analysis.speaker_order` with every `cid` in `fallback_order` (all `room_chars`). Checking normalized `speaker_order` as a wake-up signal would wake *every* co-present bundled character on *every* turn!
  3. **Phase 5 & `met_character_ids` coverage:** `stage0_dispatch.py` and `stage5_memories_events_indexing.py` iterate `ctx.scene_characters`; omitting dormant characters there skips CARE decay and `met_character_ids`, while including them without gating triggers character-agent LLM calls. Meanwhile `save_turn.py`, `post_clerk.py`, and `campaign_spatial/overrides.py` must all maintain `met_character_ids` monotonically (after Stage 4B off-screen arrivals).
- **Mitigation:**
  - **Phase 1:** Pass `dormant_bundled_candidates` separately from `room_chars` (rendered as a compact `Background Locals Present` stub block); capture `phase1_selected_bundled_ids` from the **raw** `PreTurnLLMOutput` (`active_speaker_id`, `speaker_order`, `character_checks`) **before** `_normalize_phase1_speakers` pads `fallback_order`, and exclude non-selected bundled characters from `fallback_order` padding (unless zero library characters are present).
  - **Zone 1–4:** Pass `awake_present_characters` as `present_characters` into `assemble_four_zone_messages` (keeping dormant full sheets out of Zone 1 and Zone 4 `<co_present_characters>`), pass `dormant_bundled_characters` separately to emit `<background_locals_present>` in Zone 4, and make `assembler.py` handle `character: CharacterRecord | None` safely when `eff_is_solo` or `is_narrator`.
  - **Phase 5:** Keep all co-present characters in `ctx.scene_characters` with `dormant_bundled_character_ids: set[str]`; have `should_fast_path_passive_bystander` return `True` for `character.id in ctx.dormant_bundled_character_ids`; carry forward `met_character_ids` in `save_turn.py`, update it after Stage 4B arrivals in Stage 5 / `post_clerk.py`, and update it in `campaign_spatial/overrides.py`.

### Trap 7 — False Positives, ReDoS & Conversational Stickiness in Deterministic Matching
- **Trap:** Unconstrained fuzzy matching on short words (`"doc"`, `"al"`, `"keep"`, `"man"`), non-escaped/backtracking regexes, or raw `user_message` scanning (leaking `@Other: "bartender"`) causes false wake-ups and `py/polynomial-redos`; meanwhile stateless matching drops multi-turn replies (`"Yeah, two fingers of bourbon"`).
- **Mitigation:**
  - Evaluate strictly over `decomposed.public_text` (never `whispers`).
  - Use linear `O(N)` tokenization (`re.escape` / Unicode word scan, zero `.*?` regexes), length-gated Damerau-Levenshtein (`< 5` chars ⇒ exact only; `5..7` ⇒ max distance `1`; `>= 8` ⇒ max distance `2`), and a stopword exclusion set.
  - Keep a bundled character sticky for 1 turn if on `parent_turn` they were `actor_id`, in `speaker_order`, had a non-skipped `cognitions` entry, or were in `whispers`—and yield stickiness on explicit redirect (`@Other:` with empty `public_text`, or `public_text` explicitly matching another co-present character and not this one).

### Trap 8 — World CoW Forks, `WorldInspectorModal` Dirty Race & `Save World from Campaign` Media Isolation
- **Trap:**
  1. `_replace_world_edges_and_repoint_chars_conn` (`worlds/update_graph.py:345-355`) repoints `characters.world_id` on CoW forks, which would mutate existing campaigns' bundled cast; cloning without `_reconcile_character_media_for_id` orphans portrait/gallery media.
  2. In `WorldInspectorModal.tsx`, `Cast` tab CRUD runs via REST endpoints while the user might have unsaved staged map edits (`isDirty`) or trigger a CoW world fork (`activeWorldId` change).
- **Mitigation:**
  - On CoW fork (`not reuse_ids`), repoint only `'library'` characters and clone active `'world_bundled'` characters onto `target_world_id` with remapped locations, routines, artifact `lore_id`s, `character_shard` vectors, and deep-copied media (`_reconcile_character_media_for_id`). Apply the same helper in `Save World from Campaign`.
  - Wire `WorldCastTab` with `isDirty` and `onWorldMutated` (matching `WorldMediaTab.tsx`), using persisted `world.locations` and refreshing `activeWorldId` / `bundled_cast_count` after cast mutations.

### Trap 9 — `.zcc` Canonical Keys, Export Inclusion & Import Inspection
- **Trap:** `exporter.py` builds `characters.json` strictly from `character_ids` (`[]` on single-world export), `ingest_personas_characters.py` classifies non-canonical keys into `unsupported_fields` using `CANONICAL_CHARACTER_RECORD_KEYS`, and `campaign_remap_turns.py` must remap `world_snapshot.met_character_ids`.
- **Mitigation:**
  - Add `"character_scope"` and `"address_aliases"` to `CANONICAL_CHARACTER_RECORD_KEYS` (`schemas/character/records.py:257`).
  - Auto-include non-deleted `world_bundled` cast for all `exported_world_ids` inside `zcc/world_cast_io.py` / `exporter.py`; surface `bundled_cast_count` on `EntitySummary` in `inspector.py` & `ImportPreviewModal.tsx`; remap `met_character_ids` in `campaign_remap_turns.py` & `campaign_ingest_state.py`.

### Trap 10 — Unified Frontend Visibility, Real Appointment Schema & `test_prompt_governance.py`
- **Trap:** Duplicating visibility rules across `mapPresence.ts`, `LiveInspector.tsx`, `codexHelpers.ts`, and `useComposerSlashAndMentions.ts` invites drift; additionally, appointments live inside `movement_plan.appointments` with `AppointmentStatus = "pending" | "ongoing_partial" | "ongoing"` (`frontend/src/types/party.ts:60-90`), not a top-level list or `"scheduled"` status, and adding new prompt keys breaks `test_prompt_governance.py`.
- **Mitigation:**
  - Centralize visibility in one leaf helper `frontend/src/utils/bundledCastVisibility.ts` (importing only `../types`) that checks `USER_PARTY_MEMBER_ID` party membership and `pending`/`ongoing_partial`/`ongoing` appointments targeting `{ kind: "player" }` (or empty `meeting_with`).
  - Add **zero** new prompt keys to `backend/app/prompts/defaults.py`.
