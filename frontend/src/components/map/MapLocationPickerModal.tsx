import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, ArrowRight, Check, ChevronRight, FolderOpen, RotateCcw, Search, Trash2, X } from "lucide-react";
import type {
  CompassDirection,
  FastTravelRouteSummary,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
} from "../../types";
import { useModalDialog } from "../../hooks/useModalDialog";
import { useOverlayBackHandler } from "../../hooks/useOverlayBackHandler";
import { getViewportTier } from "../../utils/campaignLayout";
import { isImeComposing } from "../../utils/keyboard";
import {
  buildRevealedEdgeSetAndPairs,
  computeNonSecretReachableLocationIds,
  isMovementEdgeRevealed,
} from "../../utils/movementHelpers";
import { computeRouteLegEstimate, formatTravelMinutesCompact } from "../../utils/scheduleHelpers";
import {
  resolveUnitTraversableEdges,
  type AccessCapableItem,
  type CampaignSpatialAccessContext,
} from "../../utils/spatialAccessHelpers";
import { filterAndRankMapSearchResults } from "./mapSearch";
import { CONTAINER_CARD_HALF_H, CONTAINER_CARD_HALF_W } from "./mapGeometry";
import {
  computeFullMapCoords,
  computeGhostNodeCoords,
  projectTopologyForDepth,
} from "./topologyProjection";
import { SpatialTopologyCanvas } from "./SpatialTopologyCanvas";
import { CanvasPickerPreviewLayer } from "./canvas/CanvasPickerPreviewLayer";

export interface MapLocationPickerModalProps {
  isOpen: boolean;
  pickerMode: "single" | "multi";
  title?: string;
  confirmLabel?: string;
  warningBanner?: React.ReactNode;
  disallowOriginConfirmation?: boolean;
  originLocationId?: string | null;
  playerLocationId?: string | null;
  initialSelectedLocationIds?: string[];
  unitSpeedModifier?: number;
  locations: LocationNode[];
  containers: LocationContainer[];
  edges: LocationEdge[];
  unlockLore: boolean;
  revealedEdgeIds?: string[];
  visitedLocationIds?: string[];
  knownSecretLinks?: MovementLinkOverride[];
  bypassBlockedLinks?: MovementLinkOverride[];
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  unitKeyItems?: readonly AccessCapableItem[];
  disabledLocationIds?: ReadonlySet<string>;
  disabledReasonByLocationId?: ReadonlyMap<string, string>;
  dimmedContainerIds?: ReadonlySet<string>;
  fastTravelRoutesByLocationId?: ReadonlyMap<string, FastTravelRouteSummary>;
  getSelectionWarning?: (locationId: string) => string | null;
  onConfirmSingle?: (locationId: string) => void;
  onConfirmMulti?: (locationIds: string[]) => void;
  onCancel: () => void;
}

const NOOP = () => {};

export const MapLocationPickerModal: React.FC<MapLocationPickerModalProps> = ({
  isOpen,
  pickerMode,
  title,
  confirmLabel,
  warningBanner,
  disallowOriginConfirmation = false,
  originLocationId,
  playerLocationId,
  initialSelectedLocationIds = [],
  unitSpeedModifier = 1.0,
  locations,
  containers,
  edges,
  unlockLore,
  revealedEdgeIds = [],
  visitedLocationIds = [],
  knownSecretLinks = [],
  bypassBlockedLinks = [],
  edgeBlockOverrides = null,
  unitKeyItems = [],
  disabledLocationIds,
  disabledReasonByLocationId,
  dimmedContainerIds,
  fastTravelRoutesByLocationId,
  getSelectionWarning,
  onConfirmSingle,
  onConfirmMulti,
  onCancel,
}) => {
  const { requestClose } = useOverlayBackHandler({
    isOpen,
    onClose: onCancel,
    id: "map-location-picker",
    priority: 20,
  });
  const pickerDialogRef = useRef<HTMLDivElement>(null);
  useModalDialog({
    isOpen,
    onClose: requestClose,
    dialogRef: pickerDialogRef,
  });

  const [searchQuery, setSearchQuery] = useState("");
  const [currentContainerId, setCurrentContainerId] = useState<string | null>(null);
  const [selectedLocId, setSelectedLocId] = useState<string | null>(
    pickerMode === "single" ? (initialSelectedLocationIds[0] ?? null) : null
  );
  const [pickedIds, setPickedIds] = useState<string[]>(
    pickerMode === "multi" ? initialSelectedLocationIds : []
  );
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [hoveredNodeKey, setHoveredNodeKey] = useState<string | null>(null);

  const svgRef = useRef<SVGSVGElement>(null!);
  const canvasWrapRef = useRef<HTMLDivElement>(null!);
  const viewportGroupRef = useRef<SVGGElement>(null!);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const panDragRef = useRef({
    active: false,
    moved: false,
    button: 0,
    startClientX: 0,
    startClientY: 0,
    origPanX: 0,
    origPanY: 0,
  });

  const { filteredLocations, filteredContainers, filteredEdges } = useMemo(() => {
    if (unlockLore) {
      return { filteredLocations: locations, filteredContainers: containers, filteredEdges: edges };
    }
    const reachable = computeNonSecretReachableLocationIds(locations, edges, {
      revealedEdgeIds,
      visitedLocationIds,
      currentLocationId: playerLocationId ?? undefined,
    });
    const locs = locations.filter((l) => reachable.has(l.id));
    const allowedLocIds = new Set(locs.map((l) => l.id));
    const { revealedIds, revealedPairs } = buildRevealedEdgeSetAndPairs(edges, revealedEdgeIds);
    const contById = new Map(containers.map((c) => [c.id, c]));
    const visibleContIds = new Set<string>();
    for (const loc of locs) {
      let cid = loc.container_id ?? null;
      while (cid && !visibleContIds.has(cid)) {
        visibleContIds.add(cid);
        cid = contById.get(cid)?.parent_container_id ?? null;
      }
    }
    return {
      filteredLocations: locs,
      filteredContainers: containers.filter((c) => visibleContIds.has(c.id)),
      filteredEdges: edges.filter(
        (e) =>
          allowedLocIds.has(e.from_location_id) &&
          allowedLocIds.has(e.to_location_id) &&
          isMovementEdgeRevealed(e, revealedIds, revealedPairs)
      ),
    };
  }, [locations, containers, edges, unlockLore, playerLocationId, revealedEdgeIds, visitedLocationIds]);

  const locById = useMemo(() => new Map(filteredLocations.map((l) => [l.id, l])), [filteredLocations]);
  const safeOriginLocationId = useMemo(
    () => (originLocationId && locById.has(originLocationId) ? originLocationId : null),
    [originLocationId, locById]
  );

  const openResetContextRef = useRef({
    initialSelectedLocationIds,
    locById,
    pickerMode,
    playerLocationId,
    safeOriginLocationId,
  });
  openResetContextRef.current = {
    initialSelectedLocationIds,
    locById,
    pickerMode,
    playerLocationId,
    safeOriginLocationId,
  };

  // Reset picker session when opened
  useEffect(() => {
    if (!isOpen) return;
    const ctx = openResetContextRef.current;
    setSearchQuery("");
    if (ctx.pickerMode === "single") {
      const initId = ctx.initialSelectedLocationIds[0] ?? null;
      const initLoc = initId ? ctx.locById.get(initId) ?? null : null;
      setSelectedLocId(initLoc ? initLoc.id : null);
      setCurrentContainerId(initLoc?.container_id ?? null);
      setPickedIds([]);
    } else {
      const visiblePicked = ctx.initialSelectedLocationIds.filter((id) =>
        ctx.locById.has(id)
      );
      setPickedIds(visiblePicked);
      const focusId =
        visiblePicked[visiblePicked.length - 1] ??
        ctx.playerLocationId ??
        ctx.safeOriginLocationId;
      const focusLoc = focusId ? ctx.locById.get(focusId) ?? null : null;
      setCurrentContainerId(focusLoc?.container_id ?? null);
      setSelectedLocId(null);
    }
    setZoom(1);
    setPan({ x: 0, y: 0 });
    const isMobile =
      typeof window !== "undefined" && getViewportTier(window.innerWidth) === "mobile";
    if (!isMobile) {
      searchInputRef.current?.focus({ preventScroll: true });
    }
  }, [isOpen]);

  const projectedTopology = useMemo(
    () =>
      projectTopologyForDepth(
        currentContainerId,
        filteredContainers,
        filteredLocations,
        filteredEdges,
        safeOriginLocationId ?? undefined,
        undefined,
        { mode: "campaign", unlockLore, revealedEdgeIds }
      ),
    [currentContainerId, filteredContainers, filteredLocations, filteredEdges, safeOriginLocationId, unlockLore, revealedEdgeIds]
  );

  const fullMapCoords = useMemo(() => {
    const pseudoNodes: LocationNode[] = [
      ...projectedTopology.visibleLocations,
      ...projectedTopology.visibleSupernodes.map((sn) => ({
        id: sn.container.id,
        world_id: sn.container.world_id,
        name: sn.container.name,
        summary: sn.container.description,
        description: sn.container.description,
        environmental_tags: sn.container.environmental_tags,
        is_starting_location: false,
        ui_x: sn.container.ui_x ?? null,
        ui_y: sn.container.ui_y ?? null,
      })),
    ];
    const pseudoEdges: LocationEdge[] = projectedTopology.projectedEdges.map((pe) => ({
      ...pe.rawEdge,
      id: pe.id,
      from_location_id: pe.sourceNodeId,
      to_location_id: pe.targetNodeId,
    }));
    return computeFullMapCoords(pseudoNodes, pseudoEdges, projectedTopology.anchorNodeId);
  }, [projectedTopology]);

  const ghostCoords = useMemo(() => {
    const footprints: Record<string, { halfW: number; halfH: number }> = {};
    for (const sn of projectedTopology.visibleSupernodes) {
      footprints[sn.container.id] = { halfW: CONTAINER_CARD_HALF_W, halfH: CONTAINER_CARD_HALF_H };
    }
    return computeGhostNodeCoords(
      projectedTopology.ghostExternalNodes,
      projectedTopology.ghostEdges,
      fullMapCoords,
      projectedTopology.currentContainer?.ghost_coords,
      footprints
    );
  }, [projectedTopology, fullMapCoords]);

  const searchResults = useMemo(
    () =>
      filterAndRankMapSearchResults({
        query: searchQuery,
        locations: filteredLocations,
        containers: filteredContainers,
      }).filter((m) => m.kind === "location"),
    [searchQuery, filteredLocations, filteredContainers]
  );

  const effectiveFilteredEdges = useMemo(
    () =>
      resolveUnitTraversableEdges({
        edges: filteredEdges,
        edgeBlockOverrides,
        unitItems: unitKeyItems,
        unitBypassLinks: bypassBlockedLinks,
      }),
    [filteredEdges, edgeBlockOverrides, unitKeyItems, bypassBlockedLinks]
  );

  const pickerSpatialAccessContext = useMemo<CampaignSpatialAccessContext | null>(() => {
    const hasOverrides = Boolean(
      edgeBlockOverrides && Object.keys(edgeBlockOverrides).length > 0
    );
    if (!hasOverrides && unitKeyItems.length === 0 && bypassBlockedLinks.length === 0) {
      return null;
    }
    return {
      edgeBlockOverrides: edgeBlockOverrides ?? {},
      playerItems: [...unitKeyItems],
      playerBypassBlockedLinks: [...bypassBlockedLinks],
      activePartyEscortItems: [],
      activePartyEscortBypassLinks: [],
    };
  }, [edgeBlockOverrides, unitKeyItems, bypassBlockedLinks]);

  const selectedSingleLoc = selectedLocId ? (locById.get(selectedLocId) ?? null) : null;
  const activePreviewIds = pickerMode === "multi" ? pickedIds : selectedLocId ? [selectedLocId] : [];
  const legFromId =
    pickerMode === "multi"
      ? (pickedIds[pickedIds.length - 1] ?? safeOriginLocationId)
      : safeOriginLocationId;
  const singleEstimate = useMemo(() => {
    if (pickerMode !== "single" || !selectedLocId) return null;
    if (fastTravelRoutesByLocationId) {
      const route = fastTravelRoutesByLocationId.get(selectedLocId);
      return route
        ? {
            reachable: true,
            travelMinutes: route.travelMinutes,
            hops: route.hops,
            pathLocationIds: route.pathLocationIds,
          }
        : { reachable: false, travelMinutes: 0, hops: 0, pathLocationIds: [] };
    }
    return computeRouteLegEstimate({
      fromId: safeOriginLocationId,
      toId: selectedLocId,
      edges: effectiveFilteredEdges,
      unlockLore,
      revealedEdgeIds,
      knownSecretLinks,
      bypassBlockedLinks,
      unitSpeedModifier,
    });
  }, [pickerMode, safeOriginLocationId, selectedLocId, fastTravelRoutesByLocationId, effectiveFilteredEdges, unlockLore, revealedEdgeIds, knownSecretLinks, bypassBlockedLinks, unitSpeedModifier]);

  const multiEstimate = useMemo(() => {
    if (pickerMode !== "multi" || pickedIds.length === 0) return null;
    let totalMinutes = 0;
    let totalHops = 0;
    let allReachable = true;
    const chain = [safeOriginLocationId, ...pickedIds].filter(Boolean) as string[];
    if (chain.length < 2) {
      return { totalMinutes: 0, totalHops: 0, allReachable: true };
    }
    for (let i = 0; i < chain.length - 1; i++) {
      const leg = computeRouteLegEstimate({
        fromId: chain[i],
        toId: chain[i + 1],
        edges: effectiveFilteredEdges,
        unlockLore,
        revealedEdgeIds,
        knownSecretLinks,
        bypassBlockedLinks,
        unitSpeedModifier,
      });
      if (!leg.reachable) {
        allReachable = false;
      } else {
        totalMinutes += leg.travelMinutes;
        totalHops += leg.hops;
      }
    }
    return { totalMinutes, totalHops, allReachable };
  }, [pickerMode, pickedIds, safeOriginLocationId, effectiveFilteredEdges, unlockLore, revealedEdgeIds, knownSecretLinks, bypassBlockedLinks, unitSpeedModifier]);

  const handleSelectOrAppendLocation = (locationId: string) => {
    if (!locById.has(locationId)) return;
    setSelectedLocId(locationId);
    if (pickerMode === "multi") {
      setPickedIds((prev) =>
        prev[prev.length - 1] === locationId ? prev : [...prev, locationId]
      );
    }
  };

  const handlePickSearchResult = (locationId: string) => {
    const loc = locById.get(locationId);
    if (!loc) return;
    setCurrentContainerId(loc.container_id ?? null);
    setPan({ x: 0, y: 0 });
    handleSelectOrAppendLocation(locationId);
    setSearchQuery("");
  };

  const canConfirmSingle = useCallback(
    (locId: string | null): locId is string =>
      Boolean(
        locId &&
          locById.has(locId) &&
          (!disallowOriginConfirmation || locId !== safeOriginLocationId) &&
          !disabledLocationIds?.has(locId)
      ),
    [locById, disallowOriginConfirmation, safeOriginLocationId, disabledLocationIds]
  );

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (
        !isImeComposing(e) &&
        e.key === "Enter" &&
        pickerMode === "single" &&
        canConfirmSingle(selectedLocId) &&
        !(e.target instanceof HTMLInputElement && searchResults.length > 0)
      ) {
        e.preventDefault();
        e.stopPropagation();
        onConfirmSingle?.(selectedLocId);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [isOpen, pickerMode, selectedLocId, searchResults.length, canConfirmSingle, onConfirmSingle]);

  const emptyOccupiedSlots = useMemo(() => new Map<string, Set<CompassDirection>>(), []);

  if (!isOpen) return null;

  const isMobileViewport =
    typeof window !== "undefined" && getViewportTier(window.innerWidth) === "mobile";
  const isSameAsOriginBlocked = Boolean(
    disallowOriginConfirmation &&
      selectedSingleLoc &&
      selectedSingleLoc.id === safeOriginLocationId
  );
  const selectedDisabledReason =
    pickerMode === "single" &&
    selectedSingleLoc &&
    disabledLocationIds?.has(selectedSingleLoc.id)
      ? disabledReasonByLocationId?.get(selectedSingleLoc.id) ?? "Unavailable"
      : null;
  const selectionWarning =
    pickerMode === "single" &&
    selectedSingleLoc &&
    !disabledLocationIds?.has(selectedSingleLoc.id)
      ? (getSelectionWarning?.(selectedSingleLoc.id) ?? null)
      : null;

  const modalMarkup = (
    <div
      className="modal-backdrop map-picker-backdrop"
      onClick={(e) => {
        e.stopPropagation();
        requestClose();
      }}
    >
      <div
        ref={pickerDialogRef}
        tabIndex={-1}
        className="modal-panel map-picker-modal"
        role="dialog"
        aria-modal="true"
        aria-label={title || (pickerMode === "multi" ? "Pick Route Stops on Map" : "Select Location on Map")}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="map-picker-header">
          <div className="map-picker-title-row">
            <h3>{title || (pickerMode === "multi" ? "Pick Route Stops" : "Pick Destination")}</h3>
            <button type="button" className="icon-btn-sm" onClick={requestClose} aria-label="Close map picker">
              <X size={16} />
            </button>
          </div>
          <div className="map-picker-controls">
            <div className="map-picker-search-wrap">
              <Search size={14} />
              <input
                ref={searchInputRef}
                type="search"
                className="map-picker-search-input"
                placeholder="Search locations by name..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (!isImeComposing(e) && e.key === "Enter") {
                    e.preventDefault();
                    e.stopPropagation();
                    if (searchResults.length > 0) {
                      const topId = searchResults[0].id;
                      if (pickerMode === "single") {
                        if (canConfirmSingle(topId)) {
                          onConfirmSingle?.(topId);
                        } else {
                          handlePickSearchResult(topId);
                        }
                      } else {
                        handlePickSearchResult(topId);
                      }
                    }
                  }
                }}
              />
              {searchResults.length > 0 && (
                <div className="map-picker-search-results" role="listbox">
                  {searchResults.slice(0, 12).map((res) => {
                    const isDisabled = Boolean(disabledLocationIds?.has(res.id));
                    const disabledReason = isDisabled
                      ? (disabledReasonByLocationId?.get(res.id) ?? "Unavailable")
                      : null;
                    return (
                      <button
                        key={res.key}
                        type="button"
                        aria-disabled={isDisabled || undefined}
                        className={`map-picker-search-item${isDisabled ? " map-picker-search-item--disabled" : ""}`}
                        onClick={() => handlePickSearchResult(res.id)}
                      >
                        <span className="map-picker-search-name">{res.name}</span>
                        {res.breadcrumb && (
                          <span className="map-picker-search-crumb">{res.breadcrumb}</span>
                        )}
                        {disabledReason && (
                          <span className="map-picker-search-reason">{disabledReason}</span>
                        )}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
            <nav className="map-picker-breadcrumbs" aria-label="Map hierarchy">
              <button
                type="button"
                className={`map-picker-crumb ${currentContainerId === null ? "is-active" : ""}`}
                onClick={() => setCurrentContainerId(null)}
              >
                <FolderOpen size={12} /> World
              </button>
              {projectedTopology.breadcrumbs.map((crumb) => (
                <React.Fragment key={crumb.id}>
                  <ChevronRight size={12} className="muted" />
                  <button
                    type="button"
                    className={`map-picker-crumb ${currentContainerId === crumb.id ? "is-active" : ""}`}
                    onClick={() => setCurrentContainerId(crumb.id)}
                  >
                    {crumb.name}
                  </button>
                </React.Fragment>
              ))}
            </nav>
          </div>
        </header>

        {warningBanner && (
          <div className="map-picker-warning-banner" role="note">
            <AlertTriangle size={14} aria-hidden="true" />
            <span>{warningBanner}</span>
          </div>
        )}

        <div className="map-picker-canvas-wrap" ref={canvasWrapRef}>
          <SpatialTopologyCanvas
            mode="campaign"
            canvasWrapRef={canvasWrapRef}
            svgRef={svgRef}
            viewportGroupRef={viewportGroupRef}
            panDragRef={panDragRef}
            zoom={zoom}
            setZoom={setZoom}
            pan={pan}
            setPan={setPan}
            nodeDrag={null}
            setNodeDrag={NOOP}
            linkDrag={null}
            setLinkDrag={NOOP}
            hoveredNodeKey={hoveredNodeKey}
            setHoveredNodeKey={setHoveredNodeKey}
            projectedTopology={projectedTopology}
            workingEdges={filteredEdges}
            locationMap={locById}
            fullMapCoords={fullMapCoords}
            ghostCoords={ghostCoords}
            selectedContainer={null}
            selectedLocation={selectedSingleLoc}
            activeLoc={safeOriginLocationId ? locById.get(safeOriginLocationId) : undefined}
            activeNeighborIds={new Set()}
            unreachableSet={new Set()}
            occupiedSlotsByLocId={emptyOccupiedSlots}
            isMutatingLocked={true}
            inlineEdgeEdit={null}
            setInlineEdgeEdit={NOOP}
            statusNotice={null}
            setStatusNotice={NOOP}
            setSelectedLocId={(val) => {
              const next = typeof val === "function" ? val(selectedLocId) : val;
              setSelectedLocId(next);
            }}
            setSelectedContainerId={NOOP}
            setContextMenu={NOOP}
            openContextMenuAt={NOOP}
            handleUpdateEdgeDistance={NOOP}
            handleDeleteEdge={NOOP}
            handleDeleteEdgeGroup={NOOP}
            drillIntoContainer={(cid) => {
              setCurrentContainerId(cid);
              setPan({ x: 0, y: 0 });
            }}
            isMobileViewport={isMobileViewport}
            unlockLore={unlockLore}
            spatialAccessContext={pickerSpatialAccessContext}
            pickerMode={true}
            pickerDisabledLocationIds={disabledLocationIds}
            pickerDisabledReasonByLocationId={disabledReasonByLocationId}
            pickerDimmedContainerIds={dimmedContainerIds}
            onPickerLocationClick={handleSelectOrAppendLocation}
            onPickerLocationDoubleClick={
              pickerMode === "single"
                ? (locId) => {
                    if (canConfirmSingle(locId)) onConfirmSingle?.(locId);
                  }
                : undefined
            }
            pickerPreviewOverlay={
              <CanvasPickerPreviewLayer
                originLocationId={safeOriginLocationId}
                pickedLocationIds={activePreviewIds}
                edges={effectiveFilteredEdges}
                unlockLore={unlockLore}
                revealedEdgeIds={revealedEdgeIds}
                knownSecretLinks={knownSecretLinks}
                bypassBlockedLinks={bypassBlockedLinks}
                edgeBlockOverrides={edgeBlockOverrides}
                unitKeyItems={unitKeyItems}
                unitSpeedModifier={unitSpeedModifier}
                fastTravelRoutesByLocationId={fastTravelRoutesByLocationId}
                projectedTopology={projectedTopology}
                fullMapCoords={fullMapCoords}
                ghostCoords={ghostCoords}
              />
            }
          />
        </div>

        <footer className="map-picker-footer">
          {pickerMode === "single" ? (
            <div className="map-picker-single-summary">
              <div className="map-picker-selection-meta">
                <span className="map-picker-meta-label">
                  From <strong>{(safeOriginLocationId && locById.get(safeOriginLocationId)?.name) || (originLocationId ? "Hidden" : "Current")}</strong>
                </span>
                <ArrowRight size={13} />
                <span className="map-picker-meta-target">
                  {selectedSingleLoc ? selectedSingleLoc.name : "Click any location or drill into an area"}
                </span>
                {singleEstimate && selectedSingleLoc && (
                  <span
                    className={`map-picker-meta-eta${
                      isSameAsOriginBlocked || selectedDisabledReason
                        ? " map-picker-meta-eta--blocked"
                        : ""
                    }`}
                  >
                    {selectedSingleLoc.id === safeOriginLocationId
                      ? disallowOriginConfirmation
                        ? "Already here — select another location"
                        : "Same location"
                      : selectedDisabledReason
                        ? selectedDisabledReason
                        : singleEstimate.reachable
                          ? `~${formatTravelMinutesCompact(singleEstimate.travelMinutes)} · ${singleEstimate.hops} ${singleEstimate.hops === 1 ? "hop" : "hops"}`
                          : "No open passage (may block)"}
                  </span>
                )}
              </div>
              {selectionWarning && (
                <div className="map-picker-soft-warning" role="note">
                  <AlertTriangle size={13} aria-hidden="true" />
                  <span>{selectionWarning}</span>
                </div>
              )}
              <div className="map-picker-actions">
                <button type="button" className="btn btn-secondary btn-sm" onClick={requestClose}>
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={!canConfirmSingle(selectedLocId)}
                  onClick={() => canConfirmSingle(selectedLocId) && onConfirmSingle?.(selectedLocId)}
                >
                  <Check size={13} /> {confirmLabel || "Confirm Destination"}
                </button>
              </div>
            </div>
          ) : (
            <div className="map-picker-multi-summary">
              <div className="map-picker-tray">
                {pickedIds.length === 0 ? (
                  <span className="muted">Click locations on the map in order to queue stops (next leg starts from {(legFromId && locById.get(legFromId)?.name) || "origin"}).</span>
                ) : (
                  <>
                    {pickedIds.map((lid, idx) => (
                      <span key={`${idx}:${lid}`} className="map-picker-stop-chip">
                        <strong>{idx + 1}.</strong> {locById.get(lid)?.name || lid}
                        <button
                          type="button"
                          className="map-picker-chip-remove"
                          aria-label={`Remove stop ${idx + 1}`}
                          onClick={() => setPickedIds((prev) => prev.filter((_, i) => i !== idx))}
                        >
                          <X size={10} />
                        </button>
                      </span>
                    ))}
                    {multiEstimate && (
                      <span className="map-picker-multi-eta">
                        {multiEstimate.allReachable
                          ? `~${formatTravelMinutesCompact(multiEstimate.totalMinutes)} · ${multiEstimate.totalHops} ${multiEstimate.totalHops === 1 ? "hop" : "hops"}`
                          : "Includes blocked leg"}
                      </span>
                    )}
                  </>
                )}
              </div>
              <div className="map-picker-actions">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={pickedIds.length === 0}
                  onClick={() => setPickedIds((prev) => prev.slice(0, -1))}
                >
                  <RotateCcw size={12} /> Undo Last
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={pickedIds.length === 0}
                  onClick={() => setPickedIds([])}
                >
                  <Trash2 size={12} /> Clear
                </button>
                <button type="button" className="btn btn-secondary btn-sm" onClick={requestClose}>
                  Cancel
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={pickedIds.length === 0}
                  onClick={() => pickedIds.length > 0 && onConfirmMulti?.(pickedIds)}
                >
                  <Check size={13} /> Confirm {pickedIds.length} {pickedIds.length === 1 ? "Stop" : "Stops"}
                </button>
              </div>
            </div>
          )}
        </footer>
      </div>
    </div>
  );

  return typeof document !== "undefined" ? createPortal(modalMarkup, document.body) : modalMarkup;
};
