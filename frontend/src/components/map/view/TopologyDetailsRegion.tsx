import type React from "react";
import { useMemo } from "react";
import { ChevronUp, LogIn, X } from "lucide-react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  LocationContainer,
  LocationEdge,
  LocationLoreNodeDraft,
  LocationNode,
  LocationOverrideOptions,
  LocationProp,
  LoreNode,
  MechanicsTopicId,
  PartyRecord,
  WorldMediaItem,
} from "../../../types";
import { LocationOverrideButton } from "../../inspector/LocationOverrideButton";
import { MapDetailsDrawer, type WorldPromptContext } from "../MapDetailsDrawer";
import { resolveMapIconComponent } from "../mapIcons";
import type { PropTransferTarget } from "../MapPropsSection";
import type { ConsistencyReport } from "../spatialConsistency";
import type {
  ProjectedMapPresenceModel,
  VisibleMapPresenceModel,
} from "../../../utils/mapPresence";
import type { MapMoveController } from "../../../utils/mapMovementResolver";
import type { CampaignSpatialAccessContext } from "../../../utils/spatialAccessHelpers";
import {
  CONTAINER_DEPTH_LABELS,
  isEdgeRevealed,
  resolveBundleLinkPairs,
  resolveRevealedEdgePairs,
  type LinkPairInspectorData,
  type ProjectedDepthTopology,
  type ProjectedGhostEdge,
  type ProjectedGhostExternalNode,
  type SelectedEdgeState,
} from "../topologyProjection";
import type { EdgePairPatch } from "../topologySnapshotOps";
import type { IconBrowserTargetState } from "./TopologyDialogsHost";

export interface TopologyDetailsRegionProps {
  mode: "campaign" | "editor";
  isMobileViewport: boolean;
  isMobileSheetExpanded: boolean;
  setIsMobileSheetExpanded: React.Dispatch<React.SetStateAction<boolean>>;
  hasDetailsOpen: boolean;
  selectedLocation: LocationNode | null;
  selectedContainer: LocationContainer | null;
  selectedGhost: ProjectedGhostExternalNode | null;
  selectedGhostEdges: ProjectedGhostEdge[];
  selectedEdgePair: LinkPairInspectorData | null;
  selectedEdgeBundle: LinkPairInspectorData[] | null;
  selectedEdgeState: SelectedEdgeState | null;
  selectedGhostLocId: string | null;
  currentGhostOverrides?: Record<string, { x: number; y: number }>;
  projectedTopology: ProjectedDepthTopology;
  workingContainers: LocationContainer[];
  workingLocations: LocationNode[];
  workingEdges: LocationEdge[];
  locationMap: Map<string, LocationNode>;
  activeLoc: LocationNode | undefined;
  baselineSecretEdgeIds: Set<string>;
  baselineLocationIds: Set<string>;
  baselineContainerIds: Set<string>;
  revealedEdgeIds: readonly string[];
  revealedLoreIds: readonly string[];
  revealedPropIds: readonly string[];
  worldArtifactLore: LoreNode[];
  propTransferTargets?: PropTransferTarget[];
  usedMapIconKeys: string[];
  worldMedia: WorldMediaItem[];
  defaultStartingCharsByLocationId?: Record<string, string[]>;
  visitedContainerIds: string[];
  parties: PartyRecord[];
  characterStates: Record<string, CharacterStateSnapshot>;
  characterRecords: Record<string, CharacterRecord>;
  worldTimestamp: string | null;
  worldContext?: WorldPromptContext;
  effectiveMutatingLocked: boolean;
  unlockLore: boolean;
  coLocatedPartyNpcs: Array<{ id: string; name: string }>;
  isOverriding: boolean;
  consistencyReport: ConsistencyReport;
  clearAllSelection: () => void;
  patchLocation: (locId: string, patch: Partial<LocationNode>, pushUndo?: boolean) => void;
  patchContainer: (contId: string, patch: Partial<LocationContainer>, pushUndo?: boolean) => void;
  handlePatchEdgePair: (edgeId: string, patch: EdgePairPatch) => void;
  resetCoordinates: (kind: "location" | "container", id: string) => void;
  handleResetGhostCoords: (externalLocId: string) => void;
  handleDeleteEdge: (edgeId: string) => void;
  canDeleteEdge: (edgeId: string) => { allowed: boolean; reason?: string };
  selectEdgePair: (edgeId: string, returnBundleEdgeIds?: string[]) => void;
  selectEdgeBundle: (edgeIds: string[]) => void;
  onToggleEdgeReveal?: (edgeId: string, revealed: boolean) => Promise<void> | void;
  handleJumpToContainer: (targetContainerId: string | null, focusLocId?: string) => void;
  drillIntoContainer: (contId: string | null) => void;
  onOverrideLocation?: (
    locationId: string,
    options?: LocationOverrideOptions
  ) => Promise<void> | void;
  onSaveCampaignLocationLore?: (
    locationId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onSaveCampaignContainerLore?: (
    containerId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onToggleLoreReveal?: (loreId: string, revealed: boolean) => Promise<void> | void;
  onSaveCampaignLocationProps?: (
    locationId: string,
    props: LocationProp[]
  ) => Promise<void> | void;
  onTogglePropReveal?: (propId: string, revealed: boolean) => Promise<void> | void;
  onTransferProp?: (propId: string, holderId: string) => Promise<void> | void;
  setIconBrowserTarget: React.Dispatch<React.SetStateAction<IconBrowserTargetState | null>>;
  canDeleteLocation: (locId: string) => { allowed: boolean; reason?: string };
  canDeleteContainer: (contId: string) => { allowed: boolean; reason?: string };
  canConvertLocation: (locId: string) => { allowed: boolean; reason?: string };
  canMoveOutToParent: (
    kind: "location" | "container",
    id: string
  ) => { allowed: boolean; reason?: string; parentLabel?: string };
  handleDeleteLocation: (locId: string) => void;
  handleDeleteContainer: (contId: string) => void;
  onChangeContainerDepth?: (contId: string, nextDepth: 1 | 2 | 3 | 4) => void;
  handleSetStartingLocation: (locId: string) => void;
  handleConvertLocationToContainer: (locId: string) => void;
  handleMoveOutToParent: (kind: "location" | "container", id: string) => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  mapPresence?: VisibleMapPresenceModel;
  projectedPresence?: ProjectedMapPresenceModel;
  spatialAccessContext?: CampaignSpatialAccessContext | null;
  mapMove?: MapMoveController;
}

export const TopologyDetailsRegion: React.FC<TopologyDetailsRegionProps> = ({
  mode,
  isMobileViewport,
  isMobileSheetExpanded,
  setIsMobileSheetExpanded,
  hasDetailsOpen,
  selectedLocation,
  selectedContainer,
  selectedGhost,
  selectedGhostEdges,
  selectedEdgePair,
  selectedEdgeBundle,
  selectedEdgeState,
  selectedGhostLocId,
  currentGhostOverrides,
  projectedTopology,
  workingContainers,
  workingLocations,
  workingEdges,
  locationMap,
  activeLoc,
  baselineSecretEdgeIds,
  baselineLocationIds,
  baselineContainerIds,
  revealedEdgeIds,
  revealedLoreIds,
  revealedPropIds,
  worldArtifactLore,
  propTransferTargets,
  usedMapIconKeys,
  worldMedia,
  defaultStartingCharsByLocationId,
  visitedContainerIds,
  parties,
  characterStates,
  characterRecords,
  worldTimestamp,
  worldContext,
  effectiveMutatingLocked,
  unlockLore,
  coLocatedPartyNpcs,
  isOverriding,
  consistencyReport,
  clearAllSelection,
  patchLocation,
  patchContainer,
  handlePatchEdgePair,
  resetCoordinates,
  handleResetGhostCoords,
  handleDeleteEdge,
  canDeleteEdge,
  selectEdgePair,
  selectEdgeBundle,
  onToggleEdgeReveal,
  handleJumpToContainer,
  drillIntoContainer,
  onOverrideLocation,
  onSaveCampaignLocationLore,
  onSaveCampaignContainerLore,
  onToggleLoreReveal,
  onSaveCampaignLocationProps,
  onTogglePropReveal,
  onTransferProp,
  setIconBrowserTarget,
  canDeleteLocation,
  canDeleteContainer,
  canConvertLocation,
  canMoveOutToParent,
  handleDeleteLocation,
  handleDeleteContainer,
  onChangeContainerDepth,
  handleSetStartingLocation,
  handleConvertLocationToContainer,
  handleMoveOutToParent,
  onOpenMechanicsHelp,
  mapPresence,
  projectedPresence,
  spatialAccessContext = null,
  mapMove,
}) => {
  const selectedExternalPortals = useMemo(() => {
    if (!selectedLocation) return [];
    const revealedIdSet = new Set(revealedEdgeIds);
    const revealedPairs = resolveRevealedEdgePairs(workingEdges, revealedEdgeIds);
    return (projectedTopology.externalPortalsByLocationId[selectedLocation.id] ?? []).map(
      (ext) => ({
        edgeId: ext.edge.id,
        destinationName: ext.destination.name,
        destinationContainerName: ext.destinationContainerName ?? "World Root",
        directionLabel: ext.edge.direction_label,
        compassDirection: ext.edge.compass_direction,
        distanceMeters: ext.edge.distance_meters,
        speedModifier: ext.edge.speed_modifier,
        travelMode: ext.edge.travel_mode ?? null,
        obstacles: ext.edge.obstacles ?? [],
        isBlocked: Boolean(ext.edge.is_blocked),
        isSecret: Boolean(ext.edge.is_secret),
        isUndiscoveredSecret: Boolean(
          ext.edge.is_secret &&
            (mode !== "campaign" ||
              !isEdgeRevealed(ext.edge, revealedIdSet, revealedPairs))
        ),
      })
    );
  }, [
    selectedLocation,
    projectedTopology.externalPortalsByLocationId,
    workingEdges,
    revealedEdgeIds,
    mode,
  ]);

  const selectedContainerStats = useMemo(() => {
    if (!selectedContainer) return null;
    const stats = projectedTopology.visibleSupernodes.find(
      (s) => s.container.id === selectedContainer.id
    );
    return stats
      ? {
          descendantLocationCount: stats.descendantLocationCount,
          externalPortalsCount: stats.externalPortalsCount,
          hasActivePlayer: stats.hasActivePlayer,
        }
      : null;
  }, [selectedContainer, projectedTopology.visibleSupernodes]);

  return (() => {
          const detailsDrawerEl = hasDetailsOpen ? (
            <MapDetailsDrawer
              mode={mode}
              selectedLocation={selectedLocation}
              selectedContainer={selectedContainer}
              selectedGhost={selectedGhost}
              selectedGhostEdges={selectedGhostEdges}
              selectedEdgePair={selectedEdgePair}
              selectedEdgeBundle={selectedEdgeBundle}
              returnBundleEdgeIds={
                selectedEdgeState?.kind === "pair"
                  ? selectedEdgeState.returnBundleEdgeIds
                  : undefined
              }
              revealedEdgeIds={revealedEdgeIds}
              allEdges={workingEdges}
              isEdgeSavedSecretInDb={
                selectedEdgePair
                  ? baselineSecretEdgeIds.has(selectedEdgePair.primary.id) ||
                    Boolean(
                      selectedEdgePair.reciprocal &&
                        baselineSecretEdgeIds.has(selectedEdgePair.reciprocal.id)
                    )
                  : false
              }
              hasGhostOverride={Boolean(
                selectedGhostLocId && currentGhostOverrides?.[selectedGhostLocId]
              )}
              containers={workingContainers}
              allLocations={workingLocations}
              dynamicPortalIds={projectedTopology.dynamicPortalIds}
              externalPortals={selectedExternalPortals}
              containerStats={selectedContainerStats}
              activeLocId={activeLoc?.id}
              worldTimestamp={worldTimestamp}
              worldContext={worldContext}
              isMutatingLocked={effectiveMutatingLocked}
              isLocationSavedInDb={
                selectedLocation
                  ? baselineLocationIds.has(selectedLocation.id)
                  : false
              }
              isContainerSavedInDb={
                selectedContainer
                  ? baselineContainerIds.has(selectedContainer.id)
                  : false
              }
              depthLabels={CONTAINER_DEPTH_LABELS}
              onClose={() => {
                if (isMobileViewport) {
                  setIsMobileSheetExpanded(false);
                } else {
                  clearAllSelection();
                }
              }}
              onPatchLocation={patchLocation}
              onPatchContainer={patchContainer}
              onPatchEdgePair={handlePatchEdgePair}
              onResetCoordinates={resetCoordinates}
              onResetGhostCoords={handleResetGhostCoords}
              onDeleteEdge={handleDeleteEdge}
              canDeleteEdge={canDeleteEdge}
              onInspectEdgePair={(edgeId, groupedEdgeIds) => {
                if (groupedEdgeIds && groupedEdgeIds.length > 0) {
                  const pairs = resolveBundleLinkPairs(groupedEdgeIds, workingEdges);
                  if (pairs.length > 1) {
                    selectEdgeBundle(groupedEdgeIds);
                    return;
                  }
                }
                selectEdgePair(edgeId);
              }}
              onSelectEdgePair={selectEdgePair}
              onBackToBundle={
                selectedEdgeState?.kind === "pair" &&
                selectedEdgeState.returnBundleEdgeIds &&
                selectedEdgeState.returnBundleEdgeIds.length > 0
                  ? () =>
                      selectEdgeBundle(
                        selectedEdgeState.returnBundleEdgeIds ?? []
                      )
                  : undefined
              }
              onToggleEdgeReveal={onToggleEdgeReveal}
              onJumpToContainer={handleJumpToContainer}
              onDrillIntoContainer={(cid) => {
                setIsMobileSheetExpanded(false);
                drillIntoContainer(cid);
              }}
              coLocatedPartyNpcs={coLocatedPartyNpcs}
              onOverrideLocation={onOverrideLocation}
              isOverriding={isOverriding}
              onSaveCampaignLocationLore={onSaveCampaignLocationLore}
              onSaveCampaignContainerLore={onSaveCampaignContainerLore}
              unlockLore={unlockLore}
              revealedLoreIds={revealedLoreIds}
              onToggleLoreReveal={onToggleLoreReveal}
              revealedPropIds={revealedPropIds}
              worldArtifactLore={worldArtifactLore}
              propTransferTargets={propTransferTargets}
              onSaveCampaignLocationProps={onSaveCampaignLocationProps}
              onTogglePropReveal={onTogglePropReveal}
              onTransferProp={onTransferProp}
              usedIconKeys={usedMapIconKeys}
              onOpenIconBrowser={(target) => {
                if (!effectiveMutatingLocked) setIconBrowserTarget(target);
              }}
              worldMedia={worldMedia}
              defaultStartingCharsByLocationId={defaultStartingCharsByLocationId}
              visitedContainerIds={visitedContainerIds}
              parties={parties}
              characterStates={characterStates}
              characterRecords={characterRecords}
              canDeleteLocation={canDeleteLocation}
              canDeleteContainer={canDeleteContainer}
              canConvertLocation={canConvertLocation}
              canMoveOutToParent={canMoveOutToParent}
              onDeleteLocation={handleDeleteLocation}
              onDeleteContainer={handleDeleteContainer}
              onChangeContainerDepth={onChangeContainerDepth}
              onSetStartingLocation={handleSetStartingLocation}
              onConvertToContainer={handleConvertLocationToContainer}
              onMoveOutToParent={handleMoveOutToParent}
              onOpenMechanicsHelp={onOpenMechanicsHelp}
              consistencyReport={consistencyReport}
              mapPresence={mapPresence}
              projectedPresence={projectedPresence}
              spatialAccessContext={spatialAccessContext}
              mapMove={mapMove}
            />
          ) : null;

          if (isMobileViewport) {
            if (!hasDetailsOpen) return null;

            const peekName = selectedContainer
              ? selectedContainer.name
              : selectedGhost
              ? selectedGhost.destination.name
              : selectedEdgeBundle
              ? `Boundary Passages (${selectedEdgeBundle.length})`
              : selectedEdgePair
              ? `${
                  locationMap.get(selectedEdgePair.primary.from_location_id)?.name ??
                  selectedEdgePair.primary.from_location_id
                } ${selectedEdgePair.reciprocal ? "↔" : "→"} ${
                  locationMap.get(selectedEdgePair.primary.to_location_id)?.name ??
                  selectedEdgePair.primary.to_location_id
                }`
              : selectedLocation?.name ?? "";
            const isSelectedLocSavedInDb = Boolean(
              selectedLocation &&
                baselineLocationIds.has(selectedLocation.id) &&
                !selectedLocation.id.startsWith("new_")
            );
            const peekBadge = selectedContainer
              ? `L${selectedContainer.depth}`
              : selectedGhost
              ? "Portal"
              : selectedEdgeBundle
              ? "Bundle"
              : selectedEdgePair
              ? "Link"
              : selectedLocation?.id === activeLoc?.id
              ? mode === "campaign"
                ? "Current"
                : "Start"
              : "Location";
            const PeekIcon = selectedContainer
              ? resolveMapIconComponent(
                  selectedContainer.icon,
                  "container",
                  selectedContainer.depth
                )
              : selectedGhost
              ? resolveMapIconComponent(
                  selectedGhost.destination.icon,
                  "location"
                )
              : resolveMapIconComponent(
                  selectedLocation?.icon,
                  "location"
                );

            return (
              <>
                {!isMobileSheetExpanded && (
                  <div
                    className="map-mobile-peek-bar"
                    role="region"
                    aria-label="Selected map element"
                  >
                    <button
                      type="button"
                      className="map-mobile-peek-main"
                      onClick={() => setIsMobileSheetExpanded(true)}
                      aria-label={`Inspect ${peekName}`}
                    >
                      <PeekIcon
                        size={15}
                        color={
                          selectedContainer ||
                          selectedLocation?.id === activeLoc?.id
                            ? "#fbbf24"
                            : "#22d3ee"
                        }
                        style={{ flexShrink: 0 }}
                      />
                      <span className="map-mobile-peek-name">{peekName}</span>
                      <span className="badge map-mobile-peek-badge">
                        {peekBadge}
                      </span>
                    </button>

                    <div className="map-mobile-peek-actions">
                      {selectedContainer && (
                        <button
                          type="button"
                          className="btn btn-cyan map-mobile-peek-cta"
                          onClick={() => drillIntoContainer(selectedContainer.id)}
                        >
                          <LogIn size={13} />
                          <span>Enter</span>
                        </button>
                      )}
                      {selectedGhost && (
                        <button
                          type="button"
                          className="btn btn-cyan map-mobile-peek-cta"
                          onClick={() =>
                            handleJumpToContainer(
                              selectedGhost.destination.container_id ?? null,
                              selectedGhost.destination.id
                            )
                          }
                        >
                          <LogIn size={13} />
                          <span>Jump</span>
                        </button>
                      )}
                      {selectedLocation &&
                        !selectedContainer &&
                        !selectedGhost &&
                        mode === "campaign" &&
                        selectedLocation.id !== activeLoc?.id &&
                        isSelectedLocSavedInDb &&
                        (onOverrideLocation || mapMove) && (() => {
                          const moveAction =
                            mapMove?.resolveAction(selectedLocation.id) ?? null;
                          return (
                            <div className="map-mobile-peek-override">
                              <LocationOverrideButton
                                targetLocationId={selectedLocation.id}
                                targetLocationName={selectedLocation.name}
                                coLocatedPartyNpcs={coLocatedPartyNpcs}
                                disabled={
                                  isOverriding ||
                                  effectiveMutatingLocked ||
                                  !onOverrideLocation
                                }
                                isPending={isOverriding}
                                inline
                                menuPlacement="up"
                                onOverride={onOverrideLocation ?? (() => {})}
                                moveAction={moveAction}
                                onExecuteMove={() =>
                                  mapMove?.executeMove(selectedLocation.id, {
                                    fromFullMap: true,
                                  })
                                }
                                isMoveBusy={mapMove?.isMoveBusy}
                              />
                            </div>
                          );
                        })()}
                      <button
                        type="button"
                        className="btn map-mobile-peek-btn"
                        onClick={() => setIsMobileSheetExpanded(true)}
                        aria-label="Open details"
                        title="Open details"
                      >
                        <ChevronUp size={15} />
                        <span>Details</span>
                      </button>
                      <button
                        type="button"
                        className="btn map-mobile-peek-dismiss"
                        onClick={clearAllSelection}
                        aria-label="Clear selection"
                        title="Clear selection"
                      >
                        <X size={14} />
                      </button>
                    </div>
                  </div>
                )}

                {isMobileSheetExpanded && (
                  <>
                    <div
                      className="map-mobile-sheet-backdrop"
                      onClick={() => setIsMobileSheetExpanded(false)}
                    />
                    <div
                      className="map-mobile-details-sheet"
                      role="dialog"
                      aria-label="Map Element Details Sheet"
                    >
                      {detailsDrawerEl}
                    </div>
                  </>
                )}
              </>
            );
          }

          return hasDetailsOpen ? (
            detailsDrawerEl
          ) : (
            <div
              aria-label="Map Element Details Placeholder"
              className="map-details-placeholder"
            >
              <strong style={{ color: "var(--text-secondary)", fontSize: "0.8rem" }}>
                No Map Element Selected
              </strong>
              <span>
                Click any location, container, link, or external ghost destination to inspect its details.
              </span>
              <span style={{ fontSize: "0.7rem" }}>
                Double-click a container card to enter it, or double-click a link distance badge to edit distance quickly.
              </span>
            </div>
          );
        })();
};
