import React, { useEffect, useMemo, useState } from "react";
import { GitBranch, Layers, Link2, MapPin, X } from "lucide-react";
import type { CompassDirection } from "../../../types";
import {
  CONTAINER_DEPTH_LABELS,
  DEFAULT_EXTERIOR_DISTANCE_METERS,
  DEFAULT_FALLBACK_DISTANCE_METERS,
  DEFAULT_INTERIOR_DISTANCE_METERS,
  clampEdgeDistanceMeters,
  formatWalkingDuration,
  parseCommittedEdgeDistance,
  sanitizeEdgeDistanceInput,
} from "../topologyProjection";
import type { ExistingLinkSuggestion } from "../spatialConsistency";
import {
  EmptyCanvasLinkExistingSection,
  type EmptyCanvasLinkState,
  type ExistingLinkTargetOption,
} from "./EmptyCanvasLinkExistingSection";

export type { EmptyCanvasLinkState, ExistingLinkTargetOption };

export interface EmptyCanvasCreateModalProps {
  state: EmptyCanvasLinkState | null;
  sourceContainerId?: string | null;
  sourceOccupiedPorts?: Map<CompassDirection, string>;
  existingTargets?: ExistingLinkTargetOption[];
  onSuggestExistingLink?: (targetLocationId: string) => ExistingLinkSuggestion | null;
  onCancel: () => void;
  onCreate: (opts: {
    kind: "location" | "hub" | "container";
    name: string;
    distanceMeters: number;
    containerDepth?: 1 | 2 | 3 | 4;
  }) => void;
  onLinkExisting?: (opts: {
    targetLocationId: string;
    distanceMeters: number;
    sourceSlot?: CompassDirection;
    targetSlot?: CompassDirection;
  }) => void;
}

export const EmptyCanvasCreateModal: React.FC<EmptyCanvasCreateModalProps> = ({
  state,
  sourceContainerId = null,
  sourceOccupiedPorts = new Map(),
  existingTargets = [],
  onSuggestExistingLink,
  onCancel,
  onCreate,
  onLinkExisting,
}) => {
  const [kind, setKind] = useState<"location" | "hub" | "container" | "existing">(
    "location"
  );
  const [name, setName] = useState("");
  const [distanceDraft, setDistanceDraft] = useState(
    String(DEFAULT_INTERIOR_DISTANCE_METERS)
  );
  const [distanceDirty, setDistanceDirty] = useState(false);
  const [depth, setDepth] = useState<1 | 2 | 3 | 4>(1);
  const [existingQuery, setExistingQuery] = useState("");
  const [selectedExistingId, setSelectedExistingId] = useState<string>("");
  const [activeSourceSlot, setActiveSourceSlot] = useState<CompassDirection>(
    state?.sourceSlot ?? "N"
  );
  const [targetSlot, setTargetSlot] = useState<CompassDirection | undefined>(undefined);

  useEffect(() => {
    if (state) {
      setKind("location");
      setName("");
      setDistanceDraft(
        String(
          clampEdgeDistanceMeters(
            state.defaultDistanceMeters ?? DEFAULT_INTERIOR_DISTANCE_METERS,
            DEFAULT_INTERIOR_DISTANCE_METERS
          )
        )
      );
      setDistanceDirty(false);
      setDepth(state.availableDepths[0] ?? 1);
      setExistingQuery("");
      setSelectedExistingId("");
      setActiveSourceSlot(state.sourceSlot);
      setTargetSlot(undefined);
    }
  }, [state]);

  useEffect(() => {
    if (!state || distanceDirty) return;
    if (kind === "container") {
      setDistanceDraft(String(DEFAULT_EXTERIOR_DISTANCE_METERS));
    } else if (kind === "location" || kind === "hub") {
      setDistanceDraft(
        String(
          clampEdgeDistanceMeters(
            state.defaultDistanceMeters ?? DEFAULT_INTERIOR_DISTANCE_METERS,
            DEFAULT_INTERIOR_DISTANCE_METERS
          )
        )
      );
    }
  }, [kind, state, distanceDirty]);

  const filteredExistingTargets = useMemo(() => {
    const q = existingQuery.trim().toLowerCase();
    const list = q
      ? existingTargets.filter(
          (item) =>
            item.location.name.toLowerCase().includes(q) ||
            item.breadcrumb.toLowerCase().includes(q)
        )
      : existingTargets;
    return [...list].sort((a, b) => {
      if (a.alreadyLinked !== b.alreadyLinked) {
        return a.alreadyLinked ? 1 : -1;
      }
      return a.location.name.localeCompare(b.location.name);
    });
  }, [existingTargets, existingQuery]);

  const selectedExisting = useMemo(
    () =>
      existingTargets.find((item) => item.location.id === selectedExistingId) ??
      null,
    [existingTargets, selectedExistingId]
  );

  const existingSuggestion = useMemo(
    () =>
      kind === "existing" && selectedExistingId
        ? onSuggestExistingLink?.(selectedExistingId) ?? null
        : null,
    [kind, selectedExistingId, onSuggestExistingLink]
  );

  if (!state) return null;

  const placeholder =
    kind === "hub"
      ? `${state.sourceName} — Corridor`
      : kind === "container"
      ? "New District or Building"
      : "New Location Name";

  const contextDefaultMeters =
    kind === "container"
      ? DEFAULT_EXTERIOR_DISTANCE_METERS
      : state.defaultDistanceMeters ?? DEFAULT_FALLBACK_DISTANCE_METERS;
  const parsedDistanceMeters =
    parseCommittedEdgeDistance(distanceDraft) ??
    clampEdgeDistanceMeters(contextDefaultMeters, contextDefaultMeters);

  return (
    <div
      className="map-inner-dialog-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Create or Link Connected Element"
      style={{
        position: "absolute",
        inset: 0,
        background: "rgba(9, 13, 22, 0.82)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        zIndex: 35,
        padding: 16,
      }}
      onClick={(e) => {
        e.stopPropagation();
        onCancel();
      }}
    >
      <div
        style={{
          width: "min(480px, 95%)",
          background: "var(--bg-card)",
          border: "1px solid rgba(6, 182, 212, 0.5)",
          borderRadius: 8,
          padding: 16,
          display: "flex",
          flexDirection: "column",
          gap: 11,
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            fontSize: "0.88rem",
            fontWeight: 700,
            color: "var(--accent-cyan)",
          }}
        >
          <span>
            {kind === "existing" ? "Link Existing" : "Create & Connect"} from &ldquo;
            {state.sourceName}&rdquo; [
            {kind === "existing" ? activeSourceSlot : state.sourceSlot}]
          </span>
          <button
            type="button"
            className="btn"
            style={{ padding: "2px 6px" }}
            onClick={onCancel}
            aria-label="Close"
          >
            <X size={13} />
          </button>
        </div>

        <div className="map-create-kind-grid">
          <button
            type="button"
            className="btn"
            onClick={() => setKind("location")}
            style={{
              justifyContent: "center",
              fontSize: "0.72rem",
              padding: "6px 5px",
              borderColor: kind === "location" ? "#22d3ee" : "var(--border-subtle)",
              background:
                kind === "location" ? "rgba(6, 182, 212, 0.16)" : "var(--bg-panel)",
              color: kind === "location" ? "#67e8f9" : "var(--text-secondary)",
            }}
          >
            <MapPin size={13} /> Location
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => setKind("hub")}
            style={{
              justifyContent: "center",
              fontSize: "0.72rem",
              padding: "6px 5px",
              borderColor: kind === "hub" ? "#a855f7" : "var(--border-subtle)",
              background:
                kind === "hub" ? "rgba(168, 85, 247, 0.16)" : "var(--bg-panel)",
              color: kind === "hub" ? "#e9d5ff" : "var(--text-secondary)",
            }}
          >
            <GitBranch size={13} /> Passage Hub
          </button>
          <button
            type="button"
            className="btn"
            disabled={!state.canCreateContainer || state.availableDepths.length === 0}
            onClick={() => setKind("container")}
            title={
              !state.canCreateContainer
                ? "Cannot add a container inside a Level 1 container"
                : "Create container with an auto-linked entry location"
            }
            style={{
              justifyContent: "center",
              fontSize: "0.72rem",
              padding: "6px 5px",
              borderColor: kind === "container" ? "#f59e0b" : "var(--border-subtle)",
              background:
                kind === "container" ? "rgba(245, 158, 11, 0.16)" : "var(--bg-panel)",
              color: kind === "container" ? "#fde68a" : "var(--text-secondary)",
              opacity: state.canCreateContainer ? 1 : 0.45,
            }}
          >
            <Layers size={13} /> Container
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => setKind("existing")}
            title="Connect to an existing location anywhere in the world"
            style={{
              justifyContent: "center",
              fontSize: "0.72rem",
              padding: "6px 5px",
              borderColor: kind === "existing" ? "#10b981" : "var(--border-subtle)",
              background:
                kind === "existing" ? "rgba(16, 185, 129, 0.16)" : "var(--bg-panel)",
              color: kind === "existing" ? "#6ee7b7" : "var(--text-secondary)",
            }}
          >
            <Link2 size={13} /> Existing
          </button>
        </div>

        {kind === "existing" ? (
          <EmptyCanvasLinkExistingSection
            state={state}
            sourceContainerId={sourceContainerId}
            sourceOccupiedPorts={sourceOccupiedPorts}
            existingTargetsCount={existingTargets.length}
            filteredExistingTargets={filteredExistingTargets}
            selectedExisting={selectedExisting}
            existingSuggestion={existingSuggestion}
            existingQuery={existingQuery}
            setExistingQuery={setExistingQuery}
            distanceDraft={distanceDraft}
            setDistanceDraft={setDistanceDraft}
            distanceDirty={distanceDirty}
            setDistanceDirty={setDistanceDirty}
            parsedDistanceMeters={parsedDistanceMeters}
            activeSourceSlot={activeSourceSlot}
            setActiveSourceSlot={setActiveSourceSlot}
            targetSlot={targetSlot}
            setTargetSlot={setTargetSlot}
            onSelectExistingTarget={setSelectedExistingId}
            onSuggestExistingLink={onSuggestExistingLink}
          />
        ) : (
          <div
            style={{
              display: "grid",
              gridTemplateColumns:
                kind === "container" ? "1fr 110px 90px" : "1fr 90px",
              gap: 8,
            }}
          >
            <div className="field-group" style={{ gap: 4 }}>
              <label style={{ fontSize: "0.72rem" }}>Name</label>
              <input
                className="field-input"
                placeholder={placeholder}
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoFocus
              />
            </div>
            {kind === "container" && (
              <div className="field-group" style={{ gap: 4 }}>
                <label style={{ fontSize: "0.72rem" }}>Level</label>
                <select
                  className="field-select"
                  value={depth}
                  onChange={(e) =>
                    setDepth(Number(e.target.value) as 1 | 2 | 3 | 4)
                  }
                >
                  {state.availableDepths.map((d) => (
                    <option key={d} value={d}>
                      L{d} — {CONTAINER_DEPTH_LABELS[d]}
                      {d === 1 ? " (Lore)" : ""}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <div className="field-group" style={{ gap: 4 }}>
              <label style={{ fontSize: "0.72rem" }}>
                Distance (m) · {formatWalkingDuration(parsedDistanceMeters)}
              </label>
              <input
                type="text"
                inputMode="decimal"
                className="field-input"
                placeholder="e.g. 20 or 1.5km"
                value={distanceDraft}
                onChange={(e) => {
                  setDistanceDirty(true);
                  setDistanceDraft(sanitizeEdgeDistanceInput(e.target.value));
                }}
              />
            </div>
          </div>
        )}

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 2 }}>
          <button
            type="button"
            className="btn"
            style={{ padding: "5px 11px", fontSize: "0.75rem" }}
            onClick={onCancel}
          >
            Cancel
          </button>
          {kind === "existing" ? (
            <button
              type="button"
              className="btn btn-cyan"
              disabled={!selectedExisting || selectedExisting.alreadyLinked || !onLinkExisting}
              style={{ padding: "5px 12px", fontSize: "0.75rem" }}
              onClick={() => {
                if (!selectedExisting || !onLinkExisting) return;
                onLinkExisting({
                  targetLocationId: selectedExisting.location.id,
                  distanceMeters: parsedDistanceMeters,
                  sourceSlot: activeSourceSlot,
                  targetSlot,
                });
              }}
            >
              Link Existing Location
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-cyan"
              style={{ padding: "5px 12px", fontSize: "0.75rem" }}
              onClick={() =>
                onCreate({
                  kind,
                  name: name.trim() || placeholder,
                  distanceMeters: parsedDistanceMeters,
                  containerDepth: kind === "container" ? depth : undefined,
                })
              }
            >
              Create &amp; Link
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
