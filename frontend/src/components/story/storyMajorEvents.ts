import type { CampaignStateBundle, LoreNode, MajorEventRecord } from "../../types";
import { getActiveBranchTreeNodes } from "../../utils/turnTree";
import { extractLoreDisplayDateLabel } from "../world/codexHelpers";

export interface StoryMajorEventItem {
  key: string;
  turnId: string;
  turnDepthIndex: number;
  isPriorHistory: boolean;
  hasTurnMajorEventRecord: boolean;
  scope: "world" | "location";
  eventTimestamp: string | null;
  dateLabel: string;
  title: string;
  summary: string;
  keywords: string[];
  loreNodeId: string | null;
  locationId: string | null;
  locationName: string | null;
  previousDescription: string | null;
  updatedDescription: string | null;
  currentLocationTags: string[];
  tagsAdded: string[];
  tagsRemoved: string[];
}

export interface GroupedStoryMajorEvents {
  priorHistory: StoryMajorEventItem[];
  thisCampaign: StoryMajorEventItem[];
}

function parseSortableTimestampMs(ts?: string | null): number | null {
  const cleaned = (ts ?? "").trim();
  if (!cleaned) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:[T\s]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?$/.exec(
    cleaned
  );
  if (!match) return null;
  const [, y, m, d, hh = "0", mm = "0", ss = "0"] = match;
  const parsed = Date.UTC(
    Number(y),
    Number(m) - 1,
    Number(d),
    Number(hh),
    Number(mm),
    Number(ss)
  );
  return Number.isNaN(parsed) ? null : parsed;
}

function comparePriorHistoryItems(a: StoryMajorEventItem, b: StoryMajorEventItem): number {
  const aTs = (a.eventTimestamp ?? "").trim();
  const bTs = (b.eventTimestamp ?? "").trim();
  if (!aTs && bTs) return -1;
  if (aTs && !bTs) return 1;
  if (aTs && bTs) {
    const aMs = parseSortableTimestampMs(aTs);
    const bMs = parseSortableTimestampMs(bTs);
    if (aMs !== null && bMs !== null && aMs !== bMs) {
      return aMs - bMs;
    }
    const tsCmp = aTs.localeCompare(bTs, undefined, { sensitivity: "base" });
    if (tsCmp !== 0) return tsCmp;
  }
  const titleCmp = a.title.localeCompare(b.title, undefined, { sensitivity: "base" });
  if (titleCmp !== 0) return titleCmp;
  return a.key.localeCompare(b.key);
}

function indexMajorLoreNodes(nodes: readonly LoreNode[]) {
  const byId = new Map<string, LoreNode>();
  const byOrigin = new Map<string, LoreNode>();
  const byTurn = new Map<string, LoreNode>();
  for (const ln of nodes) {
    if (!ln.is_major_event) continue;
    byId.set(ln.id, ln);
    if (ln.origin_lore_id) byOrigin.set(ln.origin_lore_id, ln);
    if (ln.created_at_turn_id) byTurn.set(ln.created_at_turn_id, ln);
  }
  return { byId, byOrigin, byTurn };
}

export function buildStoryMajorEvents(
  bundle: CampaignStateBundle
): StoryMajorEventItem[] {
  const activeBranchNodes = getActiveBranchTreeNodes(bundle);
  const turnById = new Map(activeBranchNodes.map((t) => [t.id, t]));
  const majorEventEntries: Array<{
    turnId: string;
    depthIndex: number;
    me: MajorEventRecord;
  }> = Array.isArray(bundle.active_branch_major_events)
    ? bundle.active_branch_major_events
        .filter((entry) => entry.major_event && !entry.major_event.deleted)
        .map((entry) => ({
          turnId: entry.turn_id,
          depthIndex: entry.depth_index,
          me: entry.major_event,
        }))
    : (bundle.active_branch_turns ?? [])
        .filter((t) => t.post_turn?.major_event && !t.post_turn.major_event.deleted)
        .map((t) => ({
          turnId: t.id,
          depthIndex: t.depth_index,
          me: t.post_turn!.major_event!,
        }));
  const locById = new Map(
    (bundle.visible_locations ?? []).map((loc) => [loc.id, loc])
  );
  if (bundle.active_location?.id && !locById.has(bundle.active_location.id)) {
    locById.set(bundle.active_location.id, bundle.active_location);
  }

  const activeWorldLore = bundle.world_lore_nodes ?? [];
  const hasWorldLoreList = Array.isArray(bundle.world_lore_nodes);
  const worldIdx = indexMajorLoreNodes(activeWorldLore);

  const visibleLocLoreNodes: Array<{ lore: LoreNode; locId: string; locName: string }> = [];
  for (const loc of locById.values()) {
    for (const ln of loc.lore_nodes ?? []) {
      if (ln.is_major_event) {
        visibleLocLoreNodes.push({ lore: ln, locId: loc.id, locName: loc.name });
      }
    }
  }
  const locIdx = indexMajorLoreNodes(visibleLocLoreNodes.map((entry) => entry.lore));

  const items: StoryMajorEventItem[] = [];
  const consumedLoreIds = new Set<string>();

  for (const { turnId, depthIndex, me } of majorEventEntries) {
    if (me.deleted) continue;

    if (me.scope === "world") {
      const liveLore =
        (me.lore_node_id
          ? worldIdx.byId.get(me.lore_node_id) ??
            worldIdx.byOrigin.get(me.lore_node_id)
          : undefined) ?? worldIdx.byTurn.get(turnId);

      if (hasWorldLoreList && me.lore_node_id && !liveLore) {
        continue;
      }
      if (liveLore) {
        consumedLoreIds.add(liveLore.id);
      }

      const loc = me.location_id ? locById.get(me.location_id) : undefined;
      const effTs = liveLore?.event_timestamp ?? (me.date_label || null);
      items.push({
        key: `me:${turnId}`,
        turnId,
        turnDepthIndex: depthIndex,
        isPriorHistory: false,
        hasTurnMajorEventRecord: true,
        scope: "world",
        eventTimestamp: effTs,
        dateLabel: extractLoreDisplayDateLabel(effTs) || me.date_label || "",
        title: liveLore?.title ?? me.title,
        summary: liveLore?.content ?? me.summary,
        keywords: liveLore?.entity_tags ?? me.keywords ?? [],
        loreNodeId: liveLore?.id ?? me.lore_node_id ?? null,
        locationId: me.location_id ?? null,
        locationName: loc?.name ?? me.location_name ?? null,
        previousDescription: null,
        updatedDescription: null,
        currentLocationTags: [],
        tagsAdded: [],
        tagsRemoved: [],
      });
    } else {
      const loc = me.location_id ? locById.get(me.location_id) : undefined;
      const liveLocLore =
        (me.lore_node_id
          ? locIdx.byId.get(me.lore_node_id) ??
            locIdx.byOrigin.get(me.lore_node_id)
          : undefined) ?? locIdx.byTurn.get(turnId);

      if (loc && Array.isArray(loc.lore_nodes) && me.lore_node_id && !liveLocLore) {
        continue;
      }
      if (liveLocLore) {
        consumedLoreIds.add(liveLocLore.id);
      }
      const effTs = liveLocLore?.event_timestamp ?? (me.date_label || null);
      items.push({
        key: `me:${turnId}`,
        turnId,
        turnDepthIndex: depthIndex,
        isPriorHistory: false,
        hasTurnMajorEventRecord: true,
        scope: "location",
        eventTimestamp: effTs,
        dateLabel: extractLoreDisplayDateLabel(effTs) || me.date_label || "",
        title: liveLocLore?.title ?? me.title,
        summary: liveLocLore?.content ?? me.summary,
        keywords: liveLocLore?.entity_tags ?? me.keywords ?? [],
        loreNodeId: liveLocLore?.id ?? me.lore_node_id ?? null,
        locationId: me.location_id ?? null,
        locationName: loc?.name ?? me.location_name ?? null,
        previousDescription: me.previous_description ?? null,
        updatedDescription: me.updated_description ?? loc?.description ?? null,
        currentLocationTags: loc?.environmental_tags ?? [],
        tagsAdded: me.tags_added ?? [],
        tagsRemoved: me.tags_removed ?? [],
      });
    }
  }

  for (const ln of activeWorldLore) {
    if (!ln.is_major_event || consumedLoreIds.has(ln.id)) continue;
    const turn = ln.created_at_turn_id ? turnById.get(ln.created_at_turn_id) : undefined;
    const effTs = ln.event_timestamp ?? null;
    items.push({
      key: `lore:${ln.id}`,
      turnId: turn?.id ?? ln.created_at_turn_id ?? "",
      turnDepthIndex: turn?.depth_index ?? 0,
      isPriorHistory: !turn && !ln.created_at_turn_id,
      hasTurnMajorEventRecord: false,
      scope: "world",
      eventTimestamp: effTs,
      dateLabel: extractLoreDisplayDateLabel(effTs),
      title: ln.title,
      summary: ln.content,
      keywords: ln.entity_tags ?? [],
      loreNodeId: ln.id,
      locationId: null,
      locationName: null,
      previousDescription: null,
      updatedDescription: null,
      currentLocationTags: [],
      tagsAdded: [],
      tagsRemoved: [],
    });
  }

  for (const { lore: ln, locId, locName } of visibleLocLoreNodes) {
    if (!ln.is_major_event || consumedLoreIds.has(ln.id)) continue;
    const turn = ln.created_at_turn_id ? turnById.get(ln.created_at_turn_id) : undefined;
    const loc = locById.get(locId);
    const effTs = ln.event_timestamp ?? null;
    items.push({
      key: `lore:${ln.id}`,
      turnId: turn?.id ?? ln.created_at_turn_id ?? "",
      turnDepthIndex: turn?.depth_index ?? 0,
      isPriorHistory: !turn && !ln.created_at_turn_id,
      hasTurnMajorEventRecord: false,
      scope: "location",
      eventTimestamp: effTs,
      dateLabel: extractLoreDisplayDateLabel(effTs),
      title: ln.title,
      summary: ln.content,
      keywords: ln.entity_tags ?? [],
      loreNodeId: ln.id,
      locationId: locId,
      locationName: locName,
      previousDescription: null,
      updatedDescription: null,
      currentLocationTags: loc?.environmental_tags ?? [],
      tagsAdded: [],
      tagsRemoved: [],
    });
  }

  const grouped = groupStoryMajorEvents(items);
  return [...grouped.priorHistory, ...grouped.thisCampaign];
}

export function groupStoryMajorEvents(
  items: readonly StoryMajorEventItem[]
): GroupedStoryMajorEvents {
  const priorHistory: StoryMajorEventItem[] = [];
  const thisCampaign: StoryMajorEventItem[] = [];
  for (const item of items) {
    if (item.isPriorHistory || !item.turnId) {
      priorHistory.push(item);
    } else {
      thisCampaign.push(item);
    }
  }
  priorHistory.sort(comparePriorHistoryItems);
  thisCampaign.sort((a, b) => {
    if (a.turnDepthIndex !== b.turnDepthIndex) {
      return a.turnDepthIndex - b.turnDepthIndex;
    }
    return a.key.localeCompare(b.key);
  });
  return { priorHistory, thisCampaign };
}
