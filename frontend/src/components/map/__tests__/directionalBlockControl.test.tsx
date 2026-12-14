import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { LocationEdge, LocationNode } from "../../../types";
import {
  DirectionalBlockControl,
  getDirectionalBlockState,
} from "../DirectionalBlockControl";
import { MapLinkInspectorSection } from "../MapLinkInspectorSection";
import { applyEdgePairPatchToEdges } from "../mutations/edgeSnapshotOps";
import type { LinkPairInspectorData } from "../topologyProjection";

function makePair(): { fwd: LocationEdge; rev: LocationEdge } {
  const fwd: LocationEdge = {
    id: "edge_fwd",
    world_id: "w1",
    from_location_id: "loc_courtyard",
    to_location_id: "loc_archive",
    direction_label: "Oaken door to Archive",
    compass_direction: "N",
    distance_meters: 15,
    speed_modifier: 1,
    travel_mode: null,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  };
  const rev: LocationEdge = {
    id: "edge_rev",
    world_id: "w1",
    from_location_id: "loc_archive",
    to_location_id: "loc_courtyard",
    direction_label: "Oaken door to Courtyard",
    compass_direction: "S",
    distance_meters: 15,
    speed_modifier: 1,
    travel_mode: null,
    obstacles: [],
    is_blocked: false,
    is_secret: false,
  };
  return { fwd, rev };
}

describe("DirectionalBlockControl and asymmetric edge block patching", () => {
  it("resolves directional block state across bidirectional and one-way links", () => {
    expect(getDirectionalBlockState(false, false, true)).toBe("open");
    expect(getDirectionalBlockState(true, true, true)).toBe("both");
    expect(getDirectionalBlockState(true, false, true)).toBe("forward_only");
    expect(getDirectionalBlockState(false, true, true)).toBe("reverse_only");
    expect(getDirectionalBlockState(true, false, false)).toBe("both");
    expect(getDirectionalBlockState(false, true, false)).toBe("open");
  });

  it("renders four directional options with group semantics when a reciprocal edge exists", () => {
    const { fwd, rev } = makePair();
    const html = renderToStaticMarkup(
      <DirectionalBlockControl
        primary={{ ...fwd, is_blocked: true }}
        reciprocal={{ ...rev, is_blocked: false }}
        fromName="Courtyard"
        toName="Archive"
        isMutatingLocked={false}
      />
    );
    expect(html).toContain('role="group"');
    expect(html).toContain('aria-label="Blocked link"');
    expect(html).toContain("Open");
    expect(html).toContain("Blocked Both Ways");
    expect(html).toContain("Blocked A→B Only");
    expect(html).toContain("Blocked B→A Only");
    expect(html).toContain("Courtyard → Archive");
    expect(html).toContain('aria-pressed="true"');
  });

  it("renders two options when one-way (no reciprocal edge)", () => {
    const { fwd } = makePair();
    const html = renderToStaticMarkup(
      <DirectionalBlockControl
        primary={{ ...fwd, is_blocked: false }}
        reciprocal={null}
        fromName="Courtyard"
        toName="Archive"
        isMutatingLocked={false}
      />
    );
    expect(html).toContain('role="group"');
    expect(html).toContain('aria-label="Blocked link"');
    expect(html).toContain("Open");
    expect(html).toContain(">Blocked<");
    expect(html).not.toContain("Blocked A→B Only");
    expect(html).not.toContain("Blocked B→A Only");
  });

  it("applies asymmetric forward/reverse block patches and preserves legacy mirroring when omitted", () => {
    const { fwd, rev } = makePair();

    // A→B only
    const aOnly = applyEdgePairPatchToEdges([fwd, rev], fwd.id, {
      is_blocked: true,
      reciprocal_is_blocked: false,
    });
    expect(aOnly.changed).toBe(true);
    expect(aOnly.nextEdges.find((e) => e.id === fwd.id)?.is_blocked).toBe(true);
    expect(aOnly.nextEdges.find((e) => e.id === rev.id)?.is_blocked).toBe(false);

    // B→A only
    const bOnly = applyEdgePairPatchToEdges(aOnly.nextEdges, fwd.id, {
      is_blocked: false,
      reciprocal_is_blocked: true,
    });
    expect(bOnly.changed).toBe(true);
    expect(bOnly.nextEdges.find((e) => e.id === fwd.id)?.is_blocked).toBe(false);
    expect(bOnly.nextEdges.find((e) => e.id === rev.id)?.is_blocked).toBe(true);

    // Legacy caller omitting reciprocal_is_blocked mirrors is_blocked across both directions
    const mirrored = applyEdgePairPatchToEdges([fwd, rev], fwd.id, {
      is_blocked: true,
    });
    expect(mirrored.changed).toBe(true);
    expect(mirrored.nextEdges.find((e) => e.id === fwd.id)?.is_blocked).toBe(true);
    expect(mirrored.nextEdges.find((e) => e.id === rev.id)?.is_blocked).toBe(true);
  });

  it("renders partial directional lock pills (Blocked A→B, Blocked B→A, Blocked) in link bundle rows", () => {
    const { fwd, rev } = makePair();
    const locs: LocationNode[] = [
      {
        id: "loc_courtyard",
        world_id: "w1",
        name: "Courtyard",
        summary: "Yard",
        description: "Open yard",
        environmental_tags: [],
        is_starting_location: true,
        is_visited: true,
        lore_nodes: [],
        props: [],
      },
      {
        id: "loc_archive",
        world_id: "w1",
        name: "Archive",
        summary: "Books",
        description: "Quiet hall",
        environmental_tags: [],
        is_starting_location: false,
        is_visited: false,
        lore_nodes: [],
        props: [],
      },
    ];
    const bundle: LinkPairInspectorData[] = [
      { pairKey: "k1", primary: { ...fwd, id: "e_ab_only", is_blocked: true }, reciprocal: { ...rev, id: "e_ab_rev", is_blocked: false } },
      { pairKey: "k2", primary: { ...fwd, id: "e_ba_only", is_blocked: false }, reciprocal: { ...rev, id: "e_ba_rev", is_blocked: true } },
      { pairKey: "k3", primary: { ...fwd, id: "e_both", is_blocked: true }, reciprocal: { ...rev, id: "e_both_rev", is_blocked: true } },
    ];
    const html = renderToStaticMarkup(
      <MapLinkInspectorSection
        mode="editor"
        allLocations={locs}
        allEdges={bundle.flatMap((p) => (p.reciprocal ? [p.primary, p.reciprocal] : [p.primary]))}
        selectedEdgeBundle={bundle}
        onClose={() => {}}
      />
    );
    expect(html).toContain("Blocked A→B");
    expect(html).toContain("Blocked B→A");
    expect(html).toContain(" Blocked</span>");
  });
});
