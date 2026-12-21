import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  TurnNodeRecord,
  TurnTreeNodeSummary,
} from "../types";

export type TurnTreeNodeLike = TurnTreeNodeSummary | TurnNodeRecord;

export function isTurnTreeNodeSummary(
  node: TurnTreeNodeLike,
): node is TurnTreeNodeSummary {
  return "swipe_group_key" in node;
}

function fnv1a32Utf8(text: string): number {
  let h = 0x811c9dc5;
  if (typeof TextEncoder !== "undefined") {
    const bytes = new TextEncoder().encode(text);
    for (let i = 0; i < bytes.length; i += 1) {
      h ^= bytes[i];
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return h;
  }
  for (let i = 0; i < text.length; i += 1) {
    h ^= text.charCodeAt(i) & 0xff;
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h;
}

function truncatePreview(text: string, maxLen: number): string {
  const clean = (text || "").replace(/\s+/g, " ").trim();
  if (clean.length <= maxLen) return clean;
  return `${clean.slice(0, Math.max(1, maxLen - 1)).trimEnd()}…`;
}

export function computeSwipeGroupKey(
  parentTurnId: string | null | undefined,
  userMessage: string,
): string {
  const msg = userMessage || "";
  const hex = fnv1a32Utf8(msg).toString(16).padStart(8, "0");
  return `${parentTurnId ?? "ROOT"}::${msg.length}:${hex}`;
}

export function getSwipeGroupKey(node: TurnTreeNodeLike): string {
  if (isTurnTreeNodeSummary(node)) return node.swipe_group_key;
  return computeSwipeGroupKey(node.parent_turn_id, node.user_message);
}

export function getTurnUserPreview(node: TurnTreeNodeLike): string {
  if (isTurnTreeNodeSummary(node)) return node.user_message_preview;
  return node.user_message || "";
}

export function getTurnProsePreview(node: TurnTreeNodeLike): string {
  if (isTurnTreeNodeSummary(node)) return node.raw_prose_preview;
  return node.raw_prose || "";
}

export function getTurnWorldTimestamp(node: TurnTreeNodeLike): string {
  if (isTurnTreeNodeSummary(node)) return node.world_timestamp;
  return node.world_snapshot?.world_timestamp ?? "";
}

export function getTurnActiveLocationId(node: TurnTreeNodeLike): string {
  if (isTurnTreeNodeSummary(node)) return node.active_location_id;
  return node.world_snapshot?.active_location_id ?? "";
}

export function getTurnFirstVisitLocationTitle(
  node: TurnTreeNodeLike,
): string | null {
  if (isTurnTreeNodeSummary(node)) {
    return node.first_visit_location_title ?? null;
  }
  const cards = node.post_turn?.first_visit_cards;
  if (cards && cards.length > 0) {
    const locCard =
      cards.find((c) => c.entity_type === "location") ?? cards[cards.length - 1];
    if (locCard?.title) return locCard.title;
  }
  return null;
}

export function getTurnNotableSummary(node: TurnTreeNodeLike): string {
  if (isTurnTreeNodeSummary(node)) {
    return (node.notable_event_summary ?? "").trim();
  }
  return (node.post_turn?.notable_event_summary ?? "").trim();
}

export function getTurnTreeNodes(
  bundle: CampaignStateBundle | null | undefined,
): TurnTreeNodeLike[] {
  if (!bundle) return [];
  if (bundle.turn_tree && bundle.turn_tree.length > 0) {
    return bundle.turn_tree;
  }
  if (bundle.all_turn_nodes && bundle.all_turn_nodes.length > 0) {
    return bundle.all_turn_nodes;
  }
  return bundle.active_branch_turns ?? [];
}

export function getActiveBranchTreeNodes(
  bundle: CampaignStateBundle | null | undefined,
): TurnTreeNodeLike[] {
  if (!bundle) return [];
  if (bundle.turn_tree && bundle.turn_tree.length > 0) {
    return bundle.turn_tree.filter((n) => n.is_on_active_branch);
  }
  return bundle.active_branch_turns ?? [];
}

export function getActiveBranchTurnsCount(
  bundle: CampaignStateBundle | null | undefined,
): number {
  return getActiveBranchTreeNodes(bundle).length;
}

export function turnRecordToTreeSummary(
  turn: TurnNodeRecord,
  isOnActiveBranch: boolean,
): TurnTreeNodeSummary {
  const me = turn.post_turn?.major_event;
  return {
    id: turn.id,
    parent_turn_id: turn.parent_turn_id ?? null,
    depth_index: turn.depth_index,
    actor_id: turn.actor_id,
    pov_actor_id: turn.pov_actor_id ?? null,
    created_at: turn.created_at,
    is_bookmarked: Boolean(turn.is_bookmarked),
    user_note: turn.user_note ?? null,
    user_message_preview: truncatePreview(turn.user_message, 200),
    raw_prose_preview: truncatePreview(turn.raw_prose, 220),
    swipe_group_key: computeSwipeGroupKey(turn.parent_turn_id, turn.user_message),
    active_location_id: turn.world_snapshot?.active_location_id ?? "",
    first_visit_location_title: getTurnFirstVisitLocationTitle(turn),
    world_timestamp: turn.world_snapshot?.world_timestamp ?? "",
    notable_event_summary: getTurnNotableSummary(turn) || null,
    has_major_event: Boolean(me && !me.deleted),
    is_on_active_branch: isOnActiveBranch,
  };
}

/** Find the closed chapter containing `turnId` using lightweight tree nodes. */
export function findChapterForTurnIdInTree(
  turns: readonly TurnTreeNodeLike[],
  chapters: readonly CampaignChapterRecord[] | undefined | null,
  turnId: string | null | undefined,
): CampaignChapterRecord | null {
  if (!turnId || !turns.length || !chapters?.length) return null;
  const idxById = new Map<string, number>();
  turns.forEach((t, idx) => idxById.set(t.id, idx));
  const targetIdx = idxById.get(turnId);
  if (targetIdx === undefined) return null;

  for (const ch of chapters) {
    const startIdx = idxById.get(ch.start_turn_id);
    const endIdx = idxById.get(ch.end_turn_id);
    if (
      startIdx !== undefined &&
      endIdx !== undefined &&
      targetIdx >= startIdx &&
      targetIdx <= endIdx
    ) {
      return ch;
    }
  }
  return null;
}

/**
 * Count distinct timeline leaves reachable from `turnId`.
 * Returns `>= 2` when `turnId` is an ancestor shared by multiple sibling/descendant branches.
 */
export function countTurnDescendantBranches(
  nodes: readonly TurnTreeNodeLike[],
  turnId: string | null | undefined,
): number {
  if (!turnId || nodes.length === 0) return 1;
  const childrenByParent = new Map<string, string[]>();
  for (const node of nodes) {
    if (!node.parent_turn_id) continue;
    const list = childrenByParent.get(node.parent_turn_id);
    if (list) {
      list.push(node.id);
    } else {
      childrenByParent.set(node.parent_turn_id, [node.id]);
    }
  }
  let leafCount = 0;
  const stack: string[] = [turnId];
  const visited = new Set<string>();
  while (stack.length > 0) {
    const cur = stack.pop()!;
    if (visited.has(cur)) continue;
    visited.add(cur);
    const children = childrenByParent.get(cur);
    if (!children || children.length === 0) {
      leafCount += 1;
    } else {
      for (const childId of children) stack.push(childId);
    }
  }
  return Math.max(1, leafCount);
}
