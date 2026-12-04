import React from "react";
import {
  Anchor,
  ArrowUpRight,
  Eye,
  EyeOff,
  Layers,
  Lock,
  LogIn,
  Pencil,
  Ruler,
  Star,
  Trash2,
  Unlock,
} from "lucide-react";
import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
} from "../../../types";
import {
  formatDistanceCompact,
  formatTravelDuration,
} from "../topologyProjection";

export type ContextMenuTarget =
  | { kind: "location"; id: string }
  | { kind: "container"; id: string }
  | { kind: "ghost"; externalLocationId: string; connectedPortalIds: string[] }
  | {
      kind: "edge";
      edgeId: string;
      groupedEdgeIds?: string[];
      pairCount?: number;
    };

export interface MapContextMenuState {
  x: number;
  y: number;
  target: ContextMenuTarget;
}

export interface MapContextMenuProps {
  menu: MapContextMenuState | null;
  locations: LocationNode[];
  containers: LocationContainer[];
  edges: LocationEdge[];
  mode: "editor" | "campaign";
  unlockLore?: boolean;
  canDeleteContainer: (contId: string) => { allowed: boolean; reason?: string };
  canDeleteLocation: (locId: string) => { allowed: boolean; reason?: string };
  canConvertLocation: (locId: string) => { allowed: boolean; reason?: string };
  canMoveOutToParent: (
    kind: "location" | "container",
    id: string
  ) => { allowed: boolean; parentLabel: string; reason?: string };
  onClose: () => void;
  onInspect: (kind: "location" | "container", id: string) => void;
  onEnterContainer: (contId: string) => void;
  onSetStartingLocation: (locId: string) => void;
  onConvertToContainer: (locId: string) => void;
  onMoveOutToParent: (kind: "location" | "container", id: string) => void;
  onDeleteLocation: (locId: string) => void;
  onDeleteContainer: (contId: string) => void;
  onEditEdgeDistance: (edgeId: string) => void;
  onInspectEdge?: (edgeId: string, groupedEdgeIds?: string[]) => void;
  onToggleEdgeBlocked?: (edgeId: string) => void;
  onToggleEdgeSecret?: (edgeId: string) => void;
  onDeleteEdge: (edgeId: string) => void;
  onDeleteEdgeGroup?: (edgeIds: string[]) => void;
  onSetLocationAnchor?: (locId: string, anchorLocationId: string | null) => void;
}

const menuItemStyle = (disabled = false, danger = false): React.CSSProperties => ({
  display: "flex",
  alignItems: "center",
  gap: 8,
  width: "100%",
  textAlign: "left",
  background: "transparent",
  border: "none",
  borderRadius: 5,
  padding: "6px 9px",
  fontSize: "0.75rem",
  color: disabled
    ? "var(--text-muted)"
    : danger
    ? "#fda4af"
    : "var(--text-primary)",
  cursor: disabled ? "not-allowed" : "pointer",
  opacity: disabled ? 0.52 : 1,
});

export const MapContextMenu: React.FC<MapContextMenuProps> = ({
  menu,
  locations,
  containers,
  edges,
  mode,
  unlockLore = false,
  canDeleteContainer,
  canDeleteLocation,
  canConvertLocation,
  canMoveOutToParent,
  onClose,
  onInspect,
  onEnterContainer,
  onSetStartingLocation,
  onConvertToContainer,
  onMoveOutToParent,
  onDeleteLocation,
  onDeleteContainer,
  onEditEdgeDistance,
  onInspectEdge,
  onToggleEdgeBlocked,
  onToggleEdgeSecret,
  onDeleteEdge,
  onDeleteEdgeGroup,
  onSetLocationAnchor,
}) => {
  if (!menu) return null;

  const { target } = menu;
  const loc = target.kind === "location" ? locations.find((l) => l.id === target.id) : null;
  const cont = target.kind === "container" ? containers.find((c) => c.id === target.id) : null;
  const ghostExtLoc =
    target.kind === "ghost"
      ? locations.find((l) => l.id === target.externalLocationId) ?? null
      : null;
  const edge = target.kind === "edge" ? edges.find((e) => e.id === target.edgeId) : null;

  return (
    <div
      role="menu"
      aria-label="Map Element Actions"
      style={{
        position: "absolute",
        left: menu.x,
        top: menu.y,
        minWidth: 215,
        background: "var(--bg-card)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 8,
        padding: 5,
        boxShadow: "0 12px 32px rgba(0, 0, 0, 0.55)",
        zIndex: 45,
        display: "flex",
        flexDirection: "column",
        gap: 2,
      }}
      onClick={(e) => e.stopPropagation()}
    >
      {loc && (() => {
        const delCheck = canDeleteLocation(loc.id);
        const convCheck = canConvertLocation(loc.id);
        const moveOutCheck = canMoveOutToParent("location", loc.id);
        return (
          <>
            <div
              style={{
                padding: "3px 9px 5px",
                fontSize: "0.68rem",
                fontWeight: 700,
                color: "var(--accent-cyan)",
                borderBottom: "1px solid var(--border-subtle)",
                marginBottom: 2,
              }}
            >
              {loc.name}
            </div>
            <button
              type="button"
              style={menuItemStyle()}
              onClick={() => {
                onInspect("location", loc.id);
                onClose();
              }}
            >
              <Pencil size={13} color="#22d3ee" />
              <span>Edit Details &amp; Icon</span>
            </button>
            {mode === "editor" && !loc.is_starting_location && (
              <button
                type="button"
                style={menuItemStyle()}
                onClick={() => {
                  onSetStartingLocation(loc.id);
                  onClose();
                }}
              >
                <Star size={13} color="#fbbf24" />
                <span>Set as Starting Location</span>
              </button>
            )}
            <button
              type="button"
              style={menuItemStyle(!convCheck.allowed)}
              disabled={!convCheck.allowed}
              title={convCheck.reason}
              onClick={() => {
                if (!convCheck.allowed) return;
                onConvertToContainer(loc.id);
                onClose();
              }}
            >
              <Layers size={13} color="#fbbf24" />
              <span>Convert to Container (L1)</span>
            </button>
            {loc.container_id && (
              <button
                type="button"
                style={menuItemStyle(!moveOutCheck.allowed)}
                disabled={!moveOutCheck.allowed}
                title={moveOutCheck.reason}
                onClick={() => {
                  if (!moveOutCheck.allowed) return;
                  onMoveOutToParent("location", loc.id);
                  onClose();
                }}
              >
                <ArrowUpRight size={13} />
                <span>Move Out to {moveOutCheck.parentLabel}</span>
              </button>
            )}
            <div style={{ borderTop: "1px solid var(--border-subtle)", margin: "2px 0" }} />
            <button
              type="button"
              style={menuItemStyle(!delCheck.allowed, true)}
              disabled={!delCheck.allowed}
              title={delCheck.reason}
              onClick={() => {
                if (!delCheck.allowed) return;
                onDeleteLocation(loc.id);
                onClose();
              }}
            >
              <Trash2 size={13} />
              <span>
                Delete Location{!delCheck.allowed && delCheck.reason ? " (Locked)" : ""}
              </span>
            </button>
          </>
        );
      })()}

      {cont && (() => {
        const delCheck = canDeleteContainer(cont.id);
        const moveOutCheck = canMoveOutToParent("container", cont.id);
        return (
          <>
            <div
              style={{
                padding: "3px 9px 5px",
                fontSize: "0.68rem",
                fontWeight: 700,
                color: "#fbbf24",
                borderBottom: "1px solid var(--border-subtle)",
                marginBottom: 2,
              }}
            >
              L{cont.depth} · {cont.name}
            </div>
            <button
              type="button"
              style={menuItemStyle()}
              onClick={() => {
                onEnterContainer(cont.id);
                onClose();
              }}
            >
              <LogIn size={13} color="#22d3ee" />
              <span>Enter Container</span>
            </button>
            <button
              type="button"
              style={menuItemStyle()}
              onClick={() => {
                onInspect("container", cont.id);
                onClose();
              }}
            >
              <Pencil size={13} />
              <span>Edit Details &amp; Icon</span>
            </button>
            {cont.parent_container_id && (
              <button
                type="button"
                style={menuItemStyle(!moveOutCheck.allowed)}
                disabled={!moveOutCheck.allowed}
                title={moveOutCheck.reason}
                onClick={() => {
                  if (!moveOutCheck.allowed) return;
                  onMoveOutToParent("container", cont.id);
                  onClose();
                }}
              >
                <ArrowUpRight size={13} />
                <span>Move Out to {moveOutCheck.parentLabel}</span>
              </button>
            )}
            <div style={{ borderTop: "1px solid var(--border-subtle)", margin: "2px 0" }} />
            <button
              type="button"
              style={menuItemStyle(!delCheck.allowed, true)}
              disabled={!delCheck.allowed}
              title={delCheck.reason}
              onClick={() => {
                if (!delCheck.allowed) return;
                onDeleteContainer(cont.id);
                onClose();
              }}
            >
              <Trash2 size={13} />
              <span>Delete Container</span>
            </button>
          </>
        );
      })()}

      {ghostExtLoc && target.kind === "ghost" && (() => {
        const connectedPortals = target.connectedPortalIds
          .map((pid) => locations.find((l) => l.id === pid))
          .filter((l): l is LocationNode => Boolean(l));
        return (
          <>
            <div
              style={{
                padding: "3px 9px 5px",
                fontSize: "0.68rem",
                fontWeight: 700,
                color: "#67e8f9",
                borderBottom: "1px solid var(--border-subtle)",
                marginBottom: 2,
              }}
            >
              External: {ghostExtLoc.name}
            </div>
            {onSetLocationAnchor && connectedPortals.map((portal) => {
              const isAlreadyAnchored =
                portal.anchor_location_id === ghostExtLoc.id;
              return (
                <button
                  key={portal.id}
                  type="button"
                  style={menuItemStyle()}
                  onClick={() => {
                    onSetLocationAnchor(
                      portal.id,
                      isAlreadyAnchored ? null : ghostExtLoc.id
                    );
                    onClose();
                  }}
                >
                  <Anchor
                    size={13}
                    color={isAlreadyAnchored ? "#fbbf24" : "#22d3ee"}
                  />
                  <span>
                    {isAlreadyAnchored
                      ? `Clear Anchor on ${portal.name}`
                      : `Anchor ${portal.name} here`}
                  </span>
                </button>
              );
            })}
            <button
              type="button"
              style={menuItemStyle()}
              onClick={() => {
                onInspect("location", ghostExtLoc.id);
                onClose();
              }}
            >
              <LogIn size={13} color="#22d3ee" />
              <span>Inspect {ghostExtLoc.name}</span>
            </button>
          </>
        );
      })()}

      {edge && target.kind === "edge" && (() => {
        const isMultiBundle =
          Boolean(target.pairCount && target.pairCount > 1) &&
          Boolean(target.groupedEdgeIds && target.groupedEdgeIds.length > 1);
        if (isMultiBundle) {
          const bundleIds = target.groupedEdgeIds!;
          return (
            <>
              <div
                style={{
                  padding: "3px 9px 5px",
                  fontSize: "0.68rem",
                  fontWeight: 700,
                  color: "#67e8f9",
                  borderBottom: "1px solid var(--border-subtle)",
                  marginBottom: 2,
                }}
              >
                Boundary Passages ({target.pairCount})
              </div>
              {onInspectEdge && (
                <button
                  type="button"
                  style={menuItemStyle()}
                  onClick={() => {
                    onInspectEdge(edge.id, bundleIds);
                    onClose();
                  }}
                >
                  <Pencil size={13} color="#22d3ee" />
                  <span>Inspect {target.pairCount} Passages...</span>
                </button>
              )}
              {mode === "editor" && onDeleteEdgeGroup && (
                <>
                  <div style={{ borderTop: "1px solid var(--border-subtle)", margin: "2px 0" }} />
                  <button
                    type="button"
                    style={menuItemStyle(false, true)}
                    onClick={() => {
                      onDeleteEdgeGroup(bundleIds);
                      onClose();
                    }}
                  >
                    <Trash2 size={13} />
                    <span>Delete All {target.pairCount} Passages</span>
                  </button>
                </>
              )}
            </>
          );
        }

        const canToggleSecret = mode === "editor" || unlockLore;
        return (
          <>
            <div
              style={{
                padding: "3px 9px 5px",
                fontSize: "0.68rem",
                fontWeight: 700,
                color: "#67e8f9",
                borderBottom: "1px solid var(--border-subtle)",
                marginBottom: 2,
              }}
            >
              Link ({formatDistanceCompact(edge.distance_meters)} ·{" "}
              {formatTravelDuration(edge.distance_meters, edge.speed_modifier)})
            </div>
            {onInspectEdge && (
              <button
                type="button"
                style={menuItemStyle()}
                onClick={() => {
                  onInspectEdge(edge.id, target.groupedEdgeIds);
                  onClose();
                }}
              >
                <Pencil size={13} color="#22d3ee" />
                <span>Inspect Link...</span>
              </button>
            )}
            <button
              type="button"
              style={menuItemStyle()}
              onClick={() => {
                onEditEdgeDistance(edge.id);
                onClose();
              }}
            >
              <Ruler size={13} color="#22d3ee" />
              <span>Edit Distance</span>
            </button>
            {onToggleEdgeBlocked && (
              <button
                type="button"
                style={menuItemStyle()}
                onClick={() => {
                  onToggleEdgeBlocked(edge.id);
                  onClose();
                }}
              >
                {edge.is_blocked ? <Unlock size={13} /> : <Lock size={13} />}
                <span>{edge.is_blocked ? "Mark Unblocked" : "Mark Blocked"}</span>
              </button>
            )}
            {canToggleSecret && onToggleEdgeSecret && (
              <button
                type="button"
                style={menuItemStyle()}
                onClick={() => {
                  onToggleEdgeSecret(edge.id);
                  onClose();
                }}
              >
                {edge.is_secret ? <Eye size={13} /> : <EyeOff size={13} />}
                <span>{edge.is_secret ? "Mark Non-Secret" : "Mark Secret"}</span>
              </button>
            )}
            {mode === "editor" && (
              <>
                <div style={{ borderTop: "1px solid var(--border-subtle)", margin: "2px 0" }} />
                <button
                  type="button"
                  style={menuItemStyle(false, true)}
                  onClick={() => {
                    onDeleteEdge(edge.id);
                    onClose();
                  }}
                >
                  <Trash2 size={13} />
                  <span>Delete Link</span>
                </button>
              </>
            )}
          </>
        );
      })()}
    </div>
  );
};
