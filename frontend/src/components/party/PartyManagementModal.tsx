import React from "react";
import { Users, X } from "lucide-react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  CreateNpcPartyPayload,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MechanicsTopicId,
  MovementPlanSuggestPayload,
  MovementPlanSuggestResponse,
  MovementPlanUpdatePayload,
  PartyActionSpec,
  PartyRecord,
} from "../../types";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import { usePartyManagementState } from "./usePartyManagementState";
import { PlayerPartySection } from "./PlayerPartySection";
import { NpcPartiesSection } from "./NpcPartiesSection";
import { SoloCharactersSection } from "./SoloCharactersSection";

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
  onOverrideCharacterLocation: (
    characterId: string,
    locationId: string
  ) => void | Promise<void>;
  onCreateNpcParty: (payload: CreateNpcPartyPayload) => void | Promise<void>;
  onDisbandNpcParty: (partyId: string) => void | Promise<void>;
  onPatchPartyMovementPlan?: (
    partyId: string,
    payload: MovementPlanUpdatePayload
  ) => void | Promise<void>;
  onPatchCharacterMovementPlan?: (
    characterId: string,
    payload: MovementPlanUpdatePayload
  ) => void | Promise<void>;
  onSuggestMovementPlan?: (
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
  initialFocusPartyId?: string | null;
  focusNonce?: number;
  onOpenCharacterSchedule?: (characterId: string) => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
}

export const PartyManagementModal: React.FC<PartyManagementModalProps> = ({
  isOpen,
  onClose,
  campaignId: _campaignId,
  parties,
  activeLocationId,
  containers = [],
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
  onOverrideCharacterLocation,
  onCreateNpcParty,
  onDisbandNpcParty,
  onPatchPartyMovementPlan,
  onPatchCharacterMovementPlan,
  onSuggestMovementPlan,
  initialFocusPartyId = null,
  focusNonce = 0,
  onOpenCharacterSchedule,
  onOpenMechanicsHelp,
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
    onOverrideCharacterLocation,
    onCreateNpcParty,
    onDisbandNpcParty,
    onSuggestMovementPlan,
  });

  if (!isOpen) return null;

  return (
    <div className="modal-backdrop" onClick={onClose}>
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
            onClick={onClose}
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
            locations={locations}
            locNameById={state.locNameById}
            invitableCoLocatedNpcs={state.invitableCoLocatedNpcs}
            actionMessage={state.actionMessage}
            setActionMessage={state.setActionMessage}
            selectedInviteIds={state.selectedInviteIds}
            setSelectedInviteIds={state.setSelectedInviteIds}
            confirmDisbandId={state.confirmDisbandId}
            setConfirmDisbandId={state.setConfirmDisbandId}
            setMoveTargets={state.setMoveTargets}
            isLocked={state.isLocked}
            getCharName={state.getCharName}
            getCharCurrentLoc={state.getCharCurrentLoc}
            getMoveTarget={state.getMoveTarget}
            handleRelocateChar={state.handleRelocateChar}
            submitInCharacterAction={state.submitInCharacterAction}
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
            setMoveTargets={state.setMoveTargets}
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
            getMoveTarget={state.getMoveTarget}
            handleRelocateChar={state.handleRelocateChar}
            handleDisbandNpcGroup={state.handleDisbandNpcGroup}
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
            setMoveTargets={state.setMoveTargets}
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
            getMoveTarget={state.getMoveTarget}
            handleRelocateChar={state.handleRelocateChar}
            onPatchCharacterMovementPlan={onPatchCharacterMovementPlan}
            onSuggestMovementPlan={onSuggestMovementPlan}
            onOpenCharacterSchedule={onOpenCharacterSchedule}
          />
        </div>
      </div>
    </div>
  );
};
