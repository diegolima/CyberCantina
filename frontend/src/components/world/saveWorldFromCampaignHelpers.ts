import type {
  CampaignSaveWorldDelta,
  CampaignSaveWorldDisabledReason,
  CampaignSaveWorldMode,
  CampaignSaveWorldPreviewResponse,
} from "../../types";

export interface DeltaPillItem {
  label: string;
  tone: "emerald" | "amber" | "rose";
}

export function formatSaveWorldDisabledReason(
  reason: CampaignSaveWorldDisabledReason | null | undefined
): string {
  switch (reason) {
    case "seeded_world":
      return "Built-in worlds always save as a new user-owned copy so showcase updates stay clean.";
    case "frozen_cow":
      return "This campaign is pinned to an older world snapshot (the library world was updated separately or in a previous save). Save as a new copy instead.";
    case "not_owner":
      return "You can only update worlds you own; save as a new copy instead.";
    default:
      return "Update existing world is unavailable for this campaign; save as a new copy instead.";
  }
}

export function buildSaveWorldDeltaPills(
  delta: CampaignSaveWorldDelta
): DeltaPillItem[] {
  const pills: DeltaPillItem[] = [];
  if (delta.locations_added > 0) {
    pills.push({
      label: `+${delta.locations_added} location${delta.locations_added === 1 ? "" : "s"}`,
      tone: "emerald",
    });
  }
  if (delta.locations_removed > 0) {
    pills.push({
      label: `-${delta.locations_removed} location${delta.locations_removed === 1 ? "" : "s"}`,
      tone: "rose",
    });
  }
  if (delta.containers_added > 0) {
    pills.push({
      label: `+${delta.containers_added} container${delta.containers_added === 1 ? "" : "s"}`,
      tone: "emerald",
    });
  }
  if (delta.edges_added > 0) {
    pills.push({
      label: `+${delta.edges_added} passage${delta.edges_added === 1 ? "" : "s"}`,
      tone: "emerald",
    });
  }
  if (delta.edges_removed > 0) {
    pills.push({
      label: `-${delta.edges_removed} passage${delta.edges_removed === 1 ? "" : "s"}`,
      tone: "rose",
    });
  }
  if (delta.lore_added > 0) {
    pills.push({
      label: `+${delta.lore_added} lore`,
      tone: "emerald",
    });
  }
  if (delta.lore_removed > 0) {
    pills.push({
      label: `-${delta.lore_removed} lore`,
      tone: "rose",
    });
  }
  if (delta.props_added_or_edited > 0) {
    pills.push({
      label: `~${delta.props_added_or_edited} prop${delta.props_added_or_edited === 1 ? "" : "s"}`,
      tone: "amber",
    });
  }
  return pills;
}

export function buildSaveWorldBranchLockPill(
  preview: CampaignSaveWorldPreviewResponse | null | undefined
): DeltaPillItem | null {
  const count = preview?.branch_lock_override_count ?? 0;
  if (count <= 0) return null;
  return {
    label: `~${count} branch lock override${count === 1 ? "" : "s"}`,
    tone: "amber",
  };
}

export function resolveDefaultNameForSaveMode(
  preview: CampaignSaveWorldPreviewResponse,
  mode: CampaignSaveWorldMode
): string {
  return mode === "update_existing"
    ? preview.source_world_name
    : preview.suggested_copy_name;
}

export function resolveExcludedFutureHistoryCount(
  preview: CampaignSaveWorldPreviewResponse | null,
  includeMajorEvents: boolean,
  useCurrentClock: boolean
): number {
  const counts = preview?.future_history_excluded_counts;
  if (!counts) return 0;
  if (includeMajorEvents) {
    return useCurrentClock
      ? counts.current_clock_with_major
      : counts.base_clock_with_major;
  }
  return useCurrentClock
    ? counts.current_clock_without_major
    : counts.base_clock_without_major;
}

export function resolveUseCurrentClockOnMajorEventsToggle(
  checked: boolean,
  currentUseCurrentClock: boolean
): boolean {
  return checked ? true : currentUseCurrentClock;
}
