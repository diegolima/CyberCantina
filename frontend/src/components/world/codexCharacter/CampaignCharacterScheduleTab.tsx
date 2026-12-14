import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowRight, Users } from "lucide-react";
import {
  USER_PARTY_MEMBER_ID,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type LocationContainer,
  type LocationEdge,
  type LocationNode,
  type MovementLinkOverride,
  type MovementPlanSuggestPayload,
  type MovementPlanSuggestResponse,
  type MovementPlanUpdatePayload,
  type PartyRecord,
  type ScheduleCopySource,
} from "../../../types";
import { findCharacterParty } from "../../../utils/scheduleHelpers";
import { ScheduleEditor, type ScheduleSaveResult } from "../../party/ScheduleEditor";
import { useWorldSheetSubEditor } from "../inspector/WorldSheetDirtyContext";

export interface CodexCharacterScheduleContext {
  containers: LocationContainer[];
  edges: LocationEdge[];
  revealedEdgeIds: string[];
  visitedLocationIds: string[];
  parties: PartyRecord[];
  participants?: readonly CharacterRecord[];
  personaName?: string | null;
  worldTimestamp: string | null;
  activeLocationId?: string;
  copySources?: ScheduleCopySource[];
  onPatchCharacterMovementPlan?: (
    characterId: string,
    payload: MovementPlanUpdatePayload
  ) => void | Promise<void>;
  onSuggestMovementPlan?: (
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
  onOpenPartyModal?: (focusPartyId?: string) => void;
  edgeBlockOverrides?: Readonly<Record<string, boolean>>;
  playerBypassBlockedLinks?: MovementLinkOverride[];
  onUpdatePlayerAccess?: (next: MovementLinkOverride[]) => Promise<unknown> | void;
  isUpdatingAccess?: boolean;
  accessActionError?: string | null;
}

export interface CampaignCharacterScheduleTabProps {
  character: CharacterRecord;
  state: CharacterStateSnapshot;
  locations: LocationNode[];
  unlockLore: boolean;
  isMutatingLocked: boolean;
  isActive: boolean;
  scheduleContext?: CodexCharacterScheduleContext;
  onClickCurrentLocation?: () => void;
}

export const CampaignCharacterScheduleTab: React.FC<CampaignCharacterScheduleTabProps> = ({
  character,
  state,
  locations,
  unlockLore,
  isMutatingLocked,
  isActive,
  scheduleContext,
  onClickCurrentLocation,
}) => {
  const [hasUnsavedChanges, setHasUnsavedChanges] = useState(false);
  const [confirmLeaveForParty, setConfirmLeaveForParty] = useState(false);
  const scheduleSaveRef = useRef<(() => Promise<ScheduleSaveResult>) | null>(null);

  useEffect(() => {
    setConfirmLeaveForParty(false);
  }, [character.id]);

  useWorldSheetSubEditor({
    id: "codex-schedule",
    tab: "codex",
    priority: 10,
    label: "Character Schedule",
    missingHandlerError:
      "Unable to save character schedule right now. Return to the character's Schedule tab and click Save Schedule.",
    saveErrorFallback: "Fix the highlighted character schedule issue before saving.",
    isDirty: Boolean(scheduleContext) && hasUnsavedChanges,
    getSaveHandler: () => scheduleSaveRef.current,
    enabled: Boolean(scheduleContext),
  });

  const parties = scheduleContext?.parties ?? [];
  const party = findCharacterParty(character.id, parties);
  const inPlayerParty = Boolean(party && party.member_ids.includes(USER_PARTY_MEMBER_ID));
  const partyLabel = party?.name || (inPlayerParty ? "Player Party" : "NPC Party");

  const handleQuickLink = () => {
    if (!scheduleContext?.onOpenPartyModal) return;
    if (hasUnsavedChanges) {
      setConfirmLeaveForParty(true);
      return;
    }
    scheduleContext.onOpenPartyModal(party?.id);
  };

  const warningBanner = party ? (
    <div className="schedule-party-warning" role="status">
      <div className="schedule-party-warning-body">
        <AlertTriangle size={15} />
        <div>
          <strong>
            {inPlayerParty
              ? "In Player Party — Personal Schedule Paused"
              : `In NPC Party (${partyLabel}) — Personal Schedule Paused`}
          </strong>
          <p>
            {inPlayerParty
              ? `${character.name}'s personal Routine and Route are ignored while traveling with your party. You can still edit and save changes now; they automatically resume when leaving.`
              : `${character.name} follows ${partyLabel}'s group schedule while in this party. Personal edits saved here stay paused until they leave or the party disbands.`}
          </p>
        </div>
      </div>
      {scheduleContext?.onOpenPartyModal && (
        <button
          type="button"
          className="btn btn-secondary btn-sm schedule-party-jump-btn"
          onClick={handleQuickLink}
        >
          <Users size={12} />
          <span>{inPlayerParty ? "Open Player Party" : "Manage Party Schedule"}</span>
          <ArrowRight size={12} />
        </button>
      )}
    </div>
  ) : undefined;

  return (
    <div
      className="codex-char-schedule-tab"
      style={{ display: isActive ? undefined : "none" }}
    >
      {confirmLeaveForParty && scheduleContext?.onOpenPartyModal && (
        <div className="schedule-dirty-guard-bar" role="alertdialog" aria-label="Unsaved schedule changes">
          <span>You have unsaved schedule edits. Discard them and switch to Party Management?</span>
          <div className="schedule-dirty-guard-actions">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setConfirmLeaveForParty(false)}
            >
              Stay
            </button>
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={() => {
                setConfirmLeaveForParty(false);
                scheduleContext.onOpenPartyModal?.(party?.id);
              }}
            >
              Discard &amp; Open
            </button>
          </div>
        </div>
      )}

      <ScheduleEditor
        unitKind="solo"
        unitId={character.id}
        unitLabel={character.name}
        currentLocationId={state.current_location_id}
        playerLocationId={scheduleContext?.activeLocationId}
        existingPlan={state.movement_plan ?? null}
        isPausedInParty={Boolean(party)}
        locations={locations}
        containers={scheduleContext?.containers ?? []}
        edges={scheduleContext?.edges ?? []}
        revealedEdgeIds={scheduleContext?.revealedEdgeIds ?? []}
        visitedLocationIds={scheduleContext?.visitedLocationIds ?? []}
        edgeBlockOverrides={scheduleContext?.edgeBlockOverrides ?? null}
        unitKeyItems={[...(state.equipped ?? []), ...(state.inventory ?? [])]}
        unlockLore={unlockLore}
        isLocked={isMutatingLocked}
        worldTimestamp={scheduleContext?.worldTimestamp ?? null}
        participants={scheduleContext?.participants}
        parties={scheduleContext?.parties}
        personaName={scheduleContext?.personaName}
        copySources={scheduleContext?.copySources}
        warningBanner={warningBanner}
        saveHandleRef={scheduleSaveRef}
        onClickCurrentLocation={onClickCurrentLocation}
        onDirtyChange={setHasUnsavedChanges}
        onSave={
          scheduleContext?.onPatchCharacterMovementPlan
            ? (payload) =>
                scheduleContext.onPatchCharacterMovementPlan!(character.id, payload)
            : undefined
        }
        onSuggest={
          scheduleContext?.onSuggestMovementPlan
            ? (preferredMode, preferredLayer) =>
                scheduleContext.onSuggestMovementPlan!({
                  unit_kind: "character",
                  unit_id: character.id,
                  unit_name: character.name,
                  start_location_id: state.current_location_id,
                  preferred_mode: preferredMode,
                  preferred_layer: preferredLayer,
                })
            : undefined
        }
      />
    </div>
  );
};
