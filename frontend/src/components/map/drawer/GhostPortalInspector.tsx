import React from "react";
import { LogIn, MapPin, Pencil, RotateCcw, X } from "lucide-react";
import type { LocationNode } from "../../../types";
import { formatDistanceCompact, formatTravelDuration } from "../../../utils/spatialDistance";
import { resolveMapIconComponent } from "../mapIcons";
import type { ProjectedGhostEdge, ProjectedGhostExternalNode } from "../topologyProjection";
import { MapOccupantsSection } from "./MapOccupantsSection";
import type { MapOccupantItem } from "../../../utils/mapPresence";

export interface GhostPortalInspectorProps {
  mode: "editor" | "campaign";
  isMutatingLocked: boolean;
  hasGhostOverride: boolean;
  selectedGhost: ProjectedGhostExternalNode;
  selectedGhostEdges: ProjectedGhostEdge[];
  allLocations: LocationNode[];
  onClose: () => void;
  onResetGhostCoords?: (externalLocId: string) => void;
  onInspectEdgePair?: (edgeId: string, groupedEdgeIds?: string[]) => void;
  onJumpToContainer?: (containerId: string | null, focusLocId?: string) => void;
  onDeleteEdge?: (edgeId: string) => void;
  occupants?: readonly MapOccupantItem[];
}

export const GhostPortalInspector: React.FC<GhostPortalInspectorProps> = ({
  mode,
  isMutatingLocked,
  hasGhostOverride,
  selectedGhost,
  selectedGhostEdges,
  allLocations,
  onClose,
  onResetGhostCoords,
  onInspectEdgePair,
  onJumpToContainer,
  onDeleteEdge,
  occupants = [],
}) => {
    const dest = selectedGhost.destination;
    const GhostIcon = resolveMapIconComponent(
      dest.icon,
      dest.is_hub ? "hub" : "location"
    );
    const locLookup = new Map(allLocations.map((l) => [l.id, l]));
    const seenPortalLinks = new Set<string>();
    const uniqueLinks = selectedGhostEdges.filter((ge) => {
      if (seenPortalLinks.has(ge.portalLocationId)) return false;
      seenPortalLinks.add(ge.portalLocationId);
      return true;
    });

    return (
      <div
        aria-label="Map Element Details"
        className="map-details-drawer"
        style={{
          background: "var(--bg-card)",
          borderRadius: 8,
          border: "1px solid var(--border-subtle)",
          padding: 14,
          display: "flex",
          flexDirection: "column",
          gap: 11,
          overflowY: "auto",
          minHeight: 0,
          height: "100%",
          maxHeight: "100%",
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}
        >
          <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
            <span
              className="badge"
              style={{
                fontSize: "0.66rem",
                color: "#67e8f9",
                borderColor: "rgba(6, 182, 212, 0.45)",
              }}
            >
              External Destination
            </span>
            <span className="badge" style={{ fontSize: "0.64rem" }}>
              Read-Only Ghost
            </span>
          </div>
          <button
            type="button"
            className="btn"
            style={{ padding: "2px 7px", fontSize: "0.68rem" }}
            onClick={onClose}
            aria-label="Close details"
          >
            <X size={12} />
          </button>
        </div>

        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            fontSize: "0.92rem",
            fontWeight: 700,
            color: "var(--text-primary)",
          }}
        >
          <GhostIcon size={16} color="var(--accent-cyan)" />
          <span>{dest.name}</span>
        </div>

        <div
          style={{
            fontSize: "0.72rem",
            color: "var(--text-secondary)",
            background: "var(--bg-panel)",
            padding: "6px 8px",
            borderRadius: 5,
            border: "1px solid var(--border-subtle)",
          }}
        >
          Home Scope: <strong style={{ color: "#67e8f9" }}>{selectedGhost.destinationContainerName}</strong>
        </div>

        {mode === "campaign" && <MapOccupantsSection occupants={occupants} />}

        {dest.summary && (
          <div
            style={{
              fontSize: "0.75rem",
              color: "var(--text-secondary)",
              lineHeight: 1.45,
              background: "var(--bg-panel)",
              padding: "8px 10px",
              borderRadius: 6,
              border: "1px solid var(--border-subtle)",
            }}
          >
            {dest.summary}
          </div>
        )}

        <div
          style={{
            fontSize: "0.7rem",
            color: "var(--text-muted)",
            lineHeight: 1.4,
          }}
        >
          Drag this ghost stub on the canvas to save its position in this view without moving its real coordinates. Narrative fields are read-only outside its home container.
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {onJumpToContainer && (
            <button
              type="button"
              className="btn btn-cyan"
              style={{
                flex: 1,
                fontSize: "0.74rem",
                justifyContent: "center",
                gap: 6,
              }}
              onClick={() => onJumpToContainer(dest.container_id ?? null, dest.id)}
            >
              <LogIn size={13} /> Jump to {selectedGhost.destinationContainerName}
            </button>
          )}
          {hasGhostOverride && !isMutatingLocked && onResetGhostCoords && (
            <button
              type="button"
              className="btn"
              style={{ fontSize: "0.72rem", gap: 5 }}
              onClick={() => onResetGhostCoords(dest.id)}
            >
              <RotateCcw size={12} /> Reset Stub
            </button>
          )}
        </div>

        <div
          style={{
            background: "var(--bg-panel)",
            border: "1px solid rgba(6, 182, 212, 0.3)",
            borderRadius: 6,
            padding: "8px 9px",
            fontSize: "0.72rem",
            display: "flex",
            flexDirection: "column",
            gap: 6,
          }}
        >
          <span
            style={{
              fontWeight: 700,
              color: "#67e8f9",
              display: "flex",
              alignItems: "center",
              gap: 4,
            }}
          >
            <MapPin size={11} /> Connected Portals Here ({uniqueLinks.length})
          </span>
          {uniqueLinks.map((ge) => {
            const portalLoc = locLookup.get(ge.portalLocationId);
            const matchingGhostEdgeIds = selectedGhostEdges
              .filter((item) => item.portalLocationId === ge.portalLocationId)
              .map((item) => item.rawEdge.id);
            return (
              <div
                key={ge.id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 6,
                  color: "var(--text-secondary)",
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div>
                    {portalLoc?.name ?? ge.portalLocationId} (
                    {formatDistanceCompact(ge.distance_meters)} ·{" "}
                    {formatTravelDuration(ge.distance_meters, ge.speed_modifier)}
                    {ge.is_blocked ? " · Blocked" : ""}
                    {ge.isUndiscoveredSecret
                      ? " · Secret"
                      : ge.is_secret
                      ? " · Discovered Secret"
                      : ""}
                    {ge.obstacles.length > 0
                      ? ` · ${ge.obstacles.join(", ")}`
                      : ""}
                    )
                  </div>
                  {ge.direction_label && (
                    <div
                      style={{
                        fontSize: "0.66rem",
                        color: "var(--text-muted)",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                      title={ge.direction_label}
                    >
                      via {ge.direction_label}
                    </div>
                  )}
                </div>
                <div style={{ display: "inline-flex", alignItems: "center", gap: 4, flexShrink: 0 }}>
                  {!isMutatingLocked && onInspectEdgePair && (
                    <button
                      type="button"
                      className="btn"
                      title="Edit passage label & details"
                      aria-label={`Edit link from ${portalLoc?.name ?? ge.portalLocationId}`}
                      style={{
                        padding: "2px 6px",
                        fontSize: "0.68rem",
                      }}
                      onClick={() =>
                        onInspectEdgePair(ge.rawEdge.id, matchingGhostEdgeIds)
                      }
                    >
                      <Pencil size={10} />
                    </button>
                  )}
                  {mode === "editor" && !isMutatingLocked && onDeleteEdge && (
                    <button
                      type="button"
                      className="btn"
                      title="Remove external boundary link"
                      aria-label={`Remove link from ${portalLoc?.name ?? ge.portalLocationId}`}
                      style={{
                        padding: "2px 6px",
                        fontSize: "0.68rem",
                        color: "#fb7185",
                        borderColor: "rgba(244, 63, 94, 0.35)",
                      }}
                      onClick={() => onDeleteEdge(ge.rawEdge.id)}
                    >
                      Remove
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
};
