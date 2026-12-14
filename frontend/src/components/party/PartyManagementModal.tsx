import React, { useMemo } from "react";
import { Users, X } from "lucide-react";
import type {
  CharacterRecord, CharacterStateSnapshot, CreateNpcPartyPayload, LocationContainer,
  LocationEdge, LocationNode, LocationOverrideOptions, MechanicsTopicId, MovementLinkOverride,
  MovementPlanSuggestPayload, MovementPlanSuggestResponse, MovementPlanUpdatePayload,
  PartyActionSpec, PartyRecord,
} from "../../types";
import { buildCampaignScheduleCopySources } from "../../utils/scheduleImportHelpers";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import { MapLocationPickerModal } from "../map/MapLocationPickerModal";
import { usePartyManagementState } from "./usePartyManagementState";
import { PlayerPartySection } from "./PlayerPartySection";
import { NpcPartiesSection } from "./NpcPartiesSection";
import { SoloCharactersSection } from "./SoloCharactersSection";

const EMPTY_CONTAINERS: LocationContainer[] = [];
const EMPTY_EDGES: LocationEdge[] = [];
const EMPTY_IDS: string[] = [];

export interface PartyManagementModalProps {
  isOpen: boolean;
  onClose: () => void;
  campaignId?: string;
  parties: PartyRecord[];
  activeLocationId: string;
  containers?: LocationContainer[];
  locations: LocationNode[];
  edges?: LocationEdge[];
  revealedEdgeIds?: string[];
  visitedLocationIds?: string[];
  unlockLore?: boolean;
  presentCharacterIds: string[];
  characterRecords: Record<string, CharacterRecord>;
  characterStates: Record<string, CharacterStateSnapshot>;
  worldTimestamp?: string | null;
  personaName?: string | null;
  isMutatingLocked?: boolean;
  onSubmitPartyTurn: (action: PartyActionSpec) => void | Promise<void>;
  onOverrideLocation?: (locationId: string, options?: LocationOverrideOptions) => void | Promise<void>;
  onOverrideCharacterLocation: (characterId: string, locationId: string) => void | Promise<void>;
  onOverridePartyLocation?: (partyId: string, locationId: string) => void | Promise<void>;
  onCreateNpcParty: (payload: CreateNpcPartyPayload) => void | Promise<void>;
  onDisbandNpcParty: (partyId: string) => void | Promise<void>;
  onPatchPartyMovementPlan?: (partyId: string, payload: MovementPlanUpdatePayload) => void | Promise<void>;
  onPatchCharacterMovementPlan?: (characterId: string, payload: MovementPlanUpdatePayload) => void | Promise<void>;
  onSuggestMovementPlan?: (payload: MovementPlanSuggestPayload) => Promise<MovementPlanSuggestResponse>;
  initialFocusPartyId?: string | null;
  focusNonce?: number;
  onOpenCharacterSchedule?: (characterId: string) => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  playerBypassBlockedLinks?: MovementLinkOverride[];
  isUpdatingAccess?: boolean;
  accessActionError?: string | null;
  onUpdatePlayerAccess?: (next: MovementLinkOverride[]) => Promise<unknown> | void;
}

export const PartyManagementModal: React.FC<PartyManagementModalProps> = ({
  isOpen,
  onClose,
  campaignId: _campaignId,
  parties,
  activeLocationId,
  containers = EMPTY_CONTAINERS,
  locations,
  edges = EMPTY_EDGES,
  revealedEdgeIds = EMPTY_IDS,
  visitedLocationIds = EMPTY_IDS,
  unlockLore = false,
  presentCharacterIds,
  characterRecords,
  characterStates,
  worldTimestamp = null,
  personaName,
  isMutatingLocked = false,
  onSubmitPartyTurn,
  onOverrideLocation,
  onOverrideCharacterLocation,
  onOverridePartyLocation,
  onCreateNpcParty,
  onDisbandNpcParty,
  onPatchPartyMovementPlan,
  onPatchCharacterMovementPlan,
  onSuggestMovementPlan,
  initialFocusPartyId = null,
  focusNonce = 0,
  onOpenCharacterSchedule,
  onOpenMechanicsHelp,
  edgeBlockOverrides = null,
  playerBypassBlockedLinks = [],
  isUpdatingAccess = false,
  accessActionError = null,
  onUpdatePlayerAccess,
}) => {
  const state = usePartyManagementState({
    isOpen,
    onClose,
    parties,
    activeLocationId,
    locations,
    edges,
    revealedEdgeIds,
    visitedLocationIds,
    unlockLore,
    presentCharacterIds,
    characterRecords,
    characterStates,
    worldTimestamp,
    personaName,
    isMutatingLocked,
    initialFocusPartyId,
    focusNonce,
    onSubmitPartyTurn,
    onOverrideLocation,
    onOverrideCharacterLocation,
    onOverridePartyLocation,
    onCreateNpcParty,
    onDisbandNpcParty,
    onSuggestMovementPlan,
  });

  const scheduleParticipants = useMemo(() => Object.values(characterRecords), [characterRecords]);
  const scheduleCopySources = useMemo(
    () => buildCampaignScheduleCopySources({ characterRecords, characterStates, parties }),
    [characterRecords, characterStates, parties]
  );

  if (!isOpen) return null;

  const picker = state.relocatePickerTarget;
  const pickerOriginId =
    picker?.kind === "builder_routine"
      ? state.npcBuilderLocId || activeLocationId
      : picker?.currentLocId ?? activeLocationId;
  const pickerInitialIds =
    picker?.kind === "builder_routine"
      ? picker.initialLocId
        ? [picker.initialLocId]
        : []
      : picker
        ? [picker.currentLocId]
        : [];
  const pickerTitle =
    picker?.kind === "character"
      ? `Relocate ${picker.charName}`
      : picker?.kind === "player_party" || picker?.kind === "npc_party"
        ? `Move ${picker.partyName}`
        : "Pick Stop Destination";
  const pickerWarning =
    picker?.kind === "character" && picker.partyName ? (
      <>
        Moving <strong>{picker.charName}</strong> to another location removes them from{" "}
        <strong>{picker.partyName}</strong>.
      </>
    ) : undefined;

  return (
    <div className="modal-backdrop" onClick={state.requestClose}>
      <div
        ref={state.dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="Party Management"
        tabIndex={-1}
        className="modal-panel party-modal-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Users size={18} color="var(--accent-cyan)" />
            <h2 style={{ margin: 0, fontSize: "1.05rem" }}>Party Management</h2>
            <MechanicsHelpButton
              topicId="spatial-parties"
              label="Parties & Strict Co-Location"
              onOpenHelp={onOpenMechanicsHelp}
            />
          </div>
          <button
            type="button"
            className="btn"
            style={{ padding: "4px 6px" }}
            onClick={state.requestClose}
            aria-label="Close Party Management"
          >
            <X size={16} />
          </button>
        </div>

        <div
          className="modal-body"
          style={{ overflowY: "auto", display: "flex", flexDirection: "column", gap: 14 }}
        >
          {state.localError && (
            <div className="party-modal-error" role="alert">
              {state.localError}
            </div>
          )}

          <PlayerPartySection
            playerParty={state.playerParty}
            playerLabel={state.playerLabel}
            playerPartyNpcIds={state.playerPartyNpcIds}
            activeLocationId={activeLocationId}
            locNameById={state.locNameById}
            invitableCoLocatedNpcs={state.invitableCoLocatedNpcs}
            actionMessage={state.actionMessage}
            setActionMessage={state.setActionMessage}
            selectedInviteIds={state.selectedInviteIds}
            setSelectedInviteIds={state.setSelectedInviteIds}
            confirmDisbandId={state.confirmDisbandId}
            setConfirmDisbandId={state.setConfirmDisbandId}
            isLocked={state.isLocked}
            getCharName={state.getCharName}
            getCharCurrentLoc={state.getCharCurrentLoc}
            onOpenRelocateCharacter={state.openRelocateCharacterPicker}
            onOpenMovePlayerParty={state.openMovePlayerPartyPicker}
            submitInCharacterAction={state.submitInCharacterAction}
            playerBypassBlockedLinks={playerBypassBlockedLinks}
            edges={edges}
            locations={locations}
            revealedEdgeIds={revealedEdgeIds}
            allowedLocationIds={state.playerReachableIds}
            edgeBlockOverrides={edgeBlockOverrides}
            unlockLore={unlockLore}
            isUpdatingAccess={isUpdatingAccess}
            accessActionError={accessActionError}
            onUpdatePlayerAccess={onUpdatePlayerAccess}
          />

          <NpcPartiesSection
            npcParties={state.npcParties}
            showCreateNpcForm={state.showCreateNpcForm}
            setShowCreateNpcForm={state.setShowCreateNpcForm}
            eligibleNpcLocations={state.eligibleNpcLocations}
            npcBuilderLocId={state.npcBuilderLocId}
            setNpcBuilderLocId={state.setNpcBuilderLocId}
            npcBuilderMembers={state.npcBuilderMembers}
            setNpcBuilderMembers={state.setNpcBuilderMembers}
            npcBuilderName={state.npcBuilderName}
            setNpcBuilderName={state.setNpcBuilderName}
            npcBuilderGoal={state.npcBuilderGoal}
            setNpcBuilderGoal={state.setNpcBuilderGoal}
            npcBuilderInheritRoute={state.npcBuilderInheritRoute}
            setNpcBuilderInheritRoute={state.setNpcBuilderInheritRoute}
            npcBuilderMovementPlan={state.npcBuilderMovementPlan}
            setNpcBuilderMovementPlan={state.setNpcBuilderMovementPlan}
            npcBuilderSuggesting={state.npcBuilderSuggesting}
            npcBuilderSuggestError={state.npcBuilderSuggestError}
            npcBuilderSuggestRationale={state.npcBuilderSuggestRationale}
            npcBuilderSuggestSpeed={state.npcBuilderSuggestSpeed}
            setNpcBuilderSuggestSpeed={state.setNpcBuilderSuggestSpeed}
            npcBuilderAllowedLocations={state.npcBuilderAllowedLocations}
            builderCandidates={state.builderCandidates}
            clearBuilderDraft={state.clearBuilderDraft}
            handleSuggestBuilderPlan={state.handleSuggestBuilderPlan}
            handleCreateNpcGroupSubmit={state.handleCreateNpcGroupSubmit}
            expandedRouteKey={state.expandedRouteKey}
            setExpandedRouteKey={state.setExpandedRouteKey}
            confirmDisbandId={state.confirmDisbandId}
            setConfirmDisbandId={state.setConfirmDisbandId}
            setBusyAction={state.setBusyAction}
            setLocalError={state.setLocalError}
            activeLocationId={activeLocationId}
            containers={containers}
            locations={locations}
            edges={edges}
            revealedEdgeIds={revealedEdgeIds}
            visitedLocationIds={visitedLocationIds}
            unlockLore={unlockLore}
            worldTimestamp={worldTimestamp}
            locNameById={state.locNameById}
            playerReachableIds={state.playerReachableIds}
            isLocked={state.isLocked}
            getCharName={state.getCharName}
            getCharCurrentLoc={state.getCharCurrentLoc}
            onOpenRelocateCharacter={state.openRelocateCharacterPicker}
            onOpenMoveNpcParty={state.openMoveNpcPartyPicker}
            onPickBuilderLocation={state.openBuilderRoutinePicker}
            handleDisbandNpcGroup={state.handleDisbandNpcGroup}
            copySources={scheduleCopySources}
            participants={scheduleParticipants}
            allParties={parties}
            personaName={personaName}
            characterStates={characterStates}
            edgeBlockOverrides={edgeBlockOverrides}
            onPatchPartyMovementPlan={onPatchPartyMovementPlan}
            onSuggestMovementPlan={onSuggestMovementPlan}
          />

          <SoloCharactersSection
            soloCharacters={state.soloCharacters}
            showSoloSection={state.showSoloSection}
            setShowSoloSection={state.setShowSoloSection}
            characterStates={characterStates}
            expandedRouteKey={state.expandedRouteKey}
            setExpandedRouteKey={state.setExpandedRouteKey}
            setBusyAction={state.setBusyAction}
            setLocalError={state.setLocalError}
            activeLocationId={activeLocationId}
            locations={locations}
            edges={edges}
            revealedEdgeIds={revealedEdgeIds}
            visitedLocationIds={visitedLocationIds}
            unlockLore={unlockLore}
            worldTimestamp={worldTimestamp}
            locNameById={state.locNameById}
            playerReachableIds={state.playerReachableIds}
            isLocked={state.isLocked}
            getCharCurrentLoc={state.getCharCurrentLoc}
            copySources={scheduleCopySources}
            participants={scheduleParticipants}
            parties={parties}
            personaName={personaName}
            onOpenRelocateCharacter={(charId) => state.openRelocateCharacterPicker(charId, null)}
            onPatchCharacterMovementPlan={onPatchCharacterMovementPlan}
            onSuggestMovementPlan={onSuggestMovementPlan}
            onOpenCharacterSchedule={onOpenCharacterSchedule}
            edgeBlockOverrides={edgeBlockOverrides}
          />
        </div>
      </div>
      <MapLocationPickerModal
        isOpen={picker !== null}
        pickerMode="single"
        title={pickerTitle}
        confirmLabel={picker?.kind === "builder_routine" ? "Confirm Destination" : "Move Here"}
        warningBanner={pickerWarning}
        disallowOriginConfirmation={picker !== null && picker.kind !== "builder_routine"}
        originLocationId={pickerOriginId}
        playerLocationId={activeLocationId}
        initialSelectedLocationIds={pickerInitialIds}
        locations={locations}
        containers={containers}
        edges={edges}
        unlockLore={unlockLore}
        revealedEdgeIds={revealedEdgeIds}
        visitedLocationIds={visitedLocationIds}
        onConfirmSingle={state.confirmRelocatePicker}
        onCancel={state.closeRelocatePicker}
      />
    </div>
  );
};
