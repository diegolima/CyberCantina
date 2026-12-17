import React from "react";
import { ArrowUpRight, Layers, MapPin, Pencil, Star, Trash2, X } from "lucide-react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  LocationContainer,
  LocationEdge,
  LocationLoreNodeDraft,
  LocationNode,
  LocationProp,
  LoreNode,
  PartyRecord,
  WorldPromptContext,
} from "../../../types";
import { evaluateClockPlanDisplay, formatAppointmentStatusLabel } from "../../../utils/appointmentHelpers";
import { buildUnitMovementOverlays } from "../../../utils/movementHelpers";
import {
  formatDistanceCompact,
  formatTravelDuration,
} from "../../../utils/spatialDistance";
import { MapLoreSection } from "../MapLoreSection";
import { MapPropsSection, type PropTransferTarget } from "../MapPropsSection";
import type { ExternalPortalEntry } from "./drawerTypes";

export interface LocationInspectorFooterSectionsProps {
  mode: "editor" | "campaign";
  selectedLocation: LocationNode;
  allLocations: LocationNode[];
  allContainers?: readonly LocationContainer[];
  allEdges: LocationEdge[];
  externalPortals: ExternalPortalEntry[];
  parentContainerName: string | null;
  worldContext?: WorldPromptContext;
  isMutatingLocked: boolean;
  isLocationSavedInDb: boolean;
  unlockLore: boolean;
  revealedLoreIds: readonly string[];
  revealedPropIds: readonly string[];
  revealedEdgeIds?: readonly string[];
  worldArtifactLore: LoreNode[];
  propTransferTargets?: PropTransferTarget[];
  parties: PartyRecord[];
  characterStates: Record<string, CharacterStateSnapshot>;
  characterRecords: Record<string, CharacterRecord>;
  worldTimestamp: string | null;
  onPatchLocation: (locId: string, patch: Partial<LocationNode>) => void;
  onInspectEdgePair?: (edgeId: string, groupedEdgeIds?: string[]) => void;
  onDeleteEdge?: (edgeId: string) => void;
  onSaveCampaignLocationProps?: (
    locationId: string,
    props: LocationProp[]
  ) => Promise<void> | void;
  onTogglePropReveal?: (propId: string, revealed: boolean) => Promise<void> | void;
  onTransferProp?: (propId: string, holderId: string) => Promise<void> | void;
  onSaveCampaignLocationLore?: (
    locationId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onToggleLoreReveal?: (loreId: string, revealed: boolean) => Promise<void> | void;
  canConvertLocation?: (locId: string) => { allowed: boolean; reason?: string };
  canMoveOutToParent?: (
    kind: "location" | "container",
    id: string
  ) => { allowed: boolean; reason?: string; parentLabel?: string };
  canDeleteLocation?: (locId: string) => { allowed: boolean; reason?: string };
  onSetStartingLocation?: (locId: string) => void;
  onConvertToContainer?: (locId: string) => void;
  onMoveOutToParent?: (kind: "location" | "container", id: string) => void;
  onDeleteLocation?: (locId: string) => void;
}

export const LocationInspectorFooterSections: React.FC<
  LocationInspectorFooterSectionsProps
> = ({
  mode,
  selectedLocation,
  allLocations,
  allContainers = [],
  allEdges,
  externalPortals,
  parentContainerName,
  worldContext,
  isMutatingLocked,
  isLocationSavedInDb,
  unlockLore,
  revealedLoreIds,
  revealedPropIds,
  revealedEdgeIds = [],
  worldArtifactLore,
  propTransferTargets,
  parties,
  characterStates,
  characterRecords,
  worldTimestamp,
  onPatchLocation,
  onInspectEdgePair,
  onDeleteEdge,
  onSaveCampaignLocationProps,
  onTogglePropReveal,
  onTransferProp,
  onSaveCampaignLocationLore,
  onToggleLoreReveal,
  canConvertLocation,
  canMoveOutToParent,
  canDeleteLocation,
  onSetStartingLocation,
  onConvertToContainer,
  onMoveOutToParent,
  onDeleteLocation,
}) => (
  <>
      {/* External cross-boundary note (read-only awareness; edit distance/delete directly on edge labels!) */}
      {externalPortals.length > 0 && (
        <div
          style={{
            background: "var(--bg-panel)",
            border: "1px solid rgba(6, 182, 212, 0.3)",
            borderRadius: 6,
            padding: "7px 9px",
            fontSize: "0.71rem",
            display: "flex",
            flexDirection: "column",
            gap: 3,
          }}
        >
          <span style={{ fontWeight: 700, color: "#67e8f9", display: "flex", alignItems: "center", gap: 4 }}>
            <MapPin size={11} /> External Boundary Links ({externalPortals.length})
          </span>
          {externalPortals.map((ext) => (
            <div
              key={ext.edgeId}
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 6,
                color: "var(--text-secondary)",
              }}
            >
              <div style={{ minWidth: 0 }}>
                <span>
                  [{ext.compassDirection || "?"}] → {ext.destinationName} (
                  {ext.destinationContainerName},{" "}
                  {formatDistanceCompact(ext.distanceMeters)} ·{" "}
                  {formatTravelDuration(ext.distanceMeters, ext.speedModifier)}
                  {ext.isBlocked ? " · Blocked" : ""}
                  {ext.isUndiscoveredSecret
                    ? " · Secret"
                    : ext.isSecret
                    ? " · Discovered Secret"
                    : ""}
                  {ext.obstacles.length > 0
                    ? ` · ${ext.obstacles.join(", ")}`
                    : ""}
                  )
                </span>
                {ext.directionLabel && (
                  <div
                    style={{
                      fontSize: "0.66rem",
                      color: "var(--text-muted)",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                    title={ext.directionLabel}
                  >
                    via {ext.directionLabel}
                  </div>
                )}
              </div>
              <div style={{ display: "inline-flex", alignItems: "center", gap: 4, flexShrink: 0 }}>
                {!isMutatingLocked && onInspectEdgePair && (
                  <button
                    type="button"
                    className="btn"
                    title="Edit passage label & details"
                    aria-label={`Edit link to ${ext.destinationName}`}
                    style={{
                      padding: "1px 5px",
                      fontSize: "0.66rem",
                      flexShrink: 0,
                    }}
                    onClick={() => onInspectEdgePair(ext.edgeId)}
                  >
                    <Pencil size={10} />
                  </button>
                )}
                {mode === "editor" && !isMutatingLocked && onDeleteEdge && (
                  <button
                    type="button"
                    className="btn"
                    title="Remove external boundary link"
                    aria-label={`Remove link to ${ext.destinationName}`}
                    style={{
                      padding: "1px 5px",
                      fontSize: "0.66rem",
                      color: "#fb7185",
                      borderColor: "rgba(244, 63, 94, 0.35)",
                      flexShrink: 0,
                    }}
                    onClick={() => onDeleteEdge(ext.edgeId)}
                  >
                    <X size={10} />
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
      <MapPropsSection
        mode={mode}
        isMutatingLocked={isMutatingLocked}
        locationId={selectedLocation.id}
        locationName={selectedLocation.name}
        propsList={selectedLocation.props ?? []}
        savedInDb={isLocationSavedInDb}
        worldArtifactLore={worldArtifactLore}
        allLocations={allLocations}
        allContainers={allContainers}
        allEdges={allEdges}
        unlockLore={unlockLore}
        revealedPropIds={revealedPropIds}
        revealedEdgeIds={revealedEdgeIds}
        onDraftUpdate={
          mode === "editor"
            ? (nextProps) =>
                onPatchLocation(selectedLocation.id, { props: nextProps })
            : undefined
        }
        onCampaignSave={onSaveCampaignLocationProps}
        onTogglePropReveal={onTogglePropReveal}
        onTransferProp={onTransferProp}
        transferTargets={propTransferTargets}
      />
      <MapLoreSection
        mode={mode}
        isMutatingLocked={isMutatingLocked}
        targetId={selectedLocation.id}
        targetName={selectedLocation.name}
        worldId={selectedLocation.world_id}
        scopeLabel="Location Lore & Secrets"
        emptyText="No local lore attached to this location."
        loreList={selectedLocation.lore_nodes ?? []}
        canEditDraftLore={mode === "editor"}
        savedInDb={isLocationSavedInDb}
        onDraftUpdate={
          mode === "editor"
            ? (nextLore) =>
                onPatchLocation(selectedLocation.id, { lore_nodes: nextLore })
            : undefined
        }
        onCampaignSave={onSaveCampaignLocationLore}
        unlockLore={unlockLore}
        revealedLoreIds={revealedLoreIds}
        onToggleLoreReveal={onToggleLoreReveal}
        worldContext={worldContext}
        entityKind="location"
        parentContainerName={parentContainerName}
        targetSummary={selectedLocation.summary}
        targetDescription={selectedLocation.description}
        targetTags={selectedLocation.environmental_tags ?? []}
      />

      {mode === "campaign" &&
        unlockLore &&
        (parties.length > 0 || Object.keys(characterStates).length > 0) && (() => {
          const locNameMap: Record<string, string> = {};
          for (const l of allLocations) locNameMap[l.id] = l.name;
          const overlays = buildUnitMovementOverlays(
            parties,
            characterStates,
            characterRecords,
            allEdges
          ).filter(
            (ov) =>
              ov.plan.target_location_ids.includes(selectedLocation.id) ||
              (ov.plan.routine_entries?.some(
                (entry) => entry.location_id === selectedLocation.id
              ) ??
                false) ||
              (ov.plan.appointments?.some(
                (appt) => appt.location_id === selectedLocation.id
              ) ??
                false) ||
              ov.plan.waypoints.includes(selectedLocation.id) ||
              ov.inTransitEdge?.fromId === selectedLocation.id ||
              ov.inTransitEdge?.toId === selectedLocation.id
          );
          if (overlays.length === 0) return null;
          return (
            <div className="map-gm-routes-box">
              <div style={{ fontSize: "0.72rem", fontWeight: 600, color: "var(--accent-amber)", marginBottom: 4 }}>
                [GM] Active Off-Screen Routes Here
              </div>
              {overlays.map((ov) => (
                <div key={`${ov.unitKind}-${ov.unitId}`} style={{ fontSize: "0.72rem", color: "var(--text-secondary)", marginBottom: 4 }}>
                  <div>
                    • <strong>{ov.unitLabel}</strong> ({ov.unitKind}):{" "}
                    {evaluateClockPlanDisplay({
                      plan: ov.plan,
                      currentLocationId: ov.currentLocationId,
                      worldTimestamp: worldTimestamp ?? null,
                      edges: allEdges,
                      locNameById: locNameMap,
                    }).statusLabel}
                  </div>
                  {(ov.plan.mode === "routine" || ov.plan.route_suspended_by_appointment_id) && (ov.plan.appointments?.length ?? 0) > 0 && (
                    <div className="routine-stop-chips" style={{ marginTop: 2, paddingLeft: 10 }}>
                      {(ov.plan.appointments ?? []).map((appt, idx) => (
                        <span
                          key={appt.id || `appt-${idx}`}
                          className={`routine-stop-chip${appt.id === ov.plan.active_appointment_id || appt.status === "ongoing" || appt.status === "ongoing_partial" ? " routine-stop-chip--active" : ""}`}
                        >
                          {appt.scheduled_arrival_at}{" "}
                          {locNameMap[appt.location_id] || appt.location_id}
                          {appt.label ? ` (${appt.label})` : ""}
                          {appt.status && appt.status !== "pending" ? ` · ${formatAppointmentStatusLabel(appt, worldTimestamp).label}` : ""}
                        </span>
                      ))}
                    </div>
                  )}
                  {ov.plan.mode === "routine" && (ov.plan.routine_entries?.length ?? 0) > 0 && (
                    <div className="routine-stop-chips" style={{ marginTop: 2, paddingLeft: 10 }}>
                      {(ov.plan.routine_entries ?? []).map((entry, idx) => (
                        <span
                          key={`${entry.target_time}-${entry.location_id}-${idx}`}
                          className={`routine-stop-chip${idx === ov.plan.target_index ? " routine-stop-chip--active" : ""}`}
                        >
                          {entry.target_time}{" "}
                          {locNameMap[entry.location_id] || entry.location_id}
                          {entry.label ? ` (${entry.label})` : ""}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          );
        })()}

      {/* Touch-Accessible Location Actions (parity with right-click / Delete key) */}
      {!isMutatingLocked &&
        (onSetStartingLocation ||
          onConvertToContainer ||
          onMoveOutToParent ||
          onDeleteLocation) &&
        (() => {
          const convCheck = canConvertLocation
            ? canConvertLocation(selectedLocation.id)
            : { allowed: false };
          const moveOutCheck = canMoveOutToParent
            ? canMoveOutToParent("location", selectedLocation.id)
            : { allowed: false, parentLabel: "Parent" };
          const delCheck = canDeleteLocation
            ? canDeleteLocation(selectedLocation.id)
            : { allowed: true };
          return (
            <div className="map-drawer-actions">
              <div className="map-drawer-actions-label">Location Actions</div>
              <div className="map-drawer-actions-grid">
                {mode === "editor" &&
                  !selectedLocation.is_starting_location &&
                  onSetStartingLocation && (
                    <button
                      type="button"
                      className="btn"
                      onClick={() => onSetStartingLocation(selectedLocation.id)}
                    >
                      <Star size={13} color="#fbbf24" />
                      <span>Set as Starting Location</span>
                    </button>
                  )}
                {onConvertToContainer && (
                  <button
                    type="button"
                    className="btn"
                    disabled={!convCheck.allowed}
                    title={convCheck.reason}
                    onClick={() => {
                      if (convCheck.allowed) {
                        onConvertToContainer(selectedLocation.id);
                      }
                    }}
                  >
                    <Layers size={13} color="#fbbf24" />
                    <span>Convert to Container (L1)</span>
                  </button>
                )}
                {selectedLocation.container_id && onMoveOutToParent && (
                  <button
                    type="button"
                    className="btn"
                    disabled={!moveOutCheck.allowed}
                    title={moveOutCheck.reason}
                    onClick={() => {
                      if (moveOutCheck.allowed) {
                        onMoveOutToParent("location", selectedLocation.id);
                      }
                    }}
                  >
                    <ArrowUpRight size={13} />
                    <span>Move Out to {moveOutCheck.parentLabel ?? "Parent"}</span>
                  </button>
                )}
                {onDeleteLocation && (
                  <button
                    type="button"
                    className="btn map-drawer-action-danger"
                    disabled={!delCheck.allowed}
                    title={delCheck.reason}
                    onClick={() => {
                      if (delCheck.allowed) {
                        onDeleteLocation(selectedLocation.id);
                      }
                    }}
                  >
                    <Trash2 size={13} />
                    <span>
                      Delete Location
                      {!delCheck.allowed && delCheck.reason ? " (Locked)" : ""}
                    </span>
                  </button>
                )}
              </div>
              {!delCheck.allowed && delCheck.reason && (
                <div className="map-drawer-action-hint">{delCheck.reason}</div>
              )}
            </div>
          );
        })()}
  </>
);
