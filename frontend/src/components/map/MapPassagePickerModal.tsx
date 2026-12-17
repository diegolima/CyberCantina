import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  ArrowLeftRight,
  ArrowRight,
  Check,
  ChevronRight,
  FolderOpen,
  KeyRound,
  Search,
  X,
} from "lucide-react";
import type {
  CompassDirection,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementLinkOverride,
} from "../../types";
import { useModalDialog } from "../../hooks/useModalDialog";
import { useOverlayBackHandler } from "../../hooks/useOverlayBackHandler";
import { getViewportTier } from "../../utils/campaignLayout";
import { isImeComposing } from "../../utils/keyboard";
import type { CampaignSpatialAccessContext } from "../../utils/spatialAccessHelpers";
import { filterAndRankMapSearchResults } from "./mapSearch";
import { CONTAINER_CARD_HALF_H, CONTAINER_CARD_HALF_W } from "./mapGeometry";
import {
  computeFullMapCoords,
  computeGhostNodeCoords,
  projectTopologyForDepth,
} from "./topologyProjection";
import { SpatialTopologyCanvas } from "./SpatialTopologyCanvas";
import {
  filterEligiblePassages,
  filterVisiblePassageTopology,
  flipOverrideDirectionAt,
  isEdgeCoveredByOverrides,
  isEdgeEffectivelyBlocked,
  isOverrideVisibleInTopology,
  resolveInspectedPassages,
  resolveMatchedEdgeIdsForOverrides,
  toggleEdgeInOverrides,
} from "./passagePickerHelpers";

export interface MapPassagePickerModalProps {
  isOpen: boolean;
  title?: string;
  value: MovementLinkOverride[];
  edges: LocationEdge[];
  locations: LocationNode[];
  containers: LocationContainer[];
  unlockLore: boolean;
  revealedEdgeIds?: string[];
  visitedLocationIds?: string[];
  playerLocationId?: string | null;
  allowedLocationIds?: ReadonlySet<string>;
  onlyBlockedOptions?: boolean;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  onConfirm: (next: MovementLinkOverride[]) => void;
  onCancel: () => void;
}

type InspectedPassageTarget =
  | { kind: "room"; locationId: string }
  | { kind: "bundle"; edgeIds: string[] };

const NOOP = () => {};

export const MapPassagePickerModal: React.FC<MapPassagePickerModalProps> = ({
  isOpen,
  title = "Pick Passages on Map",
  value,
  edges,
  locations,
  containers,
  unlockLore,
  revealedEdgeIds = [],
  visitedLocationIds = [],
  playerLocationId = null,
  allowedLocationIds,
  onlyBlockedOptions = false,
  edgeBlockOverrides = null,
  onConfirm,
  onCancel,
}) => {
  const { requestClose } = useOverlayBackHandler({
    isOpen,
    onClose: onCancel,
    id: "map-passage-picker",
    priority: 22,
  });
  const dialogRef = useRef<HTMLDivElement>(null);
  useModalDialog({ isOpen, onClose: requestClose, dialogRef });

  const { filteredLocations, filteredContainers, filteredEdges, revealedIds, revealedPairs } =
    useMemo(
      () =>
        filterVisiblePassageTopology({
          locations,
          containers,
          edges,
          unlockLore,
          revealedEdgeIds,
          visitedLocationIds,
          playerLocationId,
          allowedLocationIds,
        }),
      [
        locations,
        containers,
        edges,
        unlockLore,
        revealedEdgeIds,
        visitedLocationIds,
        playerLocationId,
        allowedLocationIds,
      ]
    );

  const effectiveAllowedLocationIds = useMemo(
    () => (unlockLore ? undefined : new Set(filteredLocations.map((l) => l.id))),
    [unlockLore, filteredLocations]
  );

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

  const [stagedVisible, setStagedVisible] = useState<MovementLinkOverride[]>(visibleValue);
  const [searchQuery, setSearchQuery] = useState("");
  const [currentContainerId, setCurrentContainerId] = useState<string | null>(null);
  const [showOpenEdges, setShowOpenEdges] = useState(false);
  const [inspectedTarget, setInspectedTarget] = useState<InspectedPassageTarget | null>(null);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);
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

  const locById = useMemo(
    () => new Map(filteredLocations.map((l) => [l.id, l])),
    [filteredLocations]
  );
  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const l of filteredLocations) map[l.id] = l.name;
    return map;
  }, [filteredLocations]);
  const edgeById = useMemo(
    () => new Map(filteredEdges.map((e) => [e.id, e])),
    [filteredEdges]
  );

  const openResetRef = useRef({ visibleValue, locById, playerLocationId });
  openResetRef.current = { visibleValue, locById, playerLocationId };

  useEffect(() => {
    if (!isOpen) return;
    const ctx = openResetRef.current;
    setStagedVisible(ctx.visibleValue);
    setSearchQuery("");
    setShowOpenEdges(false);
    setInspectedTarget(null);
    setStatusNotice(null);
    const focusLocId = ctx.visibleValue[0]?.from_location_id ?? ctx.playerLocationId ?? null;
    const focusLoc = focusLocId ? ctx.locById.get(focusLocId) ?? null : null;
    setCurrentContainerId(focusLoc?.container_id ?? null);
    setZoom(1);
    setPan({ x: 0, y: 0 });
    const isMobile =
      typeof window !== "undefined" && getViewportTier(window.innerWidth) === "mobile";
    if (!isMobile) searchInputRef.current?.focus({ preventScroll: true });
  }, [isOpen]);

  const blockedCount = useMemo(
    () =>
      filteredEdges.filter((e) => isEdgeEffectivelyBlocked(e, edgeBlockOverrides)).length,
    [filteredEdges, edgeBlockOverrides]
  );
  const openCount = filteredEdges.length - blockedCount;

  const eligibleEdges = useMemo(
    () =>
      filterEligiblePassages({
        edges: filteredEdges,
        onlyBlockedOptions,
        showOpenEdges,
        edgeBlockOverrides,
      }),
    [filteredEdges, onlyBlockedOptions, showOpenEdges, edgeBlockOverrides]
  );
  const eligibleEdgeIds = useMemo(
    () => new Set(eligibleEdges.map((e) => e.id)),
    [eligibleEdges]
  );

  const projectedTopology = useMemo(
    () =>
      projectTopologyForDepth(
        currentContainerId,
        filteredContainers,
        filteredLocations,
        filteredEdges,
        playerLocationId ?? undefined,
        undefined,
        { mode: "campaign", unlockLore, revealedEdgeIds }
      ),
    [
      currentContainerId,
      filteredContainers,
      filteredLocations,
      filteredEdges,
      playerLocationId,
      unlockLore,
      revealedEdgeIds,
    ]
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
      footprints[sn.container.id] = {
        halfW: CONTAINER_CARD_HALF_W,
        halfH: CONTAINER_CARD_HALF_H,
      };
    }
    return computeGhostNodeCoords(
      projectedTopology.ghostExternalNodes,
      projectedTopology.ghostEdges,
      fullMapCoords,
      projectedTopology.currentContainer?.ghost_coords,
      footprints
    );
  }, [projectedTopology, fullMapCoords]);

  const stagedMatchedEdgeIds = useMemo(
    () => resolveMatchedEdgeIdsForOverrides(stagedVisible, filteredEdges),
    [stagedVisible, filteredEdges]
  );
  const selectedEdgeState = useMemo(
    () =>
      stagedMatchedEdgeIds.length > 0
        ? ({ kind: "bundle", edgeIds: stagedMatchedEdgeIds } as const)
        : null,
    [stagedMatchedEdgeIds]
  );
  const pickerSpatialAccessContext = useMemo<CampaignSpatialAccessContext>(
    () => ({
      edgeBlockOverrides: edgeBlockOverrides ?? {},
      playerItems: [{ name: "Selected Key", unlocks_links: stagedVisible }],
      playerBypassBlockedLinks: [],
      activePartyEscortItems: [],
      activePartyEscortBypassLinks: [],
    }),
    [edgeBlockOverrides, stagedVisible]
  );

  const searchResults = useMemo(
    () =>
      filterAndRankMapSearchResults({
        query: searchQuery,
        locations: filteredLocations,
        containers: filteredContainers,
      }),
    [searchQuery, filteredLocations, filteredContainers]
  );

  const inspectedEdges = useMemo(() => {
    if (!inspectedTarget) return [];
    const base =
      inspectedTarget.kind === "room"
        ? filteredEdges.filter(
            (e) =>
              e.from_location_id === inspectedTarget.locationId ||
              e.to_location_id === inspectedTarget.locationId
          )
        : inspectedTarget.edgeIds
            .map((id) => edgeById.get(id))
            .filter((e): e is LocationEdge => Boolean(e));
    return resolveInspectedPassages({
      baseEdges: base,
      eligibleEdgeIds,
      stagedVisible,
      edgeBlockOverrides,
    });
  }, [inspectedTarget, filteredEdges, edgeById, eligibleEdgeIds, stagedVisible, edgeBlockOverrides]);

  const emptyOccupiedSlots = useMemo(() => new Map<string, Set<CompassDirection>>(), []);

  if (!isOpen) return null;

  const isMobileViewport =
    typeof window !== "undefined" && getViewportTier(window.innerWidth) === "mobile";

  const handleToggleEdge = (edge: LocationEdge) => {
    const covered = isEdgeCoveredByOverrides(edge, stagedVisible);
    if (!covered && !eligibleEdgeIds.has(edge.id)) {
      setStatusNotice(
        onlyBlockedOptions
          ? "Only blocked passages can be bound here."
          : 'Open passage hidden — enable "Show open passages" to bind it.'
      );
      return;
    }
    setStatusNotice(null);
    setStagedVisible((prev) => toggleEdgeInOverrides(edge, prev, filteredEdges));
  };

  const handlePickSearchResult = (resKind: "location" | "container", id: string) => {
    if (resKind === "container") {
      setCurrentContainerId(id);
      setInspectedTarget(null);
    } else {
      const loc = locById.get(id);
      if (loc) setCurrentContainerId(loc.container_id ?? null);
      setInspectedTarget({ kind: "room", locationId: id });
    }
    setPan({ x: 0, y: 0 });
    setSearchQuery("");
  };

  const inspectorTitle =
    inspectedTarget?.kind === "room"
      ? `Passages at ${locNameById[inspectedTarget.locationId] ?? inspectedTarget.locationId}`
      : inspectedTarget?.kind === "bundle"
        ? "Cross-Area Passages"
        : "";

  const modalMarkup = (
    <div
      className="modal-backdrop map-picker-backdrop"
      onClick={(e) => {
        e.stopPropagation();
        requestClose();
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="modal-panel map-picker-modal map-passage-picker-modal"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="map-picker-header">
          <div className="map-picker-title-row">
            <h3>
              <KeyRound size={15} style={{ verticalAlign: "text-bottom", marginRight: 6 }} />
              {title}
            </h3>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {!onlyBlockedOptions && blockedCount > 0 && openCount > 0 && (
                <button
                  type="button"
                  className={`btn btn-xs ${showOpenEdges ? "btn-amber" : ""}`}
                  onClick={() => setShowOpenEdges((v) => !v)}
                >
                  {showOpenEdges ? "Blocked only" : `Show open (${openCount})`}
                </button>
              )}
              <button
                type="button"
                className="icon-btn-sm"
                onClick={requestClose}
                aria-label="Close passage picker"
              >
                <X size={16} />
              </button>
            </div>
          </div>

          <div className="map-picker-controls">
            <div className="map-picker-search-wrap">
              <Search size={14} />
              <input
                ref={searchInputRef}
                type="search"
                className="map-picker-search-input"
                placeholder="Search rooms or areas to inspect passages..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (!isImeComposing(e) && e.key === "Enter" && searchResults.length > 0) {
                    e.preventDefault();
                    e.stopPropagation();
                    handlePickSearchResult(searchResults[0].kind, searchResults[0].id);
                  }
                }}
              />
              {searchResults.length > 0 && (
                <div className="map-picker-search-results" role="listbox">
                  {searchResults.slice(0, 12).map((res) => (
                    <button
                      key={res.key}
                      type="button"
                      className="map-picker-search-item"
                      onClick={() => handlePickSearchResult(res.kind, res.id)}
                    >
                      <span className="map-picker-search-name">{res.name}</span>
                      {res.breadcrumb && (
                        <span className="map-picker-search-crumb">{res.breadcrumb}</span>
                      )}
                    </button>
                  ))}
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
            selectedLocation={
              inspectedTarget?.kind === "room"
                ? (locById.get(inspectedTarget.locationId) ?? null)
                : null
            }
            selectedEdgeState={selectedEdgeState}
            onSelectEdgePair={(edgeId) => {
              const target = edgeById.get(edgeId);
              if (target) handleToggleEdge(target);
            }}
            onSelectEdgeBundle={(edgeIds) =>
              setInspectedTarget({ kind: "bundle", edgeIds })
            }
            activeLoc={playerLocationId ? locById.get(playerLocationId) : undefined}
            activeNeighborIds={new Set()}
            unreachableSet={new Set()}
            occupiedSlotsByLocId={emptyOccupiedSlots}
            isMutatingLocked={true}
            inlineEdgeEdit={null}
            setInlineEdgeEdit={NOOP}
            statusNotice={statusNotice}
            setStatusNotice={setStatusNotice}
            setSelectedLocId={NOOP}
            setSelectedContainerId={NOOP}
            setContextMenu={NOOP}
            openContextMenuAt={NOOP}
            handleUpdateEdgeDistance={NOOP}
            handleDeleteEdge={NOOP}
            handleDeleteEdgeGroup={NOOP}
            drillIntoContainer={(cid) => {
              setCurrentContainerId(cid);
              setInspectedTarget(null);
              setPan({ x: 0, y: 0 });
            }}
            isMobileViewport={isMobileViewport}
            unlockLore={unlockLore}
            spatialAccessContext={pickerSpatialAccessContext}
            pickerMode={true}
            onPickerLocationClick={(locId) =>
              setInspectedTarget({ kind: "room", locationId: locId })
            }
          />
        </div>

        {inspectedTarget && (
          <div className="map-passage-inspector" aria-label={inspectorTitle}>
            <div className="map-passage-inspector-head">
              <span>{inspectorTitle}</span>
              <button
                type="button"
                className="icon-btn-sm"
                onClick={() => setInspectedTarget(null)}
                aria-label="Close passage list"
              >
                <X size={13} />
              </button>
            </div>
            {inspectedEdges.length === 0 ? (
              <div className="map-passage-inspector-empty">
                No eligible passages in this selection.
              </div>
            ) : (
              <div className="map-passage-inspector-list">
                {inspectedEdges.map((edge) => {
                  const isBound = isEdgeCoveredByOverrides(edge, stagedVisible);
                  const blocked = isEdgeEffectivelyBlocked(edge, edgeBlockOverrides);
                  return (
                    <button
                      key={edge.id}
                      type="button"
                      className={`btn btn-xs map-passage-inspector-item${isBound ? " btn-amber" : ""}`}
                      onClick={() => handleToggleEdge(edge)}
                    >
                      {isBound && <Check size={11} />}
                      <span>
                        {locNameById[edge.from_location_id] ?? edge.from_location_id} →{" "}
                        {locNameById[edge.to_location_id] ?? edge.to_location_id}
                      </span>
                      {blocked && <span className="map-passage-tag">Blocked</span>}
                      {edge.is_secret && <span className="map-passage-tag">Secret</span>}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        )}

        <footer className="map-picker-footer">
          <div className="map-picker-multi-summary">
            <div className="map-picker-tray">
              {stagedVisible.length === 0 ? (
                <span className="muted">
                  Click a passage on the map (or click a room/bundle) to bind passages.
                </span>
              ) : (
                stagedVisible.map((ov, idx) => {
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
                        title={
                          isBidi
                            ? "Bidirectional (click for one-way →)"
                            : "One-way → (click for bidirectional ↔)"
                        }
                        onClick={() =>
                          setStagedVisible((prev) => flipOverrideDirectionAt(prev, idx))
                        }
                      >
                        {isBidi ? <ArrowLeftRight size={11} /> : <ArrowRight size={11} />}
                      </button>
                      <button
                        type="button"
                        className="item-unlock-link-remove-btn"
                        title="Remove passage binding"
                        onClick={() =>
                          setStagedVisible((prev) => prev.filter((_, i) => i !== idx))
                        }
                      >
                        <X size={11} />
                      </button>
                    </span>
                  );
                })
              )}
            </div>
            <div className="map-picker-actions">
              <button type="button" className="btn btn-secondary btn-sm" onClick={requestClose}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-amber btn-sm"
                onClick={() => onConfirm([...stagedVisible, ...hiddenSecretOverrides])}
              >
                <Check size={13} /> Apply Bindings ({stagedVisible.length})
              </button>
            </div>
          </div>
        </footer>
      </div>
    </div>
  );

  return typeof document !== "undefined" ? createPortal(modalMarkup, document.body) : modalMarkup;
};
