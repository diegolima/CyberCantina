import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  PersonaRecord,
  WorldRecord,
} from "../../types";
import {
  buildAttendeeOptions,
  formatAppointmentAttendeeLabel,
} from "../../utils/appointmentAttendeeHelpers";
import {
  computeVisibleMapPresence,
  resolveActiveCampaignCharacterStates,
} from "../../utils/mapPresence";
import { buildCampaignScheduleCopySources } from "../../utils/scheduleImportHelpers";
import { LiveInspector } from "../LiveInspector";
import liveInspectorSource from "../LiveInspector.tsx?raw";
import { buildAllCampaignCharacters } from "../chat/stage/chatStageHelpers";
import { buildCampaignCharacterEntries } from "../world/codexCastHelpers";
import { WorldInspectorMapTab } from "../world/inspector/WorldInspectorBaseAndMapTabs";

function makeChar(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: "char_viktor",
    name: "Viktor Vance",
    tagline: "Dockside fixer",
    character_bio: "Runs Pier 4.",
    physical_appearance: "Weathered coat",
    species: "Human",
    sex: "Male",
    pronouns: "he/him",
    age: "42",
    core_persona: "Calm and calculating.",
    initial_message: "Speak fast.",
    creator: "test",
    creator_notes: "",
    tags: [],
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Calm",
      valence: 0.1,
      arousal: 0.3,
      core_drive: "Stay ahead",
      core_fear: "Exposure",
      default_want: "Read the room",
      default_plan: "- Stay guarded",
    },
    memory_shards: [],
    version: 1,
    portraits: {},
    gallery: [],
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeState(
  characterId: string,
  locId: string,
  overrides: Partial<CharacterStateSnapshot> = {}
): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: characterId,
    current_location_id: locId,
    mood_label: "Calm",
    valence: 0,
    arousal: 0.3,
    active_want: "watch",
    active_plan: "wait",
    relationship_notes: {},
    inventory: [],
    ...overrides,
  };
}

const LOC_BAR: LocationNode = {
  id: "loc_bar",
  world_id: "w1",
  name: "Cantina Bar",
  summary: "Smoky taproom.",
  description: "Neon-lit corner bar.",
  environmental_tags: [],
  is_starting_location: true,
  is_visited: true,
  props: [
    {
      id: "prop_keycard",
      name: "Dock Keycard",
      note: "Access card",
      flags: [],
      is_hidden: false,
    },
  ],
};

const WORLD: WorldRecord = {
  id: "w1",
  name: "Sprawl",
  global_rules: {
    genre: "Cyberpunk",
    tone: "Noir",
    setting_overview: "Orbital port.",
    tech_or_magic_rules: "Chrome.",
    starting_timestamp: "2094-11-14 20:00",
  },
  containers: [],
  locations: [LOC_BAR],
  edges: [],
  lore_nodes: [],
  media: [],
  pending_deletion: false,
  created_at: "2026-01-01T00:00:00Z",
};

const PERSONA: PersonaRecord = {
  id: "pers_1",
  owner_id: "owner_1",
  name: "Valerie Wells",
  species: "Human",
  age_is_secret: false,
  equipped: [],
  inventory: [],
  lore_entries: [],
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

describe("Milestone 3 handed-over campaign_persona & active cast POV regressions", () => {
  const personaChar = makeChar({
    id: "char_persona",
    name: "Valerie Wells",
    character_scope: "campaign_persona",
    portraits: { default: "/api/media/characters/char_persona/default.webp" },
  });
  const viktor = makeChar({
    id: "char_viktor",
    name: "Viktor Vance",
    portraits: { default: "/api/media/characters/char_viktor/default.webp" },
  });
  const mara = makeChar({
    id: "char_mara",
    name: "Mara Chen",
  });

  const bundle: CampaignStateBundle = {
    campaign: {
      id: "camp_1",
      name: "Ensemble",
      world_id: "w1",
      character_id: "char_viktor",
      participant_character_ids: ["char_persona", "char_viktor", "char_mara"],
      persona_id: "pers_1",
      persona_character_id: "char_persona",
      active_pov_actor_id: "char_viktor",
      persona_snapshot: {
        ...PERSONA,
        portrait_url: "/api/media/personas/pers_1/default.webp",
      },
      world_settings: {
        describe_on_first_visit: false,
        unlock_lore: true,
      },
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: [],
    all_turn_nodes: [],
    current_world_snapshot: {
      turn_id: "t1",
      world_timestamp: "2094-11-14 20:10",
      campaign_elapsed_minutes: 10,
      active_location_id: "loc_bar",
      scene_flags: [],
      parties: [],
    },
    current_character_state: makeState("char_viktor", "loc_bar"),
    character_states: {
      char_persona: makeState("char_persona", "loc_bar"),
      char_viktor: makeState("char_viktor", "loc_bar"),
      char_mara: makeState("char_mara", "loc_bar"),
    },
    character_records: {
      char_persona: personaChar,
      char_viktor: viktor,
      char_mara: mara,
    },
    present_character_ids: ["char_persona", "char_mara"],
    active_location: LOC_BAR,
    neighbor_locations: [],
    visible_locations: [LOC_BAR],
    visible_edges: [],
    episodic_chunks: [],
  };

  it("includes handed-over campaign_persona and excludes active cast POV across stage, mapPresence, codex, appointments, and schedule import helpers", () => {
    const povContext = {
      active_pov_actor_id: "char_viktor",
      persona_character_id: "char_persona",
    };

    // 1. chatStageHelpers.buildAllCampaignCharacters
    const stageChars = buildAllCampaignCharacters(
      bundle.character_records,
      viktor,
      povContext
    );
    expect(stageChars.map((c) => c.id).sort()).toEqual(["char_mara", "char_persona"]);

    // 2. mapPresence: resolveActiveCampaignCharacterStates & computeVisibleMapPresence
    const activeStates = resolveActiveCampaignCharacterStates(bundle);
    expect(Object.keys(activeStates).sort()).toEqual(["char_mara", "char_persona"]);
    const mapPresence = computeVisibleMapPresence({
      locations: [LOC_BAR],
      edges: [],
      parties: [],
      characterStates: bundle.character_states!,
      characterRecords: bundle.character_records,
      activeLocationId: "loc_bar",
      unlockLore: false,
      activePovActorId: "char_viktor",
      personaCharacterId: "char_persona",
    });
    expect(
      mapPresence.stationaryByLocationId.loc_bar?.map((o) => o.id).sort()
    ).toEqual(["char_mara", "char_persona"]);

    // 3. codexCastHelpers.buildCampaignCharacterEntries
    const npcOnlyEntries = buildCampaignCharacterEntries(bundle, viktor, [
      personaChar,
      viktor,
      mara,
    ]);
    expect(npcOnlyEntries.map((e) => e.record.id).sort()).toEqual([
      "char_mara",
      "char_persona",
    ]);

    const codexWithActivePov = buildCampaignCharacterEntries(
      bundle,
      viktor,
      [personaChar, viktor, mara],
      { includeActivePovCharacter: true }
    );
    expect(codexWithActivePov.map((e) => e.record.id).sort()).toEqual([
      "char_mara",
      "char_persona",
      "char_viktor",
    ]);

    // 4. appointmentAttendeeHelpers.buildAttendeeOptions & formatAppointmentAttendeeLabel
    const attendeeOpts = buildAttendeeOptions({
      unitKind: "solo",
      unitId: "char_mara",
      participants: [personaChar, viktor, mara],
      parties: [],
      personaName: "Viktor Vance",
      povContext,
    });
    expect(attendeeOpts.some((o) => o.kind === "character" && o.id === "char_persona")).toBe(
      true
    );
    expect(attendeeOpts.some((o) => o.kind === "character" && o.id === "char_viktor")).toBe(
      false
    );
    expect(
      formatAppointmentAttendeeLabel(
        { kind: "character", id: "char_persona" },
        {
          charNameById: { char_persona: "Valerie Wells", char_viktor: "Viktor Vance" },
          personaName: "Viktor Vance",
          povContext,
        }
      )
    ).toBe("Valerie Wells");

    // 5. scheduleImportHelpers.buildCampaignScheduleCopySources
    const copySources = buildCampaignScheduleCopySources({
      characterRecords: bundle.character_records,
      characterStates: bundle.character_states,
      parties: [],
      povContext,
    });
    expect(copySources.map((s) => s.unitId).sort()).toEqual([
      "char_mara",
      "char_persona",
    ]);
  });

  it("routes LiveInspector PhysicalStateControl to active cast character dossier (not Persona sheet) and threads activePovId to propTransferTargets", () => {
    // Active POV is cast character (Viktor): passing ONLY onOpenPersonaInCodex must NOT render the clickable Codex link
    const castPovWithoutCharHandlerHtml = ReactDOMServer.renderToStaticMarkup(
      <LiveInspector
        bundle={bundle}
        world={WORLD}
        character={viktor}
        participants={[personaChar, viktor, mara]}
        onOpenPersonaInCodex={vi.fn()}
      />
    );
    expect(castPovWithoutCharHandlerHtml).toContain("Valerie Wells");
    expect(castPovWithoutCharHandlerHtml).toContain('aria-label="Open Valerie Wells in Codex"');
    expect(castPovWithoutCharHandlerHtml).not.toContain(
      'aria-label="Open Viktor Vance in Codex"'
    );

    // Passing onOpenCharacterInCodex renders the clickable PhysicalStateControl link for Viktor Vance
    const castPovWithCharHandlerHtml = ReactDOMServer.renderToStaticMarkup(
      <LiveInspector
        bundle={bundle}
        world={WORLD}
        character={viktor}
        participants={[personaChar, viktor, mara]}
        onOpenCharacterInCodex={vi.fn()}
      />
    );
    expect(castPovWithCharHandlerHtml).toContain(
      'aria-label="Open Viktor Vance in Codex"'
    );

    // When active POV is Persona (char_persona), passing ONLY onOpenPersonaInCodex DOES render the clickable link
    const personaPovBundle: CampaignStateBundle = {
      ...bundle,
      campaign: {
        ...bundle.campaign,
        active_pov_actor_id: "char_persona",
      },
    };
    const personaPovHtml = ReactDOMServer.renderToStaticMarkup(
      <LiveInspector
        bundle={personaPovBundle}
        world={WORLD}
        character={viktor}
        participants={[personaChar, viktor, mara]}
        onOpenPersonaInCodex={vi.fn()}
      />
    );
    expect(personaPovHtml).toContain('aria-label="Open Valerie Wells in Codex"');

    // propTransferTargets in LiveInspector uses resolveActivePovActorId(bundle.campaign) ?? "player"
    expect(liveInspectorSource).toContain(
      'resolveActivePovActorId(bundle.campaign) ?? "player"'
    );

    // WorldInspectorMapTab renders activePovActorId ("char_viktor", not "player") + handed-over char_persona in prop transfer select
    const mapTabHtml = ReactDOMServer.renderToStaticMarkup(
      <WorldInspectorMapTab
        activeTab="map"
        mode="campaign"
        isCampaignMode={true}
        worldId="w1"
        activeWorldId="w1"
        name="Sprawl"
        globalRules={WORLD.global_rules}
        effectiveContainers={[]}
        effectiveLocations={[LOC_BAR]}
        effectiveEdges={[]}
        activeLocationId="loc_bar"
        campaignUnlockLore={true}
        isMutatingLocked={false}
        revealedLoreIds={[]}
        revealedEdgeIds={[]}
        revealedPropIds={[]}
        parties={[]}
        characterStates={bundle.character_states!}
        characterRecords={bundle.character_records!}
        worldTimestamp="2094-11-14 20:10"
        loreNodes={[]}
        activePersona={bundle.campaign.persona_snapshot!}
        campaignCharacters={buildCampaignCharacterEntries(bundle, viktor, [
          personaChar,
          viktor,
          mara,
        ])}
        visitedContainerIds={["loc_bar"]}
        media={[]}
        defaultStartingCharsByLocationId={{}}
        externalMapFocus={null}
        mapReturnLabel={null}
        isDirty={false}
        saving={false}
        onCreateStarterLocation={vi.fn()}
        onOpenReimagine={vi.fn()}
        onSaveCampaignMap={vi.fn()}
        onSaveMapEditor={vi.fn()}
        onRequestClose={vi.fn()}
        onChangeGraph={vi.fn()}
        onSaveCampaignLocationProps={vi.fn()}
        onTransferCampaignProp={vi.fn()}
        onOpenInternalMechanicsHelp={vi.fn()}
        activePovActorId="char_viktor"
      />
    );
    expect(mapTabHtml).toContain('<option value="char_viktor"');
    expect(mapTabHtml).toContain('<option value="char_persona"');
    expect(mapTabHtml).not.toContain('<option value="player"');
  });
});
