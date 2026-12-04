import React from "react";
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  FolderPlus,
  Loader2,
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
  NewCampaignStep1Basics,
  NewCampaignStep2Characters,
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
        {s.isSubmitting && (
          <div
            style={{
              position: "absolute",
              inset: 0,
              background: "rgba(10, 14, 23, 0.88)",
              backdropFilter: "blur(4px)",
              zIndex: 50,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: 14,
              padding: 24,
              textAlign: "center",
            }}
          >
            <Loader2
              size={36}
              color="var(--accent-emerald)"
              className="spin"
              style={{ animation: "spin 1.2s linear infinite" }}
            />
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <span
                style={{
                  fontSize: "1.05rem",
                  fontWeight: 600,
                  color: "var(--text-primary)",
                }}
              >
                Preparing campaign...
              </span>
              <span
                style={{
                  fontSize: "0.82rem",
                  color: "var(--text-secondary)",
                  maxWidth: 380,
                  lineHeight: 1.45,
                }}
              >
                {s.startFocus === "world"
                  ? "Staging participant characters into their starting locations. This may take a few moments."
                  : "Initializing world timeline snapshots and baseline states."}
              </span>
            </div>
          </div>
        )}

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

          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 5,
              flexWrap: "wrap",
            }}
          >
            <button
              type="button"
              className={`badge ${s.step === 1 ? "badge--active" : ""}`}
              onClick={() => !s.isSubmitting && s.setStep(1)}
              style={{
                cursor: s.isSubmitting ? "default" : "pointer",
                background:
                  s.step === 1
                    ? "var(--accent-emerald)"
                    : "rgba(255, 255, 255, 0.05)",
                color: s.step === 1 ? "#000" : "var(--text-secondary)",
                fontSize: "0.7rem",
                padding: "2px 7px",
              }}
            >
              1. Setup
            </button>
            <button
              type="button"
              className={`badge ${s.step === 2 ? "badge--active" : ""}`}
              onClick={() => !s.isSubmitting && s.setStep(2)}
              style={{
                cursor: s.isSubmitting ? "default" : "pointer",
                background:
                  s.step === 2
                    ? "var(--accent-emerald)"
                    : "rgba(255, 255, 255, 0.05)",
                color: s.step === 2 ? "#000" : "var(--text-secondary)",
                fontSize: "0.7rem",
                padding: "2px 7px",
              }}
            >
              2. Characters ({s.selectedCharIds.length})
            </button>
            <button
              type="button"
              className={`badge ${s.step === 3 ? "badge--active" : ""}`}
              onClick={() => {
                if (!s.isSubmitting && s.selectedCharIds.length > 0) s.setStep(3);
              }}
              disabled={s.selectedCharIds.length === 0}
              style={{
                cursor:
                  s.selectedCharIds.length > 0 && !s.isSubmitting
                    ? "pointer"
                    : "not-allowed",
                background:
                  s.step === 3
                    ? "var(--accent-emerald)"
                    : "rgba(255, 255, 255, 0.05)",
                color: s.step === 3 ? "#000" : "var(--text-secondary)",
                opacity: s.selectedCharIds.length === 0 ? 0.5 : 1,
                fontSize: "0.7rem",
                padding: "2px 7px",
              }}
            >
              3. Locations &amp; Parties
            </button>
            <button
              type="button"
              className={`badge ${s.step === 4 ? "badge--active" : ""}`}
              onClick={() => {
                if (!s.isSubmitting && s.selectedCharIds.length > 0) s.setStep(4);
              }}
              disabled={s.selectedCharIds.length === 0}
              style={{
                cursor:
                  s.selectedCharIds.length > 0 && !s.isSubmitting
                    ? "pointer"
                    : "not-allowed",
                background:
                  s.step === 4
                    ? "var(--accent-emerald)"
                    : "rgba(255, 255, 255, 0.05)",
                color: s.step === 4 ? "#000" : "var(--text-secondary)",
                opacity: s.selectedCharIds.length === 0 ? 0.5 : 1,
                fontSize: "0.7rem",
                padding: "2px 7px",
              }}
            >
              4. Opening Scene
            </button>
          </div>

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
              selectedPersonaId={s.selectedPersonaId}
              personas={personas}
              selectedPersona={s.selectedPersona}
              onChangeCampaignName={(name) => {
                s.setCampaignName(name);
                s.setHasUserEditedName(true);
              }}
              onChangeWorld={s.handleWorldChange}
              onChangePersonaId={s.setSelectedPersonaId}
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
              canConfigureStartingRoutines={s.canConfigureStartingRoutines}
              isSubmitting={s.isSubmitting}
              onTogglePlayerPartyMember={s.handleTogglePlayerPartyMember}
              onOpenNpcBuilder={() => {
                s.setShowNpcBuilder(true);
                s.setNpcBuilderMemberIds([]);
                s.setNpcBuilderLocationId(s.startLocId);
                s.setNpcBuilderLeaderId("");
                s.setNpcBuilderName("");
                s.setNpcBuilderGoal("");
              }}
              onCancelNpcBuilder={() => s.resetNpcBuilder(s.startLocId)}
              onToggleBuilderMember={s.toggleBuilderMember}
              onChangeBuilderLocationId={s.setNpcBuilderLocationId}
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
                  (s.step === 2 && s.selectedCharIds.length === 0) ||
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
                  s.selectedCharIds.length === 0 ||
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
