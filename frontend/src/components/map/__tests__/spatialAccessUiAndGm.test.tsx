import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignSaveWorldPreviewResponse,
  GmSpatialAccessProposal,
  LocationEdge,
  LocationNode,
} from "../../../types";
import { directedEdgeKey } from "../../../utils/spatialAccessHelpers";
import { ItemUnlockLinksPicker } from "../../ItemUnlockLinksPicker";
import { PlayerAccessOverridesPanel } from "../../PlayerAccessOverridesPanel";
import { SaveWorldFromCampaignModalContent } from "../../SaveWorldFromCampaignModal";
import { GmSpatialAccessProposalCard } from "../../chat/GmSpatialAccessProposalCard";
import { BranchAccessControl } from "../BranchAccessControl";
import { buildRenderedEdgeModels } from "../canvas/canvasTypes";
import type { NodeShapeDescriptor } from "../mapGeometry";
import { computeFullMapCoords, projectTopologyForDepth } from "../topologyProjection";

const LOCS: LocationNode[] = [
  {
    id: "loc_a",
    world_id: "w1",
    name: "Courtyard",
    summary: "Open yard",
    description: "Stone yard",
    environmental_tags: [],
    is_starting_location: true,
  },
  {
    id: "loc_b",
    world_id: "w1",
    name: "Clocktower",
    summary: "Locked spire",
    description: "High tower",
    environmental_tags: [],
    is_starting_location: false,
  },
  {
    id: "loc_c",
    world_id: "w1",
    name: "Hidden Catacomb",
    summary: "Secret vault",
    description: "Dark passage",
    environmental_tags: [],
    is_starting_location: false,
  },
];

const EDGE_FWD: LocationEdge = {
  id: "e_ab",
  world_id: "w1",
  from_location_id: "loc_a",
  to_location_id: "loc_b",
  direction_label: "North Door",
  compass_direction: "N",
  distance_meters: 25,
  speed_modifier: 1,
  obstacles: [],
  is_blocked: true,
  is_secret: false,
};

const EDGE_REV: LocationEdge = {
  ...EDGE_FWD,
  id: "e_ba",
  from_location_id: "loc_b",
  to_location_id: "loc_a",
  direction_label: "South Stairs",
  compass_direction: "S",
};

const EDGE_SECRET: LocationEdge = {
  id: "e_ac",
  world_id: "w1",
  from_location_id: "loc_a",
  to_location_id: "loc_c",
  direction_label: "Hidden Grate",
  compass_direction: "E",
  distance_meters: 15,
  speed_modifier: 1,
  obstacles: [],
  is_blocked: true,
  is_secret: true,
};

describe("Spatial Access & GM Proposal UI Components", () => {
  it("ItemUnlockLinksPicker renders bound chips and hides unrevealed secret candidates in Player Mode", () => {
    const html = renderToStaticMarkup(
      <ItemUnlockLinksPicker
        value={[{ from_location_id: "loc_a", to_location_id: "loc_b", bidirectional: true }]}
        onChange={vi.fn()}
        edges={[EDGE_FWD, EDGE_SECRET]}
        locations={LOCS}
        unlockLore={false}
        revealedEdgeIds={[]}
        onlyBlockedOptions={false}
      />
    );
    expect(html).toContain("Courtyard ↔ Clocktower");
    expect(html).not.toContain("Hidden Catacomb");

    // Defect #6: When both blocked and open passages exist, Picker surfaces blocked first + "+ N open" toggle
    const openEdge: LocationEdge = {
      ...EDGE_FWD,
      id: "e_open",
      from_location_id: "loc_a",
      to_location_id: "loc_c",
      is_blocked: false,
      is_secret: false,
    };
    const bothHtml = renderToStaticMarkup(
      <ItemUnlockLinksPicker
        value={[]}
        onChange={vi.fn()}
        edges={[openEdge, EDGE_FWD]}
        locations={LOCS}
        unlockLore={true}
        onlyBlockedOptions={false}
      />
    );
    expect(bothHtml).toContain("+ 1 open");
    expect(bothHtml).toContain("Courtyard → Clocktower (Blocked)");
  });

  it("BranchAccessControl renders effective status badges and hides mutation buttons when !unlockLore", () => {
    const overrides = { [directedEdgeKey("loc_a", "loc_b")]: false };
    const lockedModeHtml = renderToStaticMarkup(
      <BranchAccessControl
        primary={EDGE_FWD}
        reciprocal={EDGE_REV}
        fromName="Courtyard"
        toName="Clocktower"
        unlockLore={false}
        isMutatingLocked={false}
        edgeBlockOverrides={overrides}
        onUpdateEdgeBranchLock={vi.fn()}
      />
    );
    expect(lockedModeHtml).toContain("Branch-Unlocked");
    expect(lockedModeHtml).toContain("GM Mode required to override");
    expect(lockedModeHtml).not.toContain(">Unlock</button>");

    const gmAccessibleHtml = renderToStaticMarkup(
      <BranchAccessControl
        primary={EDGE_FWD}
        reciprocal={EDGE_REV}
        fromName="Courtyard"
        toName="Clocktower"
        unlockLore={true}
        isMutatingLocked={false}
        playerItems={[
          {
            name: "Clockwork Key",
            unlocks_links: [{ from_location_id: "loc_a", to_location_id: "loc_b", bidirectional: false }],
          },
        ]}
        onUpdateEdgeBranchLock={vi.fn()}
      />
    );
    expect(gmAccessibleHtml).toContain("Accessible via Clockwork Key");
    expect(gmAccessibleHtml).toContain("Both Ways:");
  });

  it("PlayerAccessOverridesPanel enforces GM Mode hint in Player Mode", () => {
    const playerHtml = renderToStaticMarkup(
      <PlayerAccessOverridesPanel
        value={[{ from_location_id: "loc_a", to_location_id: "loc_b", bidirectional: false }]}
        edges={[EDGE_FWD]}
        locations={LOCS}
        unlockLore={false}
        onSave={vi.fn()}
      />
    );
    expect(playerHtml).toContain("GM Mode required to edit");
    expect(playerHtml).toContain("Courtyard → Clocktower");
  });

  it("GmSpatialAccessProposalCard respects GM Mode lock, secret masking, and resolved states", () => {
    const pendingProposal: GmSpatialAccessProposal = {
      id: "sap_1",
      status: "pending",
      masked_secret: false,
      created_at: "2026-01-01T00:00:00Z",
      draft: {
        summary: "Unlock Tower Gate",
        rationale: "Player picked the padlock.",
        source_turns: [4],
        changes: [
          {
            id: "chg_1",
            kind: "world_unblocked",
            from_location_id: "loc_a",
            to_location_id: "loc_b",
            from_location_name: "Courtyard",
            to_location_name: "Clocktower",
            bidirectional: true,
            include: true,
          },
        ],
      },
    };

    const playerModeHtml = renderToStaticMarkup(
      <GmSpatialAccessProposalCard
        proposal={pendingProposal}
        unlockLore={false}
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    expect(playerModeHtml).toContain("GM Mode Required");
    expect(playerModeHtml).toContain("disabled");

    const maskedHtml = renderToStaticMarkup(
      <GmSpatialAccessProposalCard
        proposal={{ ...pendingProposal, masked_secret: true }}
        unlockLore={true}
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    expect(maskedHtml).toContain("Secret Masked");
    expect(maskedHtml).not.toContain("Player picked the padlock.");

    const gmModeHtml = renderToStaticMarkup(
      <GmSpatialAccessProposalCard
        proposal={pendingProposal}
        unlockLore={true}
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    expect(gmModeHtml).toContain("Turn #4");
    expect(gmModeHtml).toContain("World Unlock");
    expect(gmModeHtml).toContain("Both Ways");
    expect(gmModeHtml).toContain("Confirm Access (1/1)");

    const confirmedHtml = renderToStaticMarkup(
      <GmSpatialAccessProposalCard
        proposal={{ ...pendingProposal, status: "confirmed" }}
        unlockLore={true}
        defaultExpanded={true}
      />
    );
    expect(confirmedHtml).toContain("Applied");
    expect(confirmedHtml).toContain("world unblocked");
  });

  it("SaveWorldFromCampaignModalContent renders branch lock delta pill and unchecked-default bake toggle", () => {
    const preview: CampaignSaveWorldPreviewResponse = {
      campaign_id: "camp_1",
      source_world_id: "w1",
      source_world_name: "Spire City",
      suggested_copy_name: "Spire City (Copy)",
      can_update_existing: true,
      update_disabled_reason: null,
      current_world_timestamp: "2094-01-01 12:00",
      base_starting_timestamp: "2094-01-01 08:00",
      unlock_lore: true,
      counts: { locations: 2, containers: 0, edges: 2, lore_nodes: 0, props: 0, major_events: 0 },
      delta: {
        locations_added: 0,
        locations_removed: 0,
        containers_added: 0,
        edges_added: 0,
        edges_removed: 0,
        lore_added: 0,
        lore_removed: 0,
        props_added_or_edited: 0,
      },
      validation_errors: [],
      update_impact: null,
      branch_lock_override_count: 1,
      branch_lock_changes: [
        {
          edge_id: "e_ab",
          from_location_id: "loc_a",
          to_location_id: "loc_b",
          from_name: "Courtyard",
          to_name: "Clocktower",
          direction_label: "North Door",
          base_is_blocked: true,
          effective_is_blocked: false,
        },
      ],
    };

    const html = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        titleId="sw-title"
        nameInputId="sw-name"
        loading={false}
        loadError={null}
        preview={preview}
        savedResult={null}
        mode="save_as"
        worldName="Spire City (Copy)"
        includeMajorEvents={false}
        useCurrentClock={false}
        bakeBranchLockOverrides={false}
        saving={false}
        submitError={null}
        onRetryLoad={vi.fn()}
        onChangeMode={vi.fn()}
        onChangeWorldName={vi.fn()}
        onChangeIncludeMajorEvents={vi.fn()}
        onChangeUseCurrentClock={vi.fn()}
        onSubmit={vi.fn()}
        onClose={vi.fn()}
        onEditSavedWorld={vi.fn()}
        onStartNewCampaignWithWorld={vi.fn()}
      />
    );
    expect(html).toContain("~1 branch lock override");
    expect(html).toContain("Bake campaign branch lock overrides into saved world links (1)");
    expect(html).toContain("Unlocked on branch");
    expect(html).not.toContain('bakeBranchLockOverrides" checked');
  });

  it("buildRenderedEdgeModels surfaces asymmetric reciprocal key access on the rendered edge label", () => {
    const openFwd: LocationEdge = { ...EDGE_FWD, is_blocked: false };
    const blockedRev: LocationEdge = { ...EDGE_REV, is_blocked: true };
    const twoLocs = LOCS.slice(0, 2);
    const proj = projectTopologyForDepth(null, [], twoLocs, [openFwd, blockedRev], "loc_a", undefined, {
      mode: "campaign",
      unlockLore: false,
      revealedEdgeIds: [],
    });
    const fullMapCoords = computeFullMapCoords(proj.visibleLocations, [openFwd, blockedRev], "loc_a");
    const shapeByNodeId = new Map<string, NodeShapeDescriptor>(
      twoLocs.map((l) => [l.id, { kind: "location" }])
    );
    const rendered = buildRenderedEdgeModels({
      projectedTopology: proj,
      fullMapCoords,
      ghostCoords: {},
      shapeByNodeId,
      activeLocId: "loc_a",
      selectedEdgeState: null,
      selectedBundleEdgeIds: null,
      selectedPairEndpointKey: null,
      previewTimePairKeys: new Set(),
      consistencyReport: null,
      reconcilePreview: null,
      spatialAccessContext: {
        edgeBlockOverrides: {},
        playerBypassBlockedLinks: [],
        playerItems: [
          {
            name: "Master Ring",
            unlocks_links: [{ from_location_id: "loc_b", to_location_id: "loc_a", bidirectional: false }],
          },
        ],
        activePartyEscortItems: [],
        activePartyEscortBypassLinks: [],
      },
    });
    const labeled = rendered.find((r) => r.showLabel);
    expect(labeled?.accessCueKind).toBe("accessible");
    expect(labeled?.hoverTitle).toContain("Accessible via Master Ring");
  });
});
