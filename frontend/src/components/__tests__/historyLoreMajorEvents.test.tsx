import ReactDOMServer from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  CampaignSaveWorldPreviewResponse,
  CampaignStateBundle,
  GmCodexProposal,
  LocationContainer,
  LocationNode,
  LoreNode,
  TurnNodeRecord,
  WorldRecord,
} from "../../types";
import type { CodexFocusRequest } from "../../types/appShell";
import { GmCodexProposalCard } from "../chat/GmCodexProposalCard";
import { MapLoreSection } from "../map/MapLoreSection";
import { SaveWorldFromCampaignModalContent } from "../SaveWorldFromCampaignModal";
import { StoryMajorEventsTab } from "../story/StoryMajorEventsTab";
import {
  buildStoryMajorEvents,
  groupStoryMajorEvents,
} from "../story/storyMajorEvents";
import { CodexLoreEditor } from "../world/CodexLoreEditor";
import { extractLoreDisplayDateLabel } from "../world/codexHelpers";
import {
  resolveExcludedFutureHistoryCount,
  resolveUseCurrentClockOnMajorEventsToggle,
} from "../world/saveWorldFromCampaignHelpers";
import { WorldCodexTab } from "../world/WorldCodexTab";
import useWorldCodexStateRaw from "../world/codex/useWorldCodexState.ts?raw";
import worldInspectorActionsRaw from "../world/inspector/worldInspectorActions.ts?raw";

const noop = () => {};

function assertNoNestedButtons(html: string): void {
  let depth = 0;
  const tagRegex = /<\/?button\b[^>]*>/gi;
  let match: RegExpExecArray | null;
  while ((match = tagRegex.exec(html)) !== null) {
    const tag = match[0];
    if (tag.startsWith("</")) {
      depth = Math.max(0, depth - 1);
    } else {
      expect(depth).toBe(0);
      depth += 1;
    }
  }
  expect(depth).toBe(0);
}

function makeStoryFixture(): {
  world: WorldRecord;
  bundle: CampaignStateBundle;
  container: LocationContainer;
  loc: LocationNode;
} {
  const worldPriorTimed: LoreNode = {
    id: "wl_prior_2",
    world_id: "w1",
    title: "Crown Shattered",
    category: "history",
    content: "The high crown split in two.",
    entity_tags: ["crown"],
    event_timestamp: "1415-06-01",
    is_major_event: true,
  };
  const worldPriorUndated: LoreNode = {
    id: "wl_prior_1",
    world_id: "w1",
    title: "Founding of Sunstone",
    category: "history",
    content: "Lost to earliest memory.",
    entity_tags: ["founding"],
    event_timestamp: null,
    is_major_event: true,
  };
  const campaignWorldMe: LoreNode = {
    id: "wl_camp_1",
    world_id: "w1",
    campaign_id: "c1",
    created_at_turn_id: "t1",
    title: "Fall of the Usurper King",
    category: "history",
    content: "Struck down before the plaza.",
    entity_tags: ["usurper"],
    event_timestamp: "1420-05-10 14:30",
    is_major_event: true,
  };
  const container: LocationContainer = {
    id: "cont_ward",
    world_id: "w1",
    depth: 1,
    name: "Old Quarter",
    description: "Cobblestone district.",
    environmental_tags: [],
    lore_nodes: [],
  };
  const loc: LocationNode = {
    id: "loc1",
    world_id: "w1",
    container_id: "cont_ward",
    name: "Sunstone Plaza",
    summary: "Wide plaza.",
    description: "Towering bronze statue in center.",
    environmental_tags: ["monument"],
    is_starting_location: true,
    is_visited: true,
    lore_nodes: [
      {
        id: "loc_me_2",
        world_id: "w1",
        location_id: "loc1",
        campaign_id: "c1",
        created_at_turn_id: "t2",
        title: "Bronze Monument Raised",
        category: "history",
        content: "Erected over the drained canal.",
        entity_tags: ["statue"],
        event_timestamp: "1420-05-11 09:15",
        is_major_event: true,
      },
    ],
  };

  const t0: TurnNodeRecord = {
    id: "t0",
    campaign_id: "c1",
    parent_turn_id: null,
    depth_index: 0,
    user_message: "Start",
    actor_id: "char1",
    raw_prose: "Begin.",
    cognition: {
      recall: "",
      feeling: "Calm",
      want: "Look",
      plan: "Explore",
      valence: 0,
      arousal: 0.2,
    },
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "",
      spatial_intent: "stay",
      mentioned_entities: [],
      memory_search_queries: [],
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 10,
        relevant_modifier: 0,
      },
    },
    recalled_items: [],
    world_snapshot: {
      turn_id: "t0",
      world_timestamp: "1420-05-10 09:00",
      active_location_id: "loc1",
      scene_flags: [],
      parties: [],
    },
    character_state: {
      turn_id: "t0",
      character_id: "char1",
      current_location_id: "loc1",
      mood_label: "Calm",
      valence: 0,
      arousal: 0.2,
      active_want: "Look",
      active_plan: "Explore",
      relationship_notes: {},
      equipped: [],
      inventory: [],
    },
    created_at: "2026-01-01T00:00:00Z",
  };
  const t1: TurnNodeRecord = {
    ...t0,
    id: "t1",
    parent_turn_id: "t0",
    depth_index: 1,
    world_snapshot: { ...t0.world_snapshot, turn_id: "t1", world_timestamp: "1420-05-10 14:30" },
    post_turn: {
      elapsed_minutes: 330,
      transition_type: "stay",
      scene_flags_updated: [],
      major_event: {
        id: "me1",
        turn_id: "t1",
        scope: "world",
        title: "Fall of the Usurper King",
        summary: "Struck down before the plaza.",
        keywords: ["usurper"],
        lore_node_id: "wl_camp_1",
        date_label: "1420-05-10",
      },
    },
  };
  const t2: TurnNodeRecord = {
    ...t0,
    id: "t2",
    parent_turn_id: "t1",
    depth_index: 2,
    world_snapshot: { ...t0.world_snapshot, turn_id: "t2", world_timestamp: "1420-05-11 09:15" },
    post_turn: {
      elapsed_minutes: 1125,
      transition_type: "stay",
      scene_flags_updated: [],
      major_event: {
        id: "me2",
        turn_id: "t2",
        scope: "location",
        title: "Bronze Monument Raised",
        summary: "Erected over the drained canal.",
        keywords: ["statue"],
        location_id: "loc1",
        location_name: "Sunstone Plaza",
        updated_description: "Towering bronze statue in center.",
        tags_added: ["monument"],
        tags_removed: [],
        lore_node_id: "loc_me_2",
        date_label: "1420-05-11",
      },
    },
  };

  const world: WorldRecord = {
    id: "w1",
    name: "Ashen Reach",
    global_rules: {
      genre: "Fantasy",
      tone: "Gritty",
      setting_overview: "Marble city.",
      tech_or_magic_rules: "Low magic",
      starting_timestamp: "1420-05-10 09:00",
    },
    created_at: "2026-01-01T00:00:00Z",
    containers: [container],
    locations: [loc],
    edges: [],
    lore_nodes: [worldPriorTimed, worldPriorUndated, campaignWorldMe],
  };

  const bundle: CampaignStateBundle = {
    campaign: {
      id: "c1",
      name: "Plaza Run",
      world_id: "w1",
      character_id: "char1",
      active_leaf_turn_id: "t2",
      world_settings: { describe_on_first_visit: true, unlock_lore: true },
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: [t0, t1, t2],
    all_turn_nodes: [t0, t1, t2],
    current_world_snapshot: t2.world_snapshot,
    current_character_state: t2.character_state!,
    active_location: loc,
    neighbor_locations: [],
    visible_locations: [loc],
    visible_edges: [],
    containers: [container],
    world_lore_nodes: world.lore_nodes,
    episodic_chunks: [],
  };

  return { world, bundle, container, loc };
}

describe("History Lore & Major Events UI integration", () => {
  it("groups Story Major Events into Prior World History (undated first, chronological) above This Campaign", () => {
    const { bundle } = makeStoryFixture();
    const items = buildStoryMajorEvents(bundle);
    const grouped = groupStoryMajorEvents(items);

    expect(grouped.priorHistory.map((i) => i.title)).toEqual([
      "Founding of Sunstone",
      "Crown Shattered",
    ]);
    expect(grouped.priorHistory.every((i) => i.isPriorHistory)).toBe(true);
    expect(grouped.thisCampaign.map((i) => i.title)).toEqual([
      "Fall of the Usurper King",
      "Bronze Monument Raised",
    ]);
    expect(grouped.thisCampaign[1].loreNodeId).toBe("loc_me_2");
    expect(grouped.thisCampaign[1].locationId).toBe("loc1");
  });

  it("renders StoryMajorEventsTab without nested buttons, showing group headers only when both exist", () => {
    const { bundle } = makeStoryFixture();
    const allItems = buildStoryMajorEvents(bundle);
    const grouped = groupStoryMajorEvents(allItems);

    const bothHtml = ReactDOMServer.renderToStaticMarkup(
      <StoryMajorEventsTab
        majorEvents={allItems}
        unlockLore={true}
        isMutatingLocked={false}
        expandedMajorEventKey={grouped.priorHistory[0].key}
        onToggleExpand={noop}
        onZoomToTurn={noop}
        onOpenInCodex={noop}
      />
    );
    assertNoNestedButtons(bothHtml);
    expect(bothHtml).toContain("Prior World History");
    expect(bothHtml).toContain("This Campaign");
    expect(bothHtml).toContain("Prior History");
    expect(bothHtml).toContain("Turn #1");
    expect(bothHtml).toContain("1415-06-01");
    expect(bothHtml).toContain("Edit / Remove in Codex");

    const singleGroupHtml = ReactDOMServer.renderToStaticMarkup(
      <StoryMajorEventsTab
        majorEvents={grouped.thisCampaign}
        unlockLore={true}
        isMutatingLocked={false}
        expandedMajorEventKey={grouped.thisCampaign[0].key}
        onToggleExpand={noop}
        onZoomToTurn={noop}
        onOpenInCodex={noop}
      />
    );
    assertNoNestedButtons(singleGroupHtml);
    expect(singleGroupHtml).not.toContain("Prior World History");
    expect(singleGroupHtml).not.toContain("This Campaign");
    expect(singleGroupHtml).toContain("Open in Codex");
  });

  it("exposes Event Date / Timestamp and Major Event fields on history entries across Codex, MapLoreSection, and GM Talk", () => {
    expect(extractLoreDisplayDateLabel("1420-05-10 14:30")).toBe("1420-05-10");
    expect(extractLoreDisplayDateLabel("Third Age, Year 12 (+15m)")).toBe("Third Age, Year 12");

    const historyLore: LoreNode = {
      id: "hl_1",
      world_id: "w1",
      title: "Bridge Collapse",
      category: "history",
      content: "Fell in winter floods.",
      entity_tags: ["bridge"],
      event_timestamp: "1418-12-01",
      is_major_event: true,
    };
    const codexHistHtml = ReactDOMServer.renderToStaticMarkup(
      <CodexLoreEditor
        lore={historyLore}
        pendingTagDraft=""
        isCampaignMode={false}
        onChangeTitle={noop}
        onChangeCategory={noop}
        onChangeEventTimestamp={noop}
        onChangeIsMajorEvent={noop}
        onDraftTagsChange={noop}
        onChangeTags={noop}
        onChangeContent={noop}
        onDuplicate={noop}
        onDelete={noop}
      />
    );
    expect(codexHistHtml).toContain("Event Date / Timestamp");
    expect(codexHistHtml).toContain("Major Event");

    const codexRumorHtml = ReactDOMServer.renderToStaticMarkup(
      <CodexLoreEditor
        lore={{ ...historyLore, category: "rumor", event_timestamp: null, is_major_event: false }}
        pendingTagDraft=""
        isCampaignMode={false}
        onChangeTitle={noop}
        onChangeCategory={noop}
        onDraftTagsChange={noop}
        onChangeTags={noop}
        onChangeContent={noop}
        onDuplicate={noop}
        onDelete={noop}
      />
    );
    expect(codexRumorHtml).not.toContain("Event Date / Timestamp");
    expect(codexRumorHtml).not.toContain("Mark as Major Event");

    const contLoreHtml = ReactDOMServer.renderToStaticMarkup(
      <MapLoreSection
        mode="editor"
        isMutatingLocked={false}
        targetId="c1"
        targetName="Ward"
        worldId="w1"
        scopeLabel="Container Lore"
        emptyText="None"
        entityKind="container"
        canEditDraftLore={true}
        savedInDb={false}
        loreList={[
          {
            id: "cl_1",
            world_id: "w1",
            container_id: "c1",
            title: "Ward Founding",
            category: "history",
            content: "Built first.",
            entity_tags: ["ward"],
            event_timestamp: "1401-01-01",
            is_major_event: false,
          },
        ]}
      />
    );
    expect(contLoreHtml).toContain("1401-01-01");

    const proposal: GmCodexProposal = {
      id: "prop_1",
      status: "pending",
      draft: {
        title: "Treaty of Emberwall",
        category: "history",
        content: "Signed at dusk.",
        entity_tags: ["emberwall"],
        event_timestamp: "1420-05-10 18:00",
        is_major_event: true,
      },
      source_turns: [1],
      duplicate_matches: [],
      created_at: "2026-01-01T00:00:00Z",
    };
    const gmCardHtml = ReactDOMServer.renderToStaticMarkup(
      <GmCodexProposalCard
        proposal={proposal}
        unlockLore={true}
        worldTimestamp="1420-05-10 18:00"
      />
    );
    expect(gmCardHtml).toContain("Event Date / Timestamp");
    expect(gmCardHtml).toContain("Mark as Major Event");
  });

  it("supports Return to Story · Major Events and ancestor container expansion on location deep-links", () => {
    const { world, container, loc } = makeStoryFixture();
    const locFocus: CodexFocusRequest = {
      kind: "location",
      locationId: loc.id,
      loreId: "loc_me_2",
      returnTarget: { kind: "story_major_events", label: "Story · Major Events" },
      nonce: 1,
    };

    const codexHtml = ReactDOMServer.renderToStaticMarkup(
      <WorldCodexTab
        worldId={world.id}
        isActive={true}
        isCampaignMode={true}
        unlockLore={true}
        loreNodes={world.lore_nodes}
        pendingWorldLoreTagDrafts={{}}
        containers={[container]}
        locations={[loc]}
        activeLocationId={loc.id}
        externalFocusRequest={locFocus}
        onUpdateLoreNodes={noop}
        onUpdatePendingTagDrafts={noop}
        onMarkDirty={noop}
        onOpenOnMap={noop}
      />
    );
    expect(codexHtml).toContain("Return to Story · Major Events");
    expect(codexHtml).toContain("Bronze Monument Raised");
    expect(codexHtml).toContain("codex-lore-highlighted");
    expect(useWorldCodexStateRaw).toContain('externalFocusRequest?.kind === "location"');
    expect(useWorldCodexStateRaw).toContain("parent_container_id");
    expect(worldInspectorActionsRaw).toContain("event_timestamp");
    expect(worldInspectorActionsRaw).toContain("is_major_event");
  });

  it("handles Save World clock auto-coupling and conditional time-travel override count", () => {
    const preview: CampaignSaveWorldPreviewResponse = {
      campaign_id: "c1",
      source_world_id: "w1",
      source_world_name: "Ashen Reach",
      suggested_copy_name: "Ashen Reach (Copy)",
      can_update_existing: true,
      update_disabled_reason: null,
      current_world_timestamp: "2094-11-16 14:45",
      base_starting_timestamp: "2094-11-14 23:15",
      unlock_lore: true,
      counts: {
        locations: 2,
        containers: 1,
        edges: 1,
        lore_nodes: 4,
        props: 0,
        major_events: 1,
      },
      delta: {
        locations_added: 0,
        locations_removed: 0,
        containers_added: 0,
        edges_added: 0,
        edges_removed: 0,
        lore_added: 1,
        lore_removed: 0,
        props_added_or_edited: 0,
      },
      future_history_excluded_counts: {
        base_clock_without_major: 2,
        base_clock_with_major: 3,
        current_clock_without_major: 0,
        current_clock_with_major: 1,
      },
      validation_errors: [],
      update_impact: null,
    };

    expect(resolveExcludedFutureHistoryCount(preview, false, false)).toBe(2);
    expect(resolveExcludedFutureHistoryCount(preview, true, false)).toBe(3);
    expect(resolveExcludedFutureHistoryCount(preview, false, true)).toBe(0);
    expect(resolveExcludedFutureHistoryCount(preview, true, true)).toBe(1);

    expect(resolveUseCurrentClockOnMajorEventsToggle(true, false)).toBe(true);
    expect(resolveUseCurrentClockOnMajorEventsToggle(false, true)).toBe(true);
    expect(resolveUseCurrentClockOnMajorEventsToggle(false, false)).toBe(false);

    const hiddenOverrideHtml = ReactDOMServer.renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        titleId="t"
        nameInputId="n"
        loading={false}
        loadError={null}
        preview={preview}
        savedResult={null}
        mode="save_as"
        worldName="Ashen Reach (Copy)"
        includeMajorEvents={false}
        useCurrentClock={true}
        allowFutureHistory={false}
        saving={false}
        submitError={null}
        onRetryLoad={noop}
        onChangeMode={noop}
        onChangeWorldName={noop}
        onChangeIncludeMajorEvents={noop}
        onChangeUseCurrentClock={noop}
        onChangeAllowFutureHistory={noop}
        onSubmit={noop}
        onClose={noop}
        onEditSavedWorld={noop}
        onStartNewCampaignWithWorld={noop}
      />
    );
    expect(hiddenOverrideHtml).not.toContain("time-travel / alternate timeline");

    const shownOverrideHtml = ReactDOMServer.renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        titleId="t"
        nameInputId="n"
        loading={false}
        loadError={null}
        preview={preview}
        savedResult={null}
        mode="save_as"
        worldName="Ashen Reach (Copy)"
        includeMajorEvents={true}
        useCurrentClock={false}
        allowFutureHistory={false}
        saving={false}
        submitError={null}
        onRetryLoad={noop}
        onChangeMode={noop}
        onChangeWorldName={noop}
        onChangeIncludeMajorEvents={noop}
        onChangeUseCurrentClock={noop}
        onChangeAllowFutureHistory={noop}
        onSubmit={noop}
        onClose={noop}
        onEditSavedWorld={noop}
        onStartNewCampaignWithWorld={noop}
      />
    );
    expect(shownOverrideHtml).toContain("time-travel / alternate timeline");
    expect(shownOverrideHtml).toContain("3 entries after 2094-11-14 23:15");
    expect(shownOverrideHtml).toContain("Advance starting clock");
    expect(shownOverrideHtml).toContain("map and location states snapshot as-is");
  });

  it("omits deleted/reclassified turn Major Events, routes standalone Codex entries cleanly, and omits Major Event on Containers", () => {
    const { bundle, world } = makeStoryFixture();
    // Mark standalone Location history Major Event (created_at_turn_id=t1, NO post_turn.major_event)
    const standaloneBundle: CampaignStateBundle = {
      ...bundle,
      active_branch_turns: [bundle.active_branch_turns[0], { ...bundle.active_branch_turns[1], post_turn: null }],
      world_lore_nodes: (bundle.world_lore_nodes ?? []).map((ln) =>
        // Reclassify Turn 1's linked lore away from major event -> omitted from buildStoryMajorEvents
        ln.id === "wl_camp_1" ? { ...ln, category: "rumor", event_timestamp: null, is_major_event: false } : ln
      ),
    };
    const itemsAfterReclassify = buildStoryMajorEvents(standaloneBundle);
    expect(itemsAfterReclassify.some((i) => i.loreNodeId === "wl_camp_1")).toBe(false);

    // Tombstone/delete Turn 2's location lore node (loc_me_2) -> t2 post_turn.major_event omitted
    const tombstonedLocBundle: CampaignStateBundle = {
      ...bundle,
      visible_locations: bundle.visible_locations.map((l) => ({ ...l, lore_nodes: [] })),
    };
    const itemsAfterTombstone = buildStoryMajorEvents(tombstonedLocBundle);
    expect(itemsAfterTombstone.some((i) => i.turnId === "t2")).toBe(false);

    // Standalone campaign Location Major Event with created_at_turn_id="t1" but hasTurnMajorEventRecord=false
    const standaloneLocItem = buildStoryMajorEvents({
      ...bundle,
      active_branch_turns: bundle.active_branch_turns.map((t) => ({ ...t, post_turn: null })),
    }).find((i) => i.loreNodeId === "loc_me_2");
    expect(standaloneLocItem).toBeDefined();
    expect(standaloneLocItem?.hasTurnMajorEventRecord).toBe(false);

    const standaloneHtml = ReactDOMServer.renderToStaticMarkup(
      <StoryMajorEventsTab
        majorEvents={[standaloneLocItem!]}
        unlockLore={true}
        isMutatingLocked={false}
        expandedMajorEventKey={standaloneLocItem!.key}
        onToggleExpand={noop}
        onZoomToTurn={noop}
        onUpdateMajorEvent={async () => {}}
        onDeleteMajorEvent={async () => {}}
        onOpenInCodex={noop}
      />
    );
    expect(standaloneHtml).toContain("Edit / Remove in Codex");
    expect(standaloneHtml).not.toContain("Delete &amp; Revert");

    // Verify MapLoreSection in mode="editor" renders date + Major Event badges on Location collapsed card
    const locEditorHtml = ReactDOMServer.renderToStaticMarkup(
      <MapLoreSection
        mode="editor"
        isMutatingLocked={false}
        targetId="loc1"
        targetName="Sunstone Plaza"
        worldId={world.id}
        scopeLabel="Location Lore"
        emptyText="None"
        entityKind="location"
        canEditDraftLore={true}
        savedInDb={true}
        loreList={bundle.visible_locations[0].lore_nodes ?? []}
        onDraftUpdate={noop}
      />
    );
    expect(locEditorHtml).toContain("1420-05-11");
    expect(locEditorHtml).toContain("Major Event");

    // Verify Container MapLoreSection omits Major Event even in campaign GM form/cards
    const contCampaignHtml = ReactDOMServer.renderToStaticMarkup(
      <MapLoreSection
        mode="campaign"
        isMutatingLocked={false}
        targetId="cont_ward"
        targetName="Old Quarter"
        worldId={world.id}
        scopeLabel="Container Lore"
        emptyText="None"
        entityKind="container"
        canEditDraftLore={false}
        savedInDb={true}
        unlockLore={true}
        loreList={[
          {
            id: "cont_hist_1",
            world_id: world.id,
            container_id: "cont_ward",
            title: "Quarter Flooding",
            category: "history",
            content: "Dam burst.",
            entity_tags: ["flood"],
            event_timestamp: "1409-03-02",
            is_major_event: true,
          },
        ]}
        onCampaignSave={noop}
      />
    );
    expect(contCampaignHtml).toContain("1409-03-02");
    expect(contCampaignHtml).not.toContain("Major Event");
  });
});
