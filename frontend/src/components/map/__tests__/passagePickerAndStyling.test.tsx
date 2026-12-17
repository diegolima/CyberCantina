import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { LocationContainer, LocationEdge, LocationNode } from "../../../types";
import { ItemUnlockLinksPicker } from "../../ItemUnlockLinksPicker";
import { BranchAccessControl } from "../BranchAccessControl";
import { MapPassagePickerModal } from "../MapPassagePickerModal";
import {
  filterEligiblePassages,
  filterVisiblePassageTopology,
  flipOverrideDirectionAt,
  groupCandidateEdgesByContainer,
  isOverrideVisibleInTopology,
  resolveInspectedPassages,
  resolveMatchedEdgeIdsForOverrides,
  toggleEdgeInOverrides,
} from "../passagePickerHelpers";

const CONTAINERS: LocationContainer[] = [
  {
    id: "cont_citadel",
    world_id: "w1",
    depth: 1,
    name: "Iron Citadel",
    description: "Fortified keep",
    environmental_tags: [],
  },
];

const LOCS: LocationNode[] = [
  {
    id: "loc_gate",
    world_id: "w1",
    container_id: "cont_citadel",
    name: "Outer Gate",
    summary: "Gatehouse",
    description: "Heavy iron gate",
    environmental_tags: [],
    is_starting_location: true,
  },
  {
    id: "loc_vault",
    world_id: "w1",
    container_id: "cont_citadel",
    name: "Vault Hall",
    summary: "Inner vault",
    description: "Steel doors",
    environmental_tags: [],
    is_starting_location: false,
  },
  {
    id: "loc_crypt",
    world_id: "w1",
    name: "Hidden Crypt",
    summary: "Subterranean crypt",
    description: "Dark stairs",
    environmental_tags: [],
    is_starting_location: false,
  },
  {
    id: "loc_sanctum",
    world_id: "w1",
    name: "Inner Sanctum",
    summary: "Secret wing",
    description: "Forbidden chamber",
    environmental_tags: [],
    is_starting_location: false,
  },
];

const EDGE_BLOCKED: LocationEdge = {
  id: "e_gate_vault",
  world_id: "w1",
  from_location_id: "loc_gate",
  to_location_id: "loc_vault",
  direction_label: "North",
  distance_meters: 20,
  speed_modifier: 1.0,
  obstacles: [],
  is_blocked: true,
  is_secret: false,
};

const EDGE_REV: LocationEdge = {
  id: "e_vault_gate",
  world_id: "w1",
  from_location_id: "loc_vault",
  to_location_id: "loc_gate",
  direction_label: "South",
  distance_meters: 20,
  speed_modifier: 1.0,
  obstacles: [],
  is_blocked: true,
  is_secret: false,
};

const EDGE_SECRET: LocationEdge = {
  id: "e_vault_crypt",
  world_id: "w1",
  from_location_id: "loc_vault",
  to_location_id: "loc_crypt",
  direction_label: "Down",
  distance_meters: 30,
  speed_modifier: 1.0,
  obstacles: [],
  is_blocked: true,
  is_secret: true,
};

const EDGE_SECRET_WING: LocationEdge = {
  id: "e_crypt_sanctum",
  world_id: "w1",
  from_location_id: "loc_crypt",
  to_location_id: "loc_sanctum",
  direction_label: "East",
  distance_meters: 15,
  speed_modifier: 1.0,
  obstacles: [],
  is_blocked: true,
  is_secret: false,
};

describe("Passage Map Picker, Container Grouping & +Bind/BranchAccess Styling", () => {
  it("uses design-system .btn classes (zero ui-btn*) on ItemUnlockLinksPicker and BranchAccessControl", () => {
    const pickerHtml = renderToStaticMarkup(
      <ItemUnlockLinksPicker
        value={[]}
        onChange={vi.fn()}
        edges={[EDGE_BLOCKED, EDGE_REV]}
        locations={LOCS}
        containers={CONTAINERS}
        unlockLore={true}
      />
    );
    expect(pickerHtml).not.toContain("ui-btn");
    expect(pickerHtml).toContain("btn btn-sm item-unlock-links-add-btn");
    expect(pickerHtml).toContain("btn btn-sm item-unlock-links-map-btn");
    expect(pickerHtml).toContain("Pick on Map");
    expect(pickerHtml).toContain('<optgroup label="Iron Citadel">');

    const branchHtml = renderToStaticMarkup(
      <BranchAccessControl
        primary={EDGE_BLOCKED}
        reciprocal={EDGE_REV}
        fromName="Outer Gate"
        toName="Vault Hall"
        unlockLore={true}
        isMutatingLocked={false}
        onUpdateEdgeBranchLock={vi.fn()}
      />
    );
    expect(branchHtml).not.toContain("ui-btn");
    expect(branchHtml).toContain("btn btn-xs");
  });

  it("keeps 'Pick on Map' visible even when all eligible passages are already bound", () => {
    const allBoundHtml = renderToStaticMarkup(
      <ItemUnlockLinksPicker
        value={[{ from_location_id: "loc_gate", to_location_id: "loc_vault", bidirectional: true }]}
        onChange={vi.fn()}
        edges={[EDGE_BLOCKED, EDGE_REV]}
        locations={LOCS}
        containers={CONTAINERS}
        unlockLore={true}
      />
    );
    expect(allBoundHtml).toContain("Pick on Map");
    expect(allBoundHtml).not.toContain("item-unlock-links-add-btn");
  });

  it("supports passage toggling, direction flipping, container grouping, and Player Mode secret filtering", () => {
    const groups = groupCandidateEdgesByContainer([EDGE_BLOCKED, EDGE_SECRET], LOCS, CONTAINERS);
    expect(groups).toHaveLength(1);
    expect(groups[0].groupLabel).toBe("Iron Citadel");

    const added = toggleEdgeInOverrides(EDGE_BLOCKED, [], [EDGE_BLOCKED, EDGE_REV]);
    expect(added).toEqual([
      { from_location_id: "loc_gate", to_location_id: "loc_vault", bidirectional: true },
    ]);
    const flipped = flipOverrideDirectionAt(added, 0);
    expect(flipped[0].bidirectional).toBe(false);
    expect(resolveMatchedEdgeIdsForOverrides(added, [EDGE_BLOCKED, EDGE_REV])).toEqual([
      "e_gate_vault",
      "e_vault_gate",
    ]);
    const removed = toggleEdgeInOverrides(EDGE_REV, added, [EDGE_BLOCKED, EDGE_REV]);
    expect(removed).toEqual([]);

    const filteredPlayer = filterVisiblePassageTopology({
      locations: LOCS,
      containers: CONTAINERS,
      edges: [EDGE_BLOCKED, EDGE_SECRET],
      unlockLore: false,
      revealedEdgeIds: [],
      visitedLocationIds: ["loc_gate"],
      playerLocationId: "loc_gate",
    });
    expect(filteredPlayer.filteredLocations.map((l) => l.id)).not.toContain("loc_crypt");
    expect(filteredPlayer.filteredEdges.map((e) => e.id)).not.toContain("e_vault_crypt");
    expect(
      isOverrideVisibleInTopology(
        { from_location_id: "loc_vault", to_location_id: "loc_crypt", bidirectional: true },
        [EDGE_BLOCKED, EDGE_SECRET],
        false,
        filteredPlayer.revealedIds,
        filteredPlayer.revealedPairs
      )
    ).toBe(false);

    const openEdge: LocationEdge = { ...EDGE_BLOCKED, id: "e_open", is_blocked: false };
    expect(
      filterEligiblePassages({
        edges: [openEdge, EDGE_BLOCKED],
        onlyBlockedOptions: false,
        showOpenEdges: false,
      }).map((e) => e.id)
    ).toEqual(["e_gate_vault"]);
  });

  it("renders MapPassagePickerModal with staged chips and hides unrevealed secrets in Player Mode", () => {
    const html = renderToStaticMarkup(
      <MapPassagePickerModal
        isOpen={true}
        title="Unlocks Passages"
        value={[
          { from_location_id: "loc_gate", to_location_id: "loc_vault", bidirectional: true },
          { from_location_id: "loc_vault", to_location_id: "loc_crypt", bidirectional: false },
        ]}
        edges={[EDGE_BLOCKED, EDGE_REV, EDGE_SECRET]}
        locations={LOCS}
        containers={CONTAINERS}
        unlockLore={false}
        revealedEdgeIds={[]}
        visitedLocationIds={["loc_gate", "loc_vault"]}
        playerLocationId="loc_gate"
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    expect(html).toContain("Outer Gate ↔ Vault Hall");
    expect(html).not.toContain("Hidden Crypt");
    expect(html).toContain("Apply Bindings (1)");
  });

  it("masks non-secret edges behind unrevealed secret wings in both Picker and Modal and aligns inspector eligibility", () => {
    const pickerSecretWingHtml = renderToStaticMarkup(
      <ItemUnlockLinksPicker
        value={[
          { from_location_id: "loc_gate", to_location_id: "loc_vault", bidirectional: true },
          { from_location_id: "loc_crypt", to_location_id: "loc_sanctum", bidirectional: false },
        ]}
        onChange={vi.fn()}
        edges={[EDGE_BLOCKED, EDGE_REV, EDGE_SECRET, EDGE_SECRET_WING]}
        locations={LOCS}
        containers={CONTAINERS}
        unlockLore={false}
        revealedEdgeIds={[]}
        visitedLocationIds={["loc_gate", "loc_vault"]}
        playerLocationId="loc_gate"
      />
    );
    expect(pickerSecretWingHtml).toContain("Outer Gate ↔ Vault Hall");
    expect(pickerSecretWingHtml).not.toContain("Inner Sanctum");
    expect(pickerSecretWingHtml).not.toContain("Hidden Crypt");

    const modalSecretWingHtml = renderToStaticMarkup(
      <MapPassagePickerModal
        isOpen={true}
        title="Unlocks Passages"
        value={[
          { from_location_id: "loc_gate", to_location_id: "loc_vault", bidirectional: true },
          { from_location_id: "loc_crypt", to_location_id: "loc_sanctum", bidirectional: false },
        ]}
        edges={[EDGE_BLOCKED, EDGE_REV, EDGE_SECRET, EDGE_SECRET_WING]}
        locations={LOCS}
        containers={CONTAINERS}
        unlockLore={false}
        revealedEdgeIds={[]}
        visitedLocationIds={["loc_gate", "loc_vault"]}
        playerLocationId="loc_gate"
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    expect(modalSecretWingHtml).toContain("Outer Gate ↔ Vault Hall");
    expect(modalSecretWingHtml).not.toContain("Inner Sanctum");
    expect(modalSecretWingHtml).toContain("Apply Bindings (1)");

    const openUnbound: LocationEdge = { ...EDGE_BLOCKED, id: "e_open_unbound", is_blocked: false };
    const openBound: LocationEdge = {
      ...EDGE_REV,
      id: "e_open_bound",
      from_location_id: "loc_vault",
      to_location_id: "loc_gate",
      is_blocked: false,
    };
    const inspected = resolveInspectedPassages({
      baseEdges: [openUnbound, openBound],
      eligibleEdgeIds: new Set(["e_gate_vault"]),
      stagedVisible: [{ from_location_id: "loc_vault", to_location_id: "loc_gate", bidirectional: false }],
    });
    expect(inspected.map((e) => e.id)).toEqual(["e_open_bound"]);
  });
});
