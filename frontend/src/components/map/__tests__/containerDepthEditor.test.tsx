import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
  WorkspaceGmChangeItem,
} from "../../../types";
import { CONTAINER_DEPTH_LABELS, SpatialTopologyView } from "../../SpatialTopologyView";
import { WorkspaceGmChangeRow } from "../../workspaceGm/WorkspaceGmChangeRow";
import changeRowRaw from "../../workspaceGm/WorkspaceGmChangeRow.tsx?raw";
import { areGraphSnapshotsEqual } from "../topologyProjection";
import { MapDetailsDrawer } from "../MapDetailsDrawer";
import {
  computeChangeContainerDepthSnapshot,
  computeContainerDepthOptionsPure,
} from "../topologySnapshotOps";

const mkCont = (
  id: string,
  name: string,
  depth: 1 | 2 | 3 | 4 = 1,
  parent_container_id: string | null = null,
  extra: Partial<LocationContainer> = {}
): LocationContainer => ({
  id,
  world_id: "w1",
  parent_container_id,
  depth,
  name,
  description: `${name} description`,
  environmental_tags: [],
  ...extra,
});

const mkLoc = (
  id: string,
  name: string,
  container_id: string | null = null,
  extra: Partial<LocationNode> = {}
): LocationNode => ({
  id,
  world_id: "w1",
  container_id,
  name,
  summary: `${name} summary`,
  description: `${name} description`,
  environmental_tags: [],
  is_starting_location: false,
  ...extra,
});

const mkEdge = (
  id: string,
  from: string,
  to: string,
  compass: "N" | "S" | "E" | "W" = "E",
  distance = 50
): LocationEdge => ({
  id,
  world_id: "w1",
  from_location_id: from,
  to_location_id: to,
  direction_label: `${compass} to ${to}`,
  compass_direction: compass,
  distance_meters: distance,
  speed_modifier: 1,
  obstacles: [],
  is_blocked: false,
  is_secret: false,
});

describe("Editable container layer level (outside campaigns)", () => {
  it("computes bounds for root, leaf, nested parent, multi-child floor, and locked states", () => {
    const rootLeaf = mkCont("c_leaf", "Signal Tower", 2, null);
    const leafOpts = computeContainerDepthOptionsPure({
      container: rootLeaf,
      containers: [rootLeaf],
    });
    expect(leafOpts.minLevel).toBe(1);
    expect(leafOpts.maxLevel).toBe(4);
    expect(leafOpts.options.every((o) => o.allowed)).toBe(true);

    // Container holding Level 0 locations (N=0 child containers) allows lowering to L1 and preserves locations/edges
    const l0InsideLeaf = mkLoc("loc_in_leaf", "Watch Room", "c_leaf", {
      is_starting_location: true,
    });
    const edgeInLeaf = mkEdge("e_leaf", "loc_in_leaf", "loc_in_leaf");
    const leafLowerRes = computeChangeContainerDepthSnapshot({
      contId: "c_leaf",
      nextDepth: 1,
      workingContainers: [rootLeaf],
      workingLocations: [l0InsideLeaf],
      workingEdges: [edgeInLeaf],
    });
    expect(leafLowerRes.allowed).toBe(true);
    if (leafLowerRes.allowed) {
      expect(leafLowerRes.snapshot.containers[0].depth).toBe(1);
      expect(leafLowerRes.snapshot.locations).toEqual([l0InsideLeaf]);
      expect(leafLowerRes.snapshot.edges).toEqual([edgeInLeaf]);
    }

    // Root L1 without lore allows raising all the way to L4; with lore blocks L4
    const rootL1NoLore = mkCont("c_r1", "Depot", 1, null);
    expect(
      computeContainerDepthOptionsPure({
        container: rootL1NoLore,
        containers: [rootL1NoLore],
      }).options.find((o) => o.depth === 4)?.allowed
    ).toBe(true);

    const cParent = mkCont("c_p", "Citadel", 3, null);
    const cMid = mkCont("c_m", "Inner Ward", 2, "c_p");
    const cChild1 = mkCont("c_c1", "Armory", 1, "c_m");
    const cChild2 = mkCont("c_c2", "Vault", 1, "c_m");
    const all = [cParent, cMid, cChild1, cChild2];

    const midOpts = computeContainerDepthOptionsPure({
      container: cMid,
      containers: all,
    });
    expect(midOpts.minLevel).toBe(2);
    expect(midOpts.maxLevel).toBe(2);
    expect(midOpts.options.find((o) => o.depth === 1)?.allowed).toBe(false);
    expect(midOpts.options.find((o) => o.depth === 1)?.reason).toContain(
      "Contains 2 L1 containers"
    );
    expect(midOpts.options.find((o) => o.depth === 2)?.allowed).toBe(true);
    expect(midOpts.options.find((o) => o.depth === 3)?.allowed).toBe(false);
    expect(midOpts.options.find((o) => o.depth === 3)?.reason).toContain(
      'Inside L3 "Citadel"'
    );
    expect(midOpts.constraintHint).toContain("Locked at L2");

    // Single blocking child wording
    const singleChildOpts = computeContainerDepthOptionsPure({
      container: cMid,
      containers: [cParent, cMid, cChild1],
    });
    expect(singleChildOpts.options.find((o) => o.depth === 1)?.reason).toBe(
      'Contains L1 "Armory" — lower or move it out first.'
    );
  });

  it("enforces L1 lore guard behind parent ceiling and handles active-depth no-op", () => {
    const l3 = mkCont("c3", "Sector", 3, null);
    const l1WithLore = mkCont("c1", "Tavern", 1, "c3", {
      lore_nodes: [
        {
          id: "ln1",
          world_id: "w1",
          container_id: "c1",
          title: "Trapdoor",
          category: "secret",
          content: "Behind the bar.",
          entity_tags: ["trapdoor"],
        },
      ],
    });

    const opts = computeContainerDepthOptionsPure({
      container: l1WithLore,
      containers: [l3, l1WithLore],
    });
    expect(opts.options.find((o) => o.depth === 1)?.allowed).toBe(true);
    expect(opts.options.find((o) => o.depth === 2)?.allowed).toBe(false);
    expect(opts.options.find((o) => o.depth === 2)?.reason).toContain(
      "1 lore entry before raising above Level 1"
    );
    // Parent ceiling takes precedence for L3/L4 over L1 lore guard
    expect(opts.options.find((o) => o.depth === 3)?.reason).toContain(
      'Inside L3 "Sector"'
    );

    const blockedRes = computeChangeContainerDepthSnapshot({
      contId: "c1",
      nextDepth: 2,
      workingContainers: [l3, l1WithLore],
      workingLocations: [],
      workingEdges: [],
    });
    expect(blockedRes.allowed).toBe(false);

    const sameRes = computeChangeContainerDepthSnapshot({
      contId: "c1",
      nextDepth: 1,
      workingContainers: [l3, l1WithLore],
      workingLocations: [],
      workingEdges: [],
    });
    expect(sameRes.allowed).toBe(false);
  });

  it("syncs default tier icons while preserving custom icons", () => {
    const cDefault = mkCont("c_def", "District", 1, null, { icon: "building-2" });
    const cCustom = mkCont("c_cust", "Keep", 1, null, { icon: "castle" });
    const cUnset = mkCont("c_none", "Outpost", 2, null, { icon: null });

    const r1 = computeChangeContainerDepthSnapshot({
      contId: "c_def",
      nextDepth: 2,
      workingContainers: [cDefault],
      workingLocations: [],
      workingEdges: [],
    });
    expect(r1.allowed).toBe(true);
    if (r1.allowed) {
      expect(r1.snapshot.containers[0].depth).toBe(2);
      expect(r1.snapshot.containers[0].icon).toBe("map");
      expect(
        areGraphSnapshotsEqual(
          { containers: [cDefault], locations: [], edges: [] },
          r1.snapshot
        )
      ).toBe(false);
    }

    const r2 = computeChangeContainerDepthSnapshot({
      contId: "c_def",
      nextDepth: 3,
      workingContainers: r1.allowed ? r1.snapshot.containers : [],
      workingLocations: [],
      workingEdges: [],
    });
    expect(r2.allowed).toBe(true);
    if (r2.allowed) {
      expect(r2.snapshot.containers[0].icon).toBe("globe-2");
    }

    const rCustom = computeChangeContainerDepthSnapshot({
      contId: "c_cust",
      nextDepth: 4,
      workingContainers: [cCustom],
      workingLocations: [],
      workingEdges: [],
    });
    expect(rCustom.allowed).toBe(true);
    if (rCustom.allowed) {
      expect(rCustom.snapshot.containers[0].icon).toBe("castle");
    }

    const rUnset = computeChangeContainerDepthSnapshot({
      contId: "c_none",
      nextDepth: 1,
      workingContainers: [cUnset],
      workingLocations: [],
      workingEdges: [],
    });
    expect(rUnset.allowed).toBe(true);
    if (rUnset.allowed) {
      expect(rUnset.snapshot.containers[0].icon).toBe("building-2");
    }
  });

  it("renders segmented L1-L4 selector in editor mode only and hides it in campaign mode", () => {
    const l0 = mkLoc("l0", "Plaza", "c_mid", { is_starting_location: true });
    const cParent = mkCont("c_p", "Citadel", 3, null);
    const cMid = mkCont("c_mid", "Gatehouse", 2, "c_p");
    const cChild = mkCont("c_c", "Armory", 1, "c_mid");
    const baseDrawerProps = {
      selectedLocation: null,
      selectedContainer: cMid,
      selectedGhost: null,
      selectedGhostEdges: [],
      selectedEdgePair: null,
      selectedEdgeBundle: null,
      containers: [cParent, cMid, cChild],
      allLocations: [l0],
      allEdges: [mkEdge("e1", "l0", "l0")],
      dynamicPortalIds: new Set<string>(),
      externalPortals: [],
      containerStats: null,
      activeLocId: l0.id,
      depthLabels: CONTAINER_DEPTH_LABELS,
      onClose: vi.fn(),
      onPatchLocation: vi.fn(),
      onPatchContainer: vi.fn(),
      onResetCoordinates: vi.fn(),
      onDrillIntoContainer: vi.fn(),
      onChangeContainerDepth: vi.fn(),
    };

    const editorHtml = renderToStaticMarkup(
      <MapDetailsDrawer {...baseDrawerProps} mode="editor" />
    );
    expect(editorHtml).toContain("map-depth-segmented");
    expect(editorHtml).toContain("Container Layer Level");
    expect(editorHtml).toContain("Locked at L2 by child L1 and parent L3 &quot;Citadel&quot;.");
    expect(editorHtml).toContain('aria-pressed="true"');
    // Blocked L1/L3/L4 buttons must carry disabled and descriptive title tooltips, while active L2 is enabled
    expect(editorHtml).toContain(
      'disabled="" title="Contains L1 &quot;Armory&quot; — lower or move it out first.">L1</button>'
    );
    expect(editorHtml).toContain(
      'aria-pressed="true" title="L2 · District / Zone">L2</button>'
    );
    expect(editorHtml).toContain(
      'disabled="" title="Inside L3 &quot;Citadel&quot; — move out or raise &quot;Citadel&quot; first.">L3</button>'
    );
    expect(editorHtml).toContain(
      'disabled="" title="Inside L3 &quot;Citadel&quot; — move out or raise &quot;Citadel&quot; first.">L4</button>'
    );

    // Mutation lock disables all four buttons including the active tier
    const lockedEditorHtml = renderToStaticMarkup(
      <MapDetailsDrawer {...baseDrawerProps} mode="editor" isMutatingLocked />
    );
    const disabledCount = (lockedEditorHtml.match(/class="btn map-depth-btn[^"]*"[^>]*disabled=""/g) ?? []).length;
    expect(disabledCount).toBe(4);

    const campaignHtml = renderToStaticMarkup(
      <MapDetailsDrawer {...baseDrawerProps} mode="campaign" />
    );
    expect(campaignHtml).not.toContain("map-depth-segmented");
    expect(campaignHtml).not.toContain("Container Layer Level");

    const topologyHtml = renderToStaticMarkup(
      <SpatialTopologyView
        mode="editor"
        containers={[cParent, cMid, cChild]}
        locations={[l0]}
        edges={[]}
        activeLocationId={l0.id}
        onSaveMap={vi.fn()}
      />
    );
    expect(topologyHtml).toContain("map-topology-split");
  });

  it("uses integer step={1} for container.depth in WorkspaceGmChangeRow", () => {
    expect(changeRowRaw).toContain(
      'step={change.field_path === "container.depth" ? 1 : "any"}'
    );
    const depthChange: WorkspaceGmChangeItem = {
      change_id: "chg_01",
      field_path: "container.depth",
      op: "set",
      label: "Signal Tower — Layer Level (L1–L4)",
      target_id: "cont_leaf",
      value_kind: "number",
      before: 1,
      after: 3,
      editable_inline: true,
      min_value: 1,
      max_value: 4,
      rationale: "Promote coastal beacon",
      item_status: "pending",
    };
    const rowHtml = renderToStaticMarkup(
      <WorkspaceGmChangeRow
        change={depthChange}
        isPendingCard
        isSelected
        isBusy={false}
        editedMap={{}}
        onToggleSelected={vi.fn()}
        onUpdateEditedValue={vi.fn()}
      />
    );
    expect(rowHtml).toContain("Signal Tower — Layer Level (L1–L4)");
    expect(rowHtml).toContain("Edit Signal Tower — Layer Level (L1–L4)");
  });
});
