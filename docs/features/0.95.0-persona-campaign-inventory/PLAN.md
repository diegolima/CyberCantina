---
feature: persona-campaign-inventory
target_version: 0.95.0
document_type: plan
status: completed
last_updated: 2026-12-08
---

# Implementation Plan — Campaign Player Persona Inventory Management, Item Lore & Secrecy

## Stage 0: Feature Package Lifecycle
- [x] Create isolated worktree `.worktrees/persona-campaign-inventory` (`feat/persona-campaign-inventory`)
- [x] Author `FRD.md`
- [x] Author `REVIEW.md`
- [x] Author `PLAN.md`
- [x] Apply pre-implementation adversarial audit fixes to `FRD.md`, `REVIEW.md`, and `PLAN.md`
- [x] Obtain explicit user approval before writing production code

---

## Stage 1: Backend Schema, Prop Preservation, Repository Mixin, Live-Merge & Route
*(Keep all `.py` files `<= 800 LOC`, every function `<= 150 LOC`, compliant with `tach check`, and preserve `campaigns.py` / `repository.py` facade re-exports.)*

- [x] Update `backend/app/schemas/persona.py` (`PersonaItemInstance`):
  - Add `lore_id: str | None = Field(default=None, description="Linked World LoreNode ID if flagged as a world artifact.")`.
  - Normalize `flags` (`VALID_ITEM_FLAGS`), sanitize `note` (whitespace-collapsed, max 300 chars) and `name` (max 160 chars), and enforce the `"artifact"` ↔ `lore_id` invariant via `@model_validator(mode="after")` (matching `ItemInstance`).
- [x] Preserve `lore_id` on player prop acquisition:
  - `backend/app/db/repos/campaign_lore_items/props.py` (`transfer_campaign_prop` for `holder_id == "player"`): pass `lore_id=target_prop.lore_id`.
  - `backend/app/engine/clerk/stage5_memories_events_indexing.py` (`_update_player_post_turn_state`): pass `lore_id=claimed_prop.lore_id`.
- [x] Verify `.zcc` round-tripping in `backend/app/services/zcc/campaign_remap_core.py` (`_remap_items_json`) and `campaign_ingest_state.py` (`persona_turn_states` ingest): add round-trip coverage for `lore_id`, `flags`, `is_secret`, `trigger_keywords`.
- [x] Create `backend/app/db/repos/campaign_lore_items/persona_items.py` (`CampaignPersonaItemsMixin`) and compose it into `CampaignLoreItemsMixin` (`campaign_lore_items/__init__.py`), `backend/app/db/repos/__init__.py`, and `CantinaRepository` (`backend/app/db/repository.py`):
  - Implement `mutate_campaign_persona_item(...) -> CampaignStateBundle` using `BEGIN IMMEDIATE`:
    - Seed from `campaign.persona_snapshot` if `persona_turn_states` row is missing for `leaf_turn_id`.
    - Validate `lore_id` against the active branch's resolved non-tombstoned world-level `"artifact"` `LoreNode`s (`world_id = campaign.world_id`, `location_id IS NULL`, `container_id IS NULL`, `category == 'artifact'`, `campaign_id IS NULL OR campaign_id = campaign.id`, `created_at_turn_id IS NULL OR created_at_turn_id IN valid_turn_ids`, and not tombstoned on `(campaign.id, valid_turn_ids)`).
    - `add`: default `is_secret = (target != "equipped")` when `UNSET`, default `trigger_keywords = [clean_name.lower()]` when `UNSET` or empty, deduplicate `id` against existing items.
    - `equip`: move `inventory` → `equipped`, preserve `id`/`note`/`flags`/`lore_id`/`trigger_keywords`, set `is_secret = False`.
    - `unequip`: move `equipped` → `inventory`, preserve `id`/`note`/`flags`/`lore_id`/`trigger_keywords`, set `is_secret = True`.
    - `update`: locate by `item_id` or normalized name, preserve `base_item.id`, apply `UNSET`-aware updates for `new_name`, `note`, `flags`, `lore_id`, `is_secret`, `trigger_keywords`; when `new_name` changes and `trigger_keywords is UNSET`, update auto-default `[old_name.lower()]` / `[normalize_persona_item_key(old_name)]` to `[new_name.lower()]` while leaving customized keywords untouched; backfill blank parent metadata on `parent_turn_id`.
    - `remove`: remove from `equipped` and/or `inventory`.
    - Upsert `persona_turn_states` preserving `physical_stance` and `physical_context`.
- [x] Update `backend/app/db/repos/turns/post_clerk.py` and `backend/app/engine/clerk/stage5_memories_events_indexing.py`:
  - Pass `claimed_player_items: list[PersonaItemInstance] | None = None` from `stage5_memories_events_indexing.py` into `update_turn_post_clerk(...)`.
  - In `_upsert_post_clerk_persona_and_characters_conn`:
    - When a live `persona_turn_states` row exists on `turn_id` and `claimed_player_items is not None`, treat DB `(equipped, inventory)` as authoritative (preserving manual additions, deletions without `/retry-phase5` resurrection, equip/unequip bucket changes, and metadata/secrecy edits) and append only `claimed_player_items` not already present by `id` or `normalize_item_key(name)`, while updating `physical_stance` and `physical_context` from `updated_persona_turn_state`.
    - When no live row exists on `turn_id`, insert `updated_persona_turn_state`.
    - When `claimed_player_items is None` (direct repo callers), overlay live metadata onto `updated_persona_turn_state` if a live row exists.
- [x] Add `PersonaItemActionRequest` to `backend/app/routers/campaign_routes/schemas_and_gate.py` and create `backend/app/routers/campaign_routes/persona_routes.py` with `POST /api/campaigns/{campaign_id}/persona-items`; export from `campaign_routes/__init__.py` and `backend/app/routers/campaigns.py`.

---

## Stage 2: Backend Turn Engine Wiring (Zone 4 Item Lore & Live Gossip)
*(Keep `lore_scope.py <= 1029` LOC and `assembler.py <= 884` LOC / `resolve_phase2_turn_context <= 258` LOC by extracting `item_lore.py`; `zone4_ephemeral.py` requires no edits.)*

- [x] Create `backend/app/engine/context/item_lore.py`:
  - Move `resolve_triggered_item_lore` and `_item_matches_turn_signal` out of `backend/app/engine/context/lore_scope.py` into `item_lore.py` (re-exporting `resolve_triggered_item_lore` from `lore_scope.py`, `context/__init__.py`, and `phase2_context.py`).
  - Add helper `resolve_same_turn_persona_visibility(...)` computing `same_turn_reveal_audience_ids`: if `decomposed_message` is whisper-only (`not decomposed_message.public_text.strip() and decomposed_message.whispers_by_character_id`), restrict same-turn `pre_turn.revealed_persona_keys` strictly to `set(decomposed_message.whispers_by_character_id.keys())`; otherwise apply to all present NPCs.
  - Extend `resolve_triggered_item_lore` with `persona_snapshot`, `current_player_state`, and `decomposed_message` to inject triggered player persona item `note`s and linked World Artifact `lore_id`s:
    - Match player items when `_item_matches_turn_signal(...)` hits, **or** any `item.trigger_keywords` matches `signal_lower`, **or** `item.id in (pre_turn.revealed_persona_keys or [])`.
    - Compute `is_omniscient_player_scene = is_narrator or len(present_characters) == 0` (covering both Narrator and Solo scenes):
      - When `is_omniscient_player_scene`: inject triggered player item `note` and linked World Artifact lore into `updated_shared` (deduplicated against `shared_window` and existing `updated_shared`).
      - When `not is_omniscient_player_scene`: public items (`not item.is_secret`) may inject linked artifact lore into `updated_shared` and `note` into `updated_per_char[cid]`; secret items (`item.is_secret=True`) inject **both** `note` and linked artifact lore **strictly** into `updated_per_char[cid]` for present NPCs with `item.id in (c_state.unlocked_persona_keys | same_turn_keys_for_char)` (never `updated_shared`).
  - Provide a concise `resolve_context_item_lore_and_known_personas(...)` helper in `item_lore.py` called by `resolve_phase2_turn_context` (`backend/app/engine/context/assembler.py`) so `assembler.py` net-shrinks and passes whisper-safe same-turn unlocked persona items to `build_all_character_known_personas`.
- [x] Update `backend/app/engine/clerk/gossip.py` (`verify_prose_gossip_exchanges`) and `backend/app/engine/clerk/stage4_movement_gossip.py` (line 482):
  - Pass `current_player_state` into `verify_prose_gossip_exchanges` and read secret item `trigger_keywords` from `current_player_state.equipped + current_player_state.inventory` when available (falling back to `persona_snapshot`).

---

## Stage 3: Frontend Types, API Client & Inspector Action Wiring
- [x] Update `frontend/src/types/persona.ts` (automatically re-exported by `frontend/src/types/index.ts`):
  - Add `lore_id?: string | null` to `PersonaItemInstance`.
  - Add `PersonaItemActionPayload` interface (`item`, `item_id`, `action`, `target`, `new_name`, `note`, `flags`, `lore_id`, `is_secret`, `trigger_keywords`).
- [x] Update `frontend/src/api/campaigns.ts` (automatically spread onto `api` by `frontend/src/api/index.ts`):
  - Add `mutateCampaignPersonaItem(campaignId, payload) -> Promise<CampaignStateBundle>` calling `POST /api/campaigns/${campaignId}/persona-items`.
- [x] Update `frontend/src/hooks/useCampaignTurnActions.ts` (keep within `1,076` LOC baseline):
  - Add `handleMutatePersonaItem` calling `api.mutateCampaignPersonaItem` and updating `bundle`.
- [x] Wire `onPersonaItemAction` across:
  - `frontend/src/components/CampaignModalsHost.tsx`
  - `frontend/src/components/world/inspector/worldInspectorActions.ts`
  - `frontend/src/components/world/WorldInspectorModal.tsx`
  - `frontend/src/components/world/WorldCodexTab.tsx`
  - `frontend/src/components/world/codex/useWorldCodexData.ts`
  - `frontend/src/components/world/codex/CodexDetailPane.tsx` (update **both** `<CodexCharacterDetail kind="persona">` render sites: search-hit view around line 324—also passing `isCampaignMode` and `activeWorldName`—and Characters category view around line 507).

---

## Stage 4: Frontend Persona Inventory UI & Codex Tab Consistency
*(Keep all `.ts`/`.tsx` files `<= 800 LOC`, clean-room `tsc` passing, no comma-joined controlled inputs—use `TagChipsInput` for `trigger_keywords`.)*

- [x] Create `frontend/src/components/world/codexCharacter/CampaignPersonaInventoryTab.tsx` and extracted `PersonaInventoryItemCard.tsx`:
  - Mirror `CampaignCharacterInventoryTab.tsx` visual structure and controls:
    - Subtle branch-scope notice when editable: `"Applies next turn · branch state only (does not alter your library Persona)."`
    - Quick-Add form (`name` + `Carried (Secret)` / `Equipped (Public)` selector + `Add Item` button).
    - `Equipped Attire & Gear` and `Carried Inventory & Objects` sections.
    - Item cards with `Public` / `Secret` badge, `Permanent` badge, clickable `Artifact: <Title> →` jump button (or fallback `Artifact` badge if tombstoned/unlinked), `Lore Note` preview, quick `Equip` / `Unequip` button, and `Delete` button (confirming if `Permanent` is flagged).
    - Expanded inline editor: `Name`, `Mini-Lore Note` (max 300 chars), `Visibility` (`Public` / `Secret` toggle), `Reveal Trigger Keywords` (`TagChipsInput`), `Permanent` checkbox (persona-accurate tooltip), `Artifact` checkbox + World Artifact `LoreNode` select, `Save` / `Cancel`.
    - Clean read-only rendering when `!onPersonaItemAction` or `!isCampaignMode`.
- [x] Update `frontend/src/components/world/CodexCharacterDetail.tsx`:
  - Rename `CodexPersonaSubtab` `"gear"` → `"inventory"` (with safe runtime normalization if `"gear"` is ever passed) and update tab label **`Gear`** → **`Inventory`**.
  - Update `frontend/src/components/__tests__/worldCodex.test.tsx:697` (`initialPersonaSubtab="gear"` → `"inventory"`) in lockstep so clean-room `tsc` stays green.
  - In campaign mode (`isCampaignMode === true`), split Persona tabs into **`Profile`** (`Bio`, `Appearance`, `Lore & Secrets`, `Media`) and **`Live`** (`Inventory` with live styling matching Characters). Outside campaign mode, keep a clean read-only `Inventory` tab.
  - Render `<CampaignPersonaInventoryTab />` in place of the old read-only inline `gear` block.
- [x] Update `frontend/src/components/world/mechanics/mechanicsCatalog.ts` and `frontend/src/components/world/codexHelpers.ts` if any copy references Persona `"Gear"` or old read-only constraints.

---

## Stage 5: Tests, Architecture Docs & Full Verification
- [x] Add/update backend pytest suites:
  - `PersonaItemInstance` `lore_id` + `"artifact"` flag invariant & `LocationProp` `lore_id` preservation on player transfer/pickup.
  - `mutate_campaign_persona_item`: add (equipped default Public vs. carried default Secret), equip (auto-flips Public, preserves `id`), unequip (auto-flips Secret, preserves `id`), update (rename preserves `id` and syncs default `trigger_keywords` while keeping custom ones, `UNSET` partial updates, cross-campaign/cross-branch/tombstoned `lore_id` rejection, immediate-parent backfill), remove, missing `persona_turn_states` upsert, and `.zcc` round-trip.
  - `post_clerk.py` authoritative live-merge: preserves concurrent manual edits and claimed props, and `/retry-phase5` after manual item deletion does **not** resurrect deleted items.
  - `item_lore.py` + `assembler.py`: Narrator & Solo (`is_narrator=False, present_characters=[]`) omniscient recall, NPC epistemic isolation for secret vs. public `note`s and linked artifact `lore_id`, `trigger_keywords` signal matching, and whisper-only vs. public same-turn `revealed_persona_keys` isolation against bystanders.
  - `gossip.py` (`verify_prose_gossip_exchanges`): live `current_player_state` secret item keyword gossip propagation.
  - API endpoint `POST /api/campaigns/{campaign_id}/persona-items` auth, validation, and bundle return.
- [x] Add/update frontend Vitest suites:
  - `CampaignPersonaInventoryTab`: read-only vs. campaign editable mode, Quick-Add defaults, Equip/Unequip actions, Delete confirmation for `Permanent`, expanded editor (`TagChipsInput`, `is_secret` toggle, `Permanent`, `Artifact` + `lore_id` validation), and `Artifact` jump-to-lore button (plus missing/tombstoned artifact fallback).
  - `CodexCharacterDetail` & `CodexDetailPane`: Persona `"Inventory"` tab rename, `Profile` vs. `Live` rows in campaign mode, non-campaign read-only rendering, and search-hit Persona render site receiving `isCampaignMode` / `onPersonaItemAction`.
- [x] Regenerate & verify architecture docs:
  - `backend/.venv/bin/python scripts/generate_arch_docs.py && backend/.venv/bin/python scripts/generate_arch_docs.py --check`
- [x] Run full verification suite inside `.worktrees/persona-campaign-inventory/`:
  - `cd backend && .venv/bin/ruff check app tests && .venv/bin/tach check`
  - `backend/.venv/bin/pytest backend/tests`
  - `(cd frontend && npx tsc --typeRoots ./node_modules/@types --noEmit) && npm --prefix frontend run mechanics:check && npm --prefix frontend run arch:check && npm --prefix frontend run css:audit && npm --prefix frontend run build && npm --prefix frontend test`
  - `backend/.venv/bin/python scripts/check_code_budgets.py --check`

---

## Stage 6: Planned Wiki Updates (Applied at Merge Time to `../cybercantina-wiki`)
*(Deferred until merge to `main` so parallel worktrees do not collide.)*

- [x] `../cybercantina-wiki/Live-Inspector-Map-and-Timeline.md`: Document the Persona **Inventory** live tab in the Codex, Quick-Add, Equip/Unequip secrecy auto-flip (`Public` ↔ `Secret`), manual visibility & trigger keyword overrides, mini-lore notes, and `Permanent` / `Artifact` flags.
- [x] `../cybercantina-wiki/Playing-Directing-and-Mechanics.md`: Document how live player persona inventory items, visibility/trigger keywords, mini-lore notes, and linked World Artifacts interact with NPC discovery, gossip, and narration.
- [x] `../cybercantina-wiki/First-Campaign-and-Interface-Tour.md`: Update any reference to Persona `"Gear"` → `"Inventory"` if present.
