import React, { useEffect, useState } from "react";
import { GitBranch, X } from "lucide-react";
import type { CompassDirection } from "../../../types";
import {
  DEFAULT_FALLBACK_DISTANCE_METERS,
  clampEdgeDistanceMeters,
  formatWalkingDuration,
  parseCommittedEdgeDistance,
  sanitizeEdgeDistanceInput,
} from "../topologyProjection";

export interface PassageHubCollisionState {
  sourceNodeId: string;
  sourceName: string;
  sourceSlot: CompassDirection;
  targetNodeId: string;
  targetName: string;
  targetSlot: CompassDirection;
  collidingSide: "source" | "target" | "both";
  occupiedByName: string;
  suggestedHubName: string;
  distanceMeters: number;
  x: number;
  y: number;
  promoteIds?: string[];
}

export interface PassageHubCollisionModalProps {
  state: PassageHubCollisionState | null;
  onCancel: () => void;
  onConfirm: (hubName: string, distanceMeters: number) => void;
}

export const PassageHubCollisionModal: React.FC<PassageHubCollisionModalProps> = ({
  state,
  onCancel,
  onConfirm,
}) => {
  const [hubName, setHubName] = useState("");
  const [distanceDraft, setDistanceDraft] = useState(
    String(DEFAULT_FALLBACK_DISTANCE_METERS)
  );

  useEffect(() => {
    if (state) {
      setHubName(state.suggestedHubName);
      setDistanceDraft(
        String(
          clampEdgeDistanceMeters(
            state.distanceMeters,
            DEFAULT_FALLBACK_DISTANCE_METERS
          )
        )
      );
    }
  }, [state]);

  if (!state) return null;
  const parsedHubMeters =
    parseCommittedEdgeDistance(distanceDraft) ??
    clampEdgeDistanceMeters(
      state.distanceMeters,
      DEFAULT_FALLBACK_DISTANCE_METERS
    );

  return (
    <div
      className="map-inner-dialog-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Passage Hub Collision"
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
          width: "min(430px, 95%)",
          background: "var(--bg-card)",
          border: "1px solid rgba(168, 85, 247, 0.55)",
          borderRadius: 8,
          padding: 16,
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
        onClick={(e) => e.stopPropagation()}
      >
        <div
          style={{
            fontSize: "0.9rem",
            fontWeight: 700,
            color: "#c084fc",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          <span style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
            <GitBranch size={16} />
            Create Passage Hub to Share Exit?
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

        <div style={{ fontSize: "0.77rem", color: "var(--text-secondary)", lineHeight: 1.45 }}>
          {state.collidingSide === "target"
            ? `The [${state.targetSlot}] link node on "${state.targetName}" already connects to "${state.occupiedByName}".`
            : state.collidingSide === "both"
            ? `Both [${state.sourceSlot}] on "${state.sourceName}" and [${state.targetSlot}] on "${state.targetName}" already have active passages.`
            : `The [${state.sourceSlot}] link node on "${state.sourceName}" already connects to "${state.occupiedByName}".`}{" "}
          Inserting a <strong>Passage Hub</strong> lets paths branch cleanly from this junction. Declining cancels the link.
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 110px", gap: 8 }}>
          <div className="field-group" style={{ gap: 4 }}>
            <label style={{ fontSize: "0.72rem" }}>Passage Hub Name</label>
            <input
              className="field-input"
              value={hubName}
              onChange={(e) => setHubName(e.target.value)}
              autoFocus
            />
          </div>
          <div className="field-group" style={{ gap: 4 }}>
            <label style={{ fontSize: "0.72rem" }}>
              Distance (m) · {formatWalkingDuration(parsedHubMeters)}
            </label>
            <input
              type="text"
              inputMode="decimal"
              className="field-input"
              placeholder="e.g. 50 or 1.5km"
              value={distanceDraft}
              onChange={(e) =>
                setDistanceDraft(sanitizeEdgeDistanceInput(e.target.value))
              }
            />
          </div>
        </div>

        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 4 }}>
          <button
            type="button"
            className="btn"
            style={{ padding: "5px 11px", fontSize: "0.75rem" }}
            onClick={onCancel}
          >
            Decline (Cancel Link)
          </button>
          <button
            type="button"
            className="btn"
            disabled={!hubName.trim()}
            onClick={() => onConfirm(hubName.trim(), parsedHubMeters)}
            style={{
              padding: "5px 12px",
              fontSize: "0.75rem",
              background: "rgba(168, 85, 247, 0.22)",
              borderColor: "rgba(168, 85, 247, 0.55)",
              color: "#e9d5ff",
              fontWeight: 600,
            }}
          >
            Create Passage Hub &amp; Link
          </button>
        </div>
      </div>
    </div>
  );
};

