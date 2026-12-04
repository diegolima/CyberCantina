import React, { useEffect, useState } from "react";
import {
  Activity,
  Brain,
  ChevronDown,
  ChevronUp,
  Clock,
  Compass,
  Edit3,
  HeartPulse,
  MapPin,
  Trash2,
  UserCheck,
  Users,
} from "lucide-react";
import {
  CharacterMapFocusTarget,
  CharacterObjectiveOverridePayload,
  CharacterRecord,
  CharacterStateSnapshot,
  LocationNode,
  MapExternalFocusIntent,
  MechanicsTopicId,
  PersonaRecord,
  PhysicalStateOverridePayload,
  TurnNodeRecord,
} from "../../../types";
import { MechanicsHelpButton } from "../../shared/MechanicsHelpButton";
import { PhysicalStateControl } from "../../shared/PhysicalStateControl";
import { CharacterLocationPill } from "./CharacterLocationPill";
import { RelationalBondChart } from "./RelationalBondChart";
import { extractBondHistorySeries } from "./relationalHistory";

export interface CampaignCharacterStateTabProps {
  character: CharacterRecord;
  state: CharacterStateSnapshot;
  isPresent: boolean;
  isInTransit?: boolean;
  elsewhereLocationName?: string;
  mapFocusTarget?: CharacterMapFocusTarget | null;
  isCampaignMode?: boolean;
  onOpenOnMap?: (req: MapExternalFocusIntent) => void;
  partyRole?: "player_party" | "npc_leader" | "npc_party" | null;
  partyName?: string | null;
  transitStatusLabel?: string | null;
  schedulePill?: import("../../../utils/movementHelpers").SchedulePillInfo | null;
  routineScheduleSummary?: string | null;
  locations?: LocationNode[];
  isMutatingLocked?: boolean;
  onRelocateCharacter?: (
    characterId: string,
    locationId: string
  ) => Promise<void> | void;
  onOverridePhysicalState?: (
    payload: PhysicalStateOverridePayload
  ) => Promise<void> | void;
  onOverrideObjective?: (
    payload: CharacterObjectiveOverridePayload
  ) => Promise<void> | void;
  characterNameMap: Record<string, string>;
  personaSnapshot?: PersonaRecord | null;
  activeBranchTurns?: readonly TurnNodeRecord[];
  initialExpandedBondTargets?: readonly string[];
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  isActive: boolean;
}

export const CampaignCharacterStateTab: React.FC<CampaignCharacterStateTabProps> = ({
  character, state, isPresent, isInTransit = false, elsewhereLocationName,
  mapFocusTarget = null, isCampaignMode = true, onOpenOnMap,
  partyRole = null, partyName = null, transitStatusLabel = null,
  schedulePill = null, routineScheduleSummary = null, locations = [],
  isMutatingLocked = false, onRelocateCharacter, onOverridePhysicalState,
  onOverrideObjective, characterNameMap, personaSnapshot = null,
  activeBranchTurns = [], initialExpandedBondTargets, onOpenMechanicsHelp, isActive,
}) => {
  const [targetLocId, setTargetLocId] = useState(state.current_location_id);
  const [isRelocating, setIsRelocating] = useState(false);
  const [isEditingObjective, setIsEditingObjective] = useState(false);
  const [objSummaryDraft, setObjSummaryDraft] = useState(
    state.arc_objective?.summary ?? ""
  );
  const [objDeadlineDraft, setObjDeadlineDraft] = useState(
    state.arc_objective?.deadline_cue ?? ""
  );
  const [isSavingObjective, setIsSavingObjective] = useState(false);
  const [expandedBondTargets, setExpandedBondTargets] = useState<Set<string>>(
    () => new Set(initialExpandedBondTargets ?? [])
  );

  useEffect(() => {
    setTargetLocId(state.current_location_id);
  }, [character.id, state.current_location_id]);

  useEffect(() => {
    setIsEditingObjective(false);
    setObjSummaryDraft(state.arc_objective?.summary ?? "");
    setObjDeadlineDraft(state.arc_objective?.deadline_cue ?? "");
  }, [character.id, state.turn_id, state.arc_objective?.summary, state.arc_objective?.deadline_cue]);

  useEffect(() => {
    setExpandedBondTargets(new Set(initialExpandedBondTargets ?? []));
  }, [character.id, initialExpandedBondTargets]);

  const toggleBondTarget = (target: string) => {
    setExpandedBondTargets((prev) => {
      const next = new Set(prev);
      if (next.has(target)) next.delete(target);
      else next.add(target);
      return next;
    });
  };
  const valencePct = Math.round(((state.valence + 1) / 2) * 100);
  const arousalPct = Math.round(state.arousal * 100);
  const care = state.care_state ?? null;
  const activeEmotion = care?.active_emotion ?? "default";
  const dominancePct = care ? Math.round(((care.dominance + 1) / 2) * 100) : 50;
  const composurePct = care ? Math.round(care.composure * 100) : 82;
  const relationships = Object.entries(state.relationship_notes || {});
  const unlockedPersonaKeys = state.unlocked_persona_keys ?? [];

  return (
    <div
      style={{
        display: isActive ? "flex" : "none",
        flexDirection: "column",
        gap: 14,
      }}
    >
      {/* Status & Emotional Overview Banner */}
      <div
        style={{
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 8,
          padding: 12,
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 8,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <CharacterLocationPill
              characterId={character.id}
              characterName={character.name}
              isPresent={isPresent}
              isInTransit={isInTransit || Boolean(state.movement_plan?.in_transit || (transitStatusLabel && transitStatusLabel.startsWith("In transit")))}
              elsewhereLocationName={elsewhereLocationName}
              mapFocusTarget={mapFocusTarget}
              variant="state"
              isCampaignMode={isCampaignMode}
              onOpenOnMap={onOpenOnMap}
            />
            <span
              className="badge"
              style={{
                background: "rgba(245, 158, 11, 0.15)",
                borderColor: "rgba(245, 158, 11, 0.4)",
                color: "var(--accent-amber)",
              }}
            >
              Mood: {state.mood_label || "Neutral"}
            </span>
            {activeEmotion !== "default" && (
              <span className="badge" style={{ textTransform: "capitalize" }}>
                Expression: {activeEmotion}
              </span>
            )}
            {partyRole === "player_party" && (
              <span className="party-pill party-pill--player">
                <Users size={11} />
                {partyName || "In Your Party"}
              </span>
            )}
            {(partyRole === "npc_party" || partyRole === "npc_leader") && (
              <span className="party-pill party-pill--npc">
                <Users size={11} />
                {partyName || "NPC Party"}
                {partyRole === "npc_leader" ? " · Leader" : ""}
              </span>
            )}
            {transitStatusLabel && (
              <span className="movement-status-badge" title="Off-screen travel state">
                <MapPin size={10} />
                <span>{transitStatusLabel}</span>
              </span>
            )}
            {schedulePill && (
              <span
                className={`schedule-pill schedule-pill--${schedulePill.tone}`}
                title={schedulePill.title || schedulePill.label}
              >
                <Clock size={10} />
                <span>{schedulePill.label}</span>
              </span>
            )}
          </div>
          <div
            style={{
              fontSize: "0.72rem",
              color: "var(--text-muted)",
              display: "flex",
              alignItems: "center",
              gap: 4,
            }}
          >
            <Clock size={12} />
            Turn ID: {state.turn_id}
          </div>
        </div>

        {routineScheduleSummary && (
          <div className="codex-routine-summary-banner" title="Derived daily clock schedule">
            <Clock size={13} style={{ flexShrink: 0 }} />
            <span>
              <strong>Daily Schedule:</strong> {routineScheduleSummary}
            </span>
          </div>
        )}

        <PhysicalStateControl
          label={character.name}
          headerTitle="Physical Stance & Position"
          stance={state.physical_stance}
          context={state.physical_context}
          variant="codex"
          isMutatingLocked={isMutatingLocked}
          onSave={onOverridePhysicalState}
          onOpenMechanicsHelp={onOpenMechanicsHelp}
        />

        {onRelocateCharacter && locations.length > 0 && (
          <div
            style={{
              marginTop: 10,
              paddingTop: 10,
              borderTop: "1px solid var(--border-subtle)",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
              <span style={{ fontSize: "0.76rem", fontWeight: 600 }}>
                Relocate Character (Override)
              </span>
              {partyRole && (
                <span style={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
                  Moving away from their current room removes them from their party.
                </span>
              )}
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <select
                aria-label={`Relocate ${character.name}`}
                className="field-select"
                style={{ fontSize: "0.76rem", padding: "4px 8px" }}
                value={targetLocId}
                disabled={isMutatingLocked || isRelocating}
                onChange={(e) => setTargetLocId(e.target.value)}
              >
                {locations.map((loc) => (
                  <option key={loc.id} value={loc.id}>
                    {loc.name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ fontSize: "0.76rem", padding: "4px 10px" }}
                disabled={
                  isMutatingLocked ||
                  isRelocating ||
                  !targetLocId ||
                  targetLocId === state.current_location_id
                }
                onClick={async () => {
                  setIsRelocating(true);
                  try {
                    await onRelocateCharacter(character.id, targetLocId);
                  } finally {
                    setIsRelocating(false);
                  }
                }}
              >
                {isRelocating ? "Moving..." : "Move"}
              </button>
            </div>
          </div>
        )}

        {care?.outward_demeanor && (
          <div
            style={{
              fontSize: "0.78rem",
              color: "var(--text-secondary)",
              fontStyle: "italic",
              background: "var(--bg-panel)",
              padding: "6px 10px",
              borderRadius: 6,
              border: "1px solid var(--border-subtle)",
            }}
          >
            <strong>Outward Demeanor:</strong> {care.outward_demeanor}
          </div>
        )}

        {/* Layer 2: PAD + Composure Emotional Meters */}
        <div
          className="sidebar-label"
          style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, marginTop: 4 }}
        >
          <span>Layer 2 · Mood &amp; Composure</span>
          <MechanicsHelpButton
            topicId="care-mood-composure"
            label="Mood & Composure (PAD)"
            onOpenHelp={onOpenMechanicsHelp}
          />
        </div>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            gap: 12,
          }}
        >
          <div className="meter-row">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: "0.73rem",
                marginBottom: 4,
              }}
            >
              <span>Valence (Distressed ↔ Warm)</span>
              <span style={{ fontWeight: 600 }}>
                {state.valence >= 0
                  ? `+${state.valence.toFixed(2)}`
                  : state.valence.toFixed(2)}
              </span>
            </div>
            <div className="meter-track">
              <div
                className="meter-fill"
                style={{
                  width: `${valencePct}%`,
                  background:
                    state.valence >= 0
                      ? "var(--accent-emerald)"
                      : "var(--accent-rose)",
                }}
              />
            </div>
          </div>

          <div className="meter-row">
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                fontSize: "0.73rem",
                marginBottom: 4,
              }}
            >
              <span>Arousal / Tension</span>
              <span style={{ fontWeight: 600 }}>{state.arousal.toFixed(2)}</span>
            </div>
            <div className="meter-track">
              <div
                className="meter-fill"
                style={{
                  width: `${arousalPct}%`,
                  background: "var(--accent-amber)",
                }}
              />
            </div>
          </div>

          {care && (
            <>
              <div className="meter-row">
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    fontSize: "0.73rem",
                    marginBottom: 4,
                  }}
                >
                  <span>Dominance (Cornered ↔ Commanding)</span>
                  <span style={{ fontWeight: 600 }}>
                    {care.dominance >= 0
                      ? `+${care.dominance.toFixed(2)}`
                      : care.dominance.toFixed(2)}
                  </span>
                </div>
                <div className="meter-track">
                  <div
                    className="meter-fill"
                    style={{
                      width: `${dominancePct}%`,
                      background: "var(--accent-cyan)",
                    }}
                  />
                </div>
              </div>

              <div className="meter-row">
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    fontSize: "0.73rem",
                    marginBottom: 4,
                  }}
                >
                  <span>Composure &amp; Emotional Mask</span>
                  <span style={{ fontWeight: 600 }}>{composurePct}%</span>
                </div>
                <div className="meter-track">
                  <div
                    className="meter-fill"
                    style={{
                      width: `${composurePct}%`,
                      background:
                        care.composure >= 0.45
                          ? "#a78bfa"
                          : "var(--accent-rose)",
                    }}
                  />
                </div>
              </div>
            </>
          )}
        </div>
      </div>

      {/* Layer 3 & Layer 1: Situational Appraisal & Active Worldview */}
      {care && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            gap: 12,
          }}
        >
          <div
            style={{
              background: "var(--bg-card)",
              border: "1px solid var(--border-subtle)",
              borderRadius: 8,
              padding: 12,
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div
              className="sidebar-label"
              style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}
            >
              <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <Brain size={13} color="var(--accent-amber)" />
                Layer 3 · Scene Appraisal
              </span>
              <MechanicsHelpButton
                topicId="care-scene-appraisal"
                label="Scene Appraisal & Intent"
                onOpenHelp={onOpenMechanicsHelp}
              />
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, fontSize: "0.74rem" }}>
              <div>
                <span style={{ color: "var(--text-muted)" }}>Threat: </span>
                <strong>{Math.round(care.appraisal.threat * 100)}%</strong>
              </div>
              <div>
                <span style={{ color: "var(--text-muted)" }}>Coping: </span>
                <strong>
                  {care.appraisal.coping >= 0
                    ? `+${care.appraisal.coping.toFixed(2)}`
                    : care.appraisal.coping.toFixed(2)}
                </strong>
              </div>
              <div>
                <span style={{ color: "var(--text-muted)" }}>Goal Fit: </span>
                <strong>
                  {care.appraisal.goal_congruence >= 0
                    ? `+${care.appraisal.goal_congruence.toFixed(2)}`
                    : care.appraisal.goal_congruence.toFixed(2)}
                </strong>
              </div>
              <div>
                <span style={{ color: "var(--text-muted)" }}>Surprise: </span>
                <strong>{Math.round(care.appraisal.ambiguity * 100)}%</strong>
              </div>
            </div>
          </div>

          <div
            style={{
              background: "var(--bg-card)",
              border: "1px solid var(--border-subtle)",
              borderRadius: 8,
              padding: 12,
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div
              className="sidebar-label"
              style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}
            >
              <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <HeartPulse size={13} color="#ec4899" />
                Layer 1 · Active Worldview
              </span>
              <MechanicsHelpButton
                topicId="care-worldview-temperament"
                label="Worldview & Temperament"
                onOpenHelp={onOpenMechanicsHelp}
              />
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, fontSize: "0.74rem" }}>
              <div>
                <div style={{ color: "var(--text-muted)", fontSize: "0.69rem" }}>Benevolence</div>
                <strong>
                  {care.active_worldview.benevolence >= 0
                    ? `+${care.active_worldview.benevolence.toFixed(2)}`
                    : care.active_worldview.benevolence.toFixed(2)}
                </strong>
              </div>
              <div>
                <div style={{ color: "var(--text-muted)", fontSize: "0.69rem" }}>Belonging</div>
                <strong>
                  {care.active_worldview.belonging >= 0
                    ? `+${care.active_worldview.belonging.toFixed(2)}`
                    : care.active_worldview.belonging.toFixed(2)}
                </strong>
              </div>
              <div>
                <div style={{ color: "var(--text-muted)", fontSize: "0.69rem" }}>Agency</div>
                <strong>
                  {care.active_worldview.agency >= 0
                    ? `+${care.active_worldview.agency.toFixed(2)}`
                    : care.active_worldview.agency.toFixed(2)}
                </strong>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Multi-Scene Arc Objective */}
      <div
        style={{
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 8,
          padding: 12,
        }}
      >
        <div
          className="sidebar-label"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 6,
            marginBottom: 6,
          }}
        >
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <Compass size={13} color="var(--accent-amber)" />
            Arc Objective
          </span>
          {onOverrideObjective && !isMutatingLocked && !isEditingObjective && (
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <button
                type="button"
                className="btn btn-secondary btn-xs"
                onClick={() => {
                  setObjSummaryDraft(state.arc_objective?.summary ?? "");
                  setObjDeadlineDraft(state.arc_objective?.deadline_cue ?? "");
                  setIsEditingObjective(true);
                }}
                title="Override Arc Objective (GM Mode)"
              >
                <Edit3 size={11} />
                {state.arc_objective ? "Edit" : "Set"}
              </button>
              {state.arc_objective && (
                <button
                  type="button"
                  className="btn btn-xs"
                  disabled={isSavingObjective}
                  style={{
                    color: "var(--accent-rose)",
                    borderColor: "rgba(244, 63, 94, 0.35)",
                  }}
                  onClick={async () => {
                    setIsSavingObjective(true);
                    try {
                      await onOverrideObjective({ clear: true });
                    } finally {
                      setIsSavingObjective(false);
                    }
                  }}
                  title="Clear Arc Objective (GM Mode)"
                >
                  <Trash2 size={11} />
                  Clear
                </button>
              )}
            </span>
          )}
        </div>

        {isEditingObjective && onOverrideObjective ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <input
              type="text"
              className="field-input"
              maxLength={240}
              placeholder="Multi-scene arc goal (e.g. Reach Sector 8 through the Sluice)..."
              value={objSummaryDraft}
              onChange={(e) => setObjSummaryDraft(e.target.value)}
            />
            <input
              type="text"
              className="field-input"
              maxLength={80}
              placeholder="Optional deadline / condition (e.g. at daybreak)..."
              value={objDeadlineDraft}
              onChange={(e) => setObjDeadlineDraft(e.target.value)}
            />
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
              <button
                type="button"
                className="btn btn-secondary btn-xs"
                disabled={isSavingObjective}
                onClick={() => setIsEditingObjective(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary btn-xs"
                disabled={isSavingObjective || !objSummaryDraft.trim()}
                onClick={async () => {
                  if (!objSummaryDraft.trim()) return;
                  setIsSavingObjective(true);
                  try {
                    await onOverrideObjective({
                      summary: objSummaryDraft.trim(),
                      deadline_cue: objDeadlineDraft.trim() || null,
                      clear: false,
                    });
                    setIsEditingObjective(false);
                  } finally {
                    setIsSavingObjective(false);
                  }
                }}
              >
                {isSavingObjective ? "Saving..." : "Save Objective"}
              </button>
            </div>
          </div>
        ) : (
          <div
            style={{
              fontSize: "0.82rem",
              lineHeight: 1.5,
              color: "var(--text-primary)",
              background: "var(--bg-panel)",
              padding: "8px 12px",
              borderRadius: 6,
              border: "1px solid var(--border-subtle)",
              display: "flex",
              flexDirection: "column",
              gap: 6,
            }}
          >
            {state.arc_objective ? (
              <>
                <span>{state.arc_objective.summary}</span>
                {state.arc_objective.deadline_cue && (
                  <span
                    className="badge"
                    style={{
                      alignSelf: "flex-start",
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 4,
                      fontSize: "0.7rem",
                      borderColor: "rgba(245, 158, 11, 0.4)",
                      color: "var(--accent-amber)",
                    }}
                  >
                    <Clock size={10} />
                    {state.arc_objective.deadline_cue}
                  </span>
                )}
              </>
            ) : (
              <span style={{ color: "var(--text-muted)", fontStyle: "italic" }}>
                No active arc objective
              </span>
            )}
          </div>
        )}
      </div>

      {/* Active Scene Want */}
      <div
        style={{
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 8,
          padding: 12,
        }}
      >
        <div
          className="sidebar-label"
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            marginBottom: 6,
          }}
        >
          <Activity size={13} color="var(--accent-emerald)" />
          Active Scene Want
        </div>
        <div
          style={{
            fontSize: "0.82rem",
            lineHeight: 1.5,
            color: "var(--text-primary)",
            background: "var(--bg-panel)",
            padding: "8px 12px",
            borderRadius: 6,
            border: "1px solid var(--border-subtle)",
          }}
        >
          {state.active_want || (
            <span style={{ color: "var(--text-muted)", fontStyle: "italic" }}>
              Observing the scene carefully.
            </span>
          )}
        </div>
      </div>

      {/* Active Tactical Plan */}
      <div
        style={{
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 8,
          padding: 12,
        }}
      >
        <div
          className="sidebar-label"
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            marginBottom: 6,
          }}
        >
          <Activity size={13} color="var(--accent-cyan)" />
          Active Tactical Plan
        </div>
        <div
          style={{
            fontSize: "0.82rem",
            lineHeight: 1.5,
            color: "var(--text-primary)",
            background: "var(--bg-panel)",
            padding: "8px 12px",
            borderRadius: 6,
            border: "1px solid var(--border-subtle)",
          }}
        >
          {state.active_plan || (
            <span style={{ color: "var(--text-muted)", fontStyle: "italic" }}>
              Waiting for the other speaker to move or reply.
            </span>
          )}
        </div>
      </div>

      {/* Layer 4: Dyadic Relational Matrix & Trust Notes */}
      <div
        style={{
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 8,
          padding: 12,
        }}
      >
        <div
          className="sidebar-label"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 6,
            marginBottom: 8,
          }}
        >
          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Users size={13} color="var(--accent-violet)" />
            Layer 4 · Dyadic Relational Bonds (
            {care
              ? Object.keys(care.relations || {}).length
              : relationships.length}
            )
          </span>
          <MechanicsHelpButton
            topicId="care-dyadic-bonds"
            label="Dyadic Relational Bonds"
            onOpenHelp={onOpenMechanicsHelp}
          />
        </div>

        {care && Object.keys(care.relations || {}).length > 0 ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {Object.entries(care.relations).map(([target, edge]) => {
              const displayTarget =
                target === "user"
                  ? "Player (You)"
                  : characterNameMap[target] || target;
              const renderMiniAxis = (label: string, val: number) => {
                const pct = Math.round(((val + 1) / 2) * 100);
                return (
                  <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.69rem" }}>
                      <span style={{ color: "var(--text-muted)" }}>{label}</span>
                      <span>{val >= 0 ? `+${val.toFixed(2)}` : val.toFixed(2)}</span>
                    </div>
                    <div className="meter-track" style={{ height: 4 }}>
                      <div
                        className="meter-fill"
                        style={{
                          width: `${pct}%`,
                          background:
                            val >= 0.05
                              ? "var(--accent-emerald)"
                              : val <= -0.05
                              ? "var(--accent-rose)"
                              : "var(--text-muted)",
                        }}
                      />
                    </div>
                  </div>
                );
              };
              const isExpanded = expandedBondTargets.has(target);
              const bondPoints = isExpanded
                ? extractBondHistorySeries({
                    characterId: character.id,
                    targetId: target,
                    activeBranchTurns,
                    currentState: state,
                  })
                : [];
              return (
                <div key={target} className="codex-bond-card">
                  <button
                    type="button"
                    className="codex-bond-toggle"
                    aria-expanded={isExpanded}
                    onClick={() => toggleBondTarget(target)}
                    title={
                      isExpanded
                        ? `Collapse relational history with ${displayTarget}`
                        : `Expand turn-by-turn relational history with ${displayTarget}`
                    }
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        flexWrap: "wrap",
                        gap: 6,
                        width: "100%",
                      }}
                    >
                      <strong style={{ color: "#c4b5fd" }}>{displayTarget}</strong>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                        {edge.grievance >= 0.15 && (
                          <span
                            className="badge"
                            style={{
                              fontSize: "0.66rem",
                              padding: "1px 6px",
                              borderColor: "rgba(244, 63, 94, 0.45)",
                              color: "#fda4af",
                            }}
                          >
                            Grievance: {Math.round(edge.grievance * 100)}%
                          </span>
                        )}
                        {Math.abs(edge.obligation) >= 0.15 && (
                          <span
                            className="badge"
                            style={{
                              fontSize: "0.66rem",
                              padding: "1px 6px",
                              borderColor: "rgba(245, 158, 11, 0.45)",
                              color: "var(--accent-amber)",
                            }}
                          >
                            {edge.obligation > 0
                              ? `Indebted (+${edge.obligation.toFixed(2)})`
                              : `Owed Debt (${edge.obligation.toFixed(2)})`}
                          </span>
                        )}
                        <span className="codex-bond-chevron">
                          <span>History</span>
                          {isExpanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                        </span>
                      </div>
                    </div>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 1fr", gap: 8, width: "100%" }}>
                      {renderMiniAxis("Warmth", edge.warmth)}
                      {renderMiniAxis("Trust", edge.trust)}
                      {renderMiniAxis("Respect", edge.respect)}
                      {renderMiniAxis("Power", edge.power)}
                    </div>
                    {(edge.episodic_note || state.relationship_notes?.[target]) && (
                      <div style={{ color: "var(--text-secondary)", fontSize: "0.76rem", textAlign: "left" }}>
                        {edge.episodic_note || state.relationship_notes?.[target]}
                      </div>
                    )}
                  </button>

                  {isExpanded && (
                    <RelationalBondChart
                      targetLabel={displayTarget}
                      points={bondPoints}
                    />
                  )}
                </div>
              );
            })}
          </div>
        ) : relationships.length === 0 ? (
          <div
            style={{
              fontSize: "0.75rem",
              color: "var(--text-muted)",
              fontStyle: "italic",
            }}
          >
            No specific relationship or trust notes recorded yet.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {relationships.map(([target, note]) => {
              const displayTarget =
                target === "user"
                  ? "Player"
                  : characterNameMap[target] || target;
              return (
                <div
                  key={target}
                  style={{
                    background: "var(--bg-panel)",
                    border: "1px solid var(--border-subtle)",
                    borderRadius: 6,
                    padding: "8px 10px",
                    fontSize: "0.78rem",
                  }}
                >
                  <strong style={{ color: "#c4b5fd" }}>
                    {displayTarget}:
                  </strong>{" "}
                  <span>{note}</span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Knowledge of Player Persona & Provenance */}
      <div className="codex-knowledge-card">
        <div
          className="sidebar-label"
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: 8,
            gap: 8,
          }}
        >
          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <UserCheck size={13} color="var(--accent-emerald)" />
            Knowledge of You ({unlockedPersonaKeys.length})
          </span>
          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span style={{ fontSize: "0.7rem", color: "var(--accent-emerald)", textTransform: "none", letterSpacing: 0 }}>
              {personaSnapshot ? personaSnapshot.name : "Protagonist"}
            </span>
            <MechanicsHelpButton
              topicId="directing-knowledge-gossip"
              label="Knowledge of You & Gossip"
              onOpenHelp={onOpenMechanicsHelp}
            />
          </span>
        </div>
        {unlockedPersonaKeys.length > 0 ? (
          <div className="codex-chip-list">
            {unlockedPersonaKeys.map((k) => {
              let label = k;
              if (k === "age" && personaSnapshot?.age) {
                label = `Age: ${personaSnapshot.age}`;
              } else if (personaSnapshot) {
                const it = [
                  ...(personaSnapshot.equipped ?? []),
                  ...(personaSnapshot.inventory ?? []),
                ].find((i) => i.id === k);
                if (it) label = `Item: ${it.name}`;
                const lore = (personaSnapshot.lore_entries ?? []).find((l) => l.id === k);
                if (lore) label = `Lore: ${lore.title}`;
              }
              const prov = state.persona_knowledge_provenance?.[k];
              const provText = prov
                ? prov.learned_from === "player"
                  ? "Learned directly from you"
                  : `Gossiped by ${characterNameMap?.[prov.learned_from] || prov.learned_from}`
                : "Learned";

              return (
                <span
                  key={k}
                  className="badge codex-knowledge-badge"
                  title={`${label} (${provText})`}
                >
                  <UserCheck size={10} />
                  <span>{label}</span>
                  <span style={{ fontSize: "0.66rem", opacity: 0.78 }}>
                    • {prov?.learned_from === "player" ? "Direct" : "Gossip"}
                  </span>
                </span>
              );
            })}
          </div>
        ) : (
          <div className="codex-muted-note">
            No secrets revealed to this character yet
          </div>
        )}
      </div>
    </div>
  );
};
