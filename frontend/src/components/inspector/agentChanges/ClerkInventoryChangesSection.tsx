import React from "react";
import { ArrowRight, Package } from "lucide-react";
import type { CampaignStateBundle, PostTurnStateDelta, TurnNodeRecord } from "../../../types";
import { AgentModalCard, resolveAgentTargetDisplayName } from "./agentChangesShared";

interface ClerkInventoryChangesSectionProps {
  bundle: CampaignStateBundle;
  turn?: TurnNodeRecord | null;
  postTurn?: PostTurnStateDelta | null;
}

function normalizeNameKey(raw: string): string {
  return raw.trim().toLowerCase();
}

export function hasClerkInventoryChanges(postTurn?: PostTurnStateDelta | null): boolean {
  if (!postTurn) return false;
  const itemTransfers = postTurn.item_transfers ?? [];
  const droppedItemProps = postTurn.dropped_item_props ?? [];
  const transferredPropIds = new Set(
    itemTransfers.map((t) => t.spawned_prop_id).filter((id): id is string => Boolean(id))
  );
  const extraDroppedProps = droppedItemProps.filter((d) => !transferredPropIds.has(d.prop_id));
  const claimedProps = postTurn.claimed_props ?? [];
  return (
    itemTransfers.length > 0 ||
    extraDroppedProps.length > 0 ||
    claimedProps.length > 0 ||
    (postTurn.player_items_equipped?.length ?? 0) > 0 ||
    (postTurn.player_items_unequipped?.length ?? 0) > 0 ||
    (postTurn.player_items_obtained?.length ?? 0) > 0 ||
    (postTurn.player_items_removed?.length ?? 0) > 0 ||
    (postTurn.player_items_consumed?.length ?? 0) > 0
  );
}

export const ClerkInventoryChangesSection: React.FC<ClerkInventoryChangesSectionProps> = ({
  bundle,
  turn,
  postTurn,
}) => {
  if (!postTurn || !hasClerkInventoryChanges(postTurn)) {
    return null;
  }

  const itemTransfers = postTurn.item_transfers ?? [];
  const droppedItemProps = postTurn.dropped_item_props ?? [];
  const transferredPropIds = new Set(
    itemTransfers.map((t) => t.spawned_prop_id).filter((id): id is string => Boolean(id))
  );
  const extraDroppedProps = droppedItemProps.filter((d) => !transferredPropIds.has(d.prop_id));
  const claimedProps = postTurn.claimed_props ?? [];

  const propNameById = new Map<string, string>();
  for (const prop of bundle.active_location?.props ?? []) {
    if (prop.id && prop.name) propNameById.set(prop.id, prop.name);
  }
  for (const sp of turn?.world_snapshot?.spawned_props ?? []) {
    if (sp.id && sp.name) propNameById.set(sp.id, sp.name);
  }

  const transferredInPlayerKeys = new Set<string>(
    itemTransfers
      .filter((tr) => tr.to_holder_id === "player")
      .map((tr) => normalizeNameKey(tr.item_name))
  );
  const transferredOutPlayerKeys = new Set<string>(
    itemTransfers
      .filter((tr) => tr.from_holder_id === "player")
      .map((tr) => normalizeNameKey(tr.item_name))
  );
  const claimedPlayerKeys = new Set<string>(
    claimedProps
      .filter((cp) => cp.holder_id === "player")
      .map((cp) => normalizeNameKey(propNameById.get(cp.prop_id) ?? cp.prop_id))
  );

  const playerObtained = (postTurn.player_items_obtained ?? []).filter((name) => {
    const k = normalizeNameKey(name);
    return !transferredInPlayerKeys.has(k) && !claimedPlayerKeys.has(k);
  });
  const playerRemoved = (postTurn.player_items_removed ?? []).filter(
    (name) => !transferredOutPlayerKeys.has(normalizeNameKey(name))
  );
  const playerEquipped = postTurn.player_items_equipped ?? [];
  const playerUnequipped = postTurn.player_items_unequipped ?? [];
  const playerConsumed = postTurn.player_items_consumed ?? [];

  const playerSelfGroups: Array<{ label: string; items: string[]; accent: string }> = [
    { label: "Player Equipped", items: playerEquipped, accent: "var(--accent-cyan)" },
    { label: "Player Unequipped", items: playerUnequipped, accent: "var(--text-secondary)" },
    { label: "Player Obtained", items: playerObtained, accent: "var(--accent-emerald, #34d399)" },
    { label: "Player Consumed", items: playerConsumed, accent: "var(--accent-amber)" },
    { label: "Player Removed", items: playerRemoved, accent: "var(--rose-fg, #fda4af)" },
  ].filter((g) => g.items.length > 0);

  return (
    <AgentModalCard
      icon={<Package size={13} color="var(--accent-teal)" />}
      title="Inventory, Transfers & Room Props"
      bodyStyle={{ display: "flex", flexDirection: "column", gap: 6, fontSize: "0.78rem" }}
    >
      {itemTransfers.map((tr, idx) => (
        <div
          key={`${tr.item_id}-${tr.from_holder_id}-${tr.to_holder_id}-${idx}`}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            padding: "6px 9px",
            borderRadius: 6,
            background: "var(--bg-card)",
            border: "1px solid var(--border-subtle)",
            flexWrap: "wrap",
          }}
        >
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <span style={{ color: "var(--text-secondary)" }}>{tr.from_holder_name}</span>
            <ArrowRight size={12} color="var(--accent-teal)" />
            <span style={{ color: "var(--text-secondary)" }}>
              {tr.to_holder_name}
              {tr.to_holder_id === "location" ? " (dropped)" : ""}
            </span>
          </span>
          <strong style={{ color: "var(--text-primary)" }}>{tr.item_name}</strong>
        </div>
      ))}
      {claimedProps.map((cp, idx) => {
        const propName = propNameById.get(cp.prop_id) ?? cp.prop_id;
        const holderLabel = resolveAgentTargetDisplayName(cp.holder_id, bundle, turn);
        return (
          <div
            key={`${cp.prop_id}-${cp.holder_id}-${idx}`}
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 8,
              padding: "6px 9px",
              borderRadius: 6,
              background: "var(--bg-card)",
              border: "1px solid var(--border-subtle)",
              flexWrap: "wrap",
            }}
          >
            <span style={{ color: "var(--text-secondary)" }}>
              Room Prop Claimed by {holderLabel}
            </span>
            <strong style={{ color: "var(--text-primary)" }}>{propName}</strong>
          </div>
        );
      })}
      {extraDroppedProps.map((dp) => (
        <div
          key={dp.prop_id}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            padding: "6px 9px",
            borderRadius: 6,
            background: "var(--bg-card)",
            border: "1px solid var(--border-subtle)",
          }}
        >
          <span style={{ color: "var(--text-secondary)" }}>
            Dropped by {dp.from_character_name} in {dp.location_name}
          </span>
          <strong style={{ color: "var(--text-primary)" }}>{dp.item_name}</strong>
        </div>
      ))}
      {playerSelfGroups.map((grp) => (
        <div
          key={grp.label}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            padding: "6px 9px",
            borderRadius: 6,
            background: "var(--bg-card)",
            border: "1px solid var(--border-subtle)",
            flexWrap: "wrap",
          }}
        >
          <span style={{ color: grp.accent, fontWeight: 500 }}>{grp.label}</span>
          <strong style={{ color: "var(--text-primary)" }}>{grp.items.join(", ")}</strong>
        </div>
      ))}
    </AgentModalCard>
  );
};
