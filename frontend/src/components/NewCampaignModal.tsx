import React from "react";
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  FolderPlus,
  Sparkles,
  X,
} from "lucide-react";
import {
  CAMPAIGN_PREFIXES,
  resolveDefaultNarrativeVoice,
  resolveInitialCharacterIds,
  resolveInitialPersonaId,
  resolveInitialWorldId,
  type CampaignWizardStep,
} from "./newCampaign/newCampaignInitializers";
import { NewCampaignPartiesStep } from "./newCampaign/NewCampaignPartiesStep";
import { NewCampaignReviewStep } from "./newCampaign/NewCampaignReviewStep";
import {
  NewCampaignPreparingOverlay,
  NewCampaignStep1Basics,
  NewCampaignStep2Characters,
  NewCampaignStepBadges,
} from "./newCampaign/NewCampaignSetupSteps";
import {
  useNewCampaignState,
  type NewCampaignModalProps,
} from "./newCampaign/useNewCampaignState";

export {
  CAMPAIGN_PREFIXES,
  resolveDefaultNarrativeVoice,
  resolveInitialCharacterIds,
  resolveInitialPersonaId,
  resolveInitialWorldId,
};
export type { CampaignWizardStep, NewCampaignModalProps };

export const NewCampaignModal: React.FC<NewCampaignModalProps> = (props) => {
  const { personas, onClose, onOpenPersonaModal } = props;
  const s = useNewCampaignState(props);

  return (
    <div
      className="modal-backdrop"
      onClick={() => {
        if (!s.isSubmitting) onClose();
      }}
    >
      <div
        ref={s.dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={s.titleId}
        tabIndex={-1}
        data-workspace-gm-shortcut-blocked="true"
        className="modal-panel"
        style={{
          width: "min(660px, 95vw)",
          maxHeight: "92vh",
          display: "flex",
          flexDirection: "column",
          position: "relative",
          overflow: "hidden",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {s.isSubmitting && <NewCampaignPreparingOverlay startFocus={s.startFocus} />}

        <div className="modal-header">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              color: "var(--accent-emerald)",
            }}
          >
            <FolderPlus size={18} />
            <span id={s.titleId} style={{ fontWeight: 600 }}>
              Launch Campaign
            </span>
          </div>

          <NewCampaignStepBadges
            step={s.step}
            selectedCharCount={s.selectedCharIds.length}
            canProceedCast={s.canLaunchWithCast}
            isSubmitting={s.isSubmitting}
            onSelectStep={s.setStep}
          />

          <button
            type="button"
            className="btn"
            onClick={onClose}
            disabled={s.isSubmitting}
          >
            <X size={15} />
          </button>
        </div>

        <div
          className="modal-body"
          style={{
            flex: 1,
            overflowY: "auto",
            padding: "16px 20px",
            display: "flex",
            flexDirection: "column",
            gap: 16,
          }}
        >
          {s.errorMsg && (
            <div
              style={{
                color: "#fda4af",
                fontSize: "0.82rem",
                background: "rgba(239, 68, 68, 0.12)",
                border: "1px solid rgba(239, 68, 68, 0.3)",
                padding: "8px 12px",
                borderRadius: 6,
                display: "flex",
                alignItems: "center",
                gap: 8,
              }}
            >
              <AlertCircle size={14} color="#fda4af" />
              <span>{s.errorMsg}</span>
            </div>
          )}

          {s.step === 1 && (
            <NewCampaignStep1Basics
              campaignName={s.campaignName}
              selectedWorldId={s.selectedWorldId}
              selectableWorlds={s.selectableWorlds}
              protagonistMode={s.protagonistMode}
              onChangeProtagonistMode={s.setProtagonistMode}
              selectedPersonaId={s.selectedPersonaId}
              personas={personas}
              selectedPersona={s.selectedPersona}
              eligibleCastCharacters={s.eligibleCastCharacters}
              initialPovCharacterId={s.initialPovCharacterId}
              selectedInitialPovCharacter={s.activeProtagonistChar}
              isLoadingWorldCast={s.isLoadingWorldCast}
              onChangeCampaignName={(name) => {
                s.setCampaignName(name);
                s.setHasUserEditedName(true);
              }}
              onChangeWorld={s.handleWorldChange}
              onChangePersonaId={s.setSelectedPersonaId}
              onChangeInitialPovCharacterId={s.setInitialPovCharacterId}
              onOpenNewPersona={
                onOpenPersonaModal
                  ? () => {
                      onClose();
                      onOpenPersonaModal();
                    }
                  : undefined
              }
            />
          )}

          {s.step === 2 && (
            <NewCampaignStep2Characters
              selectableCharacters={s.selectableCharacters}
              visibleSelectableCharacters={s.visibleSelectableCharacters}
              selectedCharIds={s.selectedCharIds}
              charSearch={s.charSearch}
              effectiveCharWorldFilter={s.effectiveCharWorldFilter}
              charWorldFilterOptions={s.charWorldFilterOptions}
              selectedWorldId={s.selectedWorldId}
              selectableWorldMap={s.selectableWorldMap}
              onChangeSearch={s.setCharSearch}
              onChangeWorldFilter={s.setCharWorldFilter}
              onToggleWorldFilterBadge={s.toggleStep2WorldFilter}
              onToggleChar={s.handleToggleChar}
              onClearFilters={() => {
                s.setCharSearch("");
                s.setCharWorldFilter("");
              }}
              worldBundledCastCount={s.bundledCastCount}
              includeWorldCast={s.includeWorldCast}
              onChangeIncludeWorldCast={s.setIncludeWorldCast}
              activeProtagonistChar={s.activeProtagonistChar}
            />
          )}

          {s.step === 3 && (
            <NewCampaignPartiesStep
              selectedWorld={s.selectedWorld}
              selectedCharacters={s.selectedCharacters}
              soloCharacters={s.soloCharacters}
              startInPartyIds={s.startInPartyIds}
              draftNpcParties={s.draftNpcParties}
              charLocationMap={s.charLocationMap}
              charRoutines={s.charRoutines}
              charRoutineOverrides={s.charRoutineOverrides}
              routineSpeedDrafts={s.routineSpeedDrafts}
              openRoutineKey={s.openRoutineKey}
              suggestingKey={s.suggestingKey}
              suggestErrors={s.suggestErrors}
              suggestRationales={s.suggestRationales}
              showNpcBuilder={s.showNpcBuilder}
              npcBuilderMemberIds={s.npcBuilderMemberIds}
              npcBuilderLocationId={s.npcBuilderLocationId}
              npcBuilderLeaderId={s.npcBuilderLeaderId}
              npcBuilderName={s.npcBuilderName}
              npcBuilderGoal={s.npcBuilderGoal}
              npcBuilderRoutine={s.npcBuilderRoutine}
              charById={s.charById}
              locById={s.locById}
              startingLoc={s.startingLoc}
              startLocId={s.startLocId}
              charStartingLocs={s.charStartingLocs}
              availableSpawnLocations={s.availableSpawnLocations}
              nonSecretReachableLocations={s.nonSecretReachableLocations}
              nonSecretReachableIds={s.nonSecretReachableIds}
              canConfigureStartingRoutines={s.canConfigureStartingRoutines}
              isSubmitting={s.isSubmitting}
              onTogglePlayerPartyMember={s.handleTogglePlayerPartyMember}
              onOpenNpcBuilder={s.openNpcBuilder}
              onCancelNpcBuilder={() => s.resetNpcBuilder(s.startLocId)}
              onToggleBuilderMember={s.toggleBuilderMember}
              onChangeBuilderLocationId={s.handleChangeBuilderLocationId}
              onChangeBuilderLeaderId={s.setNpcBuilderLeaderId}
              onChangeBuilderName={s.setNpcBuilderName}
              onChangeBuilderGoal={s.setNpcBuilderGoal}
              onSetBuilderRoutine={s.setNpcBuilderRoutine}
              onSaveNpcParty={s.handleSaveNpcParty}
              onRemoveNpcParty={s.handleRemoveNpcParty}
              onSetDraftNpcParties={s.setDraftNpcParties}
              onSetCharLocationMap={s.setCharLocationMap}
              onSetCharRoutines={s.setCharRoutines}
              onSetRoutineSpeedDrafts={s.setRoutineSpeedDrafts}
              onSetOpenRoutineKey={s.setOpenRoutineKey}
              onClearSuggestUiKey={s.clearRoutineSuggestUiKey}
              onRunRoutineSuggest={s.runRoutineSuggest}
            />
          )}

          {s.step === 4 && (
            <NewCampaignReviewStep
              startFocus={s.startFocus}
              startingLoc={s.startingLoc}
              startLocId={s.startLocId}
              hasWorldStartMsg={s.hasWorldStartMsg}
              coLocatedCharacters={s.coLocatedCharacters}
              focusedCharacter={s.focusedCharacter}
              effectiveNarrativeVoice={s.effectiveNarrativeVoice}
              recommendedNarrativeVoice={s.recommendedNarrativeVoice}
              showProsePreview={s.showProsePreview}
              coLocatedParties={s.coLocatedParties}
              offScreenCharacters={s.offScreenCharacters}
              charById={s.charById}
              locById={s.locById}
              effectiveLocations={s.effectiveLocations}
              selectedCharCount={s.selectedCharIds.length}
              worldBundledCastCount={s.bundledCastCount}
              includeWorldCast={s.includeWorldCast}
              onSelectFocus={s.setStartFocus}
              onSelectFocusCharId={s.setFocusCharId}
              onSelectNarrativeVoice={(voice) => {
                s.setHasManualVoiceOverride(true);
                s.setNarrativeVoiceOverride(voice);
              }}
              onToggleProsePreview={() => s.setShowProsePreview(!s.showProsePreview)}
            />
          )}
        </div>

        <div
          className="modal-footer"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "12px 20px",
            borderTop: "1px solid var(--border-subtle)",
            background: "rgba(0, 0, 0, 0.15)",
          }}
        >
          {s.step > 1 ? (
            <button
              type="button"
              className="btn"
              onClick={() => s.setStep((prev) => (prev - 1) as CampaignWizardStep)}
              disabled={s.isSubmitting}
              style={{ display: "flex", alignItems: "center", gap: 6 }}
            >
              <ArrowLeft size={14} />
              Back
            </button>
          ) : (
            <button
              type="button"
              className="btn"
              onClick={onClose}
              disabled={s.isSubmitting}
            >
              Cancel
            </button>
          )}

          <div style={{ display: "flex", gap: 8 }}>
            {s.step < 4 ? (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => s.setStep((prev) => (prev + 1) as CampaignWizardStep)}
                disabled={
                  s.isSubmitting ||
                  (s.step === 1 &&
                    s.protagonistMode === "character" &&
                    !s.activeProtagonistChar) ||
                  (s.step === 2 && !s.canLaunchWithCast) ||
                  (s.step === 3 && s.hasInvalidDraftRoutines)
                }
                style={{ display: "flex", alignItems: "center", gap: 6 }}
              >
                <span>Next</span>
                <ArrowRight size={14} />
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void s.handleSubmit()}
                disabled={
                  s.isSubmitting ||
                  !s.canLaunchWithCast ||
                  s.hasInvalidDraftRoutines
                }
                style={{ display: "flex", alignItems: "center", gap: 6 }}
              >
                <Sparkles size={14} />
                <span>Launch Campaign</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
