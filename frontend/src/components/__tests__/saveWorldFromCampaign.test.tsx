import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { AppSidebar } from "../AppSidebar";
import { TopologyHeaderToolbar } from "../map/TopologyHeaderToolbar";
import { projectTopologyForDepth } from "../map/topologyProjection";
import { SaveWorldFromCampaignModalContent } from "../SaveWorldFromCampaignModal";
import {
  buildSaveWorldDeltaPills,
  formatSaveWorldDisabledReason,
  resolveDefaultNameForSaveMode,
} from "../world/saveWorldFromCampaignHelpers";
import type {
  CampaignSaveWorldPreviewResponse,
  CampaignSaveWorldResponse,
  CampaignStateBundle,
  LocationNode,
  UserProfile,
  WorldRecord,
} from "../../types";

const USER: UserProfile = {
  id: "u1",
  username: "runner",
  display_name: "Deck Runner",
  role: "user",
  has_password: true,
  passkeys: [],
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  last_login_at: null,
};

const LOC_HUB: LocationNode = {
  id: "loc_1",
  world_id: "w1",
  name: "Atrium",
  summary: "Main plaza",
  description: "Open glass atrium.",
  environmental_tags: ["glass"],
  is_starting_location: true,
};

const BUNDLE: CampaignStateBundle = {
  campaign: {
    id: "camp_1",
    name: "Test Run",
    world_id: "w1",
    character_id: "char_1",
    created_at: "2026-01-01T00:00:00Z",
  },
  active_branch_turns: [],
  all_turn_nodes: [],
  current_world_snapshot: {
    turn_id: "t1",
    world_timestamp: "2094-11-16 14:45",
    active_location_id: LOC_HUB.id,
    scene_flags: [],
    parties: [],
  },
  current_character_state: {
    turn_id: "t1",
    character_id: "char_1",
    current_location_id: LOC_HUB.id,
    mood_label: "Alert",
    valence: 0,
    arousal: 0.4,
    active_want: "Wait",
    active_plan: "Hold",
    relationship_notes: {},
    equipped: [],
    inventory: [],
  },
  character_states: {},
  character_records: {},
  active_location: LOC_HUB,
  visible_locations: [LOC_HUB],
  neighbor_locations: [],
  episodic_chunks: [],
  present_character_ids: [],
};

const BASE_PREVIEW: CampaignSaveWorldPreviewResponse = {
  campaign_id: "camp_1",
  source_world_id: "w1",
  source_world_name: "Neo Veridia",
  suggested_copy_name: "Neo Veridia (Campaign Copy)",
  can_update_existing: true,
  update_disabled_reason: null,
  current_world_timestamp: "2094-11-16 14:45",
  base_starting_timestamp: "2094-11-14 23:15",
  unlock_lore: false,
  counts: {
    locations: 4,
    containers: 1,
    edges: 6,
    lore_nodes: 3,
    props: 2,
    major_events: 1,
  },
  delta: {
    locations_added: 1,
    locations_removed: 0,
    containers_added: 1,
    edges_added: 2,
    edges_removed: 0,
    lore_added: 1,
    lore_removed: 0,
    props_added_or_edited: 1,
  },
  validation_errors: [],
  update_impact: {
    linked_characters: [{ id: "char_1", name: "Kira Vance" }],
    other_campaigns_count: 2,
    broken_artifact_links: [
      {
        character_id: "char_1",
        character_name: "Kira Vance",
        item_name: "Cipher Ring",
        artifact_title: "Old Cipher",
      },
    ],
  },
};

const SAVED_WORLD: WorldRecord = {
  id: "w_saved",
  name: "Neo Veridia (Campaign Copy)",
  global_rules: {
    genre: "Cyberpunk",
    tone: "Noir",
    setting_overview: "Rainy city.",
    tech_or_magic_rules: "Grounded tech.",
    starting_timestamp: "2094-11-14 23:15",
  },
  created_at: "2026-01-01T00:00:00Z",
  locations: [LOC_HUB],
  edges: [],
  lore_nodes: [],
};

const SAVED_RESPONSE: CampaignSaveWorldResponse = {
  world: SAVED_WORLD,
  mode: "save_as",
  major_events_included: 1,
};

describe("Save World from Campaign helpers & UI", () => {
  it("formats disabled reasons, delta pills, and default mode names", () => {
    expect(formatSaveWorldDisabledReason("seeded_world")).toContain("Built-in worlds");
    expect(formatSaveWorldDisabledReason("frozen_cow")).toContain("older world snapshot");
    expect(formatSaveWorldDisabledReason("not_owner")).toContain("worlds you own");
    expect(buildSaveWorldDeltaPills(BASE_PREVIEW.delta).map((p) => p.label)).toEqual([
      "+1 location",
      "+1 container",
      "+2 passages",
      "+1 lore",
      "~1 prop",
    ]);
    expect(resolveDefaultNameForSaveMode(BASE_PREVIEW, "save_as")).toBe(
      "Neo Veridia (Campaign Copy)"
    );
    expect(resolveDefaultNameForSaveMode(BASE_PREVIEW, "update_existing")).toBe(
      "Neo Veridia"
    );
  });

  it("renders Save World trigger in AppSidebar and TopologyHeaderToolbar with dirty/locked states", () => {
    const sidebarHtml = renderToStaticMarkup(
      <AppSidebar
        mode="expanded"
        bundle={BUNDLE}
        worldName="Neo Veridia"
        onSaveWorldToLibrary={vi.fn()}
        isSaveWorldDisabled={true}
        onExportCampaign={vi.fn()}
        notes={[]}
        showNotesFlyout={false}
        setShowNotesFlyout={vi.fn()}
        currentUser={USER}
        singleUserMode={true}
        setNotesModalInitialId={vi.fn()}
        setShowNotesModal={vi.fn()}
        setProfileInitialTab={vi.fn()}
        setShowProfileModal={vi.fn()}
        setAdminInitialTab={vi.fn()}
        setShowAdminModal={vi.fn()}
        handleCloseCampaign={vi.fn()}
        handleLogout={vi.fn()}
      />
    );
    expect(sidebarHtml).toContain("Save World");
    expect(sidebarHtml).toContain("Wait for the active turn to finish");

    const projected = projectTopologyForDepth(null, [], [LOC_HUB], []);
    const dirtyToolbarHtml = renderToStaticMarkup(
      <TopologyHeaderToolbar
        locationsCount={1}
        edgesCount={0}
        containersCount={0}
        hasSaveMap={true}
        effectiveDirty={true}
        hasBlockingErrors={false}
        effectiveSaving={false}
        isMutatingLocked={true}
        validationSummary={null}
        handleSaveClick={vi.fn()}
        handleCloseClick={vi.fn()}
        currentContainerId={null}
        projectedTopology={projected}
        drillIntoContainer={vi.fn()}
        onSaveWorldToLibrary={vi.fn()}
        isSaveWorldLocked={false}
      />
    );
    expect(dirtyToolbarHtml).toContain("Save World");
    expect(dirtyToolbarHtml).toContain(
      "Save unsaved map edits first before saving world to library"
    );
    expect(dirtyToolbarHtml).toMatch(
      /<button[^>]*disabled=""[^>]*aria-label="Save World to Library"/
    );

    const lockedToolbarHtml = renderToStaticMarkup(
      <TopologyHeaderToolbar
        locationsCount={1}
        edgesCount={0}
        containersCount={0}
        hasSaveMap={true}
        effectiveDirty={false}
        hasBlockingErrors={false}
        effectiveSaving={false}
        isMutatingLocked={false}
        validationSummary={null}
        handleSaveClick={vi.fn()}
        handleCloseClick={vi.fn()}
        currentContainerId={null}
        projectedTopology={projected}
        drillIntoContainer={vi.fn()}
        onSaveWorldToLibrary={vi.fn()}
        isSaveWorldLocked={true}
      />
    );
    expect(lockedToolbarHtml).toContain(
      "Wait for the active turn to finish before saving the world"
    );
    expect(lockedToolbarHtml).toMatch(
      /<button[^>]*disabled=""[^>]*aria-label="Save World to Library"/
    );

    const enabledToolbarHtml = renderToStaticMarkup(
      <TopologyHeaderToolbar
        locationsCount={1}
        edgesCount={0}
        containersCount={0}
        hasSaveMap={true}
        effectiveDirty={false}
        hasBlockingErrors={false}
        effectiveSaving={false}
        isMutatingLocked={false}
        validationSummary={null}
        handleSaveClick={vi.fn()}
        handleCloseClick={vi.fn()}
        currentContainerId={null}
        projectedTopology={projected}
        drillIntoContainer={vi.fn()}
        onSaveWorldToLibrary={vi.fn()}
        isSaveWorldLocked={false}
      />
    );
    expect(enabledToolbarHtml).toContain(
      "Save campaign world snapshot to World Library"
    );
    expect(enabledToolbarHtml).not.toMatch(
      /<button[^>]*disabled=""[^>]*aria-label="Save World to Library"/
    );
  });

  it("renders loading, Save As spoiler notice, seeded/frozen disabled, update impact, validation error, and success CTAs", () => {
    const commonProps = {
      titleId: "t",
      nameInputId: "n",
      loading: false,
      loadError: null,
      preview: BASE_PREVIEW,
      savedResult: null,
      mode: "save_as" as const,
      worldName: BASE_PREVIEW.suggested_copy_name,
      includeMajorEvents: false,
      useCurrentClock: false,
      saving: false,
      submitError: null,
      onRetryLoad: vi.fn(),
      onChangeMode: vi.fn(),
      onChangeWorldName: vi.fn(),
      onChangeIncludeMajorEvents: vi.fn(),
      onChangeUseCurrentClock: vi.fn(),
      onSubmit: vi.fn(),
      onClose: vi.fn(),
      onEditSavedWorld: vi.fn(),
      onStartNewCampaignWithWorld: vi.fn(),
    };

    const loadingHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent {...commonProps} loading={true} preview={null} />
    );
    expect(loadingHtml).toContain("Inspecting active campaign branch");

    const saveAsHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent {...commonProps} />
    );
    expect(saveAsHtml).toContain("Secrets and hidden passages from this world are preserved");
    expect(saveAsHtml).toContain("Include Major Events as World History (1)");
    expect(saveAsHtml).toContain("Advance starting clock to current campaign time (2094-11-16 14:45)");
    expect(saveAsHtml).toContain("+1 location");

    const seededHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        {...commonProps}
        preview={{
          ...BASE_PREVIEW,
          can_update_existing: false,
          update_disabled_reason: "seeded_world",
        }}
      />
    );
    expect(seededHtml).toContain("Built-in worlds always save as a new user-owned copy");

    const frozenAndNotOwnerHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        {...commonProps}
        preview={{
          ...BASE_PREVIEW,
          can_update_existing: false,
          update_disabled_reason: "frozen_cow",
          counts: { ...BASE_PREVIEW.counts, major_events: 0 },
        }}
      />
    );
    expect(frozenAndNotOwnerHtml).toContain("pinned to an older world snapshot");
    expect(frozenAndNotOwnerHtml).toContain("Include Major Events as World History (0)");

    const updateImpactHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        {...commonProps}
        mode="update_existing"
        worldName="Neo Veridia"
      />
    );
    expect(updateImpactHtml).toContain("Kira Vance");
    expect(updateImpactHtml).toContain("2 other running campaigns");
    expect(updateImpactHtml).toContain("Cipher Ring");
    expect(updateImpactHtml).toContain("Update World");

    const validationErrHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        {...commonProps}
        preview={{
          ...BASE_PREVIEW,
          validation_errors: ["Disconnected location detected."],
        }}
      />
    );
    expect(validationErrHtml).toContain("Disconnected location detected.");
    expect(validationErrHtml).toMatch(/<button type="submit"[^>]*disabled=""/);

    const loadAndSubmitErrorHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        {...commonProps}
        preview={null}
        loadError="Preview timeout"
      />
    );
    expect(loadAndSubmitErrorHtml).toContain("Preview timeout");

    // Player Mode (unlock_lore = false) MUST redact raw location/edge counts in post-save banner
    const playerSuccessHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        {...commonProps}
        savedResult={SAVED_RESPONSE}
      />
    );
    expect(playerSuccessHtml).toContain(
      "Saved &quot;Neo Veridia (Campaign Copy)&quot; to World Library"
    );
    expect(playerSuccessHtml).toContain(
      "Any unrevealed secrets from this world were preserved in the saved copy."
    );
    expect(playerSuccessHtml).not.toContain("1 locations, 0 passages");
    expect(playerSuccessHtml).toContain("Edit in World Editor");
    expect(playerSuccessHtml).toContain("Start New Campaign");
    expect(playerSuccessHtml).toContain("Done");

    // GM Mode (unlock_lore = true) displays full world counts + update wording
    const gmUpdateSuccessHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        {...commonProps}
        preview={{ ...BASE_PREVIEW, unlock_lore: true }}
        savedResult={{ ...SAVED_RESPONSE, mode: "update_existing", major_events_included: 0 }}
      />
    );
    expect(gmUpdateSuccessHtml).toContain(
      "Updated &quot;Neo Veridia (Campaign Copy)&quot; in World Library"
    );
    expect(gmUpdateSuccessHtml).toContain(
      "1 locations, 0 passages, and 0 world lore entries are ready for future campaigns."
    );

    const noCampaignCastHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        {...commonProps}
        preview={{ ...BASE_PREVIEW, campaign_created_cast_count: 0 }}
      />
    );
    expect(noCampaignCastHtml).not.toContain("Include campaign-created cast");

    const withCampaignCastHtml = renderToStaticMarkup(
      <SaveWorldFromCampaignModalContent
        {...commonProps}
        preview={{ ...BASE_PREVIEW, campaign_created_cast_count: 3 }}
        includeCampaignCreatedCast={true}
      />
    );
    expect(withCampaignCastHtml).toContain("Include campaign-created cast (3)");
    expect(withCampaignCastHtml).toMatch(/Include campaign-created cast \(3\)/);
  });
});
