import ReactDOMServer from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  CAMPAIGN_PREFIXES,
  getRandomPrefix,
} from "../newCampaign/newCampaignInitializers";
import {
  NewCampaignModal,
  resolveDefaultNarrativeVoice,
  resolveInitialCharacterIds,
  resolveInitialPersonaId,
  resolveInitialWorldId,
} from "../NewCampaignModal";
import {
  getCharacterStartingLocations,
  getCoLocatedCharacters,
  getPlayerStartingLocation,
  reconcileNpcBuilderOnAssignToPlayerParty,
  reconcileOpeningFocus,
  reconcileStateOnCharDeselect,
  reconcileStateOnWorldChange,
  resolveCharacterEffectiveLocations,
  sanitizeDraftNpcParties,
  toStartingNpcPartyPayload,
} from "../newCampaignHelpers";
import { WorldInspectorModal } from "../world/WorldInspectorModal";
import { CharacterRecord, PersonaRecord, WorldRecord } from "../../types";

function makeWorld(overrides: Partial<WorldRecord> = {}): WorldRecord {
  const worldId = overrides.id ?? "world_active_v2";
  return {
    id: worldId,
    name: "The Green Lie",
    global_rules: {
      genre: "Cyberpunk",
      tone: "Noir",
      setting_overview: "Rainy megacity.",
      tech_or_magic_rules: "Cyberware.",
      starting_timestamp: "2094-11-14 20:00",
    },
    containers: [],
    locations: [
      {
        id: "loc_1",
        world_id: worldId,
        name: "Main Floor",
        summary: "Dim bar",
        description: "Neon bar",
        environmental_tags: [],
        is_starting_location: true,
        is_hub: true,
        starting_message: "Rain taps against the glass.",
      },
    ],
    edges: [],
    lore_nodes: [],
    media: [],
    pending_deletion: false,
    created_at: "2026-11-19T18:24:42Z",
    ...overrides,
  };
}

function makeCharacter(overrides: Partial<CharacterRecord> = {}): CharacterRecord {
  return {
    id: "char_active_v2",
    world_id: "world_active_v2",
    name: "Yulia Halim",
    tagline: "Street doc",
    physical_appearance: "Tall.",
    core_persona: "Composed and sharp.",
    initial_message: "What'll it be?",
    character_bio: "Runs the clinic.",
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Calm",
      valence: 0,
      arousal: 0.3,
      core_drive: "Protect patients",
      core_fear: "Shutdown",
      default_want: "Patch people up",
      default_plan: "Check vitals",
    },
    memory_shards: [],
    equipped: [],
    inventory: [],
    portraits: {},
    gallery: [],
    tags: [],
    creator: "test",
    creator_notes: "",
    pending_deletion: false,
    version: 1,
    created_at: "2026-11-19T18:24:42Z",
    ...overrides,
  };
}

function makePersona(overrides: Partial<PersonaRecord> = {}): PersonaRecord {
  return {
    id: "pers_1",
    owner_id: "user_1",
    name: "Kael",
    tagline: "Courier",
    age_is_secret: false,
    persona_bio: "Fast on rooftops.",
    equipped: [],
    inventory: [],
    lore_entries: [],
    gallery: [],
    created_at: "2026-11-19T18:24:42Z",
    updated_at: "2026-11-19T18:24:42Z",
    ...overrides,
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("NewCampaignModal stale/pending_deletion selection safety", () => {
  it("falls back to the first active world when initialWorldId is stale or pending_deletion", () => {
    const activeWorld = makeWorld({ id: "world_v2", pending_deletion: false });
    const archivedWorld = makeWorld({ id: "world_old", pending_deletion: true });

    // Stale ID from an opened archived campaign not present in active worlds list
    expect(resolveInitialWorldId([activeWorld], "world_old")).toBe("world_v2");
    // Archived world explicitly present in list is still skipped
    expect(resolveInitialWorldId([archivedWorld, activeWorld], "world_old")).toBe("world_v2");
    // Valid active ID is preserved
    expect(resolveInitialWorldId([activeWorld], "world_v2")).toBe("world_v2");
  });

  it("falls back to the first active character and valid persona when initial IDs are stale", () => {
    const activeChar = makeCharacter({ id: "char_v2", pending_deletion: false });
    const archivedChar = makeCharacter({ id: "char_old", pending_deletion: true });
    const persona = makePersona({ id: "pers_1" });

    expect(resolveInitialCharacterIds([activeChar], "char_old")).toEqual(["char_v2"]);
    expect(resolveInitialCharacterIds([archivedChar, activeChar], "char_old")).toEqual(["char_v2"]);
    expect(resolveInitialPersonaId([persona], "pers_deleted")).toBe("pers_1");
    expect(resolveInitialPersonaId([persona], "pers_1")).toBe("pers_1");
  });

  it("renders only active worlds and selects the active world when given a stale initialWorldId", () => {
    const activeWorld = makeWorld({ id: "world_v2", name: "The Green Lie", pending_deletion: false });
    const archivedWorld = makeWorld({ id: "world_old", name: "The Green Lie (Old)", pending_deletion: true });
    const activeChar = makeCharacter();
    const persona = makePersona();

    const html = ReactDOMServer.renderToStaticMarkup(
      <NewCampaignModal
        worlds={[archivedWorld, activeWorld]}
        characters={[activeChar]}
        personas={[persona]}
        initialWorldId="world_old"
        initialCharacterId="char_deleted"
        initialPersonaId="pers_deleted"
        onClose={() => {}}
        onCreate={async () => {}}
      />
    );

    expect(html).toContain('value="world_v2"');
    expect(html).not.toContain('value="world_old"');
    expect(html).not.toContain("The Green Lie (Old)");
  });

  it("resolves default narrative voice from character count and opening focus", () => {
    expect(resolveDefaultNarrativeVoice(1, "character")).toBe("first_person");
    expect(resolveDefaultNarrativeVoice(1, "world")).toBe("storyteller");
    expect(resolveDefaultNarrativeVoice(2, "character")).toBe("storyteller");
    expect(resolveDefaultNarrativeVoice(3, "world")).toBe("storyteller");
  });

  it("displays locked Narrative Voice read-only in WorldInspectorModal campaign settings", () => {
    const world = makeWorld();
    const storytellerHtml = ReactDOMServer.renderToStaticMarkup(
      <WorldInspectorModal
        world={world}
        mode="campaign"
        initialTab="settings"
        campaignWorldSettings={{
          describe_on_first_visit: true,
          narrative_voice: "storyteller",
        }}
        onClose={() => {}}
        onSaved={() => {}}
      />
    );
    expect(storytellerHtml).toContain("Narrative Voice (Locked)");
    expect(storytellerHtml).toContain("3rd-Person Storyteller");

    const firstPersonHtml = ReactDOMServer.renderToStaticMarkup(
      <WorldInspectorModal
        world={world}
        mode="campaign"
        initialTab="settings"
        campaignWorldSettings={{
          describe_on_first_visit: true,
          narrative_voice: "first_person",
        }}
        onClose={() => {}}
        onSaved={() => {}}
      />
    );
    expect(firstPersonHtml).toContain("1st-Person In-Character");
  });

  it("renders the 4-step wizard header badges cleanly", () => {
    const html = ReactDOMServer.renderToStaticMarkup(
      <NewCampaignModal
        worlds={[makeWorld()]}
        characters={[makeCharacter()]}
        personas={[makePersona()]}
        onClose={() => {}}
        onCreate={async () => {}}
      />
    );
    expect(html).toContain("1. Setup");
    expect(html).toContain("2. Characters (1)");
    expect(html).toContain("3. Locations &amp; Parties");
    expect(html).toContain("4. Opening Scene");
  });
});

describe("NewCampaignModal starting locations & party helpers", () => {
  const worldWithCharStarts = makeWorld({
    id: "w_multi",
    locations: [
      {
        id: "loc_hub",
        world_id: "w_multi",
        name: "Hub",
        summary: "Main hub",
        description: "Hub desc",
        environmental_tags: [],
        is_starting_location: true,
        is_character_starting_location: false,
      },
      {
        id: "loc_docks",
        world_id: "w_multi",
        name: "Docks",
        summary: "Harbor docks",
        description: "Wet docks",
        environmental_tags: [],
        is_starting_location: false,
        is_character_starting_location: true,
      },
      {
        id: "loc_vault",
        world_id: "w_multi",
        name: "Secret Vault",
        summary: "Hidden vault",
        description: "Secret room",
        environmental_tags: [],
        is_starting_location: false,
        is_character_starting_location: false,
      },
    ],
  });

  const c1 = makeCharacter({ id: "c1", name: "Yulia" });
  const c2 = makeCharacter({ id: "c2", name: "Nyx" });
  const c3 = makeCharacter({ id: "c3", name: "Viktor" });

  it("strictly filters selectable Character Starting Locations (excluding player start & unflagged rooms)", () => {
    expect(getPlayerStartingLocation(worldWithCharStarts)?.id).toBe("loc_hub");
    expect(
      getCharacterStartingLocations(worldWithCharStarts).map((l) => l.id)
    ).toEqual(["loc_docks"]);
  });

  it("reconciles world changes by resetting stale location overrides and party locations", () => {
    const newWorld = makeWorld({
      id: "w_other",
      locations: [
        {
          id: "loc_other_start",
          world_id: "w_other",
          name: "Other Start",
          summary: "Start",
          description: "Desc",
          environmental_tags: [],
          is_starting_location: true,
          is_character_starting_location: false,
        },
      ],
    });
    const res = reconcileStateOnWorldChange({
      world: newWorld,
      charLocationMap: { c1: "loc_docks" },
      draftNpcParties: [
        {
          id: "p1",
          member_ids: ["c2", "c3"],
          location_id: "loc_docks",
          leader_id: "c2",
          name: "Patrol",
          shared_goal: "Guard",
        },
      ],
    });
    expect(res.charLocationMap).toEqual({});
    expect(res.draftNpcParties[0].location_id).toBe("loc_other_start");
  });

  it("prunes deselected characters, dissolves <2-member NPC parties, and reassigns leader", () => {
    const twoMemberDissolved = reconcileStateOnCharDeselect({
      charId: "c1",
      startInPartyIds: ["c1", "c2"],
      charLocationMap: { c1: "loc_docks", c3: "loc_docks" },
      draftNpcParties: [
        {
          id: "p2",
          member_ids: ["c1", "c3"],
          location_id: "loc_docks",
          leader_id: "c1",
          name: "Duo",
          shared_goal: "",
        },
      ],
    });
    expect(twoMemberDissolved.startInPartyIds).toEqual(["c2"]);
    expect(twoMemberDissolved.charLocationMap).toEqual({ c3: "loc_docks" });
    expect(twoMemberDissolved.draftNpcParties).toEqual([]);

    const threeMemberReassigned = reconcileStateOnCharDeselect({
      charId: "c1",
      startInPartyIds: [],
      charLocationMap: {},
      draftNpcParties: [
        {
          id: "p3",
          member_ids: ["c1", "c2", "c3"],
          location_id: "loc_docks",
          leader_id: "c1",
          name: "Squad",
          shared_goal: "Sweep",
        },
      ],
    });
    expect(threeMemberReassigned.draftNpcParties).toHaveLength(1);
    expect(threeMemberReassigned.draftNpcParties[0].member_ids).toEqual(["c2", "c3"]);
    expect(threeMemberReassigned.draftNpcParties[0].leader_id).toBe("c2");
  });

  it("computes effective locations, gates Character Greeting, and re-anchors focusCharId", () => {
    const effAllOffscreen = resolveCharacterEffectiveLocations({
      selectedCharIds: ["c1", "c2", "c3"],
      startLocId: "loc_hub",
      startInPartyIds: [],
      draftNpcParties: [
        {
          id: "p1",
          member_ids: ["c2", "c3"],
          location_id: "loc_docks",
          leader_id: "c2",
          name: "Docks Crew",
          shared_goal: "Unload",
        },
      ],
      charLocationMap: { c1: "loc_docks" },
    });
    expect(effAllOffscreen).toEqual({
      c1: "loc_docks",
      c2: "loc_docks",
      c3: "loc_docks",
    });
    const coNone = getCoLocatedCharacters([c1, c2, c3], effAllOffscreen, "loc_hub");
    expect(coNone).toEqual([]);
    expect(
      reconcileOpeningFocus({
        currentFocus: "character",
        currentFocusCharId: "c1",
        coLocatedCharacters: coNone,
      })
    ).toEqual({ startFocus: "world", focusCharId: "" });

    // c1 moved off-screen while c2 remains at loc_hub (via Your Party)
    const effMixed = resolveCharacterEffectiveLocations({
      selectedCharIds: ["c1", "c2", "c3"],
      startLocId: "loc_hub",
      startInPartyIds: ["c2"],
      draftNpcParties: [],
      charLocationMap: { c1: "loc_docks", c3: "loc_docks" },
    });
    expect(effMixed).toEqual({
      c1: "loc_docks",
      c2: "loc_hub",
      c3: "loc_docks",
    });
    const coMixed = getCoLocatedCharacters([c1, c2, c3], effMixed, "loc_hub");
    expect(coMixed.map((c) => c.id)).toEqual(["c2"]);
    expect(
      reconcileOpeningFocus({
        currentFocus: "character",
        currentFocusCharId: "c1",
        coLocatedCharacters: coMixed,
      })
    ).toEqual({ startFocus: "character", focusCharId: "c2" });

    expect(
      toStartingNpcPartyPayload([
        {
          id: "p1",
          member_ids: ["c2", "c3"],
          location_id: "loc_docks",
          leader_id: "c3",
          name: "  Docks Crew ",
          shared_goal: "  Patrol ",
        },
      ])
    ).toEqual([
      {
        member_ids: ["c2", "c3"],
        location_id: "loc_docks",
        leader_id: "c3",
        name: "Docks Crew",
        shared_goal: "Patrol",
      },
    ]);
  });

  it("reconciles open NPC builder overlap with Your Party and sanitizes submit-time draft NPC parties", () => {
    expect(
      reconcileNpcBuilderOnAssignToPlayerParty({
        charId: "c1",
        npcBuilderMemberIds: ["c1", "c2", "c3"],
        npcBuilderLeaderId: "c1",
      })
    ).toEqual({
      npcBuilderMemberIds: ["c2", "c3"],
      npcBuilderLeaderId: "c2",
    });

    const sanitized = sanitizeDraftNpcParties({
      draftNpcParties: [
        {
          id: "p_overlap",
          member_ids: ["c1", "c2"],
          location_id: "loc_docks",
          leader_id: "c1",
          name: "Overlap Drops",
          shared_goal: "",
        },
        {
          id: "p_valid",
          member_ids: ["c2", "c3", "c_missing"],
          location_id: "loc_deleted",
          leader_id: "c_missing",
          name: "Harbor Pair",
          shared_goal: "Patrol",
        },
      ],
      validCharIds: new Set(["c1", "c2", "c3"]),
      excludedCharIds: new Set(["c1"]),
      allowedLocIds: new Set(["loc_hub", "loc_docks"]),
      fallbackLocId: "loc_hub",
    });

    expect(sanitized).toEqual([
      {
        id: "p_valid",
        member_ids: ["c2", "c3"],
        location_id: "loc_hub",
        leader_id: "c2",
        name: "Harbor Pair",
        shared_goal: "Patrol",
      },
    ]);
  });

  it("selects campaign prefixes via Web Crypto when available and rotates deterministically otherwise", () => {
    const mathRandomSpy = vi.spyOn(Math, "random");

    vi.stubGlobal("crypto", {
      getRandomValues: (arr: Uint32Array) => {
        arr[0] = 3;
        return arr;
      },
    });
    expect(getRandomPrefix()).toBe(CAMPAIGN_PREFIXES[3]);

    vi.stubGlobal("crypto", {
      getRandomValues: (arr: Uint32Array) => {
        arr[0] = CAMPAIGN_PREFIXES.length + 2;
        return arr;
      },
    });
    expect(getRandomPrefix()).toBe(CAMPAIGN_PREFIXES[2]);

    vi.stubGlobal("crypto", undefined);
    const rotated: string[] = [];
    for (let i = 0; i < CAMPAIGN_PREFIXES.length + 1; i += 1) {
      rotated.push(getRandomPrefix());
    }
    expect(rotated).toEqual([...CAMPAIGN_PREFIXES, CAMPAIGN_PREFIXES[0]]);

    vi.stubGlobal("crypto", {});
    expect(getRandomPrefix()).toBe(CAMPAIGN_PREFIXES[1]);
    expect(mathRandomSpy).not.toHaveBeenCalled();
  });
});
