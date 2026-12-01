---
feature: starting-locations-and-parties
epic: offscreen-movement-and-routines
github_issue: 1
target_version: 0.64.0
document_type: frd
status: completed
last_updated: 2026-12-01
---

# Feature Requirements Document (FRD)
## Starting Locations & Campaign Parties

**Status:** Completed (`0.64.0`)  
**Epic:** [Off-Screen Movement & Routines](../../epics/offscreen-movement-and-routines.md)  
**GitHub Issue:** [#1](https://github.com/diegolima/CyberCantina/issues/1)  
**Target Version:** CyberCantina `0.64.0`

---

## 1. Executive Summary & Problem Statement

### 1.1 Problem Statement
Currently, every new campaign places all participant characters at the world's single player starting location (`is_starting_location`) unless caller-supplied `character_locations` overrides them—and even then:
1. Worlds have no dedicated **Character Starting Location** flag (`is_character_starting_location`) to mark spoiler-safe secondary spawn points distinct from the player's starting hub.
2. `NewCampaignModal` provides no UI to place characters at alternative starting locations or group NPCs into pre-formed starting NPC parties (with a designated leader, optional name, and `shared_goal`).
3. `campaigns.py` (`create_campaign`) couples the player's Turn 0 `active_location_id` to `character_locations.get(character.id, start_loc.id)`, leaks off-screen character spawn locations into Turn 0 `visited_location_ids`, includes off-screen characters in `root_cognitions` / `speaker_order`, and permits selecting any character for a "Character Greeting" opening even if they do not start in the same room as the player.

### 1.2 Proposed Solution
Deliver Increment #1 of the [Off-Screen Movement & Routines Epic](../../epics/offscreen-movement-and-routines.md):
1. Add `is_character_starting_location` to `LocationNode` across SQLite (including legacy table-rebuild migration), `campaign_spatial.py` row hydration, Pydantic/TypeScript schemas, Map/World Editor (`MapDetailsDrawer` + badges), `.zcc` serialization, World Wizard drafts, and **The Green Lie** seed world (bumping `SHOWCASE_WORLD_SEED_VERSION` to `4`).
2. Refactor `NewCampaignModal` into a clean **4-step wizard** (`World & Persona` → `Select Characters` → `Starting Locations & Parties` → `Opening Scene & Voice`) supporting per-character placement, starting NPC party grouping, and co-location-gated Character Greeting openings.
3. Decouple Turn 0 `active_location_id`, `visited_location_ids`, `root_cognitions`, `speaker_order`, `active_speaker_id`, and `start_in_party_character_ids` from off-screen character spawns, validate inputs and greeting co-location upfront on `POST /api/campaigns` (`422`), and pass co-located starting NPC party metadata into Clerk Turn 0 staging (`generate_clerk_starting_placement`).

---

## 2. Core Invariants

1. **Player-Start Anchor & Mutual Exclusivity (Hard):**
   - `is_character_starting_location` is mutually exclusive with `is_starting_location` (setting one clears the other). Multiple `is_character_starting_location` nodes are permitted per world.
   - Turn 0 `active_location_id` is strictly anchored to the world's `is_starting_location` (falling back to `world.locations[0]` only if unset) and is never moved by `character_locations`.
2. **Spoiler-Safe Picker & Badges (Hard):**
   - `NewCampaignModal` strictly offers only the player's starting location plus locations explicitly flagged `is_character_starting_location = True` (hiding/disabling the location picker when none are flagged).
   - Map/Codex Character Spawn badges render **only** in the World Editor or live campaign GM Mode (`mode === "editor" || unlockLore` on Map components; `!isCampaignMode || unlockLore` on Codex components), never in live campaign Player Mode.
   - Off-screen character starting locations are excluded from Turn 0 `visited_location_ids`, `root_cognitions`, and `PreTurnAnalysis.speaker_order`.
3. **Character Greeting Co-Location Gate (Hard):**
   - `start_focus = "character"` ("Character Greeting") is available in the UI **only** when at least 1 selected character starts at the player's starting location (`start_loc.id`), and the Focused Character dropdown lists **only** co-located characters.
   - `POST /api/campaigns` enforces this invariant with `422 Unprocessable Entity` if `start_focus == "character"` targets a character whose resolved starting location is not `start_loc.id`.
4. **API Placement Flexibility & Boundary Validation:**
   - `POST /api/campaigns` continues to allow `character_locations` to reference any valid `location_id` belonging to the campaign's world (while rejecting unknown `location_id`s with `422` rather than SQLite FK `500`, and while the UI restricts the picker strictly to player start + `is_character_starting_location`).
5. **Mid-Campaign Map Immutability (`is_character_starting_location`):**
   - Like `is_starting_location`, `is_character_starting_location` is a world-authoring property: it is editable only in World Editor mode (`mode === "editor"`) and cannot be designated on newly created mid-campaign rooms or changed on existing rooms during `PUT /api/campaigns/{id}/map`.
6. **Party Integrity (`min_length=2`) & Solo Separation (Hard):**
   - Starting NPC parties create standard `PartyRecord`s (`>= 2` unique selected characters, valid `leader_id` in `member_ids`, shared `location_id`, optional `name`, optional `shared_goal`, `formed_at_turn_id = root_turn_id`).
   - Each selected character may belong to at most one group (`Your Party`, one `NPC Party`, or `Solo Characters`). Solo characters are **never** stored as 1-member `PartyRecord`s.
7. **World Atmosphere Always Available:**
   - `World Atmosphere` (`start_focus = "world"`) is always selectable in Step 4, falling back cleanly to `startingLoc.description` when `startingLoc.starting_message` is blank.

---

## 3. Functional Requirements

### FR-1: Schema, Persistence & `.zcc` Serialization (`is_character_starting_location`)
- **Database (`backend/app/db/schema.sql`, `backend/app/db/repos/schema_init.py`):**
  - Add `is_character_starting_location INTEGER NOT NULL DEFAULT 0` to `location_nodes` in `schema.sql`.
  - In `schema_init.py`, add `is_character_starting_location INTEGER NOT NULL DEFAULT 0` to **both** the legacy `location_nodes_migrated` table-rebuild DDL + `copy_cols` (~L1904–L1928) **and** an idempotent `ALTER TABLE location_nodes ADD COLUMN is_character_starting_location INTEGER NOT NULL DEFAULT 0` migration placed after the legacy rebuild block (~L1945+) so legacy databases triggering the `world_media` FK rebuild never drop the column.
- **Backend Schemas (`backend/app/schemas/world.py`):**
  - Add `is_character_starting_location: bool = Field(default=False)` to `WizardLocationNodeLLMOutput` (and carry it in `to_location_draft()`), `LocationNodeDraft` (inherited by `LocationNodeCommitDraft`), and `LocationNode`.
  - Add `"is_character_starting_location"` to `CANONICAL_LOCATION_KEYS` so `.zcc` world imports recognize the key cleanly without routing it into `unsupported_fields`.
  - Enforce mutual exclusivity (`if is_starting_location: is_character_starting_location = False`) in schema validators and draft conversion.
- **Repositories & `.zcc` I/O:**
  - Update **`backend/app/db/repos/campaign_spatial.py`** (`_row_to_location` ~L1567–L1588 — the central SQLite→`LocationNode` row hydrator, plus `metadata_override_json` handling ~L1410–L1416) to read `is_character_starting_location`.
  - Update `backend/app/db/repos/worlds.py` (`create_world`, `update_world`, and `_loc_tuples` ~L113–L144) so toggling `is_character_starting_location` on a seeded world properly sets `seed_modified = 1`.
  - Note: `backend/app/db/repos/world_locations.py` only performs `INSERT`s for runtime improvised rooms, which remain `is_character_starting_location = 0`.
  - Update `backend/app/db/repos/campaign_map_update.py` to enforce mid-campaign immutability: reject designating `is_character_starting_location = True` on newly added mid-campaign locations or changing it on existing locations mid-campaign, while preserving each existing location's `is_character_starting_location` value on save.
  - Round-trip `is_character_starting_location` cleanly in `backend/app/services/import_export_service.py` and `backend/app/services/zcc_campaign_io.py`, defaulting older `.zcc` archives lacking the key to `False`.
- **Frontend Types (`frontend/src/types/world.ts`):**
  - Add `is_character_starting_location?: boolean` (default `false` in drafts/normalizers) to `LocationNode` and `LocationNodeDraft`.

### FR-2: World/Map Editor, World Codex, World Wizard & Seed World (`The Green Lie` v4)
- **Map Editor (`MapDetailsDrawer.tsx`, `useTopologyMutations.ts`, `mapValidation.ts`, `topologyProjection.ts`, `mapSearch.ts`):**
  - Render a **"Character Starting Location"** toggle in `MapDetailsDrawer` **only when `mode === "editor"`** (never shown in live `mode === "campaign"`), disabled/cleared automatically when `is_starting_location` is active, and clearing `is_character_starting_location` if a room is promoted to player `is_starting_location`.
  - Add pure helper `computeSecretOnlyCharacterStartIds(locations, edges)` in `frontend/src/components/map/mapValidation.ts` (BFS from `is_starting_location` traversing only `!e.is_secret` edges) and render a **non-blocking warning banner** in `MapDetailsDrawer` if any Character Starting Location is unreachable or reachable only via secret edges.
  - Render a subtle **Character Spawn** badge on `SpatialTopologyCanvas.tsx`, `WorldCodexTab.tsx`, `CodexLocationDetail.tsx`, and `WorldInspectorModal.tsx` gated strictly to World Editor or GM Mode (`mode === "editor" || unlockLore` on Map components; `!isCampaignMode || unlockLore` on Codex components); omit in live campaign Player Mode.
- **World Wizard (`backend/app/wizards/world_wizard.py`, `backend/app/prompts/defaults.py`, `frontend/src/components/world/worldDraftMappers.ts`):**
  - Update World Wizard prompts so generated worlds flag 1–3 natural non-secret secondary rooms as `is_character_starting_location = True` (never flagging `is_starting_location`).
  - Update `_normalize_topology` (to deterministically clear `is_character_starting_location` whenever `is_starting_location` is `True`, handling omitted or conflicting LLM output) and `_fallback_world_expansion` (flagging a natural secondary room such as `outer_courtyard`) in `backend/app/wizards/world_wizard.py`, and preserve the flag in `worldDraftMappers.ts`.
- **Built-in Showcase Seed (`The Green Lie` v4):**
  - Flag sensible non-secret public locations in `backend/app/db/showcase_data/the_green_lie/world.json` (e.g., transit terminals, plazas, and public sector hubs—never secret rooms) with `"is_character_starting_location": true`.
  - Bump `SHOWCASE_WORLD_SEED_VERSION` from `3` to `4` in `backend/app/db/seed_catalog.py` with updated changelog, update `seed.py:_populate_green_lie_world_rows` (handles fresh seeding and `mode="replace"`), and update `seed_updates.py:_clone_world_row` (~L318–L344, handles `mode="copy_and_update"` so user-customized spawn flags are preserved).

### FR-3: Backend Campaign Creation & Turn 0 Staging
- **Request & Leaf Schemas (`backend/app/schemas/party.py`, `backend/app/routers/campaign_routes/schemas_and_gate.py`, `backend/app/routers/campaigns.py`, `frontend/src/types/{party,turn}.ts`):**
  - Define `StartingNpcPartySpec` in `backend/app/schemas/party.py`:
    - `member_ids: list[str]` (`min_length=2` after deduplication)
    - `location_id: str | None = None` *(defaults to player `start_loc.id` if omitted)*
    - `leader_id: str | None = None` *(defaults to `member_ids[0]` if omitted)*
    - `name: str | None = None`
    - `shared_goal: str | None = None`
  - Add `starting_npc_parties: list[StartingNpcPartySpec] = Field(default_factory=list)` to `CampaignCreateRequest` and `CreateCampaignPayload`, preserving facade re-exports in `backend/app/routers/campaigns.py`.
- **Endpoint Validation (`backend/app/routers/campaign_routes/crud_and_state.py`):**
  - Execute **all** request validations in `crud_and_state.py` **before** invoking Clerk staging or `repo.create_campaign`, explicitly raising `HTTPException(status_code=422, ...)`:
    - Reject any `req.character_locations` value whose `location_id` does not exist in `world.locations` (`422`, preventing SQLite FK `500`).
    - Validate every `StartingNpcPartySpec`: all `member_ids` belong to `all_char_ids` and are non-overlapping across `start_in_party_character_ids` and other `starting_npc_parties`; `leader_id` (if provided) is in `member_ids`; `location_id` (if provided) exists in `world.locations`.
    - Snap `start_in_party_character_ids` strictly to `start_loc.id`. Sync `loc_map[mid]` for every member of a `starting_npc_party` to that party's resolved `location_id`.
    - Enforce Greeting eligibility: if `req.start_focus == "character"`, resolve `focused_loc_id = loc_map.get(primary_char_id, start_loc.id)` and raise `422` if `focused_loc_id != start_loc.id`.
- **Repository Turn 0 Hygiene (`backend/app/db/repos/campaigns.py`):**
  - Anchor Turn 0 `player_loc_id = start_loc.id` for `WorldStateSnapshot.active_location_id`, player party `location_id`, `start_in_party_character_ids` snapping, and Turn 0 `build_first_visit_arrival_bundle(target_location=start_loc, ...)`.
  - Separately set `root_char_state.current_location_id = loc_map.get(character.id, start_loc.id)` so placing the primary character at a Character Starting Location never gets overridden back to `start_loc.id`.
  - Do **not** pass off-screen `extra_characters` locations into `extra_visited_location_ids` on Turn 0 `build_first_visit_arrival_bundle`.
  - Materialize `root_parties` containing both the player party (if `start_in_party_character_ids` is non-empty) and all `starting_npc_parties` (with `formed_at_turn_id = root_turn_id`, `leader_id`, `location_id`, `name`, `shared_goal`).
  - Populate `root_cognitions` **only** for characters starting at `player_loc_id`; set `root_cognition = CognitionBlock(skipped=True)` when `character.id` starts off-screen (or `skip_turn_0_cognition` is true), and keep `root_cognitions = {}` when zero characters start at `player_loc_id`.
  - Compute `speaker_list` strictly from characters co-located at `player_loc_id` (`character.id` included only when `root_char_state.current_location_id == player_loc_id`). Set `PreTurnAnalysis.active_speaker_id` to `character.id` when `effective_actor_id != "__narrator__"`, or `speaker_list[0] if speaker_list else None` when `effective_actor_id == "__narrator__"` (never fabricating an off-screen character as speaker).
- **Clerk Turn 0 World Staging (`backend/app/engine/clerk_placement.py`):**
  - Extend `generate_clerk_starting_placement(...)` and `build_fallback_placement_prose(...)` to accept `starting_npc_parties: Sequence[StartingNpcPartySpec | PartyRecord] | None = None` (with resolved `leader_id`), because `crud_and_state.py` invokes Clerk staging before `repo.create_campaign` mints `root_turn_id` and `PartyRecord`s.
  - Tag co-located NPC party members in the staging prompt with their party name, leader vs. member role, and `shared_goal` so Clerk prose introduces them naturally as a cohesive group.

### FR-4: 4-Step `NewCampaignModal` Wizard
- Refactor `frontend/src/components/NewCampaignModal.tsx` into 4 steps:
  1. **Step 1 — World, Persona & Campaign Name**
  2. **Step 2 — Select Characters** *(remove the inline `Start in Party` checkbox from character cards)*
  3. **Step 3 — Starting Locations & Parties** *(sectioned roster layout matching `PartyManagementModal`)*:
     - **Your Party:** Always anchored at `startingLoc` (`is_starting_location`). Toggleable chips/checkboxes to include unassigned characters in the player's party at start.
     - **NPC Parties:** List of drafted starting NPC parties + `+ Create NPC Party` builder (requires `>= 2` available characters not in Your Party / another NPC party, shared starting location dropdown scoped to `startingLoc` + `is_character_starting_location` nodes, Leader dropdown from selected members, optional Name, optional `shared_goal`; plus Remove action on each drafted party).
     - **Solo Characters:** Remaining selected characters not in any party. When the world has 1+ `is_character_starting_location` nodes, each solo character displays a starting location dropdown (`startingLoc` default + flagged Character Starting Locations); when none exist, show a subtle note that all characters start at `startingLoc.name` (no picker shown).
     - **State Sync:** Switching world in Step 1 clears invalid character locations / NPC party locations; deselecting a character in Step 2 removes them from `startInPartyIds` and drafted NPC parties (dropping parties with `< 2` members and reassigning leader if needed).
  4. **Step 4 — Opening Scene & Voice**:
     - **World Atmosphere:** Always enabled; shows `startingLoc.starting_message` or a subtle note that `startingLoc.description` will be used as the opening threshold when `starting_message` is blank.
     - **Character Greeting:** Enabled **only** when `coLocatedCharacters.length > 0`; if `0`, disabled with a clear hint (`"Unavailable: No characters start at <Location>"`) and `startFocus` automatically switches to `"world"`.
     - **Focused Character Dropdown:** Lists **only** `coLocatedCharacters`, automatically re-anchoring `focusCharId` if the previously focused character is moved off-screen while another remains at `startingLoc`.
     - **Turn 0 Preview:** Displays co-located characters/parties staged in `startingLoc` and summarizes any characters/parties starting elsewhere off-screen.
  - **Submission Wiring:** `handleSubmit` passes both `character_locations` (derived from solo placements + NPC party locations + Your Party anchored at `startingLoc`) and `starting_npc_parties` in `onCreate({...})`.

---

## 4. Out of Scope (Deferred to Later Epic Features)
- Off-screen movement & pathfinding ticking (`Feature #2` — [#2](https://github.com/diegolima/CyberCantina/issues/2)).
- Clock-driven routines (`target_time → location`), delay-on-interaction, and lateness cues (`Feature #3` — [#3](https://github.com/diegolima/CyberCantina/issues/3)).
- Narrative LLM routine extraction & on-screen excused departures (`Feature #4` — [#4](https://github.com/diegolima/CyberCantina/issues/4)).
