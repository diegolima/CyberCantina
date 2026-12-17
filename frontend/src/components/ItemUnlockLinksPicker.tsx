import React, { useMemo, useState } from "react";
import { ArrowLeftRight, ArrowRight, KeyRound, MapPin, Plus, X } from "lucide-react";
import type { LocationContainer, LocationEdge, LocationNode, MovementLinkOverride } from "../types";
import { MapPassagePickerModal } from "./map/MapPassagePickerModal";
import {
  filterEligiblePassages,
  filterVisiblePassageTopology,
  flipOverrideDirectionAt,
  formatEdgeEndpointLabel,
  groupCandidateEdgesByContainer,
  isEdgeCoveredByOverrides,
  isEdgeEffectivelyBlocked,
  isOverrideVisibleInTopology,
} from "./map/passagePickerHelpers";

export interface ItemUnlockLinksPickerProps {
  value: MovementLinkOverride[];
  onChange: (next: MovementLinkOverride[]) => void;
  edges: LocationEdge[];
  locations: LocationNode[];
  containers?: readonly LocationContainer[];
  unlockLore?: boolean;
  revealedEdgeIds?: string[];
  visitedLocationIds?: readonly string[];
  playerLocationId?: string | null;
  allowedLocationIds?: Set<string>;
  disabled?: boolean;
  title?: string;
  emptyLabel?: string;
  compact?: boolean;
  onlyBlockedOptions?: boolean;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
}

export const ItemUnlockLinksPicker: React.FC<ItemUnlockLinksPickerProps> = ({
  value,
  onChange,
  edges,
  locations,
  containers = [],
  unlockLore = true,
  revealedEdgeIds = [],
  visitedLocationIds = [],
  playerLocationId = null,
  allowedLocationIds,
  disabled = false,
  title = "Unlocks Passages",
  emptyLabel = "None",
  compact = false,
  onlyBlockedOptions = false,
  edgeBlockOverrides,
}) => {
  const [selectedEdgeId, setSelectedEdgeId] = useState("");
  const [showOpenEdges, setShowOpenEdges] = useState(false);
  const [isMapPickerOpen, setIsMapPickerOpen] = useState(false);

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const loc of locations) {
      map[loc.id] = loc.name;
    }
    return map;
  }, [locations]);

  const {
    visibleEdgeSet,
    effectiveAllowedLocationIds,
    revealedIds,
    revealedPairs,
  } = useMemo(() => {
    const res = filterVisiblePassageTopology({
      locations,
      containers,
      edges,
      unlockLore,
      revealedEdgeIds,
      visitedLocationIds,
      playerLocationId,
      allowedLocationIds,
    });
    return {
      visibleEdgeSet: res.filteredEdges,
      effectiveAllowedLocationIds: unlockLore
        ? undefined
        : new Set(res.filteredLocations.map((l) => l.id)),
      revealedIds: res.revealedIds,
      revealedPairs: res.revealedPairs,
    };
  }, [
    locations,
    containers,
    edges,
    unlockLore,
    revealedEdgeIds,
    visitedLocationIds,
    playerLocationId,
    allowedLocationIds,
  ]);

  const hasReciprocalPair = (fromId: string, toId: string): boolean =>
    edges.some((e) => e.from_location_id === toId && e.to_location_id === fromId);

  const visibleValue = useMemo(
    () =>
      value.filter((ov) =>
        isOverrideVisibleInTopology(
          ov,
          edges,
          unlockLore,
          revealedIds,
          revealedPairs,
          effectiveAllowedLocationIds
        )
      ),
    [value, edges, unlockLore, revealedIds, revealedPairs, effectiveAllowedLocationIds]
  );

  const hiddenSecretOverrides = useMemo(
    () =>
      unlockLore
        ? []
        : value.filter(
            (ov) =>
              !isOverrideVisibleInTopology(
                ov,
                edges,
                unlockLore,
                revealedIds,
                revealedPairs,
                effectiveAllowedLocationIds
              )
          ),
    [value, edges, unlockLore, revealedIds, revealedPairs, effectiveAllowedLocationIds]
  );

  const { candidateEdges, blockedCandidateCount, openCandidateCount } = useMemo(() => {
    const uncovered = visibleEdgeSet.filter((e) => !isEdgeCoveredByOverrides(e, value));
    let blockedCount = 0;
    for (const e of uncovered) {
      if (isEdgeEffectivelyBlocked(e, edgeBlockOverrides)) blockedCount += 1;
    }
    const list = filterEligiblePassages({
      edges: uncovered,
      onlyBlockedOptions,
      showOpenEdges,
      edgeBlockOverrides,
    });
    return {
      candidateEdges: list,
      blockedCandidateCount: blockedCount,
      openCandidateCount: uncovered.length - blockedCount,
    };
  }, [visibleEdgeSet, value, onlyBlockedOptions, edgeBlockOverrides, showOpenEdges]);

  const groupedCandidates = useMemo(
    () => groupCandidateEdgesByContainer(candidateEdges, locations, containers),
    [candidateEdges, locations, containers]
  );

  const effectiveSelectedEdgeId = useMemo(() => {
    if (selectedEdgeId && candidateEdges.some((e) => e.id === selectedEdgeId)) {
      return selectedEdgeId;
    }
    return candidateEdges[0]?.id ?? "";
  }, [selectedEdgeId, candidateEdges]);

  const commitVisible = (nextVisible: MovementLinkOverride[]) => {
    onChange([...nextVisible, ...hiddenSecretOverrides]);
  };

  const handleAddSelected = () => {
    const target = candidateEdges.find((e) => e.id === effectiveSelectedEdgeId);
    if (!target || disabled) return;
    const bidi = hasReciprocalPair(target.from_location_id, target.to_location_id);
    commitVisible([
      ...visibleValue,
      {
        from_location_id: target.from_location_id,
        to_location_id: target.to_location_id,
        bidirectional: bidi,
      },
    ]);
    setSelectedEdgeId("");
  };

  const canOpenMapPicker = !disabled && visibleEdgeSet.length > 0;

  return (
    <div className={`item-unlock-links-picker${compact ? " compact" : ""}`}>
      <div className="item-unlock-links-header">
        <span className="item-unlock-links-title">
          <KeyRound size={12} />
          <span>{title}</span>
        </span>
        {!onlyBlockedOptions && !disabled && blockedCandidateCount > 0 && openCandidateCount > 0 && (
          <button
            type="button"
            className="item-unlock-links-toggle-btn"
            onClick={() => setShowOpenEdges((v) => !v)}
          >
            {showOpenEdges ? "Blocked first" : `+ ${openCandidateCount} open`}
          </button>
        )}
      </div>

      {visibleValue.length > 0 ? (
        <div className="item-unlock-links-chips">
          {visibleValue.map((ov, idx) => {
            const fromName = locNameById[ov.from_location_id] ?? ov.from_location_id;
            const toName = locNameById[ov.to_location_id] ?? ov.to_location_id;
            const isBidi = ov.bidirectional !== false;
            return (
              <span
                key={`${ov.from_location_id}-${ov.to_location_id}-${idx}`}
                className="item-unlock-link-chip"
              >
                <span className="item-unlock-link-label">
                  {fromName} {isBidi ? "↔" : "→"} {toName}
                </span>
                <button
                  type="button"
                  className="item-unlock-link-dir-btn"
                  title={isBidi ? "Bidirectional (click for one-way →)" : "One-way → (click for bidirectional ↔)"}
                  disabled={disabled}
                  onClick={() => {
                    if (!disabled) commitVisible(flipOverrideDirectionAt(visibleValue, idx));
                  }}
                >
                  {isBidi ? <ArrowLeftRight size={11} /> : <ArrowRight size={11} />}
                </button>
                <button
                  type="button"
                  className="item-unlock-link-remove-btn"
                  title="Remove passage key binding"
                  disabled={disabled}
                  onClick={() => {
                    if (!disabled) commitVisible(visibleValue.filter((_, i) => i !== idx));
                  }}
                >
                  <X size={11} />
                </button>
              </span>
            );
          })}
        </div>
      ) : (
        <div className="item-unlock-links-empty">{emptyLabel}</div>
      )}

      {(candidateEdges.length > 0 || canOpenMapPicker) && !disabled && (
        <div className="item-unlock-links-add-row">
          {candidateEdges.length > 0 && (
            <>
              <select
                className="field-select item-unlock-links-select"
                value={effectiveSelectedEdgeId}
                onChange={(e) => setSelectedEdgeId(e.target.value)}
                aria-label={title}
              >
                {groupedCandidates.map((grp) =>
                  grp.groupLabel ? (
                    <optgroup key={grp.groupLabel} label={grp.groupLabel}>
                      {grp.edges.map((edge) => (
                        <option key={edge.id} value={edge.id}>
                          {formatEdgeEndpointLabel(edge, locNameById, edgeBlockOverrides)}
                        </option>
                      ))}
                    </optgroup>
                  ) : (
                    grp.edges.map((edge) => (
                      <option key={edge.id} value={edge.id}>
                        {formatEdgeEndpointLabel(edge, locNameById, edgeBlockOverrides)}
                      </option>
                    ))
                  )
                )}
              </select>
              <button
                type="button"
                className="btn btn-sm item-unlock-links-add-btn"
                onClick={handleAddSelected}
                disabled={!effectiveSelectedEdgeId}
              >
                <Plus size={12} />
                <span>Bind</span>
              </button>
            </>
          )}
          {canOpenMapPicker && (
            <button
              type="button"
              className="btn btn-sm item-unlock-links-map-btn"
              onClick={() => setIsMapPickerOpen(true)}
              title="Open visual map to bind or unbind passages"
            >
              <MapPin size={12} />
              <span>Pick on Map</span>
            </button>
          )}
        </div>
      )}

      {canOpenMapPicker && isMapPickerOpen && (
        <MapPassagePickerModal
          isOpen={isMapPickerOpen}
          title={title}
          value={value}
          edges={edges}
          locations={locations}
          containers={[...containers]}
          unlockLore={unlockLore}
          revealedEdgeIds={revealedEdgeIds}
          visitedLocationIds={[...visitedLocationIds]}
          playerLocationId={playerLocationId}
          allowedLocationIds={allowedLocationIds}
          onlyBlockedOptions={onlyBlockedOptions}
          edgeBlockOverrides={edgeBlockOverrides}
          onConfirm={(next) => {
            onChange(next);
            setIsMapPickerOpen(false);
          }}
          onCancel={() => setIsMapPickerOpen(false)}
        />
      )}
    </div>
  );
};
