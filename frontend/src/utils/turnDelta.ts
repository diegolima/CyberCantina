import type { CampaignStateBundle, CampaignTurnDelta, TurnNodeRecord } from "../types";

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
  const nextAll = prev.all_turn_nodes.some((t) => t.id === finalTurn.id)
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
    if (parentIdx !== -1) {
      nextBranch = [
        ...prev.active_branch_turns.slice(0, parentIdx + 1),
        finalTurn,
      ];
    } else {
      nextBranch = buildBranchChain(nextAll, finalTurn);
    }
  }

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
    prose_variety_summary:
      delta.prose_variety_summary ?? prev.prose_variety_summary,
  };
}
