import React, { useMemo, useState } from "react";
import type { WorldPromptContext } from "../../types";
import { ImageLightboxModal } from "../shared/ImageLightboxModal";
import { MapLinkInspectorSection } from "./MapLinkInspectorSection";
import { ContainerInspectorForm } from "./drawer/ContainerInspectorForm";
import { computeContainerDepthOptionsPure } from "./topologySnapshotOps";
import {
  type ContainerSupernodeStats,
  type ExternalPortalEntry,
  type MapDetailsDrawerProps,
} from "./drawer/drawerTypes";
import { GhostPortalInspector } from "./drawer/GhostPortalInspector";
import { LocationInspectorFooterSections } from "./drawer/LocationInspectorFooterSections";
import { LocationInspectorForm } from "./drawer/LocationInspectorForm";
import { MapOccupantsSection } from "./drawer/MapOccupantsSection";
import { useDrawerMagicWands } from "./drawer/useDrawerMagicWands";
import {
  canonicalLocationPairKey,
  computeVisibleMapPresence,
  type MapTransitUnit,
} from "../../utils/mapPresence";

export type {
  ContainerSupernodeStats,
  ExternalPortalEntry,
  MapDetailsDrawerProps,
  WorldPromptContext,
};

export const MapDetailsDrawer: React.FC<MapDetailsDrawerProps> = ({
  mode,
  selectedLocation,
  selectedContainer,
  selectedGhost = null,
  selectedGhostEdges = [],
  selectedEdgePair = null,
  selectedEdgeBundle = null,
  revealedEdgeIds = [],
  allEdges = [],
  isEdgeSavedSecretInDb = false,
  hasGhostOverride = false,
  containers,
  allLocations,
  dynamicPortalIds,
  externalPortals,
  containerStats,
  activeLocId,
  worldContext,
  isMutatingLocked = false,
  isLocationSavedInDb = true,
  isContainerSavedInDb = true,
  depthLabels,
  onClose,
  onPatchLocation,
  onPatchContainer,
  onPatchEdgePair,
  onResetCoordinates,
  onResetGhostCoords,
  onDeleteEdge,
  canDeleteEdge,
  onInspectEdgePair,
  onSelectEdgePair,
  onBackToBundle,
  onToggleEdgeReveal,
  onJumpToContainer,
  onDrillIntoContainer,
  coLocatedPartyNpcs = [],
  onOverrideLocation,
  mapMove,
  isOverriding = false,
  onSaveCampaignLocationLore,
  onSaveCampaignContainerLore,
  unlockLore = false,
  revealedLoreIds = [],
  onToggleLoreReveal,
  revealedPropIds = [],
  worldArtifactLore = [],
  propTransferTargets,
  onSaveCampaignLocationProps,
  onTogglePropReveal,
  onTransferProp,
  usedIconKeys = [],
  worldMedia = [],
  defaultStartingCharsByLocationId,
  visitedContainerIds = [],
  parties = [],
  characterStates = {},
  characterRecords = {},
  onOpenIconBrowser,
  canDeleteLocation,
  canDeleteContainer,
  canConvertLocation,
  canMoveOutToParent,
  onDeleteLocation,
  onDeleteContainer,
  onChangeContainerDepth,
  onSetStartingLocation,
  onConvertToContainer,
  onMoveOutToParent,
  onOpenMechanicsHelp,
  consistencyReport = null,
  worldTimestamp = null,
  mapPresence,
  projectedPresence,
  spatialAccessContext = null,
}) => {
  const containerDepthOptions = useMemo(
    () =>
      mode === "editor" && selectedContainer
        ? computeContainerDepthOptionsPure({
            container: selectedContainer,
            containers,
          })
        : null,
    [mode, selectedContainer, containers]
  );

  const [lightboxImage, setLightboxImage] = useState<{
    url: string;
    label: string;
    videoUrl?: string | null;
    videoMimeType?: string | null;
  } | null>(null);

  const {
    isLocStructuralLocked,
    isLocNarrativeLocked,
    isContVisited,
    isContNarrativeLocked,
    isLevel1ContainerSelected,
    parentContainerName,
    summaryWand,
    descriptionWand,
    tagsWand,
    isSecretOnlyCharStart,
  } = useDrawerMagicWands({
    mode,
    selectedLocation,
    selectedContainer,
    containers,
    allLocations,
    allEdges,
    visitedContainerIds,
    worldContext,
    isMutatingLocked,
    unlockLore,
    onPatchLocation,
    onPatchContainer,
  });

  const effectivePresence =
    mode === "campaign"
      ? mapPresence ??
        (parties.length > 0 || Object.keys(characterStates).length > 0
          ? computeVisibleMapPresence({
              locations: allLocations,
              edges: allEdges,
              parties,
              characterStates,
              characterRecords,
              activeLocationId: activeLocId ?? "",
              unlockLore,
              revealedEdgeIds,
            })
          : undefined)
      : undefined;

  if (
    (selectedEdgeBundle && selectedEdgeBundle.length > 0) ||
    selectedEdgePair
  ) {
    const activePairs =
      selectedEdgeBundle && selectedEdgeBundle.length > 0
        ? selectedEdgeBundle
        : selectedEdgePair
        ? [selectedEdgePair]
        : [];
    const seenTransit = new Set<string>();
    const linkTransitUnits: MapTransitUnit[] = [];
    if (effectivePresence) {
      for (const pair of activePairs) {
        const pairKey = canonicalLocationPairKey(
          pair.primary.from_location_id,
          pair.primary.to_location_id
        );
        const bucket = effectivePresence.transitBucketsByPairKey[pairKey];
        if (!bucket) continue;
        for (const u of bucket.units) {
          const uk = `${u.unitKind}:${u.unitId}`;
          if (!seenTransit.has(uk)) {
            seenTransit.add(uk);
            linkTransitUnits.push(u);
          }
        }
      }
    }
    return (
      <MapLinkInspectorSection
        mode={mode}
        unlockLore={unlockLore}
        isMutatingLocked={isMutatingLocked}
        selectedEdgePair={selectedEdgePair}
        selectedEdgeBundle={selectedEdgeBundle}
        allLocations={allLocations}
        allEdges={allEdges}
        revealedEdgeIds={revealedEdgeIds}
        isEdgeSavedSecretInDb={isEdgeSavedSecretInDb}
        onClose={onClose}
        onPatchEdgePair={onPatchEdgePair}
        onToggleEdgeReveal={onToggleEdgeReveal}
        onSelectEdgePair={onSelectEdgePair}
        onBackToBundle={onBackToBundle}
        onDeleteEdge={onDeleteEdge}
        canDeleteEdge={canDeleteEdge}
        onOpenMechanicsHelp={onOpenMechanicsHelp}
        spatialAccessContext={spatialAccessContext}
        occupantsSection={
          mode === "campaign" && linkTransitUnits.length > 0 ? (
            <MapOccupantsSection
              title="In Transit Here"
              transitUnits={linkTransitUnits}
            />
          ) : undefined
        }
        consistencyDiagnostic={
          selectedEdgePair && consistencyReport
            ? consistencyReport.diagnosticsByEdgeId[selectedEdgePair.primary.id] ?? null
            : null
        }
        reconciliationAdjustment={
          selectedEdgePair && consistencyReport
            ? consistencyReport.proposedByEdgeId[selectedEdgePair.primary.id] ?? null
            : null
        }
      />
    );
  }

  if (!selectedLocation && !selectedContainer && !selectedGhost) {
    return null;
  }

  const lightboxEl = lightboxImage ? (
    <ImageLightboxModal
      url={lightboxImage.url}
      label={lightboxImage.label}
      videoUrl={lightboxImage.videoUrl}
      videoMimeType={lightboxImage.videoMimeType}
      autoPlayVideo={mode === "campaign"}
      onClose={() => setLightboxImage(null)}
    />
  ) : null;

  if (selectedGhost) {
    const ghostOccupants =
      mode === "campaign"
        ? projectedPresence?.ghostOccupantsById[selectedGhost.destination.id] ??
          effectivePresence?.stationaryByLocationId[selectedGhost.destination.id] ??
          []
        : [];
    return (
      <GhostPortalInspector
        mode={mode}
        isMutatingLocked={isMutatingLocked}
        hasGhostOverride={hasGhostOverride}
        selectedGhost={selectedGhost}
        selectedGhostEdges={selectedGhostEdges}
        allLocations={allLocations}
        onClose={onClose}
        onResetGhostCoords={onResetGhostCoords}
        onInspectEdgePair={onInspectEdgePair}
        onJumpToContainer={onJumpToContainer}
        onDeleteEdge={onDeleteEdge}
        occupants={ghostOccupants}
      />
    );
  }

  if (selectedContainer) {
    const containerOccupants =
      mode === "campaign"
        ? projectedPresence?.supernodeOccupantsById[selectedContainer.id] ?? []
        : [];
    return (
      <>
        <ContainerInspectorForm
          mode={mode}
          selectedContainer={selectedContainer}
          depthLabels={depthLabels}
          worldContext={worldContext}
          usedIconKeys={usedIconKeys}
          worldMedia={worldMedia}
          containerStats={containerStats}
          parentContainerName={parentContainerName}
          isMutatingLocked={isMutatingLocked}
          isContVisited={isContVisited}
          isContNarrativeLocked={isContNarrativeLocked}
          isLevel1ContainerSelected={isLevel1ContainerSelected}
          isContainerSavedInDb={isContainerSavedInDb}
          unlockLore={unlockLore}
          revealedLoreIds={revealedLoreIds}
          descriptionWand={descriptionWand}
          tagsWand={tagsWand}
          onClose={onClose}
          onPatchContainer={onPatchContainer}
          onResetCoordinates={onResetCoordinates}
          onDrillIntoContainer={onDrillIntoContainer}
          onOpenIconBrowser={onOpenIconBrowser}
          onSaveCampaignContainerLore={onSaveCampaignContainerLore}
          onToggleLoreReveal={onToggleLoreReveal}
          canMoveOutToParent={canMoveOutToParent}
          canDeleteContainer={canDeleteContainer}
          onMoveOutToParent={onMoveOutToParent}
          onDeleteContainer={onDeleteContainer}
          depthOptions={containerDepthOptions}
          onChangeContainerDepth={onChangeContainerDepth}
          onOpenLightbox={setLightboxImage}
          occupants={containerOccupants}
        />
        {lightboxEl}
      </>
    );
  }

  if (!selectedLocation) return null;
  const locationOccupants =
    mode === "campaign"
      ? effectivePresence?.stationaryByLocationId[selectedLocation.id] ?? []
      : [];

  return (
    <>
      <LocationInspectorForm
        mode={mode}
        unlockLore={unlockLore}
        selectedLocation={selectedLocation}
        containers={containers}
        allLocations={allLocations}
        allEdges={allEdges}
        dynamicPortalIds={dynamicPortalIds}
        activeLocId={activeLocId}
        worldContext={worldContext}
        consistencyReport={consistencyReport}
        coLocatedPartyNpcs={coLocatedPartyNpcs}
        isMutatingLocked={isMutatingLocked}
        isLocStructuralLocked={isLocStructuralLocked}
        isLocNarrativeLocked={isLocNarrativeLocked}
        isLocationSavedInDb={isLocationSavedInDb}
        isSecretOnlyCharStart={isSecretOnlyCharStart}
        usedIconKeys={usedIconKeys}
        worldMedia={worldMedia}
        defaultStartingChars={
          defaultStartingCharsByLocationId?.[selectedLocation.id]
        }
        isOverriding={isOverriding}
        summaryWand={summaryWand}
        descriptionWand={descriptionWand}
        tagsWand={tagsWand}
        onClose={onClose}
        onPatchLocation={onPatchLocation}
        onResetCoordinates={onResetCoordinates}
        onOverrideLocation={onOverrideLocation}
        mapMove={mapMove}
        onOpenIconBrowser={onOpenIconBrowser}
        onOpenLightbox={setLightboxImage}
        occupants={locationOccupants}
        footer={
          <LocationInspectorFooterSections
            mode={mode}
            selectedLocation={selectedLocation}
            allLocations={allLocations}
            allContainers={containers}
            allEdges={allEdges}
            externalPortals={externalPortals}
            parentContainerName={parentContainerName}
            worldContext={worldContext}
            isMutatingLocked={isMutatingLocked}
            isLocationSavedInDb={isLocationSavedInDb}
            unlockLore={unlockLore}
            revealedLoreIds={revealedLoreIds}
            revealedPropIds={revealedPropIds}
            revealedEdgeIds={revealedEdgeIds}
            worldArtifactLore={worldArtifactLore}
            propTransferTargets={propTransferTargets}
            parties={parties}
            characterStates={characterStates}
            characterRecords={characterRecords}
            worldTimestamp={worldTimestamp}
            onPatchLocation={onPatchLocation}
            onInspectEdgePair={onInspectEdgePair}
            onDeleteEdge={onDeleteEdge}
            onSaveCampaignLocationProps={onSaveCampaignLocationProps}
            onTogglePropReveal={onTogglePropReveal}
            onTransferProp={onTransferProp}
            onSaveCampaignLocationLore={onSaveCampaignLocationLore}
            onToggleLoreReveal={onToggleLoreReveal}
            canConvertLocation={canConvertLocation}
            canMoveOutToParent={canMoveOutToParent}
            canDeleteLocation={canDeleteLocation}
            onSetStartingLocation={onSetStartingLocation}
            onConvertToContainer={onConvertToContainer}
            onMoveOutToParent={onMoveOutToParent}
            onDeleteLocation={onDeleteLocation}
          />
        }
      />
      {lightboxEl}
    </>
  );
};
