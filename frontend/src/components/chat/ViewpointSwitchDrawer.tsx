import React, { useEffect } from "react";
import {
  ArrowLeftRight,
  Loader2,
  MapPin,
  ShieldAlert,
  User,
  Users,
  X,
} from "lucide-react";
import type { MechanicsTopicId } from "../../types";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import type { useViewpointSwitchState } from "./hooks/useViewpointSwitchState";
import type { PovReplayController } from "./hooks/usePovReplayState";
import { PovAutonomousQuickSetupCard } from "./pov/PovAutonomousQuickSetupCard";
import { PovReplayProgressBanner } from "./pov/PovCutFeedElements";
import { PovHandoverCard } from "./pov/PovHandoverCard";

export type ViewpointSwitchDrawerState = Omit<
  ReturnType<typeof useViewpointSwitchState>,
  "replay"
> & {
  replay?: PovReplayController;
};

export interface ViewpointSwitchDrawerProps {
  povState: ViewpointSwitchDrawerState;
  isCampaignBusy: boolean;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
}

export const ViewpointSwitchDrawer: React.FC<ViewpointSwitchDrawerProps> = ({
  povState,
  isCampaignBusy,
  onOpenMechanicsHelp,
}) => {
  const {
    isOpen,
    isClosing,
    close,
    candidatesData,
    isLoadingCandidates,
    candidatesError,
    reloadCandidates,
    selectedTargetActorId,
    setSelectedTargetActorId,
    handoverDraft,
    setHandoverDraft,
    handoverCached,
    isSynthesizing,
    synthesisError,
    refreshSynthesis,
    handoverNote,
    setHandoverNote,
    isRefiningHandover,
    refineError,
    handleRefineHandover,
    replayMode,
    setReplayMode,
    inlineProfile,
    setInlineProfile,
    inlineProfileNote,
    setInlineProfileNote,
    saveToMaster,
    setSaveToMaster,
    isDraftingProfile,
    isSavingProfile,
    profileError,
    handleDraftInlineProfile,
    handleSaveInlineProfile,
    handleToggleAutonomyStance,
    isSwitching,
    switchError,
    handleConfirmSwitch,
    replay,
  } = povState;

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, close]);

  if (!isOpen) return null;

  const candidates = candidatesData?.candidates ?? [];
  const switchableCandidates = candidates.filter((c) => !c.is_current_pov);
  const selectedTarget =
    switchableCandidates.find((c) => c.actor_id === selectedTargetActorId) ??
    switchableCandidates[0] ??
    null;

  const needsPersonaSetup = Boolean(
    candidatesData?.outgoing_is_persona &&
      !candidatesData?.outgoing_persona_has_minimum_profile
  );

  return (
    <section
      className={`pov-switch-drawer ${
        isClosing ? "pov-switch-drawer--closing" : ""
      }`}
      role="dialog"
      aria-label="Switch Viewpoint"
    >
      <div className="pov-drawer-header">
        <div className="pov-drawer-title-group">
          <ArrowLeftRight size={15} color="var(--accent-violet)" />
          <strong>Switch Viewpoint</strong>
          {candidatesData?.outgoing_actor_name && (
            <span className="pov-drawer-subtitle">
              Currently viewing as {candidatesData.outgoing_actor_name}
            </span>
          )}
          <MechanicsHelpButton
            topicId="viewpoint-switching"
            label="Viewpoint Switching"
            onOpenHelp={onOpenMechanicsHelp}
          />
        </div>
        <button
          type="button"
          className="btn pov-close-btn"
          aria-label="Close Switch Viewpoint"
          onClick={close}
          disabled={isSwitching}
        >
          <X size={14} />
        </button>
      </div>

      <div className="pov-drawer-body">
        {replay && replay.status !== "idle" && (
          <PovReplayProgressBanner
            replay={replay}
            activePovName={candidatesData?.outgoing_actor_name || "Active POV"}
            variant="drawer"
          />
        )}
        {isLoadingCandidates && !candidatesData ? (
          <div className="pov-loading-state">
            <Loader2 size={15} className="spin" />
            <span>Loading active campaign cast…</span>
          </div>
        ) : candidatesError ? (
          <div className="pov-error-banner" role="alert">
            <span>{candidatesError}</span>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void reloadCandidates()}
            >
              Retry
            </button>
          </div>
        ) : switchableCandidates.length === 0 ? (
          <div className="ui-empty-state ui-empty-state--compact ui-empty-state--dashed">
            No other active campaign cast members are available to switch to yet.
          </div>
        ) : (
          <>
            <div className="pov-section-label">
              Choose New Viewpoint ({switchableCandidates.length} available)
            </div>
            <div
              className="pov-candidate-grid"
              role="radiogroup"
              aria-label="Target viewpoint actor"
            >
              {switchableCandidates.map((cand) => {
                const isSelected = cand.actor_id === selectedTarget?.actor_id;
                return (
                  <button
                    key={cand.actor_id}
                    type="button"
                    role="radio"
                    aria-checked={isSelected}
                    className={`pov-candidate-chip ${
                      isSelected ? "is-selected" : ""
                    }`}
                    disabled={isSwitching || isCampaignBusy}
                    onClick={() => setSelectedTargetActorId(cand.actor_id)}
                  >
                    <div className="pov-candidate-avatar">
                      {cand.portrait_url ? (
                        <img
                          src={cand.portrait_url}
                          alt={cand.name}
                          width={30}
                          height={30}
                        />
                      ) : (
                        <User size={15} />
                      )}
                    </div>
                    <div className="pov-candidate-meta">
                      <div className="pov-candidate-name">
                        <span>{cand.name}</span>
                        {cand.character_scope === "campaign_persona" && (
                          <span className="pov-pill pov-pill--emerald">
                            Persona
                          </span>
                        )}
                        {cand.autonomy_stance === "cautious" && (
                          <span className="pov-pill pov-pill--amber">
                            <ShieldAlert size={9} /> Cautious
                          </span>
                        )}
                      </div>
                      <div className="pov-candidate-loc">
                        <MapPin size={10} />
                        <span>{cand.current_location_name || "Unknown"}</span>
                        {cand.is_in_transit && (
                          <span className="pov-pill pov-pill--cyan">
                            In Transit
                          </span>
                        )}
                        {cand.party_name && (
                          <span className="pov-pill pov-pill--muted">
                            <Users size={9} /> {cand.party_name}
                          </span>
                        )}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>

            {needsPersonaSetup ? (
              <PovAutonomousQuickSetupCard
                outgoingActorName={
                  candidatesData?.outgoing_actor_name || "Persona"
                }
                profile={inlineProfile}
                onChangeProfile={setInlineProfile}
                directorNote={inlineProfileNote}
                onChangeDirectorNote={setInlineProfileNote}
                saveToMaster={saveToMaster}
                onChangeSaveToMaster={setSaveToMaster}
                isDrafting={isDraftingProfile}
                isSaving={isSavingProfile}
                error={profileError}
                onDraftWithAi={(note) => void handleDraftInlineProfile(note)}
                onSaveProfile={() => void handleSaveInlineProfile()}
              />
            ) : (
              <PovHandoverCard
                outgoingActorName={
                  candidatesData?.outgoing_actor_name || "Protagonist"
                }
                targetActorName={selectedTarget?.name || ""}
                targetInTransit={Boolean(selectedTarget?.is_in_transit)}
                draft={handoverDraft}
                cachedHit={handoverCached}
                isSynthesizing={isSynthesizing}
                synthesisError={synthesisError}
                onRefreshSynthesis={() => void refreshSynthesis()}
                onChangeDraft={setHandoverDraft}
                directorNote={handoverNote}
                onChangeDirectorNote={setHandoverNote}
                isRefining={isRefiningHandover}
                refineError={refineError}
                onRefineWithNote={() => void handleRefineHandover()}
                onToggleAutonomyStance={handleToggleAutonomyStance}
                replayMode={replayMode}
                onChangeReplayMode={setReplayMode}
                isSwitching={isSwitching || isCampaignBusy}
                switchError={switchError}
                hasTargetSelected={Boolean(selectedTarget)}
                onSkipAndSwitch={() => void handleConfirmSwitch(true)}
                onConfirmSwitch={() => void handleConfirmSwitch(false)}
              />
            )}
          </>
        )}
      </div>
    </section>
  );
};
