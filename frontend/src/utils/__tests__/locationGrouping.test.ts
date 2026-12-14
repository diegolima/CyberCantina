import { describe, expect, it } from "vitest";
import type { LocationContainer, LocationNode } from "../../types";
import { buildGroupedLocationOptions } from "../locationGrouping";

function makeCont(
  id: string,
  name: string,
  depth: 1 | 2 | 3 | 4,
  parentId: string | null = null
): LocationContainer {
  return {
    id,
    world_id: "w1",
    name,
    description: "",
    environmental_tags: [],
    depth,
    parent_container_id: parentId,
  };
}

function makeLoc(
  id: string,
  name: string,
  containerId: string | null = null
): LocationNode {
  return {
    id,
    world_id: "w1",
    name,
    summary: "",
    description: "",
    environmental_tags: [],
    is_starting_location: false,
    container_id: containerId,
  };
}

describe("buildGroupedLocationOptions", () => {
  it("groups by immediate container with ancestor breadcrumbs (L1..L4) and top-level standalone rooms", () => {
    const cRealm = makeCont("c_realm", "Northern Reach", 4, null);
    const cCity = makeCont("c_city", "Port Meridian", 3, "c_realm");
    const cDistrict = makeCont("c_dist", "Lower Ward", 2, "c_city");
    const cInn = makeCont("c_inn", "Rusty Anchor Inn", 1, "c_dist");
    const cSecret = makeCont("c_secret", "Hidden Syndicate", 1, "c_dist");

    const locations = [
      makeLoc("l_gate", "Harbor Gate", null),
      makeLoc("l_plaza", "Ward Plaza", "c_dist"), // directly in L2 without L1
      makeLoc("l_tap", "Taproom", "c_inn"),
      makeLoc("l_loft", "Attic Loft", "c_inn"),
      makeLoc("l_orphan", "Old Ruin", "c_missing"),
    ];

    const grouped = buildGroupedLocationOptions(locations, [
      cRealm,
      cCity,
      cDistrict,
      cInn,
      cSecret,
    ]);

    expect(grouped.hasContainers).toBe(true);
    expect(grouped.groups.map((g) => g.label)).toEqual([
      "Northern Reach › Port Meridian › Lower Ward",
      "Northern Reach › Port Meridian › Lower Ward › Rusty Anchor Inn",
    ]);
    // Empty container c_secret is omitted (Player-Mode spoiler safety)
    expect(grouped.groups.some((g) => g.containerId === "c_secret")).toBe(false);
    expect(grouped.groups[0].locations.map((l) => l.id)).toEqual(["l_plaza"]);
    expect(grouped.groups[1].locations.map((l) => l.id)).toEqual([
      "l_tap",
      "l_loft",
    ]);
    expect(grouped.topLevelLocations.map((l) => l.id)).toEqual([
      "l_gate",
      "l_orphan",
    ]);
  });

  it("falls back cleanly to flat ungrouped list when no containers apply and guards cyclic parent chains", () => {
    const locs = [makeLoc("l1", "Dock", null), makeLoc("l2", "Pier", null)];
    const flat = buildGroupedLocationOptions(locs, []);
    expect(flat.hasContainers).toBe(false);
    expect(flat.groups).toEqual([]);
    expect(flat.topLevelLocations.map((l) => l.id)).toEqual(["l1", "l2"]);

    const unusedCont = makeCont("c1", "Warehouse", 1, null);
    expect(buildGroupedLocationOptions(locs, [unusedCont]).hasContainers).toBe(
      false
    );

    const cyclicA = makeCont("ca", "Alpha", 2, "cb");
    const cyclicB = makeCont("cb", "Beta", 1, "ca");
    const cyclicGrouped = buildGroupedLocationOptions(
      [makeLoc("l_in_b", "Vault", "cb")],
      [cyclicA, cyclicB]
    );
    expect(cyclicGrouped.hasContainers).toBe(true);
    expect(cyclicGrouped.groups[0].label).toBe("Alpha › Beta");
  });
});
