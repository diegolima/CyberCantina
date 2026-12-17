import React from "react";
import { ShieldCheck } from "lucide-react";
import type { LocationContainer, LocationEdge, LocationNode, MovementLinkOverride } from "../types";
import { ItemUnlockLinksPicker } from "./ItemUnlockLinksPicker";

export interface PlayerAccessOverridesPanelProps {
  value: MovementLinkOverride[];
  edges: LocationEdge[];
  locations: LocationNode[];
  containers?: readonly LocationContainer[];
  unlockLore: boolean;
  revealedEdgeIds?: string[];
  visitedLocationIds?: readonly string[];
  playerLocationId?: string | null;
  allowedLocationIds?: Set<string>;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  disabled?: boolean;
  saving?: boolean;
  error?: string | null;
  onSave: (next: MovementLinkOverride[]) => Promise<unknown> | void;
}

export const PlayerAccessOverridesPanel: React.FC<PlayerAccessOverridesPanelProps> = ({
  value,
  edges,
  locations,
  containers = [],
  unlockLore,
  revealedEdgeIds = [],
  visitedLocationIds = [],
  playerLocationId = null,
  allowedLocationIds,
  edgeBlockOverrides,
  disabled = false,
  saving = false,
  error = null,
  onSave,
}) => {
  return (
    <div className="player-access-overrides-panel">
      <div className="player-access-overrides-head">
        <span className="player-access-overrides-title">
          <ShieldCheck size={13} />
          <span>Standing Passage Clearances</span>
        </span>
        {!unlockLore && (
          <span className="player-access-gm-hint">GM Mode required to edit</span>
        )}
      </div>
      <p className="player-access-overrides-desc">
        Branch-scoped standing permissions allowing the player to cross blocked passages without carrying a key item.
      </p>
      <ItemUnlockLinksPicker
        value={value}
        onChange={(next) => void onSave(next)}
        edges={edges}
        locations={locations}
        containers={containers}
        unlockLore={unlockLore}
        revealedEdgeIds={revealedEdgeIds}
        visitedLocationIds={visitedLocationIds}
        playerLocationId={playerLocationId}
        allowedLocationIds={allowedLocationIds}
        disabled={disabled || !unlockLore || saving}
        title="Cleared Passages"
        emptyLabel="No standing clearances granted."
        onlyBlockedOptions={false}
        edgeBlockOverrides={edgeBlockOverrides}
        compact
      />
      {error && <div className="form-error">{error}</div>}
    </div>
  );
};
