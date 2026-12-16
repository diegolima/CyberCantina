import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  CampaignStateBundle,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  PersonaRecord,
  PovCandidatesResponse,
  PovHandoverDraft,
  TurnNodeRecord,
  TurnPovViewRecord,
} from "../../../../types";

type HookSlot = unknown;

const hookState = {
  slots: [] as HookSlot[],
  cursor: 0,
  cleanups: new Map<number, () => void>(),
  effectDeps: new Map<number, readonly unknown[] | undefined>(),
  pendingEffects: [] as Array<{ idx: number; fn: () => void | (() => void); deps?: readonly unknown[] }>,
  idCounter: 0,
};

function depsChanged(
  prev: readonly unknown[] | undefined,
  next: readonly unknown[] | undefined
): boolean {
  if (!prev || !next) return true;
  if (prev.length !== next.length) return true;
  for (let i = 0; i < prev.length; i += 1) {
    if (!Object.is(prev[i], next[i])) return true;
  }
  return false;
}

function resetHookState() {
  for (const cleanup of hookState.cleanups.values()) {
    cleanup();
  }
  hookState.slots = [];
  hookState.cursor = 0;
  hookState.cleanups.clear();
  hookState.effectDeps.clear();
  hookState.pendingEffects = [];
  hookState.idCounter = 0;
}

vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react")>("react");
  return {
    ...actual,
    useState<T>(initial: T | (() => T)) {
      const idx = hookState.cursor++;
      if (idx >= hookState.slots.length) {
        hookState.slots[idx] =
          typeof initial === "function" ? (initial as () => T)() : initial;
      }
      const setState = (next: T | ((prev: T) => T)) => {
        const prev = hookState.slots[idx] as T;
        hookState.slots[idx] =
          typeof next === "function" ? (next as (prev: T) => T)(prev) : next;
      };
      return [hookState.slots[idx] as T, setState] as const;
    },
    useRef<T>(initial: T) {
      const idx = hookState.cursor++;
      if (idx >= hookState.slots.length) {
        hookState.slots[idx] = { current: initial };
      }
      return hookState.slots[idx] as { current: T };
    },
    useCallback<T extends (...args: never[]) => unknown>(fn: T, deps: readonly unknown[]) {
      const idx = hookState.cursor++;
      const prev = hookState.slots[idx] as
        | { fn: T; deps: readonly unknown[] }
        | undefined;
      if (!prev || depsChanged(prev.deps, deps)) {
        hookState.slots[idx] = { fn, deps };
      }
      return (hookState.slots[idx] as { fn: T }).fn;
    },
    useMemo<T>(factory: () => T, deps: readonly unknown[]) {
      const idx = hookState.cursor++;
      const prev = hookState.slots[idx] as
        | { value: T; deps: readonly unknown[] }
        | undefined;
      if (!prev || depsChanged(prev.deps, deps)) {
        hookState.slots[idx] = { value: factory(), deps };
      }
      return (hookState.slots[idx] as { value: T }).value;
    },
    useEffect(fn: () => void | (() => void), deps?: readonly unknown[]) {
      const idx = hookState.cursor++;
      const prevDeps = hookState.effectDeps.get(idx);
      const hasRun = hookState.effectDeps.has(idx);
      if (!hasRun || depsChanged(prevDeps, deps)) {
        hookState.pendingEffects.push({ idx, fn, deps });
      }
    },
    useId() {
      const idx = hookState.cursor++;
      if (idx >= hookState.slots.length) {
        hookState.idCounter += 1;
        hookState.slots[idx] = `:r${hookState.idCounter}:`;
      }
      return hookState.slots[idx] as string;
    },
    useContext<T>(ctx: { _currentValue?: T }) {
      return (ctx?._currentValue ?? null) as T;
    },
  };
});

import { api } from "../../../../api";
import { usePovReplayState } from "../usePovReplayState";
import { useViewpointSwitchState } from "../useViewpointSwitchState";
import { usePartyManagementState } from "../../../party/usePartyManagementState";

function renderHook<TResult>(fn: () => TResult) {
  let latest: TResult;
  const run = () => {
    hookState.cursor = 0;
    hookState.pendingEffects = [];
    latest = fn();
    const effects = hookState.pendingEffects;
    hookState.pendingEffects = [];
    for (const eff of effects) {
      const prevCleanup = hookState.cleanups.get(eff.idx);
      if (prevCleanup) prevCleanup();
      hookState.effectDeps.set(eff.idx, eff.deps);
      const cleanup = eff.fn();
      if (typeof cleanup === "function") {
        hookState.cleanups.set(eff.idx, cleanup);
      } else {
        hookState.cleanups.delete(eff.idx);
      }
    }
    return latest;
  };
  latest = run();
  return {
    get current() {
      return latest;
    },
    rerender: run,
    unmount: () => resetHookState(),
  };
}

async function flushMicrotasks(rounds = 6) {
  for (let i = 0; i < rounds; i += 1) {
    await Promise.resolve();
  }
}

function makeChar(id: string, name: string, scope?: CharacterRecord["character_scope"]): CharacterRecord {
  return {
    id,
    name,
    tagline: `${name} tagline`,
    character_bio: `${name} bio`,
    physical_appearance: "Coat",
    species: "Human",
    sex: "Any",
    pronouns: "they/them",
    age: "30",
    core_persona: `${name} demeanor`,
    initial_message: "Hello.",
    creator: "test",
    creator_notes: "",
    tags: [],
    equipped: [],
    inventory: [],
    voice_anchors: [],
    baseline_psyche: {
      mood_label: "Calm",
      valence: 0,
      arousal: 0.3,
      core_drive: "Survive",
      core_fear: "Exposure",
      default_want: "Observe",
      default_plan: "- Wait",
    },
    memory_shards: [],
    version: 1,
    portraits: {},
    gallery: [],
    character_scope: scope,
    created_at: "2026-01-01T00:00:00Z",
  };
}

function makeState(characterId: string, locId: string): CharacterStateSnapshot {
  return {
    turn_id: "t1",
    character_id: characterId,
    current_location_id: locId,
    mood_label: "Calm",
    valence: 0,
    arousal: 0.3,
    active_want: "Watch",
    active_plan: "Wait",
    relationship_notes: {},
    inventory: [],
  };
}

const LOC_BAR: LocationNode = {
  id: "loc_bar",
  world_id: "w1",
  name: "Cantina Bar",
  summary: "",
  description: "",
  environmental_tags: [],
  is_starting_location: true,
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

function makeTurn(id: string, depth: number, povActorId: string | null): TurnNodeRecord {
  return {
    id,
    campaign_id: "camp_1",
    parent_turn_id: depth === 0 ? null : `t${depth - 1}`,
    depth_index: depth,
    user_message: `Action ${depth}`,
    actor_id: povActorId ?? "char_persona",
    pov_actor_id: povActorId,
    raw_prose: `Prose ${depth}`,
    cognition: {
      recall: "",
      feeling: "Calm",
      valence: 0,
      arousal: 0.3,
      want: "Watch",
      plan: "Wait",
    },
    cognitions: {},
    pre_turn: {
      user_sentiment: "neutral",
      subtext_interpretation: "",
      mentioned_entities: [],
      memory_search_queries: [],
      spatial_intent: "stay",
      mechanics_check: {
        requires_roll: false,
        action_description: "",
        skill_or_approach: "",
        difficulty_class: 12,
        relevant_modifier: 0,
      },
    },
    recalled_items: [],
    world_snapshot: {
      turn_id: id,
      world_timestamp: "2094-11-14 20:05",
      campaign_elapsed_minutes: depth * 5,
      active_location_id: "loc_bar",
      scene_flags: [],
    },
    character_states: {
      char_persona: makeState("char_persona", "loc_bar"),
      char_viktor: makeState("char_viktor", "loc_bar"),
      char_mara: makeState("char_mara", "loc_bar"),
    },
    created_at: "2026-01-01T00:05:00Z",
  };
}

function makeBundle(overrides: Partial<CampaignStateBundle> = {}): CampaignStateBundle {
  const t0 = makeTurn("t0", 0, "char_persona");
  const t1 = makeTurn("t1", 1, "char_persona");
  const t2 = makeTurn("t2", 2, "char_viktor");
  return {
    campaign: {
      id: "camp_1",
      name: "Ensemble",
      world_id: "w1",
      character_id: "char_viktor",
      persona_id: "pers_1",
      persona_character_id: "char_persona",
      active_pov_actor_id: "char_viktor",
      pov_replay_mode: "replay",
      pov_cut_anchor_turn_id: "t1",
      persona_snapshot: PERSONA,
      active_leaf_turn_id: "t2",
      created_at: "2026-01-01T00:00:00Z",
    },
    active_branch_turns: [t0, t1, t2],
    all_turn_nodes: [t0, t1, t2],
    current_world_snapshot: t2.world_snapshot,
    current_character_state: makeState("char_viktor", "loc_bar"),
    character_states: {
      char_persona: makeState("char_persona", "loc_bar"),
      char_viktor: makeState("char_viktor", "loc_bar"),
      char_mara: makeState("char_mara", "loc_bar"),
    },
    character_records: {
      char_persona: makeChar("char_persona", "Valerie Wells", "campaign_persona"),
      char_viktor: makeChar("char_viktor", "Viktor Vance"),
      char_mara: makeChar("char_mara", "Mara Chen"),
    },
    present_character_ids: ["char_persona", "char_mara"],
    active_location: LOC_BAR,
    neighbor_locations: [],
    visible_locations: [LOC_BAR],
    episodic_chunks: [],
    pov_views_by_turn_id: {},
    ...overrides,
  };
}

function makePovView(turnId: string): TurnPovViewRecord {
  return {
    turn_id: turnId,
    viewer_actor_id: "char_viktor",
    witness_mode: "witnessed",
    pov_prose: `Rewritten ${turnId} for Viktor`,
    pov_action_summary: `Action summary ${turnId}`,
    source_hash: "hash_1",
    prompt_version: 1,
    model_name: "test-model",
    created_at: "2026-01-01T00:10:00Z",
  };
}

describe("POV & Party Hook State Transitions (Node-only harness)", () => {
  beforeEach(() => {
    resetHookState();
  });

  afterEach(() => {
    resetHookState();
    vi.restoreAllMocks();
  });

  it("useViewpointSwitchState caches handover synthesis target-independently across candidate switches and refreshes on demand", async () => {
    const candidatesData: PovCandidatesResponse = {
      active_pov_actor_id: "char_persona",
      outgoing_actor_id: "char_persona",
      outgoing_actor_name: "Valerie Wells",
      outgoing_is_persona: true,
      outgoing_persona_has_minimum_profile: true,
      active_leaf_turn_id: "t1",
      pov_replay_mode: "replay",
      candidates: [
        {
          actor_id: "char_persona",
          name: "Valerie Wells",
          tagline: "Courier",
          character_scope: "campaign_persona",
          current_location_id: "loc_bar",
          current_location_name: "Cantina Bar",
          is_current_pov: true,
          is_in_transit: false,
          autonomy_stance: "autonomous",
        },
        {
          actor_id: "char_viktor",
          name: "Viktor Vance",
          tagline: "Fixer",
          character_scope: "library",
          current_location_id: "loc_bar",
          current_location_name: "Cantina Bar",
          is_current_pov: false,
          is_in_transit: false,
          autonomy_stance: "autonomous",
        },
        {
          actor_id: "char_mara",
          name: "Mara Chen",
          tagline: "Slicer",
          character_scope: "library",
          current_location_id: "loc_bar",
          current_location_name: "Cantina Bar",
          is_current_pov: false,
          is_in_transit: false,
          autonomy_stance: "autonomous",
        },
      ],
    };
    const draft1: PovHandoverDraft = {
      mood_label: "Alert",
      valence: 0,
      arousal: 0.5,
      active_want: "Secure ledger",
      active_plan: "- Watch exits",
      bonds: [],
      autonomy_stance: "autonomous",
    };
    const draftRefreshed: PovHandoverDraft = {
      ...draft1,
      mood_label: "Guarded",
    };

    const getCandidatesSpy = vi
      .spyOn(api, "getPovCandidates")
      .mockResolvedValue(candidatesData);
    const synthSpy = vi
      .spyOn(api, "synthesizePovHandover")
      .mockResolvedValueOnce({
        draft: draft1,
        cached: false,
        source_hash: "hash_1",
        turn_id: "t1",
        outgoing_actor_id: "char_persona",
      })
      .mockResolvedValueOnce({
        draft: draftRefreshed,
        cached: false,
        source_hash: "hash_1",
        turn_id: "t1",
        outgoing_actor_id: "char_persona",
      });

    const bundle = makeBundle();
    const hook = renderHook(() =>
      useViewpointSwitchState({
        campaignId: "camp_1",
        activeLeafTurnId: "t1",
        bundle,
      })
    );

    hook.current.open();
    await flushMicrotasks();
    hook.rerender();

    expect(getCandidatesSpy).toHaveBeenCalledTimes(1);
    expect(synthSpy).toHaveBeenCalledTimes(1);
    expect(hook.current.selectedTargetActorId).toBe("char_viktor");
    expect(hook.current.handoverDraft?.mood_label).toBe("Alert");
    expect(hook.current.handoverCached).toBe(false);

    // Changing selected target candidate keeps synthesis cached without re-fetching
    hook.current.setSelectedTargetActorId("char_mara");
    hook.rerender();
    expect(hook.current.selectedTargetActorId).toBe("char_mara");
    expect(hook.current.handoverDraft?.mood_label).toBe("Alert");
    expect(synthSpy).toHaveBeenCalledTimes(1);

    // Reloading candidates hits in-memory target-independent synthesisMemoryRef cache
    await hook.current.reloadCandidates();
    await flushMicrotasks();
    hook.rerender();
    expect(synthSpy).toHaveBeenCalledTimes(1);
    expect(hook.current.handoverCached).toBe(true);
    expect(hook.current.selectedTargetActorId).toBe("char_mara");

    // Explicit refreshSynthesis passes force_refresh: true and updates draft
    await hook.current.refreshSynthesis();
    await flushMicrotasks();
    hook.rerender();
    expect(synthSpy).toHaveBeenCalledTimes(2);
    expect(synthSpy).toHaveBeenLastCalledWith("camp_1", {
      force_refresh: true,
      turn_id: "t1",
    });
    expect(hook.current.handoverDraft?.mood_label).toBe("Guarded");
  });

  it("usePovReplayState supports pauseReplay, resumeReplay, and switchToPovCut while preserving committed POV & pov_views_by_turn_id", async () => {
    let liveBundle = makeBundle();
    const onBundleChange = vi.fn((next: CampaignStateBundle) => {
      liveBundle = next;
    });

    const encoder = new TextEncoder();
    const viewT1 = makePovView("t1");
    let fetchCount = 0;
    let pausedController: ReadableStreamDefaultController<Uint8Array> | null = null;

    const mockFetch = vi.fn(async (_url: string, init?: RequestInit) => {
      fetchCount += 1;
      if (fetchCount === 1) {
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            pausedController = controller;
            controller.enqueue(
              encoder.encode(
                `event: start\ndata: ${JSON.stringify({
                  viewer_actor_id: "char_viktor",
                  scope: "recent_window",
                  total: 2,
                  turn_ids: ["t1", "t2"],
                })}\n\n` +
                  `event: turn_committed\ndata: ${JSON.stringify({
                    completed: 1,
                    total: 2,
                    turn_id: "t1",
                    depth_index: 1,
                    view: viewT1,
                  })}\n\n`
              )
            );
          },
        });
        init?.signal?.addEventListener("abort", () => {
          try {
            pausedController?.close();
          } catch {
            // ignore already closed
          }
        });
        return new Response(stream, { status: 200 });
      }
      const stream2 = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(
            encoder.encode(
              `event: start\ndata: ${JSON.stringify({
                viewer_actor_id: "char_viktor",
                scope: "recent_window",
                total: 1,
                turn_ids: ["t2"],
              })}\n\n` +
                `event: complete\ndata: ${JSON.stringify({
                  viewer_actor_id: "char_viktor",
                  scope: "recent_window",
                  completed: 1,
                  total: 1,
                })}\n\n`
            )
          );
          controller.close();
        },
      });
      return new Response(stream2, { status: 200 });
    });
    vi.stubGlobal("fetch", mockFetch);

    const updateModeSpy = vi
      .spyOn(api, "updateCampaignPovReplayMode")
      .mockImplementation(async (_cid, payload) => ({
        ...liveBundle,
        campaign: {
          ...liveBundle.campaign,
          pov_replay_mode: payload.replay_mode,
        },
      }));

    const hook = renderHook(() =>
      usePovReplayState({
        campaignId: "camp_1",
        bundle: liveBundle,
        onCampaignBundleChange: onBundleChange,
      })
    );

    const replayPromise = hook.current.startReplay({
      scope: "recent_window",
      recentLimit: 20,
    });
    await flushMicrotasks(10);
    hook.rerender();

    expect(hook.current.status).toBe("streaming");
    expect(hook.current.completed).toBe(1);
    expect(hook.current.total).toBe(2);
    expect(liveBundle.pov_views_by_turn_id?.t1?.pov_prose).toBe(
      "Rewritten t1 for Viktor"
    );

    // Pause preserves completed count and committed pov_views_by_turn_id
    hook.current.pauseReplay();
    await replayPromise;
    await flushMicrotasks();
    hook.rerender();
    expect(hook.current.status).toBe("paused");
    expect(hook.current.completed).toBe(1);
    expect(liveBundle.pov_views_by_turn_id?.t1).toBeTruthy();

    // Resume restarts stream and finishes cleanly
    await hook.current.resumeReplay();
    await flushMicrotasks();
    hook.rerender();
    expect(hook.current.status).toBe("completed");
    expect(liveBundle.pov_views_by_turn_id?.t1).toBeTruthy();

    // Switch to POV Cut preserves committed POV switch (char_viktor) and pov_views_by_turn_id
    await hook.current.switchToPovCut();
    await flushMicrotasks();
    hook.rerender();
    expect(updateModeSpy).toHaveBeenCalledWith("camp_1", { replay_mode: "cut" });
    expect(hook.current.status).toBe("idle");
    expect(liveBundle.campaign.active_pov_actor_id).toBe("char_viktor");
    expect(liveBundle.campaign.pov_replay_mode).toBe("cut");
    expect(liveBundle.pov_views_by_turn_id?.t1).toBeTruthy();
  });

  it("usePovReplayState moves to error (never stuck in streaming) on premature SSE EOF, SSE error event, and HTTP non-200", async () => {
    const encoder = new TextEncoder();
    const bundle = makeBundle();

    // 1. Premature SSE EOF without complete/error terminal event
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                `event: start\ndata: ${JSON.stringify({
                  viewer_actor_id: "char_viktor",
                  scope: "recent_window",
                  total: 3,
                  turn_ids: ["t1"],
                })}\n\n`
              )
            );
            controller.close();
          },
        });
        return new Response(stream, { status: 200 });
      })
    );

    const hook = renderHook(() =>
      usePovReplayState({ campaignId: "camp_1", bundle })
    );

    await hook.current.startReplay({ scope: "recent_window" });
    await flushMicrotasks();
    hook.rerender();
    expect(hook.current.status).toBe("error");
    expect(hook.current.error).toContain("unexpectedly");

    // 2. SSE error event
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(
              encoder.encode(
                `event: error\ndata: ${JSON.stringify({
                  detail: "Provider unavailable during POV rewrite.",
                  completed: 1,
                  total: 3,
                })}\n\n`
              )
            );
            controller.close();
          },
        });
        return new Response(stream, { status: 200 });
      })
    );

    await hook.current.startReplay({ scope: "recent_window" });
    await flushMicrotasks();
    hook.rerender();
    expect(hook.current.status).toBe("error");
    expect(hook.current.error).toBe("Provider unavailable during POV rewrite.");
    expect(hook.current.completed).toBe(1);

    // 3. HTTP non-200 error
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        return new Response(
          JSON.stringify({ detail: "Failed to start POV replay." }),
          { status: 502 }
        );
      })
    );

    await hook.current.startReplay({ scope: "recent_window" });
    await flushMicrotasks();
    hook.rerender();
    expect(hook.current.status).toBe("error");
    expect(hook.current.error).toContain("Failed to start POV replay.");
  });

  it("usePartyManagementState includes handed-over campaign_persona and excludes active cast POV", () => {
    const bundle = makeBundle();
    const hook = renderHook(() =>
      usePartyManagementState({
        isOpen: true,
        onClose: vi.fn(),
        parties: [],
        activeLocationId: "loc_bar",
        locations: [LOC_BAR],
        edges: [],
        revealedEdgeIds: [],
        visitedLocationIds: ["loc_bar"],
        unlockLore: false,
        presentCharacterIds: ["char_persona", "char_mara"],
        characterRecords: bundle.character_records!,
        characterStates: bundle.character_states!,
        worldTimestamp: "2094-11-14 20:05",
        personaName: "Viktor Vance",
        activePovActorId: "char_viktor",
        personaCharacterId: "char_persona",
        isMutatingLocked: false,
        onSubmitPartyTurn: vi.fn(),
        onOverrideCharacterLocation: vi.fn(),
        onCreateNpcParty: vi.fn(),
        onDisbandNpcParty: vi.fn(),
      })
    );

    hook.rerender();

    const invitableIds = hook.current.invitableCoLocatedNpcs.map((c) => c.id);
    expect(invitableIds).toContain("char_persona");
    expect(invitableIds).not.toContain("char_viktor");

    const freeAtBar = hook.current.eligibleNpcLocations.find(
      ([locId]) => locId === "loc_bar"
    )?.[1] ?? [];
    const freeAtBarIds = freeAtBar.map((c) => c.id);
    expect(freeAtBarIds).toContain("char_persona");
    expect(freeAtBarIds).not.toContain("char_viktor");
    expect(hook.current.builderCandidates.map((c) => c.id)).toContain("char_persona");
    expect(hook.current.builderCandidates.map((c) => c.id)).not.toContain("char_viktor");

    const soloIds = hook.current.soloCharacters.map((c) => c.id);
    expect(soloIds).toContain("char_persona");
    expect(soloIds).not.toContain("char_viktor");

    const participantIds = hook.current.scheduleParticipants.map((c) => c.id);
    expect(participantIds).toContain("char_persona");
    expect(participantIds).not.toContain("char_viktor");

    const copySourceIds = hook.current.scheduleCopySources.map((s) => s.unitId);
    expect(copySourceIds).toContain("char_persona");
    expect(copySourceIds).not.toContain("char_viktor");
  });
});
