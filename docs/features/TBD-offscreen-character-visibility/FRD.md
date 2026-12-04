---
feature: offscreen-character-visibility
target_version: TBD
document_type: frd
status: under_review
last_updated: 2026-12-04
---

# Feature Requirements Document — Off-Screen Character Visibility & Codex Map Jump

## 1. Problem & Goals

In CyberCantina campaigns, NPCs and NPC parties move across locations autonomously via scheduled routines and multi-hop movement plans. Today, however, Player Mode (`!unlock_lore`) provides almost no spatial visibility of where off-screen characters are:

1. Neither the right-pane **minimap** (`InspectorLocationCard`) nor the **full spatial topology map** (`SpatialTopologyCanvas` — shown both inside `LiveInspector`'s fullscreen map modal and `WorldInspectorModal`'s `Map` tab) renders occupant indicators on locations, container supernodes, or ghost external nodes.
2. In-transit characters and parties are only drawn by the GM-only `CanvasMovementOverlay` on the full map, leaving Player Mode without mid-link movement cues and causing `LiveInspector` (`presentCharacterLocations`) to still map `in_transit` characters onto their origin `current_location_id`.
3. Hovering a character in `Here` or `Elsewhere` gives no spatial feedback on the minimap showing where they are or which exit leads toward them.
4. `buildCampaignCharacterEntries` in `frontend/src/components/world/codexHelpers.ts` leaks `elsewhereLocationName` for characters located in secret-only rooms when GM Mode is off.
5. In the World Codex (`CodexCharacterDetail` and `CampaignCharacterStateTab`), a character's `Present` / `Elsewhere` / `In Transit` pill is static text—players cannot click it to jump straight to that character on the Map tab.

**Goals:**
- Give players clear, low-clutter visual awareness of visible stationary and in-transit NPCs/parties across the minimap and full spatial topology map.
- Let desktop players hover or keyboard-focus any character in `Here` or `Elsewhere` to highlight their location, transit ray, or shortest visible exit route on the minimap.
- Let players (including mobile/touch users) click the character's `Present` / `Elsewhere` / `In Transit` pill in the Codex dossier to jump straight to the Map tab focused on that character's location or active transit link.
- Enforce one unified Player-Mode (`!unlock_lore`) spoiler boundary across the minimap, full map, hover routing, `Elsewhere` panel, and Codex.

---

## 2. Core Invariant — Unified Player-Mode Visibility & Spoiler Boundary (`!unlock_lore`)

When GM Mode is off (`!unlock_lore`), all UI surfaces (minimap, full spatial topology map, hover routing, `Elsewhere` panel, and Codex character pills/labels) **must** agree on a single visibility predicate:

1. **Reachable Non-Secret Locations (`playerReachableIds`)**:
   - Computed via `computeNonSecretReachableLocationIds` over visible locations and visible edges (using starting location, `revealed_edge_ids`, `visited_location_ids`, and `active_location.id`).
   - `visitedLocationIds` is supplied from `bundle.current_world_snapshot.visited_location_ids` (in `buildCampaignCharacterEntries` / `LiveInspector`) or derived consistently from hydrated `LocationNode.is_visited === true` (plus `activeLocationId`) inside `SpatialTopologyView`, so `LiveInspector`'s fullscreen map and `WorldInspectorModal`'s `Map` tab compute identical `playerReachableIds`.
   - Covers both **visited and unvisited** non-secret reachable locations.
2. **Stationary Character Visibility**:
   - A character is **never** counted as stationary at any location while `isCharacterInTransit(...)` is `true` (fixes `presentCharacterLocations` in `LiveInspector.tsx`, which currently maps every row including in-transit characters to `state.current_location_id`).
   - A stationary character is visible when `unlock_lore` is `true`, **or** `state.current_location_id` is in `playerReachableIds`.
3. **In-Transit Character / Party Visibility**:
   - An in-transit character or NPC party is visible on map links when:
     - `plan.waypoints.length >= 2` (backend `mask_movement_plan_for_player` already strips undiscovered secret legs so secret transit leaves `< 2` waypoints), **and**
     - When `!unlock_lore`, both `fromId = plan.waypoints[0]` and `toId = plan.waypoints[1]` are in `playerReachableIds`, **and** at least one visible (non-secret or revealed) edge connects `fromId` and `toId`.
   - When `in_transit === true` fails these checks in Player Mode (e.g., traversing an undiscovered secret link or into/from a secret-only location), the unit is omitted from all map badges and hover routing.
4. **Hidden Character Masking & Single Source of Truth for Codex**:
   - When `!unlock_lore` and a character is stationary in a secret-only location (outside `playerReachableIds`), `buildCampaignCharacterEntries` (`codexHelpers.ts`) must omit `elsewhereLocationName` (set `undefined`) so `CharacterRow`, `CodexCharacterDetail`, and `CampaignCharacterStateTab` render `"Elsewhere"` without leaking the secret location name.
   - Because `CodexCharacterDetail` does not receive `edges`, `parties`, or `revealedEdgeIds`, `buildCampaignCharacterEntries` (`codexHelpers.ts`) is the single source of truth that computes `isInTransit` and `mapFocusTarget` on `CodexCampaignCharacterEntry` (in addition to gating `elsewhereLocationName`).
   - When hidden in Player Mode, the Codex location pill must render as a static non-clickable `<span>` (`"Elsewhere"` or `"In Transit"`).
5. **GM Mode (`unlock_lore === true`)**:
   - All locations, secret links, and non-player characters/parties are visible (stationary counts still exclude `in_transit` characters and the player persona).

---

## 3. Occupant Badges on Minimap & Full Map

### 3.1 Visual Encoding & Counting Rules
- **Theme-Consistent Color**: Emerald (`var(--accent-emerald)` / `var(--emerald-fg)` with `var(--bg-deep)` backing), matching the existing `Here` header icon and staying visually distinct from active location/container amber (`--accent-amber`), neighbor/link cyan (`--accent-cyan`), hub/secret violet (`--accent-purple` / `--accent-violet`), and blocked/error rose (`--accent-rose`).
- **Counting Rule**:
  - Count **visible stationary non-player NPCs** only (exclude the player persona and exclude `in_transit` characters).
  - `0` visible NPCs → no badge rendered.
  - `1` visible NPC → small `User` icon badge.
  - `2+` visible NPCs → small `Users` icon badge.

### 3.2 Minimap (`InspectorLocationCard`)
- Only visible 1-hop locations rendered on the minimap (`activeLoc` at center + `immediateNeighbors`) display occupant badges.
- Place the badge at the **top-left** corner of the node tile/octagon (`pt.x - 11, pt.y - 10`) so it stays clear of the top-right cyan portal diamond and the 1–2 bottom text labels (`shortName` and `[Container]`/`[Outside]`).

### 3.3 Full Map (`SpatialTopologyCanvas`)
Both `LiveInspector`'s fullscreen map modal and `WorldInspectorModal`'s `Map` tab derive unified presence inside `useTopologyViewProjections` so both map surfaces render identical occupant and transit badges:
- **Level-0 Location & Hub Nodes (`CanvasLocationNodes`)**:
  - Render the emerald `User` / `Users` badge on top-left (`pt.x - 17, pt.y - 17`), or shifted cleanly to mid-left (`pt.x - 17, pt.y - 3`) if `isUnreachable` renders the amber `!` dot at top-left, keeping clear of the top-right portal diamond, bottom-left anchor pin, and bottom name label.
  - In `mode === "campaign"`, hide the World Editor's emerald `UserCheck` `is_character_starting_location` spawn pin so live occupant badges never collide with it; preserve `UserCheck` in `mode === "editor"`.
- **Container Supernodes (`CanvasNodesLayer`)**:
  - Render a rolled-up emerald `User` / `Users` badge with the numeric occupant count (since `148×50` supernode cards have ample room), counting all visible stationary NPCs inside descendant locations **plus** any visible intra-container in-transit NPCs whose `fromId` and `toId` both resolve inside that supernode.
- **Ghost External Nodes (`CanvasNodesLayer`)**:
  - Render the emerald `User` / `Users` badge when visible stationary NPCs occupy the external destination location.

---

## 4. In-Transit Mid-Link Representation & GM-Mode Reconciliation

- **Unified Mid-Link Badge (`data-layer="map-transit-badges"`)**:
  - Render a theme-consistent emerald `User` (1 visible moving solo NPC) or `Users` (2+ visible moving NPCs or an NPC party) badge near the midpoint of active transit links in **both** Player Mode and GM Mode.
  - **Perpendicular Offset**: Offset the badge perpendicularly off the link centerline so it clears minimap `N · 120m` ray labels and `computeBoundaryMarkerTicks` container-crossing gates, and clears full-map opaque distance pills (`CanvasEdgesLayer`).
  - **Direction-Agnostic & Projected-Endpoint Aggregation**: On the full map, bucket visible non-intra-container transit units by **projected visible endpoint pair** (`canonicalPairKey(visFromId, visToId)` after resolving through `fullMapCoords`, `ghostCoords`, and `projectedTopology.locationVisibleNodeId`) matched against `renderedEdges` so parallel, bidirectional (`A → B` / `B → A`), or supernode-aggregated edges collapse cleanly into a single `Users` badge instead of overlapping.
- **Minimap Bidirectional Matching**:
  - Because `bundle.neighbor_locations` lists outgoing edges from `activeLoc`, an NPC traveling `neighbor → activeLoc` must match the same visible ray as one traveling `activeLoc → neighbor`. (If a strictly one-way incoming link has no drawn ray on the minimap, omit the ray badge rather than inventing an unplottable ray.)
- **Full-Map GM Overlay Reconciliation (`CanvasMovementOverlay`)**:
  - Render unified mid-link transit badges in `data-layer="map-transit-badges"` (both Player Mode and GM Mode), and remove the duplicate GM-only mid-edge circle pins from `data-layer="gm-movement-overlays"`.
  - Keep `data-layer="gm-movement-overlays"` strictly GM-only (`mode === "campaign" && unlockLore`), containing dashed multi-hop planned route lines (`map-movement-route-line`) and GM unit name tags positioned clear of the unified transit badge, preserving the Player-Mode invariant that GM route overlays never render when `!unlockLore`.
  - Intra-container transit on the full map (where `fromId` and `toId` resolve to the same collapsed container supernode) rolls into that supernode's badge instead of placing a zero-length mid-link pin on top of the card.

---

## 5. Minimap Hover-Highlight & On-Hover Route-To

- **Clean Idle State**: The minimap displays only visible 1-hop presence and 1-hop transit badges at rest (no always-on dotted shortest-path icons).
- **Hover / Focus Interaction (`Here` & `Elsewhere` in `LiveInspector`)**:
  - Hovering or keyboard-focusing (`onMouseEnter` / `onMouseLeave` / `onFocus` / `onBlur`) a `CharacterRow` updates a `hoveredCharacterId` state in `LiveInspector` and highlights the minimap:
    1. **Direct Node Match (0 or 1 hop)**: Character is stationary at `activeLoc` or a 1-hop neighbor → solid emerald highlight ring/glow on that visible node.
    2. **Direct Transit Match (1-hop ray)**: Character (or their NPC party) is in transit on a visible ray connected to `activeLoc` → solid emerald highlight on that ray and its transit badge.
    3. **Multi-Hop Route-To (2+ hops)**: Character is stationary or in transit elsewhere along visible edges → compute shortest path via multi-target BFS over visible edges from `activeLoc` (seeding `[locId]` for stationary targets, or both visible endpoints `[u, v]` for in-transit targets to find the nearer endpoint; preferring unblocked edges first and falling back to blocked visible edges only if no unblocked path exists), and highlight the first-hop exit ray + a dashed/dotted directional route-to cue on that exit.
    4. **Hidden or Unreachable**: If the character is hidden in Player Mode (`!unlock_lore`) or unreachable from `activeLoc` over visible edges → no highlight.
  - **Hover Clear Lifecycle**: Clear `hoveredCharacterId` whenever the user clicks a `CharacterRow` to open the Codex or when `activeLoc.id` / `bundle.campaign.id` changes so hover highlights never get stuck behind modals or across scene transitions.
- **Scroll & Mobile Parity**: `LiveInspector` continues scrolling normally; hover/focus highlighting is a desktop/keyboard enhancement, while mobile/touch users locate off-screen characters by tapping a row to open the Codex and tapping its clickable location pill.

---

## 6. Occupant Inspection & Tooltips

- **SVG Hover Tooltips (`<title>`)**: Every location, container supernode, ghost external node, and mid-link transit badge includes a descriptive `<title>` listing the visible occupant names (and party/transit context where applicable).
- **Minimap Selected-Location Summary Card**: When *any* selected minimap location (including `activeLoc`) has `>= 1` visible stationary non-player NPC, list their names cleanly in a compact **Occupants** row inside the summary card below the minimap.
- **Full-Map `MapDetailsDrawer`**: Display a visible **Occupants** section for:
  - Selected locations (stationary visible NPCs).
  - Selected containers/supernodes (rolled-up visible stationary + intra-container transit NPCs, showing room/transit context).
  - Selected ghost external nodes (stationary visible NPCs at that destination).
  - Selected links/edges (visible in-transit characters/parties currently traversing that projected link pair).

---

## 7. Codex Clickable `Present` / `Elsewhere` / `In Transit` Pill → Map Focus

- **Where Clickable vs. Static**:
  - **Clickable**: Both the **Codex Character Dossier Header** pill (`CodexCharacterDetail`) and the **Current State tab** pill (`CampaignCharacterStateTab`), rendered as a shared `<button type="button">` component (`CharacterLocationPill`) when in campaign mode and visible under the Player-Mode visibility rule (`mapFocusTarget !== null`).
  - **Non-Clickable**:
    - Master-pane character list rows (`CodexMasterPane.tsx`) remain completely untouched static `<span>` badges so rows never contain nested interactive controls.
    - When a character is hidden in Player Mode (`!unlock_lore` and outside `playerReachableIds` / secret transit leg) or viewed outside campaign mode, render as a static `<span>` with no click affordance or location leak.
- **Unified Wording & Affordance**:
  - Unify label logic across both detail surfaces: `"Present"` / `"Present in Active Scene"`, `"In Transit"` (when `isInTransit` is true), or `"Elsewhere: <Location>"`, fixing `CodexCharacterDetail`'s current omission of `in_transit`.
  - Clickable pills include a trailing affordance icon (`ArrowUpRight` or `Compass`), pointer cursor, hover brighten, focus-visible ring, and descriptive `aria-label` / `title` (e.g., `"Show <Name> on Map"`).
- **Navigation, Extended Map Focus (`externalFocusRequest`) & Highlight Lifecycle**:
  - Clicking switches `WorldInspectorModal` to the `"map"` tab while keeping `WorldCodexTab` mounted (`display: none`) so character selection, subtab, and drafts are preserved.
  - Extend `externalFocusRequest` (used by `SpatialTopologyView` / `useTopologyViewportAndFocus.ts`) to support:
    - Stationary characters → `{ kind: "location", id: charLocationId, highlightCharacterId, nonce }` (drills into parent container, selects location, centers viewport, sets deterministic focus highlight).
    - In-transit characters → `{ kind: "transit", fromLocationId, toLocationId, edgeId?, highlightCharacterId, nonce }`:
      1. Drills into `fromLocationId`'s parent container (`containerMap` validated) and handles all 3 endpoint-projection cases for `toLocationId`: direct sibling node (`fullMapCoords[toId]`), collapsed child supernode (`fullMapCoords[locationVisibleNodeId[toId]]`), or cross-boundary ghost external node (`ghostCoords[toId]`).
      2. Selects the connecting projected edge (`setSelectedEdgeState`), clears node/container/ghost selection so `useTopologyViewportAndFocus` does not immediately wipe `selectedEdgeState`, and pans to the link midpoint.
  - **Deterministic Focus Highlight Lifecycle**: When `externalFocusRequest` provides `highlightCharacterId`, set a deterministic highlight state rendered with `map-focus-highlight-ring` on the target node (location/supernode/ghost) or transit badge/edge (verifiable in SSR Vitest), and clear it on any subsequent manual node/edge selection change, container drill-down, or modal close.

---

## 8. Out of Scope

- Always-on dotted shortest-path icons on idle minimap nodes/exits.
- Sticky/pinned minimap header layout changes in `LiveInspector`.
- Fog-of-war hiding of NPCs inside *reachable* unvisited locations.
- Extra inline "locate on map" buttons on `CharacterRow` cards.
- Backend database schema migrations or new API endpoints (all required state is already delivered in `CampaignStateBundle`).
