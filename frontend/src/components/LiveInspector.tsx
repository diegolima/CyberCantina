import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MapPin, UserPlus, Users } from "lucide-react";
import type { RightPanelMode } from "../utils/campaignLayout";
import { useDrawerSwipeDismiss } from "../hooks/useDrawerSwipeDismiss";
import { useModalDialog } from "../hooks/useModalDialog";
import { useOverlayBackHandler } from "../hooks/useOverlayBackHandler";
import { useOptionalNavigationHistory } from "../providers/NavigationHistoryContext";
import { ThemePaneBackdrop } from "./shared/ThemePaneBackdrop";
import {
  CampaignStateBundle,
  CampaignTurnSendOptions,
  CharacterRecord,
  CharacterStateSnapshot,
  CompassDirection,
  EdgeBranchLockUpdatePayload,
  LocationContainer,
  LocationEdge,
  LocationLoreNodeDraft,
  LocationNode,
  LocationOverrideOptions,
  LocationProp,
  MechanicsTopicId,
  PhysicalStateOverridePayload,
  WorldRecord,
} from "../types";
import {
  getActiveParties,
  getCharacterParty,
  getCoLocatedPlayerPartyNpcs,
} from "../utils/partyHelpers";
import {
  computeMinimapHoverHighlight,
  computeVisibleMapPresence,
  resolveActiveCampaignCharacterStates,
} from "../utils/mapPresence";
import { extractActivePlayerPartyAccessContext } from "../utils/spatialAccessHelpers";
import {
  isControlledParty, resolveActivePovActorId, resolveActivePovCharacterRecord,
  resolveActivePovDisplayName, resolveActivePovPortraitUrl,
  resolveBundleDiscoveredState, resolveCampaignPersonaActorId,
} from "../utils/actorIdentity";
import { isBundledCharacterVisibleOnMapOrElsewhere } from "../utils/bundledCastVisibility";
import { canUndoLeafAddedCharacter } from "../utils/midCampaignCharacter";
import { getEntityPrimaryImage } from "../utils/entityImages";
import {
  InspectorSection,
} from "./inspector/InspectorPrimitives";
import { CharacterRow } from "./inspector/CharacterRow";
import { InspectorLocationCard } from "./inspector/InspectorLocationCard";
import { useInspectorMapMovement } from "./inspector/useInspectorMapMovement";
import {
  buildAllImmediateNeighbors,
  buildMiniMapSlotGroups,
  type MiniMapSelectionState,
} from "./inspector/miniMapClusters";
import {
  MINI_MAP_CENTER,
  MINI_MAP_RX,
  MINI_MAP_RY,
  type MiniMapOpenIntent,
  resolveFullMapModalProps,
} from "./inspector/miniMapGeometry";
import { PhysicalStateControl } from "./shared/PhysicalStateControl";
import { buildCampaignCharacterEntries } from "./world/codexHelpers";
import {
  COMPASS_ANGLES,
  buildContainerBreadcrumbChain,
  computeDynamicPortalIds,
  SpatialTopologyView,
} from "./SpatialTopologyView";

/** True when the affective state moved noticeably between two snapshots. */
function moodShifted(
  prev: CharacterStateSnapshot | undefined,
  curr: CharacterStateSnapshot
): boolean {
  if (!prev) return false;
  return (
    prev.mood_label !== curr.mood_label ||
    Math.abs(prev.valence - curr.valence) >= 0.1 ||
    Math.abs(prev.arousal - curr.arousal) >= 0.1
  );
}

interface LiveInspectorProps {
  id?: string;
  mode?: RightPanelMode;
  onClose?: () => void;
  bundle: CampaignStateBundle;
  world: WorldRecord;
  character: CharacterRecord | null;
  /** All campaign participant records (primary character included). */
  participants?: CharacterRecord[];
  pendingLocationOverrideId?: string | null;
  onOverrideLocation?: (
    locationId: string,
    options?: LocationOverrideOptions
  ) => Promise<void> | void;
  onOverridePlayerPhysicalState?: (
    payload: PhysicalStateOverridePayload
  ) => Promise<void> | void;
  onSaveCampaignMap?: (payload: {
    containers: LocationContainer[];
    locations: LocationNode[];
    edges: LocationEdge[];
  }) => Promise<void> | void;
  onSaveCampaignLocationLore?: (
    locationId: string,
    loreNodes: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onSaveCampaignContainerLore?: (
    containerId: string,
    loreNodes: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onToggleCampaignLoreReveal?: (
    loreId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onToggleCampaignEdgeReveal?: (
    edgeId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onSaveCampaignLocationProps?: (
    locationId: string,
    props: LocationProp[]
  ) => Promise<void> | void;
  onToggleCampaignPropReveal?: (
    propId: string,
    revealed: boolean
  ) => Promise<void> | void;
  onTransferCampaignProp?: (
    propId: string,
    holderId: string
  ) => Promise<void> | void;
  onOpenWorldSheet?: () => void;
  onOpenCharacterInCodex?: (characterId: string) => void;
  onOpenPersonaInCodex?: (personaId: string) => void;
  onOpenAddCharacterModal?: () => void;
  onRemoveLeafAddedCharacter?: (characterId: string) => Promise<void> | void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  onSaveWorldToLibrary?: () => void;
  dismissFullMapNonce?: number;
  defaultElsewhereOpen?: boolean;
  isMutatingLocked?: boolean;
  isTurnBusy?: boolean;
  isEditingTurn?: boolean;
  onSendTurn?: (opts: CampaignTurnSendOptions) => Promise<unknown> | void;
  onUpdateEdgeBranchLock?: (
    edgeId: string,
    payload: EdgeBranchLockUpdatePayload
  ) => Promise<unknown> | void;
  onKnockExit?: (locationName: string, locationId: string) => void;
}

export const LiveInspector: React.FC<LiveInspectorProps> = ({
  id = "live-inspector-aside",
  mode = "expanded",
  onClose,
  bundle,
  world,
  character,
  participants,
  pendingLocationOverrideId,
  onOverrideLocation,
  onOverridePlayerPhysicalState,
  onSaveCampaignMap,
  onSaveCampaignLocationLore,
  onSaveCampaignContainerLore,
  onToggleCampaignLoreReveal,
  onToggleCampaignEdgeReveal,
  onSaveCampaignLocationProps,
  onToggleCampaignPropReveal,
  onTransferCampaignProp, onOpenWorldSheet, onOpenCharacterInCodex,
  onOpenPersonaInCodex, onOpenAddCharacterModal, onRemoveLeafAddedCharacter,
  onOpenMechanicsHelp, onSaveWorldToLibrary,
  dismissFullMapNonce = 0, defaultElsewhereOpen = false,
  isMutatingLocked = false, isTurnBusy = false, isEditingTurn = false,
  onSendTurn, onUpdateEdgeBranchLock, onKnockExit,
}) => {
  const activeLoc = bundle.active_location;
  const [miniMapSelection, setMiniMapSelection] =
    useState<MiniMapSelectionState>({ kind: "location", id: activeLoc.id });
  const selectedLocId =
    miniMapSelection.kind === "location" ? miniMapSelection.id : "";
  const selectedClusterSlot =
    miniMapSelection.kind === "cluster" ? miniMapSelection.slot : null;
  const setSelectedLocId: React.Dispatch<React.SetStateAction<string>> = (
    action
  ) =>
    setMiniMapSelection((prev) => ({
      kind: "location",
      id:
        typeof action === "function"
          ? action(prev.kind === "location" ? prev.id : activeLoc.id)
          : action,
    }));
  const [showFullMap, setShowFullMap] = useState(false);
  const [fullMapDirty, setFullMapDirty] = useState(false);
  const [fullMapOpenIntent, setFullMapOpenIntent] =
    useState<MiniMapOpenIntent | null>(null);
  const fullMapFocusNonceRef = useRef(0);
  const [fullMapFocusNonce, setFullMapFocusNonce] = useState(0);
  const fullMapDialogRef = useRef<HTMLDivElement>(null);
  const pendingFullMapAfterCloseRef = useRef<(() => void) | null>(null);
  const navHistory = useOptionalNavigationHistory();
  const hadFullMapGuardRef = useRef(false);
  const [isOverriding, setIsOverriding] = useState(false);
  const [hoveredCharacterId, setHoveredCharacterId] = useState<string | null>(null);

  const forceCloseFullMap = () => {
    const afterClose = pendingFullMapAfterCloseRef.current;
    pendingFullMapAfterCloseRef.current = null;
    setShowFullMap(false);
    setFullMapOpenIntent(null);
    setFullMapDirty(false);
    afterClose?.();
  };

  useEffect(() => {
    if (dismissFullMapNonce > 0) {
      pendingFullMapAfterCloseRef.current = null;
      setShowFullMap(false);
      setFullMapOpenIntent(null);
      setFullMapDirty(false);
    }
  }, [dismissFullMapNonce]);

  useEffect(() => {
    if (!showFullMap) {
      pendingFullMapAfterCloseRef.current = null;
      setFullMapDirty(false);
    }
  }, [showFullMap]);

  useEffect(() => {
    const hasPrompt = Boolean(navHistory?.guardPrompt);
    if (hadFullMapGuardRef.current && !hasPrompt && showFullMap) {
      pendingFullMapAfterCloseRef.current = null;
    }
    hadFullMapGuardRef.current = hasPrompt;
  }, [navHistory?.guardPrompt, showFullMap]);

  const { requestClose: requestFullMapClose } = useOverlayBackHandler({
    id: "fullscreen-map-modal",
    isOpen: showFullMap,
    priority: 5,
    isDirty: fullMapDirty,
    guard: {
      title: "Discard unsaved map changes?",
      message: "You have unsaved edits to this map. Discard them and close?",
      confirmLabel: "Discard",
      cancelLabel: "Stay",
    },
    onClose: forceCloseFullMap,
  });

  const requestPlainFullMapClose = () => {
    pendingFullMapAfterCloseRef.current = null;
    requestFullMapClose();
  };

  useModalDialog({
    isOpen: showFullMap,
    onClose: requestPlainFullMapClose,
    dialogRef: fullMapDialogRef,
  });

  // Latest vs previous turn on the active branch, used for "changed this turn" indicators
  const turns = bundle.active_branch_turns;
  const leafTurn = turns.length > 0 ? turns[turns.length - 1] : undefined;
  const prevTurn = turns.length > 1 ? turns[turns.length - 2] : undefined;

  // Participant roster: primary character first, then present, then elsewhere
  const characterRows = useMemo(() => {
    const entries = buildCampaignCharacterEntries(bundle, character, participants);
    const rows = entries.flatMap((entry) => {
      if (!entry.state) return [];
      const prevState =
        prevTurn?.character_states?.[entry.record.id] ??
        (character && entry.record.id === character.id
          ? (prevTurn?.character_state ?? undefined)
          : undefined) ??
        bundle.previous_turn_character_states?.[entry.record.id];
      return [
        {
          record: entry.record,
          state: entry.state,
          isPresent: Boolean(entry.isPresent),
          elsewhereLocationName: entry.elsewhereLocationName,
          transitStatusLabel: entry.transitStatusLabel ?? null,
          schedulePill: entry.schedulePill ?? null,
          moodChanged: moodShifted(prevState, entry.state),
        },
      ];
    });
    // Stable partition keeps the primary character on top among present ones
    return [...rows.filter((r) => r.isPresent), ...rows.filter((r) => !r.isPresent)];
  }, [participants, character, bundle, prevTurn]);

  const presentRows = useMemo(() => characterRows.filter((r) => r.isPresent), [characterRows]);
  const unlockLore = Boolean(bundle.campaign.world_settings?.unlock_lore);
  const activeParties = getActiveParties(bundle);
  const effectiveCharacterStates = useMemo(
    () => resolveActiveCampaignCharacterStates(bundle, character?.id),
    [bundle, character?.id]
  );
  const absentRows = useMemo(
    () =>
      characterRows.filter(
        (r) =>
          !r.isPresent &&
          isBundledCharacterVisibleOnMapOrElsewhere({
            char: r.record,
            unlockLore,
            activeParties,
            movementPlan: effectiveCharacterStates[r.record.id]?.movement_plan ?? null,
            povContext: bundle.campaign,
          })
      ),
    [characterRows, unlockLore, activeParties, effectiveCharacterStates, bundle.campaign]
  );

  const effectiveCharacterRecords = useMemo(() => {
    const map: Record<string, CharacterRecord> = {};
    for (const p of participants ?? []) map[p.id] = p;
    if (character) map[character.id] = character;
    return { ...map, ...(bundle.character_records ?? {}) };
  }, [participants, character, bundle.character_records]);

  const worldArtifactLore = useMemo(
    () =>
      (bundle.world_lore_nodes ?? world.lore_nodes ?? []).filter(
        (ln) => ln.category === "artifact"
      ),
    [bundle.world_lore_nodes, world.lore_nodes]
  );

  const propTransferTargets = useMemo(() => {
    const povLabel = resolveActivePovDisplayName(bundle, "");
    return [
      { id: resolveActivePovActorId(bundle.campaign) ?? "player", label: povLabel ? `Player (${povLabel})` : "Player" },
      ...[...presentRows, ...absentRows].map((row) => ({
        id: row.record.id,
        label: row.isPresent ? row.record.name : row.transitStatusLabel?.startsWith("In transit") ? `${row.record.name} (${row.transitStatusLabel})` : `${row.record.name} (${row.elsewhereLocationName || "Elsewhere"})`,
      })),
    ];
  }, [bundle, presentRows, absentRows]);

  const effectiveContainers = useMemo(
    () => bundle.containers ?? world.containers ?? [],
    [bundle.containers, world.containers]
  );

  const containerMap = useMemo(
    () => new Map(effectiveContainers.map((c) => [c.id, c])),
    [effectiveContainers]
  );

  const activeBreadcrumbChain = useMemo(
    () => buildContainerBreadcrumbChain(activeLoc.container_id, effectiveContainers),
    [activeLoc.container_id, effectiveContainers]
  );

  useEffect(() => {
    setMiniMapSelection({ kind: "location", id: activeLoc.id });
    setHoveredCharacterId(null);
  }, [activeLoc.id, bundle.campaign.id]);

  // 1. Deduplicate all immediate 1-hop neighbors (preserving shared compass slots)
  const immediateNeighbors = useMemo(
    () => buildAllImmediateNeighbors(bundle.neighbor_locations, activeLoc.id),
    [bundle.neighbor_locations, activeLoc.id]
  );

  const miniMapSlots = useMemo(
    () =>
      buildMiniMapSlotGroups({
        activeLoc,
        neighbors: immediateNeighbors,
        containerMap,
      }),
    [activeLoc, immediateNeighbors, containerMap]
  );

  // Mini-map coordinates: activeLoc centered; cluster members share their slot's (x, y)
  const miniMapCenter = MINI_MAP_CENTER;
  const miniMapCoords = useMemo(() => {
    const map: Record<string, { x: number; y: number; slot?: CompassDirection }> = {
      [activeLoc.id]: { x: miniMapCenter.x, y: miniMapCenter.y },
    };
    for (const nb of immediateNeighbors) {
      const angle = COMPASS_ANGLES[nb.slot];
      map[nb.destination.id] = {
        x: Math.round(miniMapCenter.x + Math.cos(angle) * MINI_MAP_RX),
        y: Math.round(miniMapCenter.y + Math.sin(angle) * MINI_MAP_RY),
        slot: nb.slot,
      };
    }
    return map;
  }, [activeLoc.id, immediateNeighbors, miniMapCenter]);

  const activeEdges = bundle.visible_edges ?? world.edges;

  const miniDynamicPortalIds = useMemo(
    () => computeDynamicPortalIds(bundle.visible_locations, activeEdges),
    [bundle.visible_locations, activeEdges]
  );

  const selectedLocation = useMemo(
    () =>
      bundle.visible_locations.find((l) => l.id === selectedLocId) ?? activeLoc,
    [bundle.visible_locations, selectedLocId, activeLoc]
  );

  const selectedNeighbor = useMemo(
    () => immediateNeighbors.find((n) => n.destination.id === selectedLocation.id),
    [immediateNeighbors, selectedLocation.id]
  );

  const activeDiscovery = useMemo(() => resolveBundleDiscoveredState(bundle), [bundle]);
  const activePovActorId = resolveActivePovActorId(bundle.campaign);
  const personaCharacterId = resolveCampaignPersonaActorId(bundle.campaign);

  const mapPresence = useMemo(
    () =>
      computeVisibleMapPresence({
        locations: bundle.visible_locations ?? [],
        edges: activeEdges,
        parties: activeParties,
        characterStates: effectiveCharacterStates,
        characterRecords: effectiveCharacterRecords,
        activeLocationId: activeLoc.id,
        unlockLore: Boolean(bundle.campaign.world_settings?.unlock_lore),
        revealedEdgeIds: activeDiscovery.revealed_edge_ids,
        visitedLocationIds: activeDiscovery.visited_location_ids,
        activePovActorId,
        personaCharacterId,
      }),
    [
      bundle.visible_locations, activeEdges, activeParties,
      effectiveCharacterStates, effectiveCharacterRecords, activeLoc.id,
      bundle.campaign.world_settings?.unlock_lore,
      activeDiscovery.revealed_edge_ids, activeDiscovery.visited_location_ids,
      activePovActorId, personaCharacterId,
    ]
  );

  const presentCharacterLocations = mapPresence.visibleStationaryLocationByCharId;

  const minimapHoverHighlight = useMemo(
    () =>
      computeMinimapHoverHighlight({
        hoveredCharacterId, activeLocationId: activeLoc.id,
        neighborIds: immediateNeighbors.map((n) => n.destination.id), presence: mapPresence,
      }),
    [hoveredCharacterId, activeLoc.id, immediateNeighbors, mapPresence]
  );

  const coLocatedPartyNpcIds = useMemo(
    () => getCoLocatedPlayerPartyNpcs(activeParties, activeLoc.id, bundle.campaign),
    [activeParties, activeLoc.id, bundle.campaign]
  );
  const coLocatedPartyNpcs = useMemo(
    () => coLocatedPartyNpcIds.map((cid) => ({ id: cid, name: bundle.character_records?.[cid]?.name || cid })),
    [coLocatedPartyNpcIds, bundle.character_records]
  );
  const mapMove = useInspectorMapMovement({
    bundle, world, coLocatedPartyNpcIds, isTurnBusy, isEditingTurn, onSendTurn,
    fullMapDirty, requestFullMapClose, forceCloseFullMap, pendingFullMapAfterCloseRef,
  });

  const handleOverrideClick = async (
    targetLocId: string,
    options?: LocationOverrideOptions
  ) => {
    if (!onOverrideLocation || isOverriding || targetLocId === activeLoc.id) {
      return;
    }
    setIsOverriding(true);
    try {
      await onOverrideLocation(targetLocId, options);
    } finally {
      setIsOverriding(false);
    }
  };

  const handleOpenFullMap = (
    intent: MiniMapOpenIntent = { kind: "active" }
  ) => {
    if (intent.kind === "active") {
      setSelectedLocId(activeLoc.id);
    } else if (intent.kind === "location") {
      setSelectedLocId(intent.id);
    }
    if (intent.kind === "location" || intent.kind === "container") {
      fullMapFocusNonceRef.current += 1;
      setFullMapFocusNonce(fullMapFocusNonceRef.current);
    }
    setFullMapOpenIntent(intent);
    setShowFullMap(true);
  };

  useEffect(() => {
    if (!showFullMap || typeof document === "undefined") return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = prevOverflow;
    };
  }, [showFullMap]);

  const inspectorClassName = [
    "inspector",
    mode === "overlay" ? "inspector--overlay" : "",
    mode === "hidden" ? "inspector--hidden" : "",
  ]
    .filter(Boolean)
    .join(" ");

  const { swipeOffsetPx, touchHandlers } = useDrawerSwipeDismiss({
    enabled: mode === "overlay",
    side: "right",
    onDismiss: onClose,
  });

  const personaSnapshot = bundle.campaign.persona_snapshot ?? null;
  const activePovChar = resolveActivePovCharacterRecord(bundle);
  const personaName = resolveActivePovDisplayName(bundle, "You");
  const personaPortraitUrl =
    resolveActivePovPortraitUrl(bundle) ??
    getEntityPrimaryImage("personas", personaSnapshot);

  const renderCharacterCard = (
    row: (typeof characterRows)[number],
    showPresenceLabel: boolean
  ) => {
    const cParty = getCharacterParty(activeParties, row.record.id);
    const partyRole = cParty
      ? isControlledParty(cParty, bundle.campaign)
        ? "player_party"
        : cParty.leader_id === row.record.id
        ? "npc_leader"
        : "npc_party"
      : null;
    return (
      <CharacterRow
        key={row.record.id}
        character={row.record}
        state={row.state}
        isPresent={row.isPresent}
        elsewhereLocationName={row.elsewhereLocationName}
        moodChanged={row.moodChanged}
        partyRole={partyRole}
        partyName={cParty?.name ?? null}
        transitStatusLabel={row.transitStatusLabel}
        schedulePill={row.schedulePill}
        showPresenceLabel={showPresenceLabel}
        onOpenInCodex={
          onOpenCharacterInCodex
            ? (cid) => {
                setHoveredCharacterId(null);
                onOpenCharacterInCodex(cid);
              }
            : undefined
        }
        onHoverCharacter={setHoveredCharacterId}
        canUndoRemove={canUndoLeafAddedCharacter(
          row.record.id,
          row.state,
          bundle.campaign,
          leafTurn
        )}
        onUndoRemove={onRemoveLeafAddedCharacter}
        isMutatingLocked={isMutatingLocked}
      />
    );
  };

  return (
    <aside
      id={id}
      className={inspectorClassName}
      aria-hidden={mode === "hidden" ? true : undefined}
      style={
        swipeOffsetPx !== 0
          ? { transform: `translateX(${swipeOffsetPx}px)`, transition: "none" }
          : undefined
      }
      {...(mode === "overlay" ? touchHandlers : {})}
    >
      <ThemePaneBackdrop slot="campaign_right_pane_bg" />
      <div className="inspector-scroll-inner">
      {/* 1. Where is here (Map) */}
      <InspectorLocationCard
        bundle={bundle}
        activeLoc={activeLoc}
        pendingLocationOverrideId={pendingLocationOverrideId}
        selectedLocId={selectedLocId}
        setSelectedLocId={setSelectedLocId}
        selectedLocation={selectedLocation}
        selectedNeighbor={selectedNeighbor}
        immediateNeighbors={immediateNeighbors}
        miniMapSlots={miniMapSlots}
        selectedClusterSlot={selectedClusterSlot}
        onSelectClusterSlot={(slot) =>
          slot
            ? setMiniMapSelection({ kind: "cluster", slot })
            : setMiniMapSelection({ kind: "location", id: activeLoc.id })
        }
        miniMapCenter={miniMapCenter}
        miniMapCoords={miniMapCoords}
        miniDynamicPortalIds={miniDynamicPortalIds}
        containerMap={containerMap}
        activeBreadcrumbChain={activeBreadcrumbChain}
        isOverriding={isOverriding}
        mapMove={mapMove}
        coLocatedPartyNpcs={coLocatedPartyNpcs}
        onOverrideLocation={onOverrideLocation}
        handleOverrideClick={handleOverrideClick}
        handleOpenFullMap={handleOpenFullMap}
        onOpenWorldSheet={onOpenWorldSheet}
        panelId={id}
        mode={mode}
        onClose={onClose}
        mapPresence={mapPresence}
        hoverHighlight={minimapHoverHighlight}
        onKnockExit={onKnockExit}
      />

      {/* Full Zoomable Map Modal (portaled to document.body to escape .inspector--overlay stacking context) */}
      {showFullMap && (() => {
        const fullMapModalProps = resolveFullMapModalProps(
          fullMapOpenIntent,
          activeLoc.id,
          fullMapFocusNonce
        );
        const fullMapModal = (
          <div
            className="modal-backdrop map-fullscreen-modal-backdrop"
            onClick={requestPlainFullMapClose}
          >
            <div
              ref={fullMapDialogRef}
              role="dialog"
              aria-modal="true"
              aria-label={`${world.name} Spatial Topology`}
              tabIndex={-1}
              className="modal-panel map-fullscreen-modal-panel"
              onClick={(e) => e.stopPropagation()}
            >
              <SpatialTopologyView
                title={`${world.name} — Full Spatial Topology (${bundle.visible_locations.length} Locations)`}
                containers={effectiveContainers}
                locations={bundle.visible_locations}
                edges={activeEdges}
                activeLocationId={activeLoc.id}
                defaultSelectedLocationId={fullMapModalProps.defaultSelectedLocationId}
                externalFocusRequest={fullMapModalProps.externalFocusRequest}
                presentCharacterLocations={presentCharacterLocations}
                mode="campaign"
                worldContext={{
                  worldId: world.id,
                  worldName: world.name,
                  genre: world.global_rules.genre,
                  tone: world.global_rules.tone,
                  settingOverview: world.global_rules.setting_overview,
                }}
                onSaveMap={onSaveCampaignMap}
                onDirtyChange={setFullMapDirty}
                onClose={requestPlainFullMapClose}
                onRequestClose={requestPlainFullMapClose}
                onOverrideLocation={handleOverrideClick}
                coLocatedPartyNpcs={coLocatedPartyNpcs}
                mapMove={mapMove}
                isOverriding={isOverriding}
                onSaveCampaignLocationLore={onSaveCampaignLocationLore}
                onSaveCampaignContainerLore={onSaveCampaignContainerLore}
                unlockLore={Boolean(bundle.campaign.world_settings?.unlock_lore)}
                revealedLoreIds={activeDiscovery.revealed_lore_ids}
                onToggleLoreReveal={onToggleCampaignLoreReveal}
                revealedEdgeIds={activeDiscovery.revealed_edge_ids}
                onToggleEdgeReveal={onToggleCampaignEdgeReveal}
                revealedPropIds={activeDiscovery.revealed_prop_ids}
                worldArtifactLore={worldArtifactLore}
                propTransferTargets={propTransferTargets}
                onSaveCampaignLocationProps={onSaveCampaignLocationProps}
                onTogglePropReveal={onToggleCampaignPropReveal}
                onTransferProp={onTransferCampaignProp}
                isMutatingLocked={isMutatingLocked}
                onSaveWorldToLibrary={onSaveWorldToLibrary}
                isSaveWorldLocked={isMutatingLocked}
                visitedContainerIds={activeDiscovery.visited_container_ids}
                parties={activeParties}
                characterStates={bundle.character_states ?? {}}
                characterRecords={bundle.character_records ?? {}}
                worldTimestamp={bundle.current_world_snapshot.world_timestamp}
                spatialAccessContext={extractActivePlayerPartyAccessContext({
                  edgeBlockOverrides: bundle.current_world_snapshot.edge_block_overrides,
                  parties: activeParties,
                  characterStates: bundle.character_states ?? {},
                  personaTurnState: bundle.current_persona_turn_state,
                  personaSnapshot: bundle.campaign.persona_snapshot,
                  activeLocationId: activeLoc.id,
                  campaign: bundle.campaign,
                  onUpdateEdgeBranchLock,
                })}
                onOpenMechanicsHelp={
                  onOpenMechanicsHelp
                    ? (topicId) => {
                        if (!fullMapDirty) {
                          forceCloseFullMap();
                          onOpenMechanicsHelp(topicId);
                          return;
                        }
                        pendingFullMapAfterCloseRef.current = () =>
                          onOpenMechanicsHelp(topicId);
                        requestFullMapClose();
                      }
                    : undefined
                }
              />
            </div>
          </div>
        );
        return typeof document !== "undefined"
          ? createPortal(fullMapModal, document.body)
          : fullMapModal;
      })()}

      {/* 2. Who is here: Here (User Persona + present characters) & collapsed Elsewhere */}
      <div className="inspector-card inspector-collapsible">
        <div className="inspector-here-header">
          <span className="inspector-section-title">
            <Users size={13} color="var(--accent-emerald)" />
            Here
          </span>
          <span className="inspector-here-actions">
            {onOpenAddCharacterModal && (
              <button
                type="button"
                className="btn btn-sm inspector-add-char-btn"
                disabled={isMutatingLocked}
                onClick={onOpenAddCharacterModal}
                title="Add another character to this campaign"
              >
                <UserPlus size={12} /> + Add Character
              </button>
            )}
            <span className="inspector-section-meta">{1 + presentRows.length}</span>
          </span>
        </div>
        <PhysicalStateControl
          label={personaName}
          variant="inspector"
          portraitUrl={personaPortraitUrl}
          showYouBadge={personaName.toLowerCase() !== "you"}
          onOpenPersona={
            (!activePovChar || activePovChar.id === personaCharacterId) &&
            personaSnapshot &&
            onOpenPersonaInCodex
              ? () => onOpenPersonaInCodex(personaSnapshot.id)
              : activePovChar && onOpenCharacterInCodex
                ? () => onOpenCharacterInCodex(activePovChar.id)
                : undefined
          }
          stance={bundle.current_persona_turn_state?.physical_stance}
          context={bundle.current_persona_turn_state?.physical_context}
          isMutatingLocked={isMutatingLocked}
          onSave={onOverridePlayerPhysicalState} onOpenMechanicsHelp={onOpenMechanicsHelp}
        />
        {presentRows.map((row) => renderCharacterCard(row, false))}
        {presentRows.length === 0 && (
          <div className="inspector-here-empty">No other characters here</div>
        )}
      </div>

      {absentRows.length > 0 && (
        <InspectorSection
          storageKey="elsewhere"
          title="Elsewhere"
          icon={<MapPin size={13} color="var(--text-muted)" />}
          meta={absentRows.length}
          defaultOpen={defaultElsewhereOpen}
          bodyClassName="inspector-section-body--flush"
        >
          {absentRows.map((row) => renderCharacterCard(row, true))}
        </InspectorSection>
      )}
      </div>
    </aside>
  );
};
