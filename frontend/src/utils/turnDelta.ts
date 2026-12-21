import type {
  ActiveBranchMajorEventRecord,
  CampaignStateBundle,
  CampaignTurnDelta,
  CampaignTurnWindowMeta,
  CharacterStateSnapshot,
  PhaseTelemetrySummary,
  ProseVarietySummary,
  TelemetryPhaseKey,
  TurnNodeRecord,
  TurnProsePatchRecord,
  TurnSpeakerDisplay,
  TurnTelemetry,
  TurnTreeNodeSummary,
  WorldRecord,
} from "../types";
import { turnRecordToTreeSummary } from "./turnTree";

const TELEMETRY_PHASE_KEYS: readonly TelemetryPhaseKey[] = [
  "phase1_pre",
  "phase3_cognition",
  "phase4_prose",
  "phase5_clerk",
];

function extractSpeakerDisplay(turn: TurnNodeRecord): TurnSpeakerDisplay | undefined {
  if (turn.speaker_display) return turn.speaker_display;
  if (
    turn.actor_id === "__narrator__" ||
    turn.actor_id === "__arrival__" ||
    turn.actor_id === "__fast_travel__" ||
    turn.actor_id === "__solo__"
  ) {
    return undefined;
  }
  const snap =
    turn.character_states?.[turn.actor_id] ??
    (turn.character_state?.character_id === turn.actor_id
      ? turn.character_state
      : null);
  if (!snap) return undefined;
  return {
    active_emotion: snap.care_state?.active_emotion || "default",
    outward_demeanor: snap.care_state?.outward_demeanor || "",
    mood_label: snap.mood_label || "",
  };
}

function slimTelemetry(
  telemetry: TurnTelemetry | null | undefined,
): TurnTelemetry | null | undefined {
  if (!telemetry) return telemetry;
  let totalUsd = telemetry.total_cost_usd ?? null;
  let paidCount = telemetry.paid_call_count ?? null;
  if (paidCount == null) {
    let calcUsd = 0;
    let calcCount = 0;
    for (const pk of TELEMETRY_PHASE_KEYS) {
      const ps = telemetry.phases?.[pk];
      if (!ps?.calls) continue;
      for (const call of ps.calls) {
        if (call.cost_usd != null && Number.isFinite(call.cost_usd) && call.cost_usd >= 0) {
          calcUsd += call.cost_usd;
          calcCount += 1;
        }
      }
    }
    if (calcCount > 0) {
      totalUsd = calcUsd;
      paidCount = calcCount;
    }
  }
  const p4 = telemetry.phases?.phase4_prose;
  const slimPhases: Partial<Record<TelemetryPhaseKey, PhaseTelemetrySummary>> = {};
  if (p4 && p4.calls && p4.calls.length > 0) {
    slimPhases.phase4_prose = {
      ...p4,
      budget_report: null,
      calls: [p4.calls[p4.calls.length - 1]],
    };
  }
  return {
    ...telemetry,
    total_cost_usd: totalUsd,
    paid_call_count: paidCount,
    phases: slimPhases,
  };
}

function slimCharacterStateForWitness(
  snap: CharacterStateSnapshot,
  turnId: string,
): CharacterStateSnapshot {
  return {
    turn_id: snap.turn_id || turnId,
    character_id: snap.character_id,
    current_location_id: snap.current_location_id,
    mood_label: "",
    valence: 0,
    arousal: 0,
    active_want: "",
    active_plan: "",
    relationship_notes: {},
    inventory: [],
    ...(snap.join_meta ? { join_meta: snap.join_meta } : {}),
    ...(snap.movement_plan?.in_transit
      ? {
          movement_plan: {
            mode: snap.movement_plan.mode ?? "manual",
            target_location_ids: [],
            loop: false,
            dwell_minutes: 0,
            unit_speed_modifier: 1,
            known_secret_links: [],
            bypass_blocked_links: [],
            status: snap.movement_plan.status ?? "moving",
            target_index: 0,
            waypoints: [],
            leg_elapsed_minutes: 0,
            dwell_remaining_minutes: 0,
            in_transit: true,
          },
        }
      : {}),
  };
}

function slimCharacterStatesForWitness(
  turn: TurnNodeRecord,
): Record<string, CharacterStateSnapshot> {
  const out: Record<string, CharacterStateSnapshot> = {};
  for (const [cid, snap] of Object.entries(turn.character_states ?? {})) {
    if (snap) {
      out[cid] = slimCharacterStateForWitness(snap, turn.id);
    }
  }
  if (
    turn.character_state?.character_id &&
    !out[turn.character_state.character_id]
  ) {
    out[turn.character_state.character_id] = slimCharacterStateForWitness(
      turn.character_state,
      turn.id,
    );
  }
  return out;
}

/**
 * Strip heavy snapshots/recalls/telemetry from an older turn for slim feed storage
 * while keeping fields needed to render the collapsed TurnCard UI and witness checks.
 */
export function slimTurnForFeed(turn: TurnNodeRecord): TurnNodeRecord {
  if (turn.is_slim) return turn;
  return {
    ...turn,
    is_slim: true,
    speaker_display: extractSpeakerDisplay(turn) ?? null,
    recalled_items_count:
      turn.recalled_items_count ?? turn.recalled_items.length,
    character_state: null,
    character_states: slimCharacterStatesForWitness(turn),
    recalled_items: [],
    telemetry: slimTelemetry(turn.telemetry),
  };
}

function slimOlderTurnsInWindow(turns: TurnNodeRecord[]): TurnNodeRecord[] {
  const keepFullFrom = Math.max(0, turns.length - 2);
  return turns.map((t, idx) => (idx < keepFullFrom ? slimTurnForFeed(t) : t));
}

function upsertTurnTreeAndActiveIds(
  prevTree: TurnTreeNodeSummary[] | undefined,
  turn: TurnNodeRecord,
): { nextTree: TurnTreeNodeSummary[]; activeIds: Set<string> } {
  const base = prevTree ?? [];
  const byId = new Map<string, TurnTreeNodeSummary>();
  for (const node of base) {
    byId.set(node.id, node);
  }
  const newSummary = turnRecordToTreeSummary(turn, true);
  byId.set(turn.id, newSummary);

  const activeIds = new Set<string>();
  let cursorId: string | null | undefined = turn.id;
  while (cursorId && !activeIds.has(cursorId)) {
    const node = byId.get(cursorId);
    if (!node) break;
    activeIds.add(cursorId);
    cursorId = node.parent_turn_id;
  }

  let replaced = false;
  const nextTree = base.map((node) => {
    const updated = node.id === turn.id ? newSummary : node;
    if (node.id === turn.id) replaced = true;
    const onActive = activeIds.has(updated.id);
    return updated.is_on_active_branch === onActive
      ? updated
      : { ...updated, is_on_active_branch: onActive };
  });
  if (!replaced) {
    nextTree.push({ ...newSummary, is_on_active_branch: true });
  }
  return { nextTree, activeIds };
}

function computeNextTurnWindow(
  prevWindow: CampaignTurnWindowMeta | null | undefined,
  nextBranch: TurnNodeRecord[],
): CampaignTurnWindowMeta | null | undefined {
  if (!prevWindow) return prevWindow;
  const hiddenCount = Math.max(0, prevWindow.hidden_unchaptered_count);
  return {
    unchaptered_total_count: hiddenCount + nextBranch.length,
    loaded_unchaptered_count: nextBranch.length,
    hidden_unchaptered_count: hiddenCount,
    oldest_loaded_turn_id:
      nextBranch[0]?.id ?? prevWindow.oldest_loaded_turn_id ?? null,
    has_more_earlier: hiddenCount > 0,
  };
}

/**
 * Reconstruct the active branch turn chain from all known turns ending at `leafTurn`.
 */
function buildBranchChain(
  allTurns: TurnNodeRecord[],
  leafTurn: TurnNodeRecord,
): TurnNodeRecord[] {
  const byId = new Map<string, TurnNodeRecord>();
  for (const turn of allTurns) {
    byId.set(turn.id, turn);
  }
  byId.set(leafTurn.id, leafTurn);

  const chain: TurnNodeRecord[] = [];
  const visited = new Set<string>();
  let cursor: TurnNodeRecord | undefined = leafTurn;
  while (cursor && !visited.has(cursor.id)) {
    visited.add(cursor.id);
    chain.push(cursor);
    cursor = cursor.parent_turn_id ? byId.get(cursor.parent_turn_id) : undefined;
  }
  chain.reverse();
  return chain;
}

/**
 * Preserve an existing `prose_variety_summary` across full-bundle mutations on the
 * same campaign and leaf turn when the response omits it.
 */
export function preserveProseVarietySummary(
  prev: CampaignStateBundle | null,
  next: CampaignStateBundle,
): CampaignStateBundle {
  if (next.prose_variety_summary != null) {
    return next;
  }
  if (
    prev?.prose_variety_summary != null &&
    prev.campaign.id === next.campaign.id &&
    prev.campaign.active_leaf_turn_id === next.campaign.active_leaf_turn_id
  ) {
    return { ...next, prose_variety_summary: prev.prose_variety_summary };
  }
  return next;
}

/**
 * Incrementally patch a loaded `CampaignStateBundle` using the slim Phase 5 `CampaignTurnDelta`.
 * Preserves existing turn history (`active_branch_turns` / `all_turn_nodes`) without O(N) SSE payloads.
 */
export function applyPhase5TurnDelta(
  prev: CampaignStateBundle | null,
  delta: CampaignTurnDelta,
): CampaignStateBundle | null {
  if (!prev) {
    return null;
  }

  const finalTurn = delta.turn;
  const isSlim = prev.bundle_mode === "slim";
  const nextAll = isSlim
    ? []
    : prev.all_turn_nodes.some((t) => t.id === finalTurn.id)
      ? prev.all_turn_nodes.map((t) => (t.id === finalTurn.id ? finalTurn : t))
      : [...prev.all_turn_nodes, finalTurn];

  let nextBranch: TurnNodeRecord[];
  const existingIdx = prev.active_branch_turns.findIndex((t) => t.id === finalTurn.id);
  if (existingIdx !== -1) {
    nextBranch = [
      ...prev.active_branch_turns.slice(0, existingIdx),
      finalTurn,
    ];
  } else {
    const parentIdx = finalTurn.parent_turn_id
      ? prev.active_branch_turns.findIndex((t) => t.id === finalTurn.parent_turn_id)
      : -1;
    const siblingIdx =
      parentIdx === -1 && finalTurn.parent_turn_id
        ? prev.active_branch_turns.findIndex(
            (t) => t.parent_turn_id === finalTurn.parent_turn_id,
          )
        : -1;
    if (parentIdx !== -1) {
      nextBranch = [
        ...prev.active_branch_turns.slice(0, parentIdx + 1),
        finalTurn,
      ];
    } else if (siblingIdx !== -1) {
      nextBranch = [
        ...prev.active_branch_turns.slice(0, siblingIdx),
        finalTurn,
      ];
    } else if (isSlim) {
      nextBranch = [finalTurn];
    } else {
      nextBranch = buildBranchChain(nextAll, finalTurn);
    }
  }

  if (isSlim) {
    nextBranch = slimOlderTurnsInWindow(nextBranch);
    const { nextTree, activeIds } = upsertTurnTreeAndActiveIds(
      prev.turn_tree,
      finalTurn,
    );
    const me = finalTurn.post_turn?.major_event;
    let nextMajorEvents: ActiveBranchMajorEventRecord[] | undefined =
      prev.active_branch_major_events;
    if (nextMajorEvents) {
      const filtered = nextMajorEvents.filter(
        (item) => item.turn_id !== finalTurn.id && activeIds.has(item.turn_id),
      );
      if (me && !me.deleted) {
        filtered.push({
          turn_id: finalTurn.id,
          depth_index: finalTurn.depth_index,
          major_event: me,
        });
        filtered.sort((a, b) => a.depth_index - b.depth_index);
      }
      nextMajorEvents = filtered;
    }
    const prevSecondLast =
      nextBranch.length >= 2 ? nextBranch[nextBranch.length - 2] : null;
    const nextPreviousStates =
      prevSecondLast?.character_states &&
      Object.keys(prevSecondLast.character_states).length > 0
        ? prevSecondLast.character_states
        : prev.previous_turn_character_states;

    const sameActivePov =
      (prev.campaign.active_pov_actor_id ?? null) ===
      (delta.campaign.active_pov_actor_id ?? null);
    const mergedPovViews =
      sameActivePov && prev.pov_views_by_turn_id
        ? {
            ...prev.pov_views_by_turn_id,
            ...(delta.pov_views_by_turn_id ?? {}),
          }
        : delta.pov_views_by_turn_id ?? {};

    return {
      ...prev,
      campaign: delta.campaign,
      active_branch_turns: nextBranch,
      all_turn_nodes: [],
      turn_tree: nextTree,
      active_branch_major_events: nextMajorEvents,
      turn_window: computeNextTurnWindow(prev.turn_window, nextBranch),
      previous_turn_character_states: nextPreviousStates,
      current_world_snapshot: delta.current_world_snapshot,
      current_character_state: delta.current_character_state,
      current_persona_turn_state: delta.current_persona_turn_state,
      character_states: delta.character_states,
      character_records: delta.character_records,
      present_character_ids: delta.present_character_ids,
      active_location: delta.active_location,
      neighbor_locations: delta.neighbor_locations,
      visible_locations: delta.visible_locations,
      visible_edges: delta.visible_edges,
      containers: delta.containers,
      world_lore_nodes: delta.world_lore_nodes,
      episodic_chunks: delta.episodic_chunks,
      all_episodic_chunks: delta.all_episodic_chunks,
      chapters: delta.chapters,
      pov_views_by_turn_id: mergedPovViews,
      prose_variety_summary:
        delta.prose_variety_summary ?? prev.prose_variety_summary,
    };
  }

  const sameActivePov =
    (prev.campaign.active_pov_actor_id ?? null) ===
    (delta.campaign.active_pov_actor_id ?? null);
  const mergedPovViews =
    sameActivePov && prev.pov_views_by_turn_id
      ? {
          ...prev.pov_views_by_turn_id,
          ...(delta.pov_views_by_turn_id ?? {}),
        }
      : delta.pov_views_by_turn_id ?? {};

  return {
    ...prev,
    campaign: delta.campaign,
    active_branch_turns: nextBranch,
    all_turn_nodes: nextAll,
    current_world_snapshot: delta.current_world_snapshot,
    current_character_state: delta.current_character_state,
    current_persona_turn_state: delta.current_persona_turn_state,
    character_states: delta.character_states,
    character_records: delta.character_records,
    present_character_ids: delta.present_character_ids,
    active_location: delta.active_location,
    neighbor_locations: delta.neighbor_locations,
    visible_locations: delta.visible_locations,
    visible_edges: delta.visible_edges,
    containers: delta.containers,
    world_lore_nodes: delta.world_lore_nodes,
    episodic_chunks: delta.episodic_chunks,
    all_episodic_chunks: delta.all_episodic_chunks,
    chapters: delta.chapters,
    pov_views_by_turn_id: mergedPovViews,
    prose_variety_summary:
      delta.prose_variety_summary ?? prev.prose_variety_summary,
  };
}

/**
 * Apply an optimistic provisional turn save immediately after Phase 4 streaming finishes.
 */
export function applyProvisionalTurnSaved(
  prev: CampaignStateBundle | null,
  savedTurn: TurnNodeRecord,
): CampaignStateBundle | null {
  if (!prev) return prev;
  const isSlim = prev.bundle_mode === "slim";
  const parentIdx = savedTurn.parent_turn_id
    ? prev.active_branch_turns.findIndex((t) => t.id === savedTurn.parent_turn_id)
    : -1;
  const siblingIdx =
    parentIdx === -1 && savedTurn.parent_turn_id
      ? prev.active_branch_turns.findIndex(
          (t) => t.parent_turn_id === savedTurn.parent_turn_id,
        )
      : -1;
  const baseBranch =
    parentIdx !== -1
      ? prev.active_branch_turns.slice(0, parentIdx + 1)
      : siblingIdx !== -1
        ? prev.active_branch_turns.slice(0, siblingIdx)
        : prev.active_branch_turns;
  const nextBranchRaw = [...baseBranch, savedTurn];

  if (isSlim) {
    const nextBranch = slimOlderTurnsInWindow(nextBranchRaw);
    const { nextTree } = upsertTurnTreeAndActiveIds(prev.turn_tree, savedTurn);
    return {
      ...prev,
      campaign: {
        ...prev.campaign,
        active_leaf_turn_id: savedTurn.id,
      },
      active_branch_turns: nextBranch,
      all_turn_nodes: [],
      turn_tree: nextTree,
      turn_window: computeNextTurnWindow(prev.turn_window, nextBranch),
      previous_turn_character_states:
        prev.character_states ?? prev.previous_turn_character_states,
      current_world_snapshot: savedTurn.world_snapshot,
      current_character_state:
        savedTurn.character_state ?? prev.current_character_state,
    };
  }

  const nextAll = prev.all_turn_nodes.some((t) => t.id === savedTurn.id)
    ? prev.all_turn_nodes.map((t) => (t.id === savedTurn.id ? savedTurn : t))
    : [...prev.all_turn_nodes, savedTurn];
  return {
    ...prev,
    campaign: {
      ...prev.campaign,
      active_leaf_turn_id: savedTurn.id,
    },
    active_branch_turns: nextBranchRaw,
    all_turn_nodes: nextAll,
    current_world_snapshot: savedTurn.world_snapshot,
    current_character_state:
      savedTurn.character_state ?? prev.current_character_state,
  };
}

/**
 * Patch bookmark/note fields for a single turn inside the live campaign bundle.
 */
export function patchTurnBookmarkInBundle(
  prev: CampaignStateBundle | null,
  updated: Pick<TurnNodeRecord, "id" | "campaign_id" | "is_bookmarked" | "user_note">,
): CampaignStateBundle | null {
  if (!prev || prev.campaign.id !== updated.campaign_id) return prev;
  const patchTurn = (t: TurnNodeRecord): TurnNodeRecord =>
    t.id === updated.id
      ? {
          ...t,
          is_bookmarked: updated.is_bookmarked,
          user_note: updated.user_note,
        }
      : t;
  return {
    ...prev,
    active_branch_turns: prev.active_branch_turns.map(patchTurn),
    all_turn_nodes: prev.all_turn_nodes.map(patchTurn),
    turn_tree: prev.turn_tree?.map((node) =>
      node.id === updated.id
        ? {
            ...node,
            is_bookmarked: Boolean(updated.is_bookmarked),
            user_note: updated.user_note,
          }
        : node,
    ),
  };
}

/**
 * Patch only prose fields (raw_prose, original_raw_prose, raw_prose_preview) for edited turns
 * without overwriting slim projections, speaker displays, or Fog-of-War redacted snapshots.
 */
export function patchTurnProseEditsInBundle(
  prev: CampaignStateBundle | null,
  updates: readonly TurnProsePatchRecord[],
  proseVarietySummary?: ProseVarietySummary | null,
): CampaignStateBundle | null {
  if (!prev || updates.length === 0) return prev;
  const byId = new Map<string, TurnProsePatchRecord>();
  for (const item of updates) {
    if (item.campaign_id === prev.campaign.id) {
      byId.set(item.turn_id, item);
    }
  }
  if (byId.size === 0) return prev;

  const patchTurn = (t: TurnNodeRecord): TurnNodeRecord => {
    const upd = byId.get(t.id);
    if (!upd) return t;
    return {
      ...t,
      raw_prose: upd.raw_prose,
      original_raw_prose: upd.original_raw_prose ?? null,
    };
  };

  return {
    ...prev,
    active_branch_turns: prev.active_branch_turns.map(patchTurn),
    all_turn_nodes: prev.all_turn_nodes.map(patchTurn),
    turn_tree: prev.turn_tree?.map((node) => {
      const upd = byId.get(node.id);
      if (!upd) return node;
      return {
        ...node,
        raw_prose_preview: upd.raw_prose_preview,
      };
    }),
    ...(proseVarietySummary !== undefined
      ? { prose_variety_summary: proseVarietySummary }
      : {}),
  };
}

/**
 * Commit an intermediate `/travel` fast-track hop to the live campaign bundle without ending SSE streaming.
 */
export function applyFastTravelHop(
  prev: CampaignStateBundle | null,
  hopTurn: TurnNodeRecord,
  world?: WorldRecord | null,
): CampaignStateBundle | null {
  const updated = applyProvisionalTurnSaved(prev, hopTurn);
  if (!updated) return updated;
  const nextLocId = hopTurn.world_snapshot?.active_location_id;
  const nextLoc = nextLocId
    ? (world?.locations.find((l) => l.id === nextLocId) ??
      updated.visible_locations.find((l) => l.id === nextLocId) ??
      updated.active_location)
    : updated.active_location;
  const hasStates =
    hopTurn.character_states && Object.keys(hopTurn.character_states).length > 0;
  return {
    ...updated,
    active_location: nextLoc,
    ...(hasStates ? { character_states: hopTurn.character_states } : {}),
  };
}
