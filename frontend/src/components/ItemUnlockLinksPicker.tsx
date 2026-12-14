import React, { useMemo, useState } from "react";
import { ArrowLeftRight, ArrowRight, KeyRound, Plus, X } from "lucide-react";
import type { LocationEdge, LocationNode, MovementLinkOverride } from "../types";
import { buildRevealedEdgeSetAndPairs, isMovementEdgeRevealed } from "../utils/movementHelpers";
import { resolveEffectiveEdgeBlocked } from "../utils/spatialAccessHelpers";

export interface ItemUnlockLinksPickerProps {
  value: MovementLinkOverride[];
  onChange: (next: MovementLinkOverride[]) => void;
  edges: LocationEdge[];
  locations: LocationNode[];
  unlockLore?: boolean;
  revealedEdgeIds?: string[];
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
  unlockLore = true,
  revealedEdgeIds = [],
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

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const loc of locations) {
      map[loc.id] = loc.name;
    }
    return map;
  }, [locations]);

  const { visibleEdgeSet, revealedIds, revealedPairs } = useMemo(() => {
    const { revealedIds: rIds, revealedPairs: rPairs } = buildRevealedEdgeSetAndPairs(
      edges,
      revealedEdgeIds
    );
    const vis = edges.filter((edge) => {
      if (unlockLore) return true;
      const secretOk =
        !edge.is_secret || isMovementEdgeRevealed(edge, rIds, rPairs);
      const locOk =
        !allowedLocationIds ||
        (allowedLocationIds.has(edge.from_location_id) &&
          allowedLocationIds.has(edge.to_location_id));
      return secretOk && locOk;
    });
    return { visibleEdgeSet: vis, revealedIds: rIds, revealedPairs: rPairs };
  }, [edges, unlockLore, revealedEdgeIds, allowedLocationIds]);

  const hasReciprocalPair = (fromId: string, toId: string): boolean =>
    edges.some((e) => e.from_location_id === toId && e.to_location_id === fromId);

  const isOverrideVisible = (ov: MovementLinkOverride): boolean => {
    if (unlockLore) return true;
    const match = edges.filter(
      (e) =>
        (e.from_location_id === ov.from_location_id && e.to_location_id === ov.to_location_id) ||
        (ov.bidirectional !== false &&
          e.from_location_id === ov.to_location_id &&
          e.to_location_id === ov.from_location_id)
    );
    if (match.length === 0) return false;
    return match.every(
      (e) =>
        (!e.is_secret || isMovementEdgeRevealed(e, revealedIds, revealedPairs)) &&
        (!allowedLocationIds ||
          (allowedLocationIds.has(e.from_location_id) &&
            allowedLocationIds.has(e.to_location_id)))
    );
  };

  const visibleValue = useMemo(
    () => value.filter((ov) => isOverrideVisible(ov)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [value, edges, unlockLore, revealedIds, revealedPairs, allowedLocationIds]
  );

  const hiddenSecretOverrides = useMemo(
    () => (unlockLore ? [] : value.filter((ov) => !isOverrideVisible(ov))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [value, edges, unlockLore, revealedIds, revealedPairs, allowedLocationIds]
  );

  const isAlreadyCovered = (edge: LocationEdge): boolean =>
    value.some(
      (ov) =>
        (ov.from_location_id === edge.from_location_id &&
          ov.to_location_id === edge.to_location_id) ||
        (ov.bidirectional !== false &&
          ov.from_location_id === edge.to_location_id &&
          ov.to_location_id === edge.from_location_id)
    );

  const isEdgeEffBlocked = (e: LocationEdge): boolean =>
    resolveEffectiveEdgeBlocked(
      e.from_location_id,
      e.to_location_id,
      Boolean(e.is_blocked),
      edgeBlockOverrides
    );

  const { candidateEdges, blockedCandidateCount, openCandidateCount } = useMemo(() => {
    const uncovered = visibleEdgeSet.filter((e) => !isAlreadyCovered(e));
    const blocked: LocationEdge[] = [];
    const open: LocationEdge[] = [];
    for (const e of uncovered) {
      if (isEdgeEffBlocked(e)) blocked.push(e);
      else open.push(e);
    }
    const list = onlyBlockedOptions
      ? blocked
      : showOpenEdges || blocked.length === 0
      ? [...blocked, ...open]
      : blocked;
    return {
      candidateEdges: list,
      blockedCandidateCount: blocked.length,
      openCandidateCount: open.length,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visibleEdgeSet, value, onlyBlockedOptions, edgeBlockOverrides, showOpenEdges]);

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
    const nextItem: MovementLinkOverride = {
      from_location_id: target.from_location_id,
      to_location_id: target.to_location_id,
      bidirectional: bidi,
    };
    commitVisible([...visibleValue, nextItem]);
    setSelectedEdgeId("");
  };

  const handleToggleBidirectional = (idx: number) => {
    if (disabled) return;
    const next = visibleValue.map((ov, i) =>
      i === idx ? { ...ov, bidirectional: ov.bidirectional === false } : ov
    );
    commitVisible(next);
  };

  const handleRemove = (idx: number) => {
    if (disabled) return;
    commitVisible(visibleValue.filter((_, i) => i !== idx));
  };

  const edgeOptionLabel = (e: LocationEdge): string => {
    const fromName = locNameById[e.from_location_id] ?? e.from_location_id;
    const toName = locNameById[e.to_location_id] ?? e.to_location_id;
    const key = `${e.from_location_id}->${e.to_location_id}`;
    const effBlocked =
      edgeBlockOverrides && Object.prototype.hasOwnProperty.call(edgeBlockOverrides, key)
        ? Boolean(edgeBlockOverrides[key])
        : Boolean(e.is_blocked);
    return `${fromName} → ${toName}${effBlocked ? " (Blocked)" : ""}${e.is_secret ? " (Secret)" : ""}`;
  };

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
                  onClick={() => handleToggleBidirectional(idx)}
                >
                  {isBidi ? <ArrowLeftRight size={11} /> : <ArrowRight size={11} />}
                </button>
                <button
                  type="button"
                  className="item-unlock-link-remove-btn"
                  title="Remove passage key binding"
                  disabled={disabled}
                  onClick={() => handleRemove(idx)}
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

      {!disabled && candidateEdges.length > 0 && (
        <div className="item-unlock-links-add-row">
          <select
            className="field-select item-unlock-links-select"
            value={effectiveSelectedEdgeId}
            onChange={(e) => setSelectedEdgeId(e.target.value)}
            aria-label={title}
          >
            {candidateEdges.map((edge) => (
              <option key={edge.id} value={edge.id}>
                {edgeOptionLabel(edge)}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="ui-btn ui-btn-ghost ui-btn-compact item-unlock-links-add-btn"
            onClick={handleAddSelected}
            disabled={!effectiveSelectedEdgeId}
          >
            <Plus size={12} />
            <span>Bind</span>
          </button>
        </div>
      )}
    </div>
  );
};
