import { describe, expect, it } from "vitest";
import {
  USER_PARTY_MEMBER_ID,
  normalizeItemInstance,
  normalizeItemList,
  type CampaignStateBundle,
  type CharacterStateSnapshot,
  type MovementLinkOverride,
  type PartyRecord,
  type TurnNodeRecord,
} from "../../types";
import {
  filterOutControlledMemberIds,
  isAppointmentAttendeeControlled,
  isCharacterAgeVisibleToViewer,
  isCharacterLoreEntryVisibleToViewer,
  isControlledActorId,
  isControlledParty,
  isLegacyPlayerSentinel,
  isSecretItemVisibleToViewer,
  resolveActivePovActorId,
  resolveActorBypassBlockedLinks,
  resolveActorDisclosuresForSubject,
  resolveBundleDiscoveredState,
  resolveCampaignPersonaActorId,
  resolveLegacyActorId,
  resolveTurnDiscoveredState,
  resolveVisibleSecondaryDisclosures,
} from "../actorIdentity";

function makeStateSnapshot(
  overrides: Partial<CharacterStateSnapshot> = {}
): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: "char_nyx",
    current_location_id: "loc_cantina",
    mood_label: "guarded",
    valence: 0,
    arousal: 0.3,
    active_want: "watch the room",
    active_plan: "stay alert",
    relationship_notes: {},
    inventory: [],
    unlocked_persona_keys: [],
    ...overrides,
  };
}

describe("actorIdentity & fog-of-war helpers", () => {
  it("resolves active POV, persona actor ID, and legacy sentinels cleanly", () => {
    expect(isLegacyPlayerSentinel("player")).toBe(true);
    expect(isLegacyPlayerSentinel(USER_PARTY_MEMBER_ID)).toBe(true);
    expect(isLegacyPlayerSentinel("char_nyx")).toBe(false);

    const campaign = {
      persona_character_id: "char_persona_1",
      active_pov_actor_id: "char_nyx",
    };
    expect(resolveCampaignPersonaActorId(campaign)).toBe("char_persona_1");
    expect(resolveActivePovActorId(campaign)).toBe("char_nyx");
    expect(
      resolveActivePovActorId({ persona_character_id: "char_persona_1" })
    ).toBe("char_persona_1");

    expect(resolveLegacyActorId("player", "char_persona_1")).toBe("char_persona_1");
    expect(resolveLegacyActorId("user", "char_persona_1")).toBe("char_persona_1");
    expect(resolveLegacyActorId("char_nyx", "char_persona_1")).toBe("char_nyx");

    expect(isControlledActorId("char_nyx", campaign)).toBe(true);
    expect(isControlledActorId("player", campaign)).toBe(true);
    expect(isControlledActorId("char_persona_1", campaign)).toBe(false);
    expect(
      isControlledActorId("char_persona_1", {
        persona_character_id: "char_persona_1",
      })
    ).toBe(true);
  });

  it("identifies controlled parties and filters controlled members for legacy & unified actors", () => {
    const unifiedParty: PartyRecord = {
      id: "party_main",
      name: "Active POV Party",
      member_ids: ["char_nyx", "char_viktor"],
      leader_id: "char_nyx",
      location_id: "loc_cantina",
    };
    const legacyParty: PartyRecord = {
      id: "party_legacy",
      name: "Legacy Party",
      member_ids: [USER_PARTY_MEMBER_ID, "char_kira"],
      leader_id: USER_PARTY_MEMBER_ID,
      location_id: "loc_cantina",
    };
    const ctx = {
      persona_character_id: "char_persona_1",
      active_pov_actor_id: "char_nyx",
    };

    expect(isControlledParty(unifiedParty, ctx)).toBe(true);
    expect(isControlledParty(legacyParty, ctx)).toBe(true);
    expect(filterOutControlledMemberIds(unifiedParty.member_ids, ctx)).toEqual([
      "char_viktor",
    ]);
    expect(filterOutControlledMemberIds(legacyParty.member_ids, ctx)).toEqual([
      "char_kira",
    ]);

    expect(
      isAppointmentAttendeeControlled({ kind: "player", id: "player" }, ctx)
    ).toBe(true);
    expect(
      isAppointmentAttendeeControlled({ kind: "character", id: "char_nyx" }, ctx)
    ).toBe(true);
    expect(
      isAppointmentAttendeeControlled({ kind: "character", id: "char_viktor" }, ctx)
    ).toBe(false);
  });

  it("isolates discovered_state per active POV and falls back to world_snapshot for legacy campaigns", () => {
    const baseBundle: Pick<
      CampaignStateBundle,
      "campaign" | "character_states" | "current_world_snapshot"
    > = {
      campaign: {
        id: "camp_1",
        name: "POV Campaign",
        world_id: "world_1",
        character_id: "char_nyx",
        persona_id: "p1",
        persona_character_id: "char_persona_1",
        active_pov_actor_id: "char_nyx",
        created_at: "",
      },
      character_states: {
        char_persona_1: makeStateSnapshot({
          character_id: "char_persona_1",
          discovered_state: {
            visited_location_ids: ["loc_cantina"],
            visited_container_ids: ["cnt_booth"],
            revealed_lore_ids: ["lore_cantina"],
            revealed_edge_ids: ["edge_1"],
            revealed_prop_ids: ["prop_1"],
            met_character_ids: ["char_nyx"],
          },
        }),
        char_nyx: makeStateSnapshot({
          character_id: "char_nyx",
          discovered_state: {
            visited_location_ids: ["loc_vault"],
            visited_container_ids: [],
            revealed_lore_ids: ["lore_vault"],
            revealed_edge_ids: ["edge_secret_vault"],
            revealed_prop_ids: [],
            met_character_ids: ["char_viktor"],
          },
        }),
      },
      current_world_snapshot: {
        turn_id: "t1",
        world_timestamp: "Day 1",
        active_location_id: "loc_cantina",
        scene_flags: [],
        visited_location_ids: ["loc_legacy"],
        visited_container_ids: [],
        revealed_lore_ids: ["lore_legacy"],
        revealed_edge_ids: [],
        revealed_prop_ids: [],
        met_character_ids: [],
      },
    };

    expect(resolveBundleDiscoveredState(baseBundle)).toEqual({
      visited_location_ids: ["loc_vault"],
      visited_container_ids: [],
      revealed_lore_ids: ["lore_vault"],
      revealed_edge_ids: ["edge_secret_vault"],
      revealed_prop_ids: [],
      met_character_ids: ["char_viktor"],
    });

    const historicalTurn: Pick<
      TurnNodeRecord,
      "pov_actor_id" | "character_states" | "world_snapshot"
    > = {
      pov_actor_id: "char_persona_1",
      character_states: baseBundle.character_states,
      world_snapshot: baseBundle.current_world_snapshot,
    };
    expect(resolveTurnDiscoveredState(historicalTurn, baseBundle)).toEqual({
      visited_location_ids: ["loc_cantina"],
      visited_container_ids: ["cnt_booth"],
      revealed_lore_ids: ["lore_cantina"],
      revealed_edge_ids: ["edge_1"],
      revealed_prop_ids: ["prop_1"],
      met_character_ids: ["char_nyx"],
    });

    const legacyBundle: Pick<
      CampaignStateBundle,
      "campaign" | "character_states" | "current_world_snapshot"
    > = {
      ...baseBundle,
      campaign: {
        ...baseBundle.campaign,
        active_pov_actor_id: "char_persona_1",
      },
      character_states: {
        char_persona_1: makeStateSnapshot({ character_id: "char_persona_1" }),
      },
    };
    expect(resolveBundleDiscoveredState(legacyBundle).visited_location_ids).toEqual([
      "loc_legacy",
    ]);
  });

  it("resolves bypass_blocked_links from active POV character state with legacy fallback", () => {
    const actorLinks: MovementLinkOverride[] = [
      { from_location_id: "loc_a", to_location_id: "loc_b", bidirectional: true },
    ];
    const legacyLinks: MovementLinkOverride[] = [
      { from_location_id: "loc_x", to_location_id: "loc_y", bidirectional: false },
    ];
    expect(
      resolveActorBypassBlockedLinks({
        activePovActorId: "char_nyx",
        characterStates: {
          char_nyx: makeStateSnapshot({
            character_id: "char_nyx",
            bypass_blocked_links: actorLinks,
          }),
        },
        personaTurnState: {
          turn_id: "t1",
          equipped: [],
          inventory: [],
          player_bypass_blocked_links: legacyLinks,
        },
      })
    ).toEqual(actorLinks);

    expect(
      resolveActorBypassBlockedLinks({
        activePovActorId: "char_nyx",
        characterStates: { char_nyx: makeStateSnapshot({ character_id: "char_nyx" }) },
        personaTurnState: {
          turn_id: "t1",
          equipped: [],
          inventory: [],
          player_bypass_blocked_links: legacyLinks,
        },
      })
    ).toEqual(legacyLinks);
  });

  it("resolves pairwise disclosures, mutual-secret gating, and item/age/lore visibility", () => {
    const observerState = makeStateSnapshot({
      character_id: "char_nyx",
      unlocked_persona_keys: ["age"],
      persona_knowledge_provenance: {
        age: {
          unlocked_at_turn_id: "t1",
          learned_from: "player",
        },
      },
      actor_disclosures: {
        char_persona_1: ["secret_scar"],
        char_viktor: ["secret_vault_key", "lore_double_agent"],
      },
      actor_disclosure_provenance: {
        "char_persona_1:secret_scar": {
          unlocked_at_turn_id: "t2",
          learned_from: "char_persona_1",
        },
        "char_viktor:secret_vault_key": {
          unlocked_at_turn_id: "t3",
          learned_from: "char_viktor",
        },
      },
    });

    const primary = resolveActorDisclosuresForSubject({
      observerState,
      subjectActorId: "char_persona_1",
      personaCharacterId: "char_persona_1",
    });
    expect(primary.keys).toEqual(["secret_scar", "age"]);
    expect(primary.provenanceByKey.secret_scar?.learned_from).toBe("char_persona_1");
    expect(primary.provenanceByKey.age?.learned_from).toBe("player");

    // Player Mode: viewer only knows secret_vault_key about Viktor, not lore_double_agent
    const playerModeSecondary = resolveVisibleSecondaryDisclosures({
      observerState,
      primarySubjectId: "char_persona_1",
      personaCharacterId: "char_persona_1",
      activePovDisclosures: { char_viktor: ["secret_vault_key"] },
      unlockLore: false,
    });
    expect(playerModeSecondary).toHaveLength(1);
    expect(playerModeSecondary[0].keys).toEqual(["secret_vault_key"]);

    // GM Mode: omniscient secondary cast disclosures
    const gmModeSecondary = resolveVisibleSecondaryDisclosures({
      observerState,
      primarySubjectId: "char_persona_1",
      personaCharacterId: "char_persona_1",
      activePovDisclosures: { char_viktor: ["secret_vault_key"] },
      unlockLore: true,
    });
    expect(gmModeSecondary[0].keys).toEqual([
      "secret_vault_key",
      "lore_double_agent",
    ]);

    const secretItem = normalizeItemInstance(
      {
        id: "item_cipher",
        name: "Cipher Key",
        note: "",
        flags: [],
        is_secret: true,
        trigger_keywords: ["cipher"],
      },
      0
    );
    expect(secretItem.is_secret).toBe(true);
    expect(secretItem.trigger_keywords).toEqual(["cipher"]);

    expect(
      isSecretItemVisibleToViewer({
        item: secretItem,
        subjectId: "char_viktor",
        activePovActorId: "char_persona_1",
        activePovDisclosures: {},
        unlockLore: false,
      })
    ).toBe(false);
    expect(
      isSecretItemVisibleToViewer({
        item: secretItem,
        subjectId: "char_viktor",
        activePovActorId: "char_persona_1",
        activePovDisclosures: { char_viktor: [secretItem.id] },
        unlockLore: false,
      })
    ).toBe(true);
    expect(
      isSecretItemVisibleToViewer({
        item: secretItem,
        subjectId: "char_viktor",
        activePovActorId: "char_viktor",
        unlockLore: false,
      })
    ).toBe(true);

    expect(
      isCharacterAgeVisibleToViewer({
        character: { id: "char_viktor", age_is_secret: true },
        activePovActorId: "char_persona_1",
        activePovDisclosures: {},
        unlockLore: false,
      })
    ).toBe(false);
    expect(
      isCharacterAgeVisibleToViewer({
        character: { id: "char_viktor", age_is_secret: true },
        activePovActorId: "char_persona_1",
        activePovDisclosures: { char_viktor: ["age"] },
        unlockLore: false,
      })
    ).toBe(true);

    expect(
      isCharacterLoreEntryVisibleToViewer({
        entry: { id: "lore_secret_1", is_secret: true },
        subjectId: "char_viktor",
        activePovActorId: "char_persona_1",
        activePovDisclosures: {},
        unlockLore: false,
      })
    ).toBe(false);
    expect(
      isCharacterLoreEntryVisibleToViewer({
        entry: { id: "lore_secret_1", is_secret: true },
        subjectId: "char_viktor",
        activePovActorId: "char_persona_1",
        activePovDisclosures: {},
        unlockLore: true,
      })
    ).toBe(true);

    const defaultedInventory = normalizeItemList(["Brass Compass"], true);
    expect(defaultedInventory[0].is_secret).toBe(true);
  });
});
