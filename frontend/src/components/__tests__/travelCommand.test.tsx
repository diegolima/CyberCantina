import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { streamCampaignTurn } from "../../api/stream";
import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
  NeighborLocationView,
} from "../../types";
import { computeFastTravelReachabilityMap } from "../../utils/fastTravelRouting";
import {
  detectSlashAutocompleteContext,
  getCommandAvailability,
  validateSlashCommandInput,
  type SlashCommandAvailabilityContext,
} from "../../utils/slashCommands";
import { applyFastTravelFallthroughState } from "../../utils/turnSubmitPayload";
import { SlashCommandPicker } from "../chat/SlashCommandPicker";
import { ComposerFooterControls } from "../chat/composer/ComposerFooterControls";
import { ComposerInputArea } from "../chat/composer/ComposerInputArea";
import { MapLocationPickerModal } from "../map/MapLocationPickerModal";
import { CanvasNodesLayer } from "../map/canvas/CanvasNodesLayer";
import chatComposerSource from "../chat/ChatComposer.tsx?raw";

const CONTAINERS: LocationContainer[] = [
  {
    id: "cont_spire",
    world_id: "w1",
    name: "North Spire",
    description: "",
    depth: 1,
    environmental_tags: [],
  },
  {
    id: "cont_empty",
    world_id: "w1",
    name: "Collapsed Wing",
    description: "",
    depth: 1,
    environmental_tags: [],
  },
];

const LOCATIONS: LocationNode[] = [
  {
    id: "loc_origin",
    world_id: "w1",
    name: "Atrium",
    summary: "",
    description: "",
    environmental_tags: [],
    is_starting_location: true,
    is_visited: true,
    ui_x: 100,
    ui_y: 100,
  },
  {
    id: "loc_hall_a",
    world_id: "w1",
    name: "Hallway",
    summary: "",
    description: "",
    environmental_tags: [],
    is_starting_location: false,
    container_id: "cont_spire",
    is_visited: true,
    ui_x: 240,
    ui_y: 100,
  },
  {
    id: "loc_hall_b",
    world_id: "w1",
    name: "Hallway",
    summary: "",
    description: "",
    environmental_tags: [],
    is_starting_location: false,
    is_visited: true,
    ui_x: 240,
    ui_y: 220,
  },
  {
    id: "loc_unvis",
    world_id: "w1",
    name: "Sealed Vault",
    summary: "",
    description: "",
    environmental_tags: [],
    is_starting_location: false,
    container_id: "cont_empty",
    is_visited: false,
    ui_x: 400,
    ui_y: 220,
  },
  {
    id: "loc_secret",
    world_id: "w1",
    name: "Hidden Crypt",
    summary: "",
    description: "",
    environmental_tags: [],
    is_starting_location: false,
    is_visited: true,
    ui_x: 400,
    ui_y: 100,
  },
];

const EDGES: LocationEdge[] = [
  {
    id: "e1",
    world_id: "w1",
    from_location_id: "loc_origin",
    to_location_id: "loc_hall_a",
    direction_label: "North Lift",
    distance_meters: 140,
    speed_modifier: 1,
    is_blocked: false,
    is_secret: false,
    obstacles: [],
  },
  {
    id: "e2",
    world_id: "w1",
    from_location_id: "loc_origin",
    to_location_id: "loc_hall_b",
    direction_label: "South Steps",
    distance_meters: 350,
    speed_modifier: 1,
    is_blocked: false,
    is_secret: false,
    obstacles: [],
  },
  {
    id: "e3",
    world_id: "w1",
    from_location_id: "loc_origin",
    to_location_id: "loc_unvis",
    direction_label: "Vault Door",
    distance_meters: 70,
    speed_modifier: 1,
    is_blocked: false,
    is_secret: false,
    obstacles: [],
  },
  {
    id: "e4",
    world_id: "w1",
    from_location_id: "loc_origin",
    to_location_id: "loc_secret",
    direction_label: "Secret Hatch",
    distance_meters: 70,
    speed_modifier: 1,
    is_blocked: false,
    is_secret: true,
    obstacles: [],
  },
];

const NB_HALL_B: NeighborLocationView = {
  edge_id: "e2",
  direction_label: "South Steps",
  compass_direction: "S",
  distance_meters: 350,
  speed_modifier: 1,
  is_blocked: false,
  is_secret: false,
  obstacles: [],
  destination: LOCATIONS[2],
};

describe("travelCommand UX, MapLocationPickerModal & SSE stream", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("drives /travel live destination filter, duplicate-name disambiguation, and pill locationId binding", () => {
    const world = {
      id: "w1",
      name: "W",
      global_rules: {
        genre: "Sci-Fi",
        tone: "Grounded",
        setting_overview: "",
        tech_or_magic_rules: "",
        starting_timestamp: "2026-06-15 10:00",
      },
      locations: LOCATIONS,
      containers: CONTAINERS,
      edges: EDGES,
      lore_nodes: [],
      media: [],
      created_at: "2026-06-15T10:00:00Z",
    };
    const bundle = {
      campaign: {
        id: "c1",
        name: "C",
        world_id: "w1",
        world_settings: { unlock_lore: false },
        persona_snapshot: { id: "p1", name: "P", equipped: [], inventory: [] },
      },
      active_location: LOCATIONS[0],
      present_character_ids: [],
      character_states: {},
      character_records: {},
      current_world_snapshot: {
        turn_id: "t0",
        world_timestamp: "2026-06-15 10:00",
        active_location_id: "loc_origin",
        visited_location_ids: ["loc_origin", "loc_hall_a", "loc_hall_b", "loc_secret"],
        revealed_edge_ids: [],
        edge_block_overrides: {},
        parties: [],
      },
      current_persona_turn_state: {
        turn_id: "t0",
        equipped: [],
        inventory: [],
        physical_stance: "standing",
        physical_context: "",
        player_bypass_blocked_links: [],
      },
    } as unknown as Parameters<typeof computeFastTravelReachabilityMap>[0]["bundle"];
    const reachability = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: [],
    });
    const ctx: SlashCommandAvailabilityContext = {
      presentCharacterCount: 0,
      eligiblePartyInviteCount: 0,
      inPlayerParty: false,
      isEditingTurn: false,
      travelUnavailableReason: null,
      travelDestinations: reachability.destinations,
    };

    const auto = detectSlashAutocompleteContext(
      "spire",
      5,
      { command: "travel", subcommand: null },
      ctx
    );
    expect(auto?.stage).toBe("location");
    expect(auto?.items.map((i) => i.locationId)).toEqual(["loc_hall_a"]);

    const pickerHtml = renderToStaticMarkup(
      <SlashCommandPicker
        isOpen={true}
        stage="location"
        items={auto!.items}
        selectedIndex={0}
        onSelect={() => {}}
        onClose={() => {}}
      />
    );
    expect(pickerHtml).toContain("Travel Destinations");
    expect(pickerHtml).toContain("North Spire");
    expect(pickerHtml).toContain("~2m · 1 hop");

    // Duplicate untagged name errors cleanly, while staged targetLocationId passes
    expect(
      validateSlashCommandInput(
        "/travel Hallway",
        { command: "travel", subcommand: null },
        ctx,
        { isSubmitting: true }
      )
    ).toContain("Multiple locations share that name");
    expect(
      validateSlashCommandInput(
        "/travel Hallway",
        {
          command: "travel",
          subcommand: null,
          targetLocationId: "loc_hall_a",
          targetLocationLabel: "Hallway",
          targetLocationBreadcrumb: "North Spire",
        },
        ctx,
        { isSubmitting: true }
      )
    ).toBeNull();

    // Unavailable upfront reasons disable /travel (appointment, editing, zero destinations)
    expect(
      getCommandAvailability("travel", {
        ...ctx,
        travelUnavailableReason: "Cannot fast travel while an appointment is ongoing",
      })
    ).toEqual({
      available: false,
      reason: "Cannot fast travel while an appointment is ongoing",
    });
    expect(
      getCommandAvailability("travel", { ...ctx, isEditingTurn: true })
    ).toEqual({ available: false, reason: "Unavailable while editing" });
    expect(
      getCommandAvailability("travel", { ...ctx, travelDestinations: [] })
    ).toEqual({ available: false, reason: "No reachable fast-travel destinations" });

    // Bound pill renders data-target-location-id AND container breadcrumb badge
    const inputHtml = renderToStaticMarkup(
      <ComposerInputArea
        textareaRef={{ current: null } as unknown as React.RefObject<HTMLTextAreaElement>}
        isGmActive={false}
        hasWhispers={false}
        decomposedInput={{
          raw_message: "Hallway",
          public_text: "Hallway",
          whispers: [],
          whispers_by_character_id: {},
          remote_whispers: [],
          prose_guidance: null,
          narrator_lines: [],
        }}
        handleRemoveMentionChip={() => {}}
        mentionPickerOpen={false}
        setMentionPickerOpen={() => {}}
        mentionQuery=""
        mentionMode="whisper"
        allCampaignCharacters={[]}
        presentCharacterIds={[]}
        mentionSelectedIndex={0}
        setMentionSelectedIndex={() => {}}
        effectiveMentionItems={[]}
        handleSelectMention={() => {}}
        handleSelectNarratorFallback={() => {}}
        slashPickerOpen={false}
        slashPickerStage="location"
        slashPickerItems={[]}
        slashSelectedIndex={0}
        activeSlashSpec={{
          id: "travel",
          name: "travel",
          aliases: ["goto"],
          iconKey: "signpost",
          accent: "cyan",
          syntax: "/travel <visited destination>",
          shortSyntax: "<destination>",
          description: "",
          placeholder: "",
          example: "",
          acceptsArgs: true,
        }}
        activeSlash={{
          command: "travel",
          subcommand: null,
          targetLocationId: "loc_hall_a",
          targetLocationLabel: "Hallway",
          targetLocationBreadcrumb: "North Spire",
        }}
        slashSyntaxHint={null}
        effectiveSlashAvailability={ctx}
        editingTurn={null}
        totalStagedOptionsCount={0}
        presentCharactersCount={0}
        characterName="Narrator"
        inputText="Hallway"
        setInputText={() => {}}
        checkAndTriggerMention={() => {}}
        activeTray="none"
        setActiveTray={() => {}}
        handleCancelEdit={() => {}}
        handleSend={() => {}}
        magicWand={{
          canEnrich: false,
          status: "idle",
          error: null,
          previousText: null,
          undoAvailable: false,
          triggerEnrich: async () => {},
          undo: () => {},
          reset: () => {},
        } as unknown as React.ComponentProps<typeof ComposerInputArea>["magicWand"]}
        slashHardError={null}
        partySlashWarning={null}
        choiceSlashWarning={null}
      />
    );
    expect(inputHtml).toContain('data-command="travel"');
    expect(inputHtml).toContain('data-target-location-id="loc_hall_a"');
    expect(inputHtml).toContain("North Spire");
  });

  it("renders Travel to… in Exits even when Fast Move is OFF, and disables cleanly when blocked", () => {
    const baseProps = {
      isGmActive: false,
      narratorBtnRef: { current: null } as unknown as React.RefObject<HTMLButtonElement>,
      exitsBtnRef: { current: null } as unknown as React.RefObject<HTMLButtonElement>,
      activePopover: "exits" as const,
      setActivePopover: () => {},
      activeTray: "none" as const,
      setActiveTray: () => {},
      handleInvokeNarrator: () => {},
      searchCooldownRemaining: 0,
      isGmMode: false,
      isBusy: false,
      editingTurn: null,
      neighborLocations: [NB_HALL_B],
      handleQuickExit: () => {},
      onOpenTravelPicker: () => {},
      presentCharacters: [],
      totalStagedOptionsCount: 0,
      showRouteControls: false,
      routeMenuOpen: false,
      setRouteMenuOpen: () => {},
      campaignRoutingMode: "auto" as const,
      enabledRoutingRules: [],
      diceMode: "auto" as const,
      setDiceMode: () => {},
      diceOverride: "",
      setDiceOverride: () => {},
      hasActiveGates: false,
      handleCancelEdit: () => {},
      isStreaming: false,
      isPhase4Running: false,
      slashHardError: null,
      partySlashWarning: null,
      inputText: "",
      activeSlash: null,
    };

    const enabledOffHtml = renderToStaticMarkup(
      <ComposerFooterControls
        {...baseProps}
        fastMove={{
          enabled: false,
          onToggle: () => {},
          eligibleEdgeIds: new Set(),
          travelToDisabled: false,
          travelToDisabledReason: null,
        }}
      />
    );
    expect(enabledOffHtml).toContain("Travel to…");
    expect(enabledOffHtml).not.toMatch(/exits-travel-to-item"[^>]*disabled/);

    const blockedHtml = renderToStaticMarkup(
      <ComposerFooterControls
        {...baseProps}
        fastMove={{
          enabled: true,
          onToggle: () => {},
          eligibleEdgeIds: new Set(),
          travelToDisabled: true,
          travelToDisabledReason: "Cannot fast travel while characters are active here",
        }}
      />
    );
    expect(blockedHtml).toContain("Cannot fast travel while characters are active here");
    expect(blockedHtml).toMatch(/exits-travel-to-item"[^>]*disabled/);
  });

  it("renders greyed unavailable rooms, dimmed 0-valid containers, static tooltips, and soft appointment warning in MapLocationPickerModal", () => {
    const world = {
      id: "w1",
      name: "W",
      global_rules: {
        genre: "Sci-Fi",
        tone: "Grounded",
        setting_overview: "",
        tech_or_magic_rules: "",
        starting_timestamp: "2026-06-15 10:00",
      },
      locations: LOCATIONS,
      containers: CONTAINERS,
      edges: EDGES,
      lore_nodes: [],
      media: [],
      created_at: "2026-06-15T10:00:00Z",
    };
    const bundle = {
      campaign: {
        id: "c1",
        name: "C",
        world_id: "w1",
        world_settings: { unlock_lore: true },
        persona_snapshot: { id: "p1", name: "P", equipped: [], inventory: [] },
      },
      active_location: LOCATIONS[0],
      present_character_ids: [],
      character_states: {},
      character_records: {},
      current_world_snapshot: {
        turn_id: "t0",
        world_timestamp: "2026-06-15 10:00",
        active_location_id: "loc_origin",
        visited_location_ids: ["loc_origin", "loc_hall_a", "loc_hall_b", "loc_secret"],
        revealed_edge_ids: [],
        edge_block_overrides: {},
        parties: [],
      },
      current_persona_turn_state: {
        turn_id: "t0",
        equipped: [],
        inventory: [],
        physical_stance: "standing",
        physical_context: "",
        player_bypass_blocked_links: [],
      },
    } as unknown as Parameters<typeof computeFastTravelReachabilityMap>[0]["bundle"];

    const map = computeFastTravelReachabilityMap({
      bundle,
      world,
      coLocatedPartyNpcIds: [],
    });

    const modalHtml = renderToStaticMarkup(
      <MapLocationPickerModal
        isOpen={true}
        pickerMode="single"
        title="Fast Travel to Destination"
        confirmLabel="Travel Here"
        disallowOriginConfirmation={true}
        originLocationId="loc_origin"
        playerLocationId="loc_origin"
        initialSelectedLocationIds={["loc_hall_b"]}
        locations={LOCATIONS}
        containers={CONTAINERS}
        edges={EDGES}
        unlockLore={true}
        revealedEdgeIds={[]}
        visitedLocationIds={["loc_origin", "loc_hall_a", "loc_hall_b", "loc_secret"]}
        disabledLocationIds={map.disabledLocationIds}
        disabledReasonByLocationId={map.disabledReasonByLocationId}
        dimmedContainerIds={map.dimmedContainerIds}
        fastTravelRoutesByLocationId={map.routesByLocationId}
        getSelectionWarning={() => 'Arrival (~2026-06-15 10:05) overlaps "Briefing" at 2026-06-15 10:04.'}
        onConfirmSingle={() => {}}
        onCancel={() => {}}
      />
    );

    // Unrevealed secret room greyed even when unlockLore=true + tooltip present
    expect(modalHtml).toContain('data-node-id="loc_secret"');
    expect(modalHtml).toContain('data-picker-disabled="true"');
    expect(modalHtml).toContain("<title>No fast-travel route</title>");
    // Container with 0 valid descendants dimmed
    expect(modalHtml).toContain('data-node-id="cont_empty" data-picker-dimmed="true"');
    // Container with valid descendant NOT dimmed
    expect(modalHtml).toContain('data-node-id="cont_spire"');
    expect(modalHtml).not.toContain('data-node-id="cont_spire" data-picker-dimmed="true"');
    // ETA + soft warning rendered, Travel Here enabled for valid selection loc_hall_b
    expect(modalHtml).toContain("~5m · 1 hop");
    expect(modalHtml).toContain("Briefing");
    expect(modalHtml).toContain("map-picker-soft-warning");

    // Disabled selection (loc_secret) disables Travel Here and displays static reason in footer
    const disabledHtml = renderToStaticMarkup(
      <MapLocationPickerModal
        isOpen={true}
        pickerMode="single"
        confirmLabel="Travel Here"
        disallowOriginConfirmation={true}
        originLocationId="loc_origin"
        playerLocationId="loc_origin"
        initialSelectedLocationIds={["loc_secret"]}
        locations={LOCATIONS}
        containers={CONTAINERS}
        edges={EDGES}
        unlockLore={true}
        revealedEdgeIds={[]}
        visitedLocationIds={["loc_origin", "loc_hall_a", "loc_hall_b", "loc_secret"]}
        disabledLocationIds={map.disabledLocationIds}
        disabledReasonByLocationId={map.disabledReasonByLocationId}
        dimmedContainerIds={map.dimmedContainerIds}
        fastTravelRoutesByLocationId={map.routesByLocationId}
        onConfirmSingle={() => {}}
        onCancel={() => {}}
      />
    );
    expect(disabledHtml).toContain("No fast-travel route");
    expect(disabledHtml).toMatch(/disabled=""[^>]*>.*Travel Here/s);

    // Cross-boundary ghost external nodes render greyed/disabled with static tooltip & selection highlight
    const ghostHtml = renderToStaticMarkup(
      <svg>
        <CanvasNodesLayer
          projectedTopology={{
            breadcrumbs: [],
            currentContainer: null,
            visibleLocations: [],
            visibleSupernodes: [],
            projectedEdges: [],
            dynamicPortalIds: new Set(),
            externalPortalsByLocationId: {},
            ghostExternalNodes: [
              {
                destination: LOCATIONS[4], // loc_secret (disabled)
                destinationContainerName: "Top Level",
                connectedPortalIds: ["loc_hall_a"],
              },
              {
                destination: LOCATIONS[2], // loc_hall_b (selected enabled ghost)
                destinationContainerName: "Top Level",
                connectedPortalIds: ["loc_hall_a"],
              },
            ],
            ghostEdges: [],
            anchorNodeId: "loc_hall_a",
            locationVisibleNodeId: {},
          }}
          fullMapCoords={{}}
          ghostCoords={{
            loc_secret: { x: 200, y: 100 },
            loc_hall_b: { x: 200, y: 220 },
          }}
          effectiveLocationMap={new Map(LOCATIONS.map((l) => [l.id, l]))}
          activeLoc={LOCATIONS[0]}
          activeNeighborIds={new Set()}
          selectedContainer={null}
          selectedLocation={LOCATIONS[2]}
          selectedGhostLocId={null}
          nodeDrag={null}
          linkDrag={null}
          portReassignDrag={null}
          hoveredNodeKey={null}
          setHoveredNodeKey={() => {}}
          activePortPreview={null}
          unreachableSet={new Set()}
          mode="campaign"
          unlockLore={true}
          isPanning={false}
          isMutatingLocked={true}
          occupiedSlotsByLocId={new Map()}
          outgoingEdgeByLocSlot={new Map()}
          armedTouchPort={null}
          setArmedTouchPort={() => {}}
          hoveredPort={null}
          setHoveredPort={() => {}}
          isMobileViewport={false}
          portHitCircleRadius={12}
          pendingTapTargetRef={{ current: null }}
          setNodeDrag={() => {}}
          setLinkDrag={() => {}}
          svgRef={{ current: null } as unknown as React.RefObject<SVGSVGElement>}
          viewportGroupRef={{ current: null } as unknown as React.RefObject<SVGGElement>}
          pan={{ x: 0, y: 0 }}
          zoom={1}
          viewBox={{ x: 0, y: 0, width: 800, height: 600 }}
          handleSvgContextMenu={() => {}}
          setStatusNotice={() => {}}
          drillIntoContainer={() => {}}
          pickerMode={true}
          pickerDisabledLocationIds={map.disabledLocationIds}
          pickerDisabledReasonByLocationId={map.disabledReasonByLocationId}
          pickerDimmedContainerIds={map.dimmedContainerIds}
        />
      </svg>
    );
    expect(ghostHtml).toContain('data-node-kind="ghost" data-node-id="loc_secret" data-picker-disabled="true"');
    expect(ghostHtml).toContain("<title>No fast-travel route</title>");
    // Selected enabled ghost node loc_hall_b highlights with #22d3ee stroke via props.selectedLocation in pickerMode
    expect(ghostHtml).toContain('stroke="#22d3ee"');
  });

  it("parses fast_travel_hop and fast_travel_fallthrough SSE frames and reveals streaming card", async () => {
    const encoder = new TextEncoder();
    const sseBody =
      `event: fast_travel_hop\ndata: ${JSON.stringify({ turn: { id: "t_hop1" } })}\n\n` +
      `event: fast_travel_fallthrough\ndata: ${JSON.stringify({
        user_message: "I head through the north door into Hallway.",
        from_location_id: "loc_hall_a",
        to_location_id: "loc_hall_b",
        edge_id: "e2",
        completed_hops: 1,
      })}\n\n`;

    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode(sseBody));
        controller.close();
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(stream, { status: 200 }))
    );

    const onFastTravelHop = vi.fn();
    const onFastTravelFallthrough = vi.fn();
    await streamCampaignTurn(
      "camp_1",
      {
        user_message: "",
        fast_travel_target_location_id: "loc_hall_b",
      },
      { onFastTravelHop, onFastTravelFallthrough }
    );

    expect(onFastTravelHop).toHaveBeenCalledWith({ turn: { id: "t_hop1" } });
    expect(onFastTravelFallthrough).toHaveBeenCalledWith(
      expect.objectContaining({
        user_message: "I head through the north door into Hallway.",
        completed_hops: 1,
      })
    );

    const updatedLive = applyFastTravelFallthroughState(
      {
        userMessage: "Initial",
        preTurn: null,
        recalledItems: [],
        cognitionRaw: "",
        cognitionParsed: null,
        proseText: "",
        phaseStatus: "Traveling along route...",
        isFastTravelPending: true,
      },
      "I head through the north door into Hallway."
    );
    expect(updatedLive?.isFastTravelPending).toBe(false);
    expect(updatedLive?.userMessage).toBe("I head through the north door into Hallway.");
  });

  it("wires MapLocationPickerModal in ChatComposer through resolveCampaignFastTravelTopology and player/escort spatial access", () => {
    expect(chatComposerSource).toContain("resolveCampaignFastTravelTopology");
    expect(chatComposerSource).toContain("extractActivePlayerPartyAccessContext");
    expect(chatComposerSource).toContain("locations={travelTopology.locations}");
    expect(chatComposerSource).toContain("containers={travelTopology.containers}");
    expect(chatComposerSource).toContain("edges={travelTopology.edges}");
    expect(chatComposerSource).toContain("unitKeyItems={[");
    expect(chatComposerSource).toContain("bypassBlockedLinks={[");

    const blockedEdges: LocationEdge[] = [
      {
        ...EDGES[0],
        id: "e_key_gate",
        from_location_id: "loc_origin",
        to_location_id: "loc_hall_a",
        is_blocked: true,
      },
      {
        ...EDGES[2],
        id: "e_branch_gate",
        from_location_id: "loc_hall_a",
        to_location_id: "loc_hall_b",
        is_blocked: true,
      },
    ];
    const pickerAccessHtml = renderToStaticMarkup(
      <MapLocationPickerModal
        isOpen={true}
        pickerMode="single"
        originLocationId="loc_origin"
        playerLocationId="loc_origin"
        locations={LOCATIONS.slice(0, 3)}
        containers={CONTAINERS}
        edges={blockedEdges}
        unlockLore={false}
        revealedEdgeIds={[]}
        visitedLocationIds={["loc_origin", "loc_hall_a", "loc_hall_b"]}
        edgeBlockOverrides={{ "loc_hall_a->loc_hall_b": false }}
        unitKeyItems={[
          {
            name: "Brass Key",
            unlocks_links: [
              {
                from_location_id: "loc_origin",
                to_location_id: "loc_hall_a",
                bidirectional: true,
              },
            ],
          },
        ]}
        onConfirmSingle={() => {}}
        onCancel={() => {}}
      />
    );
    expect(pickerAccessHtml).toContain("Accessible via Brass Key");
    expect(pickerAccessHtml).toContain("Branch-Unlocked");
  });
});
