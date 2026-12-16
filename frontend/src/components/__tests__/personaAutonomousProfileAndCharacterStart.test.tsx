import ReactDOMServer from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import {
  BASELINE_MOOD_PRESETS,
  getTemperamentPresetMeta,
  hasMinimumAutonomousProfile,
  type CampaignStateBundle,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type LocationNode,
  type PersonaAutonomousProfile,
  type PersonaRecord,
  type TurnNodeRecord,
  type WorldRecord,
} from "../../types";
import {
  resolveActivePovCharacterRecord,
  resolveActivePovDisplayName,
  resolveActivePovPortraitUrl,
} from "../../utils/actorIdentity";
import { NewCampaignModal } from "../NewCampaignModal";
import { PersonaEditorModal } from "../PersonaEditorModal";
import { LiveStreamingTurnCard } from "../chat/LiveStreamingTurnCard";
import { TurnCard } from "../chat/TurnCard";
import { NewCampaignIdentitySection } from "../newCampaign/NewCampaignIdentitySection";
import { buildCreateCampaignPayload } from "../newCampaign/newCampaignInitializers";
import { PersonaAutonomousProfileTab } from "../persona/PersonaAutonomousProfileTab";
import personaAutonomousProfileTabSource from "../persona/PersonaAutonomousProfileTab.tsx?raw";
import povAutonomousQuickSetupCardSource from "../chat/pov/PovAutonomousQuickSetupCard.tsx?raw";
import {
  createDefaultAutonomousProfile,
  sanitizeAutonomousProfileForSave,
} from "../persona/personaEditorHelpers";
import { buildCampaignCharacterEntries } from "../world/codexCastHelpers";

function makeWorld(overrides: Partial<WorldRecord> = {}): WorldRecord {
  return {
    id: "world_1",
    name: "Sprawl Station",
    global_rules: {
      genre: "Cyberpunk",
      tone: "Noir",
      setting_overview: "Orbital slum.",
      tech_or_magic_rules: "Cyberware.",
      starting_timestamp: "2094-11-14 20:00",
    },
    containers: [],
    locations: [
      {
        id: "loc_1",
        world_id: "world_1",
        name: "Main Deck",
        summary: "Hum of vents.",
        description: "Steel walkways.",
        environmental_tags: [],
        is_starting_location: true,
        starting_message: "Lights flicker.",
      },
    ],
    edges: [],
    lore_nodes: [],
    media: [],
    pending_deletion: false,
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeCharacter(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: "char_viktor",
    name: "Viktor Vance",
    tagline: "Dockside fixer",
    character_bio: "Knows every customs clerk.",
    physical_appearance: "Long grease-stained coat.",
    species: "Human",
    sex: "Male",
    pronouns: "he/him",
    age: "42",
    core_persona: "Measured, cynical, transactional.",
    initial_message: "Keep your voice down.",
    creator: "test",
    creator_notes: "",
    tags: ["fixer"],
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: BASELINE_MOOD_PRESETS[0].label,
      valence: BASELINE_MOOD_PRESETS[0].valence,
      arousal: BASELINE_MOOD_PRESETS[0].arousal,
      core_drive: "Stay solvent",
      core_fear: "Corp audit",
      default_want: "Read the room",
      default_plan: "- Watch the door",
    },
    memory_shards: [],
    version: 1,
    portraits: { default: "/api/media/characters/char_viktor/default.webp" },
    gallery: [],
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeAutonomousProfile(
  overrides: Partial<PersonaAutonomousProfile> = {}
): PersonaAutonomousProfile {
  const mood = BASELINE_MOOD_PRESETS[1];
  const preset = getTemperamentPresetMeta("stoic");
  return {
    baseline_psyche: {
      mood_label: mood.label,
      valence: mood.valence,
      arousal: mood.arousal,
      core_drive: "Outlast the syndicate",
      core_fear: "Exposed cover",
      default_want: "Secure clean passage",
      default_plan: "- Keep tone flat\n- Check sightlines",
      temperament: { ...preset.temperament },
      initial_worldview: { ...preset.worldview },
    },
    core_persona: "Quietly watchful courier who never volunteers leverage.",
    communication_style: ["clipped phrases", "dry understatement"],
    personality_traits: ["guarded", "observant"],
    moral_code: ["never burns a paying client"],
    quirks_flaws: ["taps cipher ring when tense"],
    ...overrides,
  };
}

function makePersona(overrides: Partial<PersonaRecord> = {}): PersonaRecord {
  return {
    id: "persona_1",
    owner_id: "user_1",
    name: "Valerie Wells",
    tagline: "Orbital courier",
    species: "Cyborg",
    age: "29",
    age_is_secret: true,
    sex: "Female",
    pronouns: "she/her",
    persona_bio: "Runs contraband across orbital docks.",
    tags: ["courier"],
    equipped: [],
    inventory: [],
    lore_entries: [],
    autonomous_profile: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeStateSnapshot(
  overrides: Partial<CharacterStateSnapshot> = {}
): CharacterStateSnapshot {
  return {
    turn_id: "turn_0",
    character_id: "char_viktor",
    current_location_id: "loc_1",
    mood_label: "Calm",
    valence: 0.2,
    arousal: 0.2,
    active_want: "watch the room",
    active_plan: "stay alert",
    relationship_notes: {},
    inventory: [],
    ...overrides,
  };
}

describe("Persona autonomous profile & direct cast character start", () => {
  it("validates minimum autonomous profile fields and sanitizes draft payloads", () => {
    expect(hasMinimumAutonomousProfile(null)).toBe(false);
    const starter = createDefaultAutonomousProfile();
    expect(hasMinimumAutonomousProfile(starter)).toBe(false);

    const ready = makeAutonomousProfile();
    expect(hasMinimumAutonomousProfile(ready)).toBe(true);
    expect(
      hasMinimumAutonomousProfile({
        ...ready,
        communication_style: ["   "],
      })
    ).toBe(false);

    const sanitized = sanitizeAutonomousProfileForSave({
      ...ready,
      core_persona: "  Steady nerves.  ",
      communication_style: [" clipped ", "clipped", "  dry wit "],
    });
    expect(sanitized?.core_persona).toBe("Steady nerves.");
    expect(sanitized?.communication_style).toEqual(["clipped", "dry wit"]);
    expect(sanitizeAutonomousProfileForSave(null)).toBeNull();
  });

  it("renders Autonomous AI tab and status badges in PersonaEditorModal and PersonaAutonomousProfileTab", () => {
    const readyPersona = makePersona({
      autonomous_profile: makeAutonomousProfile(),
    });
    const modalHtml = ReactDOMServer.renderToStaticMarkup(
      <PersonaEditorModal
        persona={readyPersona}
        onClose={vi.fn()}
        onSaved={vi.fn()}
      />
    );
    expect(modalHtml).toContain("Autonomous AI");
    expect(modalHtml).toContain("Ready");
    expect(modalHtml).toContain("Ready for Viewpoint Switching");
    expect(modalHtml).toContain("clipped phrases");

    const emptyTabHtml = ReactDOMServer.renderToStaticMarkup(
      <PersonaAutonomousProfileTab
        isActive
        readOnly={false}
        profile={null}
        onChange={vi.fn()}
        onDraftWithAi={vi.fn(async () => {})}
        isDraftingAi={false}
        draftError={null}
        canDraftWithAi
      />
    );
    expect(emptyTabHtml).toContain("Not Configured (Optional)");
    expect(emptyTabHtml).toContain("AI Draft from Bio");
    expect(emptyTabHtml).toContain("Set Up Manually");
  });

  it("renders Persona vs Cast Character mode toggle in NewCampaignModal & IdentitySection", () => {
    const world = makeWorld();
    const viktor = makeCharacter();
    const persona = makePersona();

    const defaultModalHtml = ReactDOMServer.renderToStaticMarkup(
      <NewCampaignModal
        worlds={[world]}
        characters={[viktor]}
        personas={[persona]}
        initialPersonaId={persona.id}
        onClose={vi.fn()}
        onCreate={async () => {}}
      />
    );
    expect(defaultModalHtml).toContain("Play with a Persona");
    expect(defaultModalHtml).toContain("Start directly as a Cast Character");
    expect(defaultModalHtml).toContain(persona.tagline!);

    const bundledNyx = makeCharacter({
      id: "char_nyx",
      name: "Nyx Calder",
      character_scope: "world_bundled",
      world_id: world.id,
      tagline: "Signal splicer",
    });
    const charModeHtml = ReactDOMServer.renderToStaticMarkup(
      <NewCampaignIdentitySection
        protagonistMode="character"
        onChangeProtagonistMode={vi.fn()}
        selectedPersonaId={persona.id}
        personas={[persona]}
        selectedPersona={persona}
        onChangePersonaId={vi.fn()}
        eligibleCastCharacters={[bundledNyx, viktor]}
        initialPovCharacterId={bundledNyx.id}
        selectedInitialPovCharacter={bundledNyx}
        onChangeInitialPovCharacterId={vi.fn()}
      />
    );
    expect(charModeHtml).toContain("Direct Cast Character Start (No Persona)");
    expect(charModeHtml).toContain("Nyx Calder (World Cast)");
    expect(charModeHtml).toContain("Viktor Vance (Library)");
    expect(charModeHtml).toContain("Signal splicer");
  });

  it("builds persona_id=null campaign payload when starting directly as a cast character", () => {
    const world = makeWorld();
    const viktor = makeCharacter({ id: "char_viktor" });
    const companion = makeCharacter({
      id: "char_mara",
      name: "Mara",
      character_scope: "world_bundled",
      world_id: world.id,
    });

    const payload = buildCreateCampaignPayload({
      worldId: world.id,
      worldName: world.name,
      selectedWorld: world,
      activePrefix: "Shadows of",
      campaignName: "",
      selectableCharacters: [viktor],
      extraCastCharacters: [companion],
      selectedCharIds: [],
      startInPartyIds: ["char_mara", "char_viktor"],
      draftNpcParties: [
        {
          id: "npc_1",
          member_ids: ["char_viktor", "char_mara"],
          location_id: "loc_1",
          leader_id: "char_viktor",
          name: "Bad Party",
          shared_goal: "",
        },
      ],
      availableSpawnLocations: world.locations,
      startLocId: "loc_1",
      charLocationMap: {},
      charRoutines: {
        char_mara: {
          routine_entries: [{ target_time: "09:00", location_id: "loc_1" }],
          unit_speed_modifier: 1,
        },
      },
      startFocus: "world",
      focusCharId: "char_mara",
      selectedPersonaId: "persona_1",
      protagonistMode: "character",
      initialPovCharacterId: "char_mara",
      canConfigureStartingRoutines: true,
      effectiveNarrativeVoice: "storyteller",
      includeWorldCast: false,
    });

    expect("error" in payload).toBe(false);
    if ("error" in payload) return;
    expect(payload.persona_id).toBeNull();
    expect(payload.initial_pov_character_id).toBe("char_mara");
    expect(payload.character_ids).toEqual(["char_mara"]);
    expect(payload.start_in_party_character_ids).toEqual([]);
    expect(payload.starting_npc_parties).toEqual([]);
    expect(payload.character_routines).toBeUndefined();

    const legacyPayload = buildCreateCampaignPayload({
      worldId: world.id,
      worldName: world.name,
      selectedWorld: world,
      activePrefix: "Shadows of",
      campaignName: "Classic Run",
      selectableCharacters: [viktor],
      selectedCharIds: ["char_viktor"],
      startInPartyIds: [],
      draftNpcParties: [],
      availableSpawnLocations: world.locations,
      startLocId: "loc_1",
      charLocationMap: {},
      charRoutines: {},
      startFocus: "world",
      focusCharId: "char_viktor",
      selectedPersonaId: "persona_1",
      protagonistMode: "persona",
      initialPovCharacterId: "char_viktor",
      canConfigureStartingRoutines: true,
      effectiveNarrativeVoice: "first_person",
      includeWorldCast: false,
    });
    expect("error" in legacyPayload).toBe(false);
    if ("error" in legacyPayload) return;
    expect(legacyPayload.persona_id).toBe("persona_1");
    expect(legacyPayload.initial_pov_character_id).toBeUndefined();
  });

  it("renders TurnCard, LiveStreamingTurnCard, and Codex entries cleanly when persona_snapshot is null", () => {
    const loc: LocationNode = makeWorld().locations[0];
    const viktor = makeCharacter({
      id: "char_viktor",
      character_scope: "world_bundled",
      world_id: "world_1",
    });
    const mara = makeCharacter({ id: "char_mara", name: "Mara", portraits: {} });
    const turn: TurnNodeRecord = {
      id: "turn_1",
      campaign_id: "camp_1",
      parent_turn_id: "turn_0",
      depth_index: 1,
      actor_id: "char_mara",
      pov_actor_id: "char_viktor",
      user_message: "I lean against the bulkhead.",
      raw_prose: "Mara eyes the hatch.",
      cognition: {
        recall: "",
        feeling: "Neutral",
        valence: 0,
        arousal: 0.3,
        want: "Assess Viktor",
        plan: "Stay alert",
      },
      cognitions: {},
      pre_turn: {
        user_sentiment: "calm",
        subtext_interpretation: "Opening check-in",
        mentioned_entities: [],
        memory_search_queries: [],
        spatial_intent: "stay",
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
        turn_id: "turn_1",
        world_timestamp: "2094-11-14 20:05",
        active_location_id: "loc_1",
        scene_flags: [],
      },
      character_state: makeStateSnapshot({ character_id: "char_mara" }),
      character_states: {},
      created_at: "2026-01-01T00:00:00Z",
    };

    const bundle: CampaignStateBundle = {
      campaign: {
        id: "camp_1",
        name: "Viktor Run",
        world_id: "world_1",
        character_id: "char_viktor",
        participant_character_ids: ["char_viktor", "char_mara"],
        persona_id: null,
        persona_character_id: null,
        active_pov_actor_id: "char_viktor",
        persona_snapshot: null,
        created_at: "2026-01-01T00:00:00Z",
      },
      active_branch_turns: [turn],
      all_turn_nodes: [turn],
      current_world_snapshot: turn.world_snapshot,
      current_character_state: makeStateSnapshot(),
      character_records: {
        char_viktor: viktor,
        char_mara: mara,
      },
      character_states: {
        char_viktor: makeStateSnapshot({ character_id: "char_viktor" }),
        char_mara: makeStateSnapshot({ character_id: "char_mara" }),
      },
      present_character_ids: ["char_mara"],
      active_location: loc,
      neighbor_locations: [],
      visible_locations: [loc],
      episodic_chunks: [],
    };

    expect(resolveActivePovDisplayName(bundle)).toBe("Viktor Vance");
    expect(resolveActivePovPortraitUrl(bundle)).toBe(
      "/api/media/characters/char_viktor/default.webp"
    );
    expect(resolveActivePovCharacterRecord(bundle)?.id).toBe("char_viktor");

    const turnHtml = ReactDOMServer.renderToStaticMarkup(
      <TurnCard
        turn={turn}
        turnIdx={0}
        bundle={bundle}
        character={mara}
        allCampaignCharacters={[viktor, mara]}
        presentCharacterIds={["char_mara"]}
        siblings={[]}
        isBusy={false}
        isDeletingTurn={false}
        isEditingThisTurn={false}
        hasActiveEditingTurn={false}
        hasDeleteLastHandler={false}
        cogOpen={false}
        memOpen={false}
        phase4ProgressByTurn={{}}
        onToggleCognition={vi.fn()}
        onToggleMemories={vi.fn()}
        onCheckoutTurn={vi.fn()}
        onStartEdit={vi.fn()}
        onCancelEdit={vi.fn()}
        onSwipeRegenerate={vi.fn()}
        onDeleteLast={vi.fn()}
        onOpenAgentModal={vi.fn()}
      />
    );
    expect(turnHtml).toContain("user-prompt-avatar");
    expect(turnHtml).toContain("/api/media/characters/char_viktor/default.webp");
    expect(turnHtml).toContain("Viktor Vance");

    const liveHtml = ReactDOMServer.renderToStaticMarkup(
      <LiveStreamingTurnCard
        liveStream={{
          userMessage: "Any freight arriving tonight?",
          phaseStatus: "Streaming...",
          cognitionRaw: "",
          cognitionParsed: null,
          recalledItems: [],
          proseText: "",
          preTurn: null,
        }}
        bundle={bundle}
        character={mara}
        allCampaignCharacters={[viktor, mara]}
        presentCharacterIds={["char_mara"]}
        phase3Progress={null}
      />
    );
    expect(liveHtml).toContain("user-prompt-avatar");
    expect(liveHtml).toContain("/api/media/characters/char_viktor/default.webp");

    const entries = buildCampaignCharacterEntries(bundle, viktor, [viktor, mara]);
    expect(entries.map((e) => e.record.id)).toContain("char_viktor");
    expect(entries.find((e) => e.record.id === "char_viktor")?.isMetOrPromoted).toBe(
      true
    );
  });

  it("uses TagChipsInput rather than comma-joined <input> handlers in PovAutonomousQuickSetupCard and PersonaAutonomousProfileTab", () => {
    for (const [label, source] of [
      ["PovAutonomousQuickSetupCard.tsx", povAutonomousQuickSetupCardSource],
      ["PersonaAutonomousProfileTab.tsx", personaAutonomousProfileTabSource],
    ] as const) {
      expect(source, label).toContain("<TagChipsInput");
      expect(source, label).not.toMatch(/<input[^>]*value=\{[^}]*\.join\(/s);
      expect(source, label).not.toMatch(/\.split\(\s*["'],["']\s*\)\.filter\(/);
    }
  });
});
