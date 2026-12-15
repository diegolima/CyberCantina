import React from "react";
import {
  AlertTriangle,
  Brain,
  ChevronDown,
  ChevronRight,
  Dices,
  Eye,
  ListChecks,
} from "lucide-react";
import type { CampaignStateBundle, CharacterRecord, DoorDecision, TurnNodeRecord } from "../../../types";

const DOOR_DECISION_LABELS: Record<DoorDecision, string> = {
  admit_once: "Door: Admit Once",
  unlock_door: "Door: Unlocked",
  step_out: "Door: Stepped Out",
  talk_through_door: "Door: Through Door",
  ignore_silent: "Door: Silent",
};
import {
  isNarratorTurnNode,
  isTurnCognitionSkipped,
} from "../../../utils/narratorCognition";
import { getTierBadgeClass } from "../chatHelpers";

export interface TurnCognitionDrawerProps {
  turn: TurnNodeRecord;
  bundle: CampaignStateBundle;
  character: CharacterRecord | null;
  isSoloTurn: boolean;
  cogOpen: boolean;
  selectedCharId: string;
  showRetained: boolean;
  onToggleCognition: (turnId: string) => void;
  onSelectCognitionChar: (turnId: string, charId: string) => void;
  onToggleRetained: (turnId: string) => void;
}

export const TurnCognitionDrawer: React.FC<TurnCognitionDrawerProps> = ({
  turn,
  bundle,
  character,
  isSoloTurn,
  cogOpen,
  selectedCharId: rawSelectedCharId,
  showRetained,
  onToggleCognition,
  onSelectCognitionChar,
  onToggleRetained,
}) => {
  const hasMultiCognition = Boolean(
    turn.cognitions && Object.keys(turn.cognitions).length > 0
  );
  if (turn.depth_index === 0 || (isSoloTurn && !hasMultiCognition)) {
    return null;
  }
  const isNarratorTurn = isNarratorTurnNode(turn);
  const remoteIdSet = new Set(turn.pre_turn?.remote_comms_character_ids ?? []);
  const thresholdIdSet = new Set(turn.pre_turn?.threshold_target_character_ids ?? []);
  const charIds = hasMultiCognition
    ? Object.keys(turn.cognitions!)
    : character
      ? [character.id]
      : [];
  const selectedCharId =
    rawSelectedCharId && charIds.includes(rawSelectedCharId)
      ? rawSelectedCharId
      : character && charIds.includes(character.id)
      ? character.id
      : charIds[0] ?? "";
  const isSelectedRemote = remoteIdSet.has(selectedCharId);
  const isSelectedThreshold = thresholdIdSet.has(selectedCharId);
  const activeCognition =
    (turn.cognitions && turn.cognitions[selectedCharId]) || turn.cognition;
  const activeCharName =
    (turn.cognition_character_names && turn.cognition_character_names[selectedCharId]) ||
    bundle.character_records?.[selectedCharId]?.name ||
    (character && selectedCharId === character.id ? character.name : "Character");

  const isSkipped = isTurnCognitionSkipped(turn, activeCognition);
  const charRoll =
    turn.pre_turn?.character_rolls?.[selectedCharId] ??
    (character && selectedCharId === character.id ? turn.pre_turn?.resolved_roll : undefined);
  const choiceRes = turn.pre_turn?.choice_resolutions?.[selectedCharId];
  const choiceSet = turn.pre_turn?.character_choices?.[selectedCharId];
  const selectedChoice = activeCognition.selected_choice;
  const compliance = activeCognition.choice_compliance;
  const complianceNote = activeCognition.choice_compliance_note;

  return (
    <div className={`cognition-box ${isSkipped ? "cognition-box-skipped" : ""}`}>
      <div className="cognition-header" onClick={() => onToggleCognition(turn.id)}>
        <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
          {isNarratorTurn ? (
            <Eye size={14} color="var(--accent-cyan)" />
          ) : isSkipped ? (
            <AlertTriangle size={14} color="#f59e0b" />
          ) : (
            <Brain size={14} />
          )}
          {isNarratorTurn ? (
            <>
              Objective Scene Observation
              <span className="cognition-header-detail"> (Detached &amp; Indifferent)</span>
            </>
          ) : isSkipped ? (
            <>
              {activeCharName} Inner Cognition
              <span className="cognition-header-detail"> (Skipped by Model)</span>
            </>
          ) : charIds.length > 1 ? (
            <>
              {activeCharName} Inner Cognition
              <span className="cognition-header-detail">
                {" "}
                ({charIds.length} Characters Evaluated)
              </span>
            </>
          ) : (
            <>
              {activeCharName} Inner Cognition
              <span className="cognition-header-detail">
                {isSelectedRemote
                  ? " (Remote Comms)"
                  : isSelectedThreshold
                  ? " (Threshold)"
                  : " (Recall → Feel → Want → Plan)"}
              </span>
            </>
          )}
          {isSelectedRemote && !isNarratorTurn && (
            <span className="mention-badge-remote">Remote</span>
          )}
          {isSelectedThreshold && !isNarratorTurn && (
            <span className="mention-badge-threshold">Threshold</span>
          )}
          {activeCognition.door_decision && !isNarratorTurn && (
            <span className="mention-badge-threshold">
              {DOOR_DECISION_LABELS[activeCognition.door_decision]}
            </span>
          )}
        </span>
        <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {isSkipped ? (
            <span className="cognition-skipped-pill">
              <AlertTriangle size={11} />
              Skipped by Model
            </span>
          ) : (
            !isNarratorTurn && (
              <span style={{ fontSize: "0.72rem", color: "var(--text-secondary)" }}>
                {activeCognition.feeling_tone
                  ? `${activeCognition.feeling_tone} · ${activeCognition.feeling_intensity || "moderate"}`
                  : `Valence ${activeCognition.valence >= 0 ? "+" : ""}${activeCognition.valence.toFixed(2)} | Arousal ${activeCognition.arousal.toFixed(2)}`}
              </span>
            )
          )}
          {cogOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        </span>
      </div>

      {cogOpen && (
        <>
          {charIds.length > 1 && !isNarratorTurn && (
            <div className="cognition-char-tabs">
              {charIds.map((cid) => {
                const isSelected = cid === selectedCharId;
                const cName =
                  turn.cognition_character_names?.[cid] ||
                  bundle.character_records?.[cid]?.name ||
                  (character && cid === character.id ? character.name : cid);
                const cBlock = turn.cognitions?.[cid];
                const isRemoteTab = remoteIdSet.has(cid);
                const isThresholdTab = thresholdIdSet.has(cid);
                const isPrimary = Boolean(
                  character && cid === character.id && !isRemoteTab && !isThresholdTab
                );
                return (
                  <button
                    key={cid}
                    type="button"
                    className={`cognition-char-tab ${isSelected ? "cognition-char-tab--active" : ""}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      onSelectCognitionChar(turn.id, cid);
                    }}
                    title={`View cognition for ${cName}${isPrimary ? " (Primary Speaker)" : isRemoteTab ? " (Remote Comms)" : isThresholdTab ? " (Threshold)" : ""}`}
                  >
                    <Brain size={11} />
                    <span>{cName}</span>
                    {isPrimary && (
                      <span style={{ fontSize: "0.62rem", opacity: 0.75 }}>(Speaker)</span>
                    )}
                    {isRemoteTab && (
                      <span className="mention-badge-remote">Remote</span>
                    )}
                    {isThresholdTab && (
                      <span className="mention-badge-threshold">Threshold</span>
                    )}
                    {cBlock && (
                      <span style={{ fontSize: "0.65rem", opacity: 0.65, marginLeft: 2 }}>
                        [{cBlock.valence >= 0 ? "+" : ""}
                        {cBlock.valence.toFixed(1)}, {cBlock.arousal.toFixed(1)}]
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          {charRoll && (
            <div
              className={`cognition-roll-banner ${getTierBadgeClass(charRoll.outcome_tier)}`}
              style={{
                margin: "6px 12px 10px",
                padding: "8px 12px",
                borderRadius: 6,
                border: "1px solid",
                fontSize: "0.75rem",
                display: "flex",
                flexDirection: "column",
                gap: 4,
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                }}
              >
                <span style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                  <Dices size={13} />
                  {charRoll.skill_or_approach}: {charRoll.outcome_tier}
                </span>
                <span style={{ opacity: 0.85, fontSize: "0.72rem" }}>
                  Rolled {charRoll.total} (d20: {charRoll.d20_raw}
                  {charRoll.modifier >= 0 ? `+${charRoll.modifier}` : charRoll.modifier}) vs DC{" "}
                  {charRoll.difficulty_class}
                </span>
              </div>
              {charRoll.plan_directive && (
                <div style={{ fontSize: "0.72rem", opacity: 0.9 }}>
                  <strong>Plan Directive:</strong> {charRoll.plan_directive}
                </div>
              )}
            </div>
          )}

          {(choiceRes || choiceSet || selectedChoice) && (
            <div
              style={{
                margin: "6px 12px 10px",
                padding: "8px 12px",
                borderRadius: 6,
                border: "1px solid var(--emerald-border)",
                background: "var(--emerald-bg-subtle)",
                fontSize: "0.75rem",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  flexWrap: "wrap",
                }}
              >
                <span
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 6,
                    fontWeight: 600,
                    color: "var(--emerald-fg)",
                  }}
                >
                  <ListChecks size={13} />
                  Director Choices Guidance
                </span>
                {compliance && (
                  <span
                    className={`choice-compliance-badge ${
                      compliance === "followed"
                        ? "choice-compliance-followed"
                        : compliance === "coerced"
                        ? "choice-compliance-coerced"
                        : "choice-compliance-fallback"
                    }`}
                    title={complianceNote || undefined}
                  >
                    {compliance === "followed" && "✓ Choice Adopted"}
                    {compliance === "coerced" && "⚡ Directorial Intervention"}
                    {compliance === "free_fallback" && "○ Gated Out — Decided Freely"}
                  </span>
                )}
              </div>

              {selectedChoice && (
                <div style={{ fontSize: "0.74rem", color: "var(--text-primary)" }}>
                  <strong style={{ color: "var(--emerald-fg)" }}>Selected Option:</strong> “
                  {selectedChoice}”
                </div>
              )}

              {complianceNote && compliance === "coerced" && (
                <div
                  style={{
                    fontSize: "0.70rem",
                    color: "#fde047",
                    opacity: 0.9,
                    fontStyle: "italic",
                  }}
                >
                  Notice: {complianceNote}
                </div>
              )}

              {choiceRes &&
                choiceRes.options_evaluated &&
                choiceRes.options_evaluated.length > 0 && (
                  <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 2 }}>
                    {choiceRes.options_evaluated.map((opt) => {
                      const isChosen = opt.label === selectedChoice;
                      const isEliminated = opt.status === "eliminated";
                      return (
                        <span
                          key={opt.id}
                          style={{
                            fontSize: "0.69rem",
                            padding: "2px 6px",
                            borderRadius: 4,
                            border: "1px solid",
                            textDecoration: isEliminated ? "line-through" : "none",
                            opacity: isEliminated ? 0.5 : 1,
                            background: isChosen
                              ? "rgba(34, 197, 94, 0.2)"
                              : isEliminated
                              ? "rgba(239, 68, 68, 0.1)"
                              : "rgba(255, 255, 255, 0.05)",
                            borderColor: isChosen
                              ? "rgba(34, 197, 94, 0.5)"
                              : isEliminated
                              ? "rgba(239, 68, 68, 0.3)"
                              : "var(--border-subtle)",
                            color: isChosen
                              ? "#86efac"
                              : isEliminated
                              ? "var(--text-muted)"
                              : "var(--text-secondary)",
                          }}
                        >
                          {isChosen ? "✓ " : isEliminated ? "✕ " : ""}
                          {opt.label}
                          {opt.gate && opt.gate !== "any" ? ` [${opt.gate}]` : ""}
                        </span>
                      );
                    })}
                  </div>
                )}
            </div>
          )}

          {isNarratorTurn ? (
            <div className="cognition-steps">
              <div className="cog-step">
                <div className="cog-step-label">Focus Area</div>
                <div>{activeCognition.recall || bundle.active_location.name}</div>
              </div>
              <div className="cog-step">
                <div className="cog-step-label">Stance</div>
                <div>
                  Impersonal, neutral, zero emotional puppeteering or helpful hints.
                </div>
              </div>
              <div className="cog-step">
                <div className="cog-step-label">Directorial Plan</div>
                <div>{activeCognition.plan || "Sensory environmental description"}</div>
              </div>
            </div>
          ) : isSkipped ? (
            <div className="cognition-skipped-content">
              <div className="cognition-skipped-banner">
                <div className="cognition-skipped-banner-title">
                  <AlertTriangle size={15} />
                  <span>Cognitive Introspection Skipped</span>
                </div>
                <div className="cognition-skipped-banner-desc">
                  The model bypassed the <code>&lt;cognition&gt;</code> block and generated
                  narrative prose directly. Emotional stance and tactical intentions were
                  retained from prior context to maintain continuity, but no new inner
                  thoughts were generated for this turn.
                </div>
                <button
                  type="button"
                  className="cognition-retained-toggle"
                  onClick={(e) => {
                    e.stopPropagation();
                    onToggleRetained(turn.id);
                  }}
                >
                  {showRetained ? "Hide retained state values" : "Inspect retained state values"}
                </button>
              </div>

              {showRetained && (
                <div className="cognition-steps cognition-steps-retained">
                  <div className="cog-step cog-step-muted">
                    <div className="cog-step-label">1. Memory Recall (Retained)</div>
                    <div>{activeCognition.recall || "None (Omitted)"}</div>
                  </div>
                  <div className="cog-step cog-step-muted">
                    <div className="cog-step-label">2. Affect & Feeling (Retained)</div>
                    <div>
                      {activeCognition.feeling || "Unchanged"}
                      <div
                        style={{
                          fontSize: "0.7rem",
                          marginTop: 4,
                          color: "var(--text-secondary)",
                        }}
                      >
                        Valence: {activeCognition.valence >= 0 ? "+" : ""}
                        {activeCognition.valence.toFixed(2)} | Arousal:{" "}
                        {activeCognition.arousal.toFixed(2)}
                      </div>
                    </div>
                  </div>
                  <div className="cog-step cog-step-muted">
                    <div className="cog-step-label">3. Immediate Want (Retained)</div>
                    <div>{activeCognition.want || "Unchanged"}</div>
                  </div>
                  <div className="cog-step cog-step-muted">
                    <div className="cog-step-label">4. Tactical Plan (Retained)</div>
                    <div>{activeCognition.plan || "Unchanged"}</div>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="cognition-steps">
              <div className="cog-step">
                <div className="cog-step-label">1. Memory Recall</div>
                <div>{activeCognition.recall || "Present in the moment."}</div>
              </div>
              <div className="cog-step">
                <div className="cog-step-label">2. Affect & Feeling</div>
                <div>{activeCognition.feeling}</div>
              </div>
              <div className="cog-step">
                <div className="cog-step-label">3. Immediate Want</div>
                <div>{activeCognition.want}</div>
              </div>
              <div className="cog-step">
                <div className="cog-step-label">4. Tactical Plan</div>
                <div>{activeCognition.plan}</div>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
