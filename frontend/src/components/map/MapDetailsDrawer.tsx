import React, { useState } from "react";
import type { WorldPromptContext } from "../../types";
import { ImageLightboxModal } from "../shared/ImageLightboxModal";
import { MapLinkInspectorSection } from "./MapLinkInspectorSection";
import { ContainerInspectorForm } from "./drawer/ContainerInspectorForm";
import {
  type ContainerSupernodeStats,
  type ExternalPortalEntry,
  type MapDetailsDrawerProps,
} from "./drawer/drawerTypes";
import { GhostPortalInspector } from "./drawer/GhostPortalInspector";
import { LocationInspectorFooterSections } from "./drawer/LocationInspectorFooterSections";
import { LocationInspectorForm } from "./drawer/LocationInspectorForm";
import { useDrawerMagicWands } from "./drawer/useDrawerMagicWands";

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
  onSetStartingLocation,
  onConvertToContainer,
  onMoveOutToParent,
  onOpenMechanicsHelp,
  consistencyReport = null,
  worldTimestamp = null,
}) => {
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

  if (
    (selectedEdgeBundle && selectedEdgeBundle.length > 0) ||
    selectedEdgePair
  ) {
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
      />
    );
  }

  if (selectedContainer) {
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
          onOpenLightbox={setLightboxImage}
        />
        {lightboxEl}
      </>
    );
  }

  if (!selectedLocation) return null;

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
        isOverriding={isOverriding}
        summaryWand={summaryWand}
        descriptionWand={descriptionWand}
        tagsWand={tagsWand}
        onClose={onClose}
        onPatchLocation={onPatchLocation}
        onResetCoordinates={onResetCoordinates}
        onOverrideLocation={onOverrideLocation}
        onOpenIconBrowser={onOpenIconBrowser}
        onOpenLightbox={setLightboxImage}
        footer={
          <LocationInspectorFooterSections
            mode={mode}
            selectedLocation={selectedLocation}
            allLocations={allLocations}
            allEdges={allEdges}
            externalPortals={externalPortals}
            parentContainerName={parentContainerName}
            worldContext={worldContext}
            isMutatingLocked={isMutatingLocked}
            isLocationSavedInDb={isLocationSavedInDb}
            unlockLore={unlockLore}
            revealedLoreIds={revealedLoreIds}
            revealedPropIds={revealedPropIds}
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
