---
feature: world-bundled-characters
target_version: TBD
document_type: frd
status: in_progress
last_updated: 2026-12-13
---

# Feature Requirements Document (FRD)
## World-Bundled Secondary Characters

**Status:** Draft (Awaiting User Approval — Revised After Pre-Implementation Audit)  
**Companion Docs:** [REVIEW.md](./REVIEW.md) · [PLAN.md](./PLAN.md)

---

## 1. Problem Statement

CyberCantina worlds often benefit from a supporting cast of recurring locals—bartenders, clinic medics, dockmasters, street informants, checkpoint guards—that make locations feel lived-in on their own schedules. Today, however, every NPC must live as a top-level record in the user's **Characters** library:

1. **Character Library Bloat:** Importing 4–5 populated worlds floods `GET /api/characters`, the Home Characters Picker, New Campaign Step 2, and Export Bundle modals with minor supporting NPCs alongside hand-crafted main characters—even with world badges and filtering (`v0.69.0`).
2. **Campaign Setup Clutter:** Exposing every minor local's starting location and multi-stop routine in New Campaign Step 2 and Step 3 turns campaign creation into a noisy configuration wall.
3. **Single-World Sharing Friction:** Single-world `.zcc` exports ([`exporter.py`](../../../backend/app/services/zcc/exporter.py)) only include explicitly selected characters, forcing authors to manage multi-entity bundles or lose a world's local cast.
4. **On-Screen Latency & Scene Hijacking:** If 6–15 locals exist in a world and several congregate in a hub room, running full Phase 3 cognition and Phase 5 character-agent LLM calls for every co-present NPC multiplies turn latency and lets background bartenders hijack scenes meant for the player and main cast.
5. **Live HUD Noise:** Putting every minor local into `Elsewhere`, minimap/full-map occupant badges (`v0.82.0`), World Codex, and off-site `@` mention lists buries the main characters the player actually tracks.

---

## 2. Goals & Non-Goals

### Goals
1. **Scoped Characters in One Table (`character_scope`):** Reuse `characters` with `character_scope IN ('library', 'world_bundled')` (enforcing `world_id IS NOT NULL` for `world_bundled`) and a dedicated `address_aliases: list[str]` field for role/nickname addressing (`"bartender"`, `"barkeep"`, `"doc"`), keeping `GET /api/characters` scoped to `'library'` by default.
2. **Spoiler-Free Campaign Creation & 0-Main-Character Play:** Add a single toggle **`Include world cast (N characters)`** (default **ON** when `N > 0`, hidden when `N === 0`) that enrolls all non-deleted bundled characters using their hidden defaults, and allow starting a campaign with **0 selected library characters** when enabled (`start_focus = "world"`).
3. **Secret-Location & Non-Spawn-Flagged Defaults + Turn-0 Stability:** Allow world-authored bundled defaults to start in any active base location of that world (including the world's starting room, rooms without `is_character_starting_location = 1`, or secret locations/edges—exempt from player-facing `403` routine-stop errors), and spawn bundled characters at their defaults on Turn 0 without altering `start_focus = "character"` greetings or default `first_person` narrative voice for 1-lead campaigns.
4. **Zero-Extra-LLM Pre-Cognition Wake-Up Gate & Dormant Fast-Path:** Deterministically wake co-present bundled characters only when addressed (`@Name:`, word-boundary/length-gated fuzzy name or `address_aliases` match on `public_text`, 1-turn conversational stickiness, zero library characters in-room, or raw Phase 1 LLM selection); otherwise skip Zone 1 full-sheet injection, Phase 3 cognition, and Phase 5 character-agent LLM calls, inject only a 1-line ambiance stub in Zone 4, and run deterministic CARE decay + movement.
5. **Low-Clutter Live Visibility (`Here`-Only + Discovery Gating):** In Player Mode (`!unlock_lore`), hide bundled characters on **both** the minimap and full map and omit them from `Elsewhere`, showing them in `Here` only when co-located—unless auto-promoted by joining the player's party or holding an active appointment with the player (`meeting_with` includes `{ kind: "player" }` or player-facing unit appointment). Gate World Codex (`"World Cast / Locals"`) and off-site remote `@mentions` on `met_character_ids`. Reveal full map/Codex visibility in GM Mode (`unlock_lore === true`).
6. **Lightweight Authoring & Non-Destructive Copy/Promote:** Add a **Cast** tab to the World Editor ([`WorldInspectorModal.tsx`](../../../frontend/src/components/world/WorldInspectorModal.tsx), `mode === "inspector"`) with a streamlined **Quick-Edit** form plus `"Open Full Character Sheet"`, `"Copy to Character Library"` (also available from a met character's Codex dossier), and `"Copy from Library"`.
7. **Complete World-Owned Lifecycle:** Include bundled cast in single-world `.zcc` exports/imports, world deletion/soft-archival (`pending_deletion = 1` when referenced by campaigns, safe FK-ordered pruning), CoW world forks (`update_world`), `Save World from Campaign`, and built-in seed updates (`apply_world_seed_update`).

### Non-Goals (Deferred Out of v1)
- AI-assisted supporting-cast generation in the World Creation Wizard (`wizard/world/draft`) or Quick-Generate inside the Cast tab.
- Workspace GM (`Neuromancer`) cast creation/editing tools and proposals.
- Populating built-in showcase seed worlds with new bundled casts.
- World-authored bundled default NPC parties (per-character starting locations and solo routines only in v1).

---

## 3. Core Architectural Invariants

1. **Single `characters` Model, Explicit Scope:** `world_bundled` characters share the canonical `CharacterRecord`, `character_states`, `character_versions`, `campaign_characters`, `campaign_character_memories`, CARE state, and media path security boundaries (`backend/app/security/media_path.py`). Invariants:
   - `character_scope == 'world_bundled'` **requires** `world_id IS NOT NULL` (enforced by SQLite `CHECK` + Pydantic validation).
   - `"character_scope"` and `"address_aliases"` belong to `CANONICAL_CHARACTER_RECORD_KEYS` (`backend/app/schemas/character/records.py`) so `.zcc` import never treats them as unrecognized `unsupported_fields`.
   - `GET /api/characters` filters `character_scope = 'library'` by default.
2. **Nullable `campaigns.character_id` Without Breaking Narrator/Solo Turns:** World-cast-only campaigns (0 library characters) store `campaigns.character_id = NULL` (`start_focus = 'world'`, `actor_id = '__narrator__'`, `narrative_voice = 'storyteller'`), so no arbitrary bundled NPC becomes an unremovable `campaign.character_id` anchor. All SQLite turn hydrators (`LEFT JOIN character_states`), turn savers (`save_turn`), rollback/subtree cleanup, and frontend bundle consumers must tolerate `campaign.character_id is None` and `TurnNodeRecord.character_state is None` without dropping turns.
3. **Public-Text-Only Addressing Isolation:** Deterministic name and `address_aliases` matching evaluates strictly against `decomposed.public_text` (never inside `@OtherChar:` whispers), using linear-time tokenization (`re.escape` / Unicode boundary scan) and length-gated Damerau-Levenshtein matching (`len < 5` ⇒ exact word-boundary only; `5..7` ⇒ max distance `1`; `>= 8` ⇒ max distance `2`; common stopwords excluded).
4. **Dormant Prompt & Compute Cost Floor:** Dormant co-present bundled characters are **excluded from `present_characters` passed into `assemble_four_zone_messages`** (never injecting full static sheets into Zone 1 Storyteller/1st-person blocks or `<co_present_characters>` in Zone 4), incur **0 Phase 3 cognition LLM calls**, **0 Phase 5 character-agent LLM calls**, and appear in Phase 4 strictly as 1-line `<background_locals_present>` entries (`Name — Tagline`), while still executing deterministic CARE decay, off-screen movement, and `met_character_ids` tracking.
5. **Unified Player-Mode Visibility & Discovery Gate (`!unlock_lore`):**
   - **Map & `Elsewhere`:** Bundled characters are omitted from minimap badges, full-map badges/drawers, and `Elsewhere` in Player Mode **unless** they belong to the player's party (`USER_PARTY_MEMBER_ID`) or have an active appointment with the player (`status in ('pending', 'ongoing_partial', 'ongoing')` inside `characterStates[cid].movement_plan?.appointments` or their `party.movement_plan?.appointments` where `meeting_with` targets `{ kind: "player" }` or is empty), in which case standard `v0.82.0` reachability/spoiler rules govern visibility.
   - **Codex & Remote Comms:** On the active branch, `world_snapshot.met_character_ids` tracks all character IDs physically co-located with the player on at least one turn (including Turn 0, off-screen arrivals moving into the player's room in Stage 4B, and manual location overrides). In Player Mode, bundled characters absent from `met_character_ids` (and not co-located on the current leaf or promoted) are hidden from World Codex and excluded from off-site remote `@` mentions (`mentions.py` + frontend `@` picker). Secret routine stops remain masked by `mask_movement_plan_for_player` in Codex Schedule unless unlocked in GM Mode.
   - **GM Mode (`unlock_lore === true`):** All active bundled characters are visible on the full map, `MapDetailsDrawer`, and World Codex (`"World Cast / Locals"`).
6. **Non-Destructive Cross-Scope Copies & Safe World Pruning:** Copying a bundled character to the library (`copy-to-library`) or copying a library character into a world's cast (`import-from-library`) always creates an independent clone with freshly copied media (`_reconcile_character_media_for_id`, user media lock + quota checks), never mutating existing worlds or in-flight campaigns. Pruning a pending-deletion world must preserve the world while any campaign references it or its `world_bundled` characters, and must delete unreferenced `world_bundled` rows + `character_shard` vectors + media before `DELETE FROM worlds`.

---

## 4. Functional Requirements

### FR-1: Schema, Migration & Character Contracts
- Add `character_scope TEXT NOT NULL DEFAULT 'library' CHECK (character_scope IN ('library', 'world_bundled'))` and `address_aliases_json TEXT NOT NULL DEFAULT '[]'` to `characters`, plus `CHECK (character_scope != 'world_bundled' OR world_id IS NOT NULL)` in `schema.sql` and migration `m0010_world_bundled_characters.py`.
- Relax `campaigns.character_id` to `TEXT NULL REFERENCES characters(id) ON DELETE RESTRICT` in `schema.sql` and `m0010_world_bundled_characters.py` (via guarded `transactional=False` table rebuild with `PRAGMA foreign_keys = OFF` and post-rebuild `PRAGMA foreign_key_check`).
- Add `met_character_ids_json TEXT NOT NULL DEFAULT '[]'` to `world_state_snapshots` (and `met_character_ids: list[str]` to `WorldStateSnapshot`).
- Expose `character_scope: Literal['library', 'world_bundled'] = 'library'` and `address_aliases: list[str] = Field(default_factory=list, max_length=20)` on `CharacterRecord`, `CharacterUpdatePayload`, `WorldCastCreatePayload`, and `CANONICAL_CHARACTER_RECORD_KEYS` (each alias trimmed, sanitized via `sanitize_character_markup(..., single_line=True)`, deduplicated case-insensitively, max 40 chars).
- Relax `default_starting_location_id` validation for `character_scope == 'world_bundled'` so any active base location (`created_at_turn_id IS NULL AND superseded_at_turn_id IS NULL`) in `world_id` is valid (even `is_starting_location = 1` or `is_character_starting_location = 0`), while preserving the `is_character_starting_location = 1 AND is_starting_location = 0` check for `'library'` characters.
- Include `bundled_cast_count: int = 0` on `WorldRecord` (derived read count of non-deleted `world_bundled` characters for `world.id` so campaign creation never needs to fetch cast details).

### FR-2: World Cast API, Quick-Edit & Non-Destructive Conversions
- `GET /api/characters` filters `character_scope = 'library'` by default.
- Dedicated World Cast endpoints (`backend/app/routers/world_cast.py`):
  - `GET /api/worlds/{world_id}/cast` → `list[CharacterRecord]` (`world_bundled` characters belonging to `world_id`, `pending_deletion = 0`).
  - `POST /api/worlds/{world_id}/cast` → create a bundled character from Quick-Edit or full payload (hydrating valid defaults for unspecified fields such as `baseline_psyche`, `voice_anchors`, `core_persona`, validating `default_starting_location_id` & `default_routine` against `world_id`, and triggering CoW world fork if `world_id` is already used by campaigns, or keeping cast operations aligned with `WorldInspectorModal` persistence).
  - `PUT /api/worlds/{world_id}/cast/{character_id}` → update bundled character (in-place or CoW-forked via `update_character` if used by a campaign, preserving `character_scope = 'world_bundled'` and `world_id`).
  - `DELETE /api/worlds/{world_id}/cast/{character_id}` → soft-archive (`pending_deletion = 1`) or prune if unused.
  - `POST /api/worlds/{world_id}/cast/import-from-library` → clone an owned `'library'` `character_id` into `world_id` as `'world_bundled'` under `get_user_media_lock` + quota enforcement, copying media via `_reconcile_character_media_for_id` and preserving/remapping compatible `default_starting_location_id` / `default_routine` / `lore_id`s when `source.world_id == world_id` (clearing otherwise).
  - `POST /api/characters/{character_id}/copy-to-library` → clone any owned or campaign-accessible `world_bundled` character into the user's `'library'` under `get_user_media_lock` + quota enforcement, copying media via `_reconcile_character_media_for_id` (optionally preserving or clearing `world_id` link).

### FR-3: World Editor `Cast` Tab & Quick-Edit UX
- Add `"cast"` tab (`WorldTab`) to `WorldInspectorModal` strictly when `mode === "inspector"` (hidden in `mode === "wizard"` and `mode === "campaign"`), showing `Cast (N)` badge.
- Follow the `WorldMediaTab` dirty/CoW contract: operate against the persisted `activeWorldId`, warn when `isDirty` has unsaved World Sheet map edits (or guide user to Save before setting locations referencing newly drawn unsaved rooms), and call `onWorldMutated` after cast mutations so `bundled_cast_count` and any CoW-forked world state stay synchronized.
- **World Cast Tab (`WorldCastTab.tsx`):**
  - Lists bundled characters for the world (name, tagline, portrait thumbnail, starting location name, routine badge, address aliases preview).
  - Actions per entry: **Edit (Quick)**, **Open Full Sheet** (opens `CharacterInspectorModal` with `address_aliases` editor and `bundledWorldContext`), **Copy to Library**, and **Delete**.
  - Top actions: **+ Add Supporting Character** (opens Quick-Edit form) and **Copy from Library** (picker over library characters).
- **Quick-Edit Form (`WorldCastQuickEditor.tsx`):**
  - Fields: `Name`, `Role / Tagline`, `Address Aliases` (`TagChipsInput`), `Core Persona`, `Voice Quote(s)`, `Temperament` (`TEMPERAMENT_ARCHETYPE_OPTIONS`), `Starting Location` (`world.locations`, including secret locations and world starting room), `Default Routine / Route` (reusing routine editor helpers), and optional `Portrait` upload (uploaded after character creation via `/api/characters/{id}/portraits/default`).
  - `"Open Full Character Sheet"` button lets authors expand into full `CharacterInspectorModal`.

### FR-4: Campaign Creation Toggle & Zero-Main-Character Support
- Add `include_world_cast: bool = True` to `CampaignCreateRequest` (`POST /api/campaigns`).
- **Frontend (`NewCampaignModal` / `NewCampaignSetupSteps` / `NewCampaignReviewStep` / `useNewCampaignState`):**
  - When selected world has `world.bundled_cast_count > 0`, show **`Include world cast ({N} {N === 1 ? "character" : "characters"})`** toggle, defaulted **ON**, hiding all bundled character names, starting locations, and routines.
  - When `include_world_cast` is ON and `world.bundled_cast_count > 0`, allow advancing past Step 2 and creating a campaign with **0 selected library characters** (forcing `start_focus = "world"` and skipping Step 3 party/routine configuration for bundled cast; Review Step shows `"World Cast: N bundled characters (defaults hidden)"`).
- **Backend (`create_campaign`):**
  - Require `(len(selected_library_ids) >= 1) OR (req.include_world_cast and len(bundled_chars) >= 1)`.
  - Compute `resolve_default_narrative_voice(len(selected_library_ids), effective_start_focus)` using the **library lead count** (not total cast including bundled characters), so 1 library lead + `start_focus = "character"` retains `first_person` while 0 library leads + `start_focus = "world"` resolves to `storyteller`.
  - If 0 library characters: `campaigns.character_id = NULL`, `start_focus = "world"`, `actor_id = "__narrator__"`, `narrative_voice = "storyteller"`.
  - When `req.include_world_cast` is true, merge all non-deleted `world_bundled` characters of `world_id` into `all_char_ids` using their `default_starting_location_id` (or `start_loc.id` if null/invalid) and `default_routine` (built as Turn-0 `MovementPlan`).
  - Exempt `world_bundled` authored defaults from the player-facing `403` `ForbiddenMovementPlanError` check in `validate_campaign_starting_routines` so secret starting locations and secret-stop routines succeed at Turn 0.
  - In `start_focus = "character"`, bundled characters spawn at their own defaults without replacing or crowding the focused lead's `initial_message`; seed Turn-0 `met_character_ids` with all characters starting at `start_loc.id`.

### FR-5: Pre-Cognition Wake-Up Gate & Dormant Fast-Path
- Before Phase 3 cognition (`phase1_to_3.py`), evaluate co-present characters via `evaluate_bundled_character_activations(...)` (`backend/app/engine/bundled_activation.py`):
  - All co-present `'library'` characters are always awake.
  - Pass co-present `'world_bundled'` candidates to Phase 1 in a dedicated compact `Background Locals Present` prompt block (`id`, `name`, `tagline`, `address_aliases`) instructing Phase 1 to include them in `active_speaker_id`, `speaker_order`, or `character_checks` **only** if directly engaged or affected; capture `phase1_selected_bundled_ids` from the **raw** `PreTurnLLMOutput` **before** `_normalize_phase1_speakers` pads `fallback_order` (and exclude non-selected bundled characters from `fallback_order` padding unless zero library characters are present).
  - A co-present `world_bundled` character is **awake** if ANY of the following hold:
    1. **Explicit `@Name:` mention** (`character.id in decomp.whispers_by_character_id`).
    2. **Name / `address_aliases` match on `decomp.public_text`:**
       - Exact word-boundary match (case-insensitive, Unicode-normalized) against full `name`, non-stopword name tokens (`len >= 3`), or any `address_aliases` entry.
       - Length-gated Damerau-Levenshtein fuzzy match against non-stopword `public_text` tokens: disabled for target tokens `< 5` chars; distance `<= 1` for `5..7` chars; distance `<= 2` for `>= 8` chars.
    3. **1-turn conversational stickiness:** Character was `parent_turn.actor_id`, in `parent_turn.pre_turn.speaker_order`, had a non-skipped entry in `parent_turn.cognitions`, or was in `parent_turn.whispers` — **unless** the current message explicitly redirects strictly to another character (at least one `@Other:` whisper with empty `public_text`, or `public_text` explicitly matches another co-present character and not this one).
    4. **Safety net:** Zero `library` characters are co-present in `active_location`, **OR** `character.id in phase1_selected_bundled_ids`.
- **Dormant behavior (for non-woken bundled characters):**
  - **Zone 1 & Zone 4 (`assembler.py` + `zone4_ephemeral.py`):** Exclude dormant bundled characters from `present_characters` passed to `assemble_four_zone_messages` (preventing Zone 1 full-sheet leakage) and pass `dormant_bundled_characters` separately so Zone 4 renders only `<background_locals_present>` (`- <Name> — <Tagline> (passive ambiance unless directly addressed)`).
  - **Phase 3 (`cognition/runner.py`):** Excluded from Phase 3 dispatch (0 cognition LLM calls).
  - **Phase 5 (`clerk/stage0_dispatch.py` & `clerk/context.py`):** Excluded from character-agent LLM dispatch (`should_fast_path_passive_bystander` returns `True` for dormant bundled characters even on user turns), executing deterministic CARE decay + off-screen movement ticks only.
  - **Met tracking (`save_turn.py`, `post_clerk.py`, `stage5_memories_events_indexing.py`, `campaign_spatial/overrides.py`):** Carry forward `met_character_ids` in `save_turn.py`, union any characters physically co-located at `new_location_id` (not `in_transit`) after Stage 4B movement in Stage 5 / `post_clerk.py`, and union newly co-located characters on manual location overrides in `campaign_spatial/overrides.py`.

### FR-6: Live UI Visibility, Codex, Remote Comms & `campaign.character_id = NULL` Safety
- **Unified Visibility Helper (`frontend/src/utils/bundledCastVisibility.ts`):**
  - `isBundledCharacterPromoted(charId, parties, characterStates)`: true if in player's `USER_PARTY_MEMBER_ID` party or named in an active (`pending` / `ongoing_partial` / `ongoing`) appointment in `characterStates[charId].movement_plan?.appointments` or their `party.movement_plan?.appointments` targeting `{ kind: "player" }` (or empty `meeting_with`).
  - When `!unlock_lore`, non-promoted `world_bundled` characters are excluded from minimap and full-map occupant/transit badges (`mapPresence.ts`), `MapDetailsDrawer` occupant lists, and `LiveInspector`'s `Elsewhere` list (shown only in `Here` when physically co-located).
  - When `unlock_lore === true` (GM Mode), all bundled characters appear on the full map, `MapDetailsDrawer`, and inspector with a subtle `World Cast` indicator.
- **Discovery-Gated World Codex & Remote Comms:**
  - `buildCampaignCharacterEntries` (`codexHelpers.ts`) excludes `world_bundled` characters in Player Mode (`!unlockLore`) unless `metSet.has(id) || isPresent || isPromoted`.
  - In `CodexMasterPane` / `WorldCodexTab`, display met (or GM-visible) bundled characters in a distinct `"World Cast / Locals"` sub-group below main characters (`Major Characters`), and show a **"Copy to Library"** action on their `CodexCharacterDetail` header.
  - Frontend `@` picker (`frontend/src/components/chat/hooks/useComposerSlashAndMentions.ts` / `CharacterMentionPicker.tsx`) and backend remote-comms resolution (`mentions.py` / `phase1_to_3.py`) exclude off-site `world_bundled` characters unless `character.id in met_character_ids` (or GM Mode / promoted).
- **Nullable `campaign.character_id` Handling:**
  - `CampaignRecord.character_id: str | None`, `CampaignStateBundle.current_character_state: CharacterStateSnapshot | None`.
  - When `campaign.character_id` is `None`: `useAppAuthAndBootstrap.ts` skips `api.getCharacter(...)` (`campaignCharacter = null`); `HomeScreen`, `LiveInspector`, `WorldCodexTab`, `CampaignModalsHost`, `bundles.py`, `slim_bundle.py`, `props_and_hydration.py`, `episodes_and_rollback.py`, `subtree_delete.py`, `save_turn.py`, `context_setup.py`, `phase4_stream.py`, `phase5_dispatch.py`, `assembler.py`, `campaign_spatial/`, `campaign_lore_items/`, and `routers/enrich.py` operate cleanly without assuming a non-null primary character.

### FR-7: World Lifecycle & `.zcc` Portability
- **World Deletion (`worlds/update.py`, `routers/worlds.py`, `DeleteConfirmationModal.tsx`):**
  - `GET /api/worlds/{world_id}/delete-impact` reports `bundled_cast_count` alongside `campaigns_using` (surfaced in `DeleteConfirmationModal.tsx`).
  - `mark_world_pending_deletion` sets `pending_deletion = 1` on `worlds` and on `world_bundled` characters of `world_id`.
  - `prune_pending_deletion_worlds` keeps any world while campaigns reference it or any of its `world_bundled` characters, and explicitly deletes unreferenced `world_bundled` rows + their `character_shard` vector entries + their character media directories (`media_path.py`) **before** `DELETE FROM worlds WHERE id = ?` (preventing `ON DELETE SET NULL` vs. `CHECK` constraint failures).
- **World CoW Fork (`worlds/update.py` & `worlds/update_graph.py`):**
  - When `update_world` forks `source_world_id -> target_world_id` (`not reuse_ids`), repoint only `character_scope = 'library'` characters as before, while **cloning** active `world_bundled` characters onto `target_world_id` with remapped `default_starting_location_id`, `default_routine_json`, item `lore_id`s, `character_shard` vectors, and copied portrait/gallery media directories (`_reconcile_character_media_for_id`), leaving `source_world_id`'s cast untouched for existing campaigns.
- **`Save World from Campaign` (`worlds/save_from_campaign*.py`, `SaveWorldFromCampaignModal.tsx`):**
  - Carry forward active/source `world_bundled` cast onto the saved/updated world (remapping location/lore IDs and cloning media), and expose `bundled_cast_count` in `CampaignSaveWorldPreviewResponse` and `SaveWorldFromCampaignModal`.
- **`.zcc` Export & Import (`services/zcc/`, `ImportPreviewModal.tsx`):**
  - Single-world export (`GET/POST /api/export/world/{world_id}`) automatically loads and exports `world_bundled` characters linked to `world_id` (preserving `character_scope = 'world_bundled'`, `address_aliases`, `default_starting_location_id`, `default_routine`, and media).
  - Bundle export automatically bundles `world_bundled` characters for every selected world without showing them in `ExportBundleModal`'s standalone character picker; `EntitySummary.bundled_cast_count` + `ImportPreviewModal` displays bundled cast counts nested under their parent world.
  - Import (`ingest_worlds.py` / `ingest_personas_characters.py`) preserves `character_scope = 'world_bundled'`, resolves world ID remaps (accepting any valid base world location for `default_starting_location_id`), and skips orphan `world_bundled` characters whose parent world wasn't imported.
  - Campaign `.zcc` export/import (`campaign_export.py`, `campaign_ingest_structure.py`, `campaign_ingest_state.py`, `campaign_remap_turns.py`) preserves nullable `campaigns.character_id`, `character_scope`, `address_aliases`, and remaps `world_snapshot.met_character_ids`.
- **Seed Updates (`db/seed_updates.py`):**
  - Extend `update_seeded_world_for_user` to reconcile bundled seed characters keyed by `(world_id, seed_key)` (supporting in-place, CoW-fork, and preserve-custom-copy modes, without stripping valid bundled starting locations).

### FR-8: Mechanics Catalog & Wiki Documentation
- Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` (`npm --prefix frontend run mechanics:export` & `mechanics:check`) to document World Cast, pre-cognition wake-up / dormant fast-path, `Here`-only discovery, party/appointment auto-promotion, and discovery-gated Codex/remote comms.
- Plan `../cybercantina-wiki/` updates in `PLAN.md` for application at merge time.
