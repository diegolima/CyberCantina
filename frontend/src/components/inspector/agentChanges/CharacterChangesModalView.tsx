import React from "react";
import { Activity, Bot, Compass, Heart, Radio, RefreshCw, X, Zap } from "lucide-react";
import type {
  CharacterAgentDelta,
  ExtractedCharacterMemory,
  ObjectiveTransitionRecord,
  PhysicalStance,
  PhysicalStateResetReason,
} from "../../../types";
import {
  AgentModalCard,
  renderPhysicalTransitionContent,
  type AgentChangesViewCommonProps,
} from "./agentChangesShared";
import { CharacterInventoryAndMemoryCards } from "./CharacterInventoryAndMemoryCards";

export const CharacterChangesModalView: React.FC<AgentChangesViewCommonProps> = ({
  target,
  bundle,
  turn,
  parentTurn,
  parentCharacterStates,
  isLoadingDetail = false,
  detailError = null,
  onRetryDetail,
  isReconciled,
  progressAgent,
  dialogRef,
  titleId,
  onClose,
}) => {
  const charId = target.agentKey;
  const charRecord = bundle.character_records?.[charId];
  const delta: CharacterAgentDelta | null =
    turn?.post_turn?.character_deltas?.[charId] ??
    progressAgent?.provisionalCharacterDelta ??
    null;

  const charName =
    turn?.post_turn?.character_names?.[charId] ||
    charRecord?.name ||
    progressAgent?.label ||
    "Agent";

  const prevCharState =
    parentCharacterStates?.[charId] ?? parentTurn?.character_states?.[charId];

  // Affective calculations
  const moodLabel = delta?.mood_label || charRecord?.tagline || "Observant and composed";
  const prevMoodLabel = prevCharState?.mood_label;
  const valDelta = delta?.valence_delta ?? 0;
  const arDelta = delta?.arousal_delta ?? 0;

  const resolvedVal =
    turn?.character_states?.[charId]?.valence ??
    (prevCharState ? Number((prevCharState.valence + valDelta).toFixed(2)) : null);
  const resolvedAr =
    turn?.character_states?.[charId]?.arousal ??
    (prevCharState ? Number((prevCharState.arousal + arDelta).toFixed(2)) : null);

  // Stances resolved
  const stanceEntries = Object.entries(delta?.stance_updates || {}).map(([rawTarget, note]) => {
    let targetLabel = rawTarget;
    if (rawTarget.toLowerCase() === "user" || rawTarget.toLowerCase() === "player") {
      targetLabel = "Player (You)";
    } else {
      const match = bundle.character_records?.[rawTarget];
      if (match) targetLabel = match.name;
    }
    return { targetKey: rawTarget, targetLabel, note };
  });

  // Inventory 4 buckets
  const eqItems = delta?.items_equipped || [];
  const unequippedItems = delta?.items_unequipped || [];
  const obtainedItems = delta?.items_obtained || [];
  const removedItems = delta?.items_removed || [];
  const hasInventoryChanges =
    eqItems.length > 0 ||
    unequippedItems.length > 0 ||
    obtainedItems.length > 0 ||
    removedItems.length > 0;

  // Spatial transition
  const locTransition = delta?.location_transition || "stay_here";
  const targetLocId = delta?.target_location_id;
  const targetLoc = targetLocId
    ? bundle.visible_locations.find((l) => l.id === targetLocId)
    : null;

  // Memories
  const newMemories: ExtractedCharacterMemory[] = delta?.new_memories || [];
  const isCompacted = Boolean(
    turn?.post_turn?.compacted_character_ids?.includes(charId)
  );

  // Arbitration involving this character
  const characterArbitrations = (turn?.post_turn?.arbitration_rulings || []).filter(
    (r) =>
      r.winner_id === charId ||
      r.claimant_ids.includes(charId) ||
      r.prior_holder_id === charId
  );

  const relationalEvents = delta?.relational_events || [];

  const prevPhysStance: PhysicalStance = prevCharState?.physical_stance ?? "unspecified";
  const prevPhysContext = prevCharState?.physical_context ?? "";
  const nextPhysStance: PhysicalStance =
    turn?.character_states?.[charId]?.physical_stance ??
    delta?.physical_stance ??
    prevPhysStance;
  const nextPhysContext =
    turn?.character_states?.[charId]?.physical_context ??
    delta?.physical_context ??
    prevPhysContext;
  const charResetReason: PhysicalStateResetReason | null =
    turn?.post_turn?.physical_state_reset_reasons?.[charId] ?? null;
  const hasPhysicalMutation =
    prevPhysStance !== nextPhysStance ||
    prevPhysContext.trim() !== nextPhysContext.trim() ||
    Boolean(charResetReason);

  const objectiveTransition: ObjectiveTransitionRecord | null =
    turn?.post_turn?.objective_transitions?.[charId] ??
    (delta?.objective_action && delta.objective_action !== "keep"
      ? {
          action: delta.objective_action,
          previous_objective: prevCharState?.arc_objective ?? null,
          new_objective:
            turn?.character_states?.[charId]?.arc_objective ??
            (delta.objective_summary
              ? {
                  summary: delta.objective_summary,
                  deadline_cue: delta.objective_deadline_cue ?? null,
                }
              : null),
          disruption_triggered: false,
        }
      : null);

  const remoteCommsRecap =
    turn?.post_turn?.remote_comms_recaps?.[charId] ??
    delta?.remote_comms_recap ??
    null;
  const isRemoteComms = Boolean(
    remoteCommsRecap ||
      turn?.pre_turn?.remote_comms_character_ids?.includes(charId) ||
      progressAgent?.channel === "remote_comms"
  );
  const isThreshold = Boolean(
    turn?.pre_turn?.threshold_target_character_ids?.includes(charId) ||
      progressAgent?.channel === "threshold"
  );

  const hasAnyMutations =
    Boolean(remoteCommsRecap) ||
    Boolean(objectiveTransition) ||
    Boolean(delta?.updated_want) ||
    Boolean(delta?.affect_tone) ||
    valDelta !== 0 ||
    arDelta !== 0 ||
    relationalEvents.length > 0 ||
    stanceEntries.length > 0 ||
    hasInventoryChanges ||
    locTransition !== "stay_here" ||
    newMemories.length > 0 ||
    characterArbitrations.length > 0 ||
    hasPhysicalMutation;

  return (
    <div className="modal-backdrop" onClick={onClose} style={{ zIndex: 85 }}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="modal-panel agent-changes-modal-panel"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="modal-header">
          <span style={{ display: "flex", alignItems: "center", gap: 9 }}>
            <div
              style={{
                width: 24,
                height: 24,
                borderRadius: "50%",
                background: "rgba(6, 182, 212, 0.15)",
                border: "1px solid rgba(6, 182, 212, 0.4)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                color: "var(--accent-cyan)",
              }}
            >
              <Bot size={13} />
            </div>
            <span id={titleId} style={{ fontWeight: 700, fontSize: "1rem" }}>{charName}</span>
            <span
              className="badge"
              style={{
                fontSize: "0.7rem",
                padding: "2px 7px",
                borderColor: "rgba(6, 182, 212, 0.35)",
                color: "var(--accent-cyan)",
              }}
            >
              Phase 4 Agent
            </span>
            {isRemoteComms && (
              <span className="mention-badge-remote">Remote</span>
            )}
            {isThreshold && (
              <span className="mention-badge-threshold">Threshold</span>
            )}
            <span style={{ color: "var(--text-muted)", fontSize: "0.8rem" }}>
              · Turn #{turn?.depth_index ?? 0}
            </span>
          </span>
          <button
            type="button"
            className="btn"
            onClick={onClose}
            aria-label="Close dialog"
          >
            <X size={15} />
          </button>
        </div>

        {/* Body */}
        <div className="modal-body agent-changes-modal-body">
          {isLoadingDetail && (
            <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)", padding: "4px 2px" }}>
              Loading full turn snapshot...
            </div>
          )}
          {detailError && (
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.78rem", color: "var(--rose-fg)" }}>
              <span>{detailError}</span>
              {onRetryDetail && (
                <button type="button" className="btn btn-sm" onClick={onRetryDetail}>
                  Retry
                </button>
              )}
            </div>
          )}
          {/* Status Banner */}
          {!isReconciled && (
            <div
              style={{
                background: "rgba(6, 182, 212, 0.1)",
                border: "1px solid rgba(6, 182, 212, 0.35)",
                borderRadius: 8,
                padding: "8px 12px",
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: "0.78rem",
                color: "var(--accent-cyan)",
              }}
            >
              <RefreshCw size={13} className="spin-slow" />
              <span>
                Provisional Agent Output — Awaiting scene arbitration and snapshot commit...
              </span>
            </div>
          )}

          {/* Affect & Emotion */}
          <AgentModalCard
            icon={<Heart size={13} color="#f472b6" />}
            title="Affect, Mood & Emotional Shift"
            bodyStyle={{ display: "flex", flexDirection: "column", gap: 8 }}
          >
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <span style={{ fontSize: "0.85rem", fontWeight: 600, color: "var(--text-primary)" }}>
                  {moodLabel}
                </span>
                {prevMoodLabel && prevMoodLabel !== moodLabel && (
                  <span style={{ fontSize: "0.76rem", color: "var(--text-muted)" }}>
                    (was: {prevMoodLabel})
                  </span>
                )}
              </div>
              {(delta?.affect_tone ||
                delta?.affect_intensity ||
                delta?.affect_agency ||
                (delta?.scene_threat && delta.scene_threat !== "none") ||
                delta?.scene_coping) && (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {delta?.affect_tone && (
                    <span className="badge" style={{ fontSize: "0.71rem" }}>
                      Tone: {delta.affect_tone}
                    </span>
                  )}
                  {delta?.affect_intensity && (
                    <span className="badge" style={{ fontSize: "0.71rem" }}>
                      Intensity: {delta.affect_intensity}
                    </span>
                  )}
                  {delta?.affect_agency && (
                    <span className="badge" style={{ fontSize: "0.71rem" }}>
                      Agency: {delta.affect_agency}
                    </span>
                  )}
                  {delta?.scene_threat && delta.scene_threat !== "none" && (
                    <span
                      className="badge"
                      style={{
                        fontSize: "0.71rem",
                        borderColor: "rgba(244, 63, 94, 0.4)",
                        color: "#fda4af",
                      }}
                    >
                      Threat: {delta.scene_threat}
                    </span>
                  )}
                  {delta?.scene_coping && (
                    <span className="badge" style={{ fontSize: "0.71rem" }}>
                      Coping: {delta.scene_coping}
                    </span>
                  )}
                </div>
              )}
              <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.78rem" }}>
                  <span style={{ color: "var(--text-muted)" }}>Valence Delta:</span>
                  <span
                    className="badge"
                    style={{
                      fontSize: "0.74rem",
                      fontWeight: 600,
                      padding: "1px 6px",
                      borderColor:
                        valDelta > 0
                          ? "rgba(16, 185, 129, 0.4)"
                          : valDelta < 0
                          ? "rgba(239, 68, 68, 0.4)"
                          : "var(--border-subtle)",
                      color: valDelta > 0 ? "#6ee7b7" : valDelta < 0 ? "#f87171" : "var(--text-secondary)",
                    }}
                  >
                    {valDelta >= 0 ? `+${valDelta.toFixed(2)}` : valDelta.toFixed(2)}
                  </span>
                  {resolvedVal !== null && (
                    <span style={{ color: "var(--text-muted)", fontSize: "0.74rem" }}>
                      (current: {resolvedVal >= 0 ? `+${resolvedVal.toFixed(2)}` : resolvedVal.toFixed(2)})
                    </span>
                  )}
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.78rem" }}>
                  <span style={{ color: "var(--text-muted)" }}>Arousal Delta:</span>
                  <span
                    className="badge"
                    style={{
                      fontSize: "0.74rem",
                      fontWeight: 600,
                      padding: "1px 6px",
                      borderColor:
                        arDelta > 0
                          ? "rgba(245, 158, 11, 0.4)"
                          : arDelta < 0
                          ? "rgba(59, 130, 246, 0.4)"
                          : "var(--border-subtle)",
                      color: arDelta > 0 ? "var(--accent-amber)" : arDelta < 0 ? "#60a5fa" : "var(--text-secondary)",
                    }}
                  >
                    {arDelta >= 0 ? `+${arDelta.toFixed(2)}` : arDelta.toFixed(2)}
                  </span>
                  {resolvedAr !== null && (
                    <span style={{ color: "var(--text-muted)", fontSize: "0.74rem" }}>
                      (current: {resolvedAr.toFixed(2)})
                    </span>
                  )}
                </div>
              </div>
          </AgentModalCard>

          {/* Physical Stance & Context */}
          {hasPhysicalMutation && (
            <AgentModalCard
              icon={<Activity size={13} color="var(--accent-cyan)" />}
              title="Physical Stance & Position"
            >
              {renderPhysicalTransitionContent(
                prevPhysStance,
                prevPhysContext,
                nextPhysStance,
                nextPhysContext,
                charResetReason
              )}
            </AgentModalCard>
          )}

          {/* Multi-Scene Arc Objective Transition */}
          {objectiveTransition && (
            <AgentModalCard
              icon={<Compass size={13} color="var(--accent-amber)" />}
              title="Arc Objective"
              headerMeta={
                <>
                  <span
                    className="badge"
                    style={{
                      fontSize: "0.68rem",
                      textTransform: "uppercase",
                      borderColor:
                        objectiveTransition.action === "abandon"
                          ? "rgba(244, 63, 94, 0.4)"
                          : objectiveTransition.action === "complete"
                            ? "rgba(16, 185, 129, 0.4)"
                            : "rgba(245, 158, 11, 0.4)",
                      color:
                        objectiveTransition.action === "abandon"
                          ? "var(--accent-rose)"
                          : objectiveTransition.action === "complete"
                            ? "var(--accent-emerald)"
                            : "var(--accent-amber)",
                    }}
                  >
                    {objectiveTransition.action === "set"
                      ? "Set"
                      : objectiveTransition.action === "refine"
                        ? "Refined"
                        : objectiveTransition.action === "complete"
                          ? "Completed"
                          : "Abandoned"}
                  </span>
                  {objectiveTransition.disruption_triggered && (
                    <span
                      className="badge"
                      style={{
                        fontSize: "0.66rem",
                        borderColor: "rgba(168, 85, 247, 0.4)",
                        color: "var(--accent-violet)",
                      }}
                    >
                      Disruption
                    </span>
                  )}
                </>
              }
              bodyStyle={{ display: "flex", flexDirection: "column", gap: 6 }}
            >
              {objectiveTransition.previous_objective && (
                <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", textDecoration: "line-through" }}>
                  {objectiveTransition.previous_objective.summary}
                  {objectiveTransition.previous_objective.deadline_cue
                    ? ` (${objectiveTransition.previous_objective.deadline_cue})`
                    : ""}
                </div>
              )}
              {objectiveTransition.new_objective ? (
                <div style={{ fontSize: "0.82rem", color: "var(--text-primary)", fontWeight: 500 }}>
                  {objectiveTransition.new_objective.summary}
                  {objectiveTransition.new_objective.deadline_cue && (
                    <span
                      className="badge"
                      style={{
                        marginLeft: 8,
                        fontSize: "0.68rem",
                        borderColor: "rgba(245, 158, 11, 0.4)",
                        color: "var(--accent-amber)",
                      }}
                    >
                      {objectiveTransition.new_objective.deadline_cue}
                    </span>
                  )}
                </div>
              ) : (
                <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)", fontStyle: "italic" }}>
                  Cleared (no active arc objective)
                </div>
              )}
            </AgentModalCard>
          )}

          {/* Immediate Want / Goal */}
          {delta?.updated_want && (
            <AgentModalCard
              icon={<Zap size={13} color="var(--accent-amber)" />}
              title="Immediate Want / Intention Shift"
              bodyStyle={{ fontSize: "0.82rem", color: "var(--accent-amber)", fontWeight: 500 }}
            >
              "{delta.updated_want}"
            </AgentModalCard>
          )}

          {remoteCommsRecap && (
            <AgentModalCard
              icon={<Radio size={13} color="var(--accent-cyan)" />}
              title="Remote Comms Recap"
              bodyStyle={{ fontSize: "0.82rem", color: "var(--text-primary)", lineHeight: 1.45 }}
            >
              {remoteCommsRecap}
            </AgentModalCard>
          )}

          <CharacterInventoryAndMemoryCards
            charId={charId}
            charName={charName}
            bundle={bundle}
            stanceEntries={stanceEntries}
            relationalEvents={relationalEvents}
            eqItems={eqItems}
            unequippedItems={unequippedItems}
            obtainedItems={obtainedItems}
            removedItems={removedItems}
            hasInventoryChanges={hasInventoryChanges}
            locTransition={locTransition}
            targetLocId={targetLocId}
            targetLoc={targetLoc}
            newMemories={newMemories}
            isCompacted={isCompacted}
            characterArbitrations={characterArbitrations}
          />

          {!hasAnyMutations && (
            <div
              style={{
                textAlign: "center",
                padding: "16px 12px",
                color: "var(--text-muted)",
                fontSize: "0.82rem",
              }}
            >
              Character Agent executed: observant and composed in scene, maintaining baseline psyche.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
