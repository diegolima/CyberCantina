import { describe, expect, it } from "vitest";
import type { CharacterStateSnapshot, LocationEdge, PartyRecord, PersonaRecord } from "../../types";
import {
  applyEdgeBlockOverrides,
  collectItemUnlockOverrides,
  directedEdgeKey,
  extractActivePlayerPartyAccessContext,
  overrideMatchesEdge,
  resolveActorEdgeAccess,
  resolveEffectiveEdgeBlocked,
  resolvePlayerMapEdgeAccess,
  resolveUnitTraversableEdges,
} from "../spatialAccessHelpers";

function makeEdge(
  id: string,
  from: string,
  to: string,
  isBlocked = false,
  isSecret = false
): LocationEdge {
  return {
    id,
    world_id: "w1",
    from_location_id: from,
    to_location_id: to,
    direction_label: `${from}->${to}`,
    compass_direction: "N",
    distance_meters: 20,
    speed_modifier: 1,
    obstacles: [],
    is_blocked: isBlocked,
    is_secret: isSecret,
  };
}

describe("spatialAccessHelpers", () => {
  it("resolves directed edge block overrides and branch-unlocked status", () => {
    const a = "loc_gate";
    const b = "loc_vault";
    const overrides = {
      [directedEdgeKey(a, b)]: false,
      [directedEdgeKey("loc_open", a)]: true,
    };

    expect(resolveEffectiveEdgeBlocked(a, b, true, overrides)).toBe(false);
    expect(resolveEffectiveEdgeBlocked(b, a, true, overrides)).toBe(true);
    expect(resolveEffectiveEdgeBlocked("loc_open", a, false, overrides)).toBe(true);

    const branchUnlocked = resolvePlayerMapEdgeAccess({
      fromLocationId: a,
      toLocationId: b,
      baseIsBlocked: true,
      edgeBlockOverrides: overrides,
    });
    expect(branchUnlocked.status).toBe("branch_unlocked");
    expect(branchUnlocked.traversable).toBe(true);

    const relocked = resolvePlayerMapEdgeAccess({
      fromLocationId: "loc_open",
      toLocationId: a,
      baseIsBlocked: false,
      edgeBlockOverrides: overrides,
    });
    expect(relocked.status).toBe("blocked");
    expect(relocked.traversable).toBe(false);
  });

  it("enforces item key directionality, standing clearance, and active party escort sharing", () => {
    const a = "loc_hall";
    const b = "loc_sanctum";
    const oneWayKey = {
      id: "it_pass",
      name: "Sanctum Pass",
      unlocks_links: [{ from_location_id: a, to_location_id: b, bidirectional: false }],
    };

    expect(overrideMatchesEdge(a, b, oneWayKey.unlocks_links)).toBe(true);
    expect(overrideMatchesEdge(b, a, oneWayKey.unlocks_links)).toBe(false);

    const collected = collectItemUnlockOverrides([
      oneWayKey,
      {
        id: "it_pass_2",
        name: "Mirror Pass",
        unlocks_links: [{ from_location_id: a, to_location_id: b, bidirectional: true }],
      },
    ]);
    expect(collected).toHaveLength(1);
    expect(collected[0].bidirectional).toBe(true);

    const viaKey = resolveActorEdgeAccess({
      fromLocationId: a,
      toLocationId: b,
      baseIsBlocked: true,
      actorItems: [oneWayKey],
    });
    expect(viaKey.status).toBe("accessible_item");
    expect(viaKey.viaItemName).toBe("Sanctum Pass");
    expect(viaKey.traversable).toBe(true);

    const viaClearance = resolvePlayerMapEdgeAccess({
      fromLocationId: b,
      toLocationId: a,
      baseIsBlocked: true,
      playerItems: [oneWayKey],
      playerBypassLinks: [{ from_location_id: b, to_location_id: a, bidirectional: false }],
    });
    expect(viaClearance.status).toBe("accessible_clearance");

    const viaEscort = resolvePlayerMapEdgeAccess({
      fromLocationId: a,
      toLocationId: b,
      baseIsBlocked: true,
      activePartyEscortItems: [oneWayKey],
    });
    expect(viaEscort.status).toBe("accessible_escort");
    expect(viaEscort.viaItemName).toBe("Sanctum Pass");
  });

  it("projects traversable edges and active player party access context without leaking bystanders", () => {
    const edges = [
      makeEdge("e_ab", "loc_a", "loc_b", true),
      makeEdge("e_ba", "loc_b", "loc_a", true),
      makeEdge("e_ac", "loc_a", "loc_c", false),
    ];
    const overrides = { [directedEdgeKey("loc_a", "loc_b")]: false };

    const afterOverrides = applyEdgeBlockOverrides(edges, overrides);
    expect(afterOverrides.find((e) => e.id === "e_ab")?.is_blocked).toBe(false);
    expect(afterOverrides.find((e) => e.id === "e_ba")?.is_blocked).toBe(true);

    const traversable = resolveUnitTraversableEdges({
      edges,
      unitBypassLinks: [{ from_location_id: "loc_b", to_location_id: "loc_a", bidirectional: false }],
    });
    expect(traversable.find((e) => e.id === "e_ab")?.is_blocked).toBe(true);
    expect(traversable.find((e) => e.id === "e_ba")?.is_blocked).toBe(false);

    const escortKey = {
      id: "it_escort",
      name: "Vault Fob",
      note: "",
      flags: [],
      unlocks_links: [{ from_location_id: "loc_a", to_location_id: "loc_b", bidirectional: true }],
    };
    const bystanderKey = {
      id: "it_bystander",
      name: "Secret Seal",
      note: "",
      flags: [],
      unlocks_links: [{ from_location_id: "loc_b", to_location_id: "loc_a", bidirectional: false }],
    };
    const parties: PartyRecord[] = [
      {
        id: "p_player",
        name: "Vanguard",
        leader_id: "user",
        member_ids: ["user", "npc_escort"],
        location_id: "loc_a",
        shared_goal: "",
      },
    ];
    const charStates: Record<string, CharacterStateSnapshot> = {
      npc_escort: {
        turn_id: "t1",
        character_id: "npc_escort",
        current_location_id: "loc_a",
        mood_label: "Alert",
        valence: 0,
        arousal: 0.3,
        active_want: "",
        active_plan: "",
        relationship_notes: {},
        equipped: [escortKey],
        inventory: [],
      },
      npc_bystander: {
        turn_id: "t1",
        character_id: "npc_bystander",
        current_location_id: "loc_a",
        mood_label: "Calm",
        valence: 0,
        arousal: 0.1,
        active_want: "",
        active_plan: "",
        relationship_notes: {},
        equipped: [bystanderKey],
        inventory: [],
      },
    };
    const persona: PersonaRecord = {
      id: "per_1",
      owner_id: "u1",
      name: "Alex",
      age_is_secret: false,
      equipped: [],
      inventory: [],
      lore_entries: [],
      gallery: [],
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    };

    const ctx = extractActivePlayerPartyAccessContext({
      edgeBlockOverrides: overrides,
      parties,
      characterStates: charStates,
      personaSnapshot: persona,
      activeLocationId: "loc_a",
    });
    expect(ctx.activePartyEscortItems.map((i) => i.name)).toEqual(["Vault Fob"]);
    expect(ctx.activePartyEscortItems.map((i) => i.name)).not.toContain("Secret Seal");

    // In-transit or off-location party members never grant escort items
    const awayCtx = extractActivePlayerPartyAccessContext({
      edgeBlockOverrides: overrides,
      parties,
      characterStates: {
        ...charStates,
        npc_escort: {
          ...charStates.npc_escort,
          current_location_id: "loc_b",
        },
      },
      personaSnapshot: persona,
      activeLocationId: "loc_a",
    });
    expect(awayCtx.activePartyEscortItems).toEqual([]);
  });
});
