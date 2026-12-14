import React, { useMemo, useState } from "react";
import { Clock, Loader2, Sparkles } from "lucide-react";
import type {
  CharacterRecord,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementPlanSuggestPayload,
  RoutineEntry,
  ScheduleCopySource,
} from "../../types";
import {
  hasInvalidRoutineTimes,
} from "../../utils/movementHelpers";
import { findRoutineScheduleOverlaps } from "../../utils/scheduleHelpers";
import {
  copyRoutineFromSource,
  getEligibleRoutineSources,
} from "../../utils/scheduleImportHelpers";
import type { DraftStartingRoutine } from "../newCampaignHelpers";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";
import { ScheduleImportPopover } from "../party/ScheduleImportPopover";
import { clampRoutineSpeed } from "./newCampaignInitializers";

export interface NewCampaignNpcPartyBuilderProps {
  npcPartyCandidateChars: CharacterRecord[];
  npcBuilderMemberIds: string[];
  npcBuilderLocationId: string;
  npcBuilderLeaderId: string;
  npcBuilderName: string;
  npcBuilderGoal: string;
  npcBuilderRoutine: DraftStartingRoutine | null;
  charById: Map<string, CharacterRecord>;
  startingLoc?: LocationNode;
  startLocId: string;
  charStartingLocs: LocationNode[];
  availableSpawnLocations: LocationNode[];
  nonSecretReachableLocations?: LocationNode[];
  containers?: LocationContainer[];
  edges: LocationEdge[];
  canConfigureStartingRoutines: boolean;
  isSubmitting: boolean;
  suggestingKey: string | null;
  suggestError?: string;
  suggestRationale?: string;
  speedDraft?: string;
  copySources?: ScheduleCopySource[];
  allowedLocationIds?: ReadonlySet<string>;
  onCancel: () => void;
  onToggleMember: (charId: string) => void;
  onChangeLocationId: (id: string) => void;
  onChangeLeaderId: (id: string) => void;
  onChangeName: (name: string) => void;
  onChangeGoal: (goal: string) => void;
  onSetRoutine: (routine: DraftStartingRoutine | null) => void;
  onSetSpeedDraft: (raw: string) => void;
  onClearSuggestUi: () => void;
  onSuggestRoutine: (
    payload: MovementPlanSuggestPayload,
    apply: (routine: DraftStartingRoutine, speedStr: string) => void
  ) => void;
  onSaveParty: () => void;
}

export const NewCampaignNpcPartyBuilder: React.FC<
  NewCampaignNpcPartyBuilderProps
> = ({
  npcPartyCandidateChars,
  npcBuilderMemberIds,
  npcBuilderLocationId,
  npcBuilderLeaderId,
  npcBuilderName,
  npcBuilderGoal,
  npcBuilderRoutine,
  charById,
  startingLoc,
  startLocId,
  charStartingLocs,
  availableSpawnLocations,
  nonSecretReachableLocations,
  containers,
  edges,
  canConfigureStartingRoutines,
  isSubmitting,
  suggestingKey,
  suggestError,
  suggestRationale,
  speedDraft,
  copySources = [],
  allowedLocationIds,
  onCancel,
  onToggleMember,
  onChangeLocationId,
  onChangeLeaderId,
  onChangeName,
  onChangeGoal,
  onSetRoutine,
  onSetSpeedDraft,
  onClearSuggestUi,
  onSuggestRoutine,
  onSaveParty,
}) => {
  const [importOpen, setImportOpen] = useState(false);

  const eligibleRoutineSources = useMemo(
    () =>
      getEligibleRoutineSources({
        sources: copySources,
        excludeUnitKind: "party",
        excludeUnitId: "__npc_builder__",
        allowedLocationIds,
      }),
    [copySources, allowedLocationIds]
  );

  return (
  <div className="party-card">
    <div className="party-card-top">
      <strong style={{ fontSize: "0.8rem" }}>New Starting NPC Party</strong>
      <button type="button" className="btn btn-sm" onClick={onCancel}>
        Cancel
      </button>
    </div>
    <div>
      <div
        style={{
          fontSize: "0.73rem",
          color: "var(--text-secondary)",
          marginBottom: 5,
        }}
      >
        Select 2 or more unassigned characters:
      </div>
      <div className="party-checkbox-row">
        {npcPartyCandidateChars.map((ch) => (
          <label key={ch.id} className="party-checkbox-chip">
            <input
              type="checkbox"
              checked={npcBuilderMemberIds.includes(ch.id)}
              onChange={() => onToggleMember(ch.id)}
            />
            <span>{ch.name}</span>
          </label>
        ))}
      </div>
    </div>

    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
      <div>
        <label
          style={{
            fontSize: "0.72rem",
            fontWeight: 600,
            display: "block",
            marginBottom: 3,
          }}
        >
          Starting Location
        </label>
        {charStartingLocs.length > 0 ? (
          <select
            className="field-select"
            value={npcBuilderLocationId || startLocId}
            onChange={(e) => onChangeLocationId(e.target.value)}
          >
            {availableSpawnLocations.map((loc) => (
              <option key={loc.id} value={loc.id}>
                {loc.name}
                {loc.id === startLocId ? " (Player Start)" : ""}
              </option>
            ))}
          </select>
        ) : (
          <div className="field-input" style={{ opacity: 0.8, fontSize: "0.74rem" }}>
            {startingLoc?.name ?? "Starting Location"}
          </div>
        )}
      </div>

      <div>
        <label
          style={{
            fontSize: "0.72rem",
            fontWeight: 600,
            display: "block",
            marginBottom: 3,
          }}
        >
          Party Leader
        </label>
        <select
          className="field-select"
          value={npcBuilderLeaderId}
          disabled={npcBuilderMemberIds.length === 0}
          onChange={(e) => onChangeLeaderId(e.target.value)}
        >
          {npcBuilderMemberIds.length === 0 ? (
            <option value="">Select members first</option>
          ) : (
            npcBuilderMemberIds.map((mid) => (
              <option key={mid} value={mid}>
                {charById.get(mid)?.name ?? mid}
              </option>
            ))
          )}
        </select>
      </div>
    </div>

    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
      <div>
        <label
          style={{
            fontSize: "0.72rem",
            fontWeight: 600,
            display: "block",
            marginBottom: 3,
          }}
        >
          Party Name (Optional)
        </label>
        <input
          type="text"
          className="field-input"
          maxLength={120}
          placeholder="e.g. Harbor Watch Patrol"
          value={npcBuilderName}
          onChange={(e) => onChangeName(e.target.value)}
        />
      </div>
      <div>
        <label
          style={{
            fontSize: "0.72rem",
            fontWeight: 600,
            display: "block",
            marginBottom: 3,
          }}
        >
          Shared Objective (Optional)
        </label>
        <input
          type="text"
          className="field-input"
          maxLength={300}
          placeholder="e.g. Secure the relay"
          value={npcBuilderGoal}
          onChange={(e) => onChangeGoal(e.target.value)}
        />
      </div>
    </div>

    {canConfigureStartingRoutines && (
      <div
        className={importOpen ? "has-active-popover" : undefined}
        style={{ display: "flex", flexDirection: "column", gap: 6 }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 6,
            flexWrap: "wrap",
          }}
        >
          <span
            style={{
              fontSize: "0.72rem",
              fontWeight: 600,
              color: "var(--text-secondary)",
            }}
          >
            Starting Daily Routine (Optional)
          </span>
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              flexWrap: "wrap",
            }}
          >
            {!npcBuilderRoutine && eligibleRoutineSources.length > 0 && (
              <ScheduleImportPopover
                category="routine"
                disabled={isSubmitting}
                routineSources={eligibleRoutineSources}
                onOpenChange={setImportOpen}
                onSelectRoutine={(src) => {
                  const res = copyRoutineFromSource(src);
                  if (res.entries.length > 0) {
                    onSetRoutine({
                      routine_entries: res.entries,
                      unit_speed_modifier: clampRoutineSpeed(speedDraft ?? "1.0"),
                    });
                    onClearSuggestUi();
                  }
                }}
              />
            )}
            <button
              type="button"
              className="btn btn-sm movement-suggest-wand-btn"
              disabled={
                isSubmitting ||
                Boolean(suggestingKey) ||
                npcBuilderMemberIds.length < 2
              }
              onClick={() =>
                onSuggestRoutine(
                  {
                    unit_kind: "party",
                    unit_name: npcBuilderName.trim() || null,
                    member_ids: npcBuilderMemberIds,
                    start_location_id: npcBuilderLocationId || startLocId,
                    shared_goal: npcBuilderGoal.trim() || null,
                    preferred_mode: "routine",
                  },
                  (routine, speedStr) => {
                    onSetRoutine(routine);
                    onSetSpeedDraft(speedStr);
                  }
                )
              }
              title="Suggest a Daily Routine for this starting NPC party"
            >
              {suggestingKey === "builder" ? (
                <Loader2 size={11} className="spinning" />
              ) : (
                <Sparkles size={11} />
              )}
              <span>
                {suggestingKey === "builder" ? "Suggesting…" : "Suggest Routine"}
              </span>
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                if (npcBuilderRoutine) {
                  onSetRoutine(null);
                  onClearSuggestUi();
                } else {
                  const routinePool = nonSecretReachableLocations ?? availableSpawnLocations;
                  const defStop =
                    routinePool.find(
                      (l) => l.id !== (npcBuilderLocationId || startLocId)
                    )?.id ?? routinePool[0]?.id;
                  if (defStop) {
                    onSetRoutine({
                      routine_entries: [
                        { target_time: "09:00", location_id: defStop, label: null },
                      ],
                      unit_speed_modifier: 1.0,
                    });
                  }
                }
              }}
            >
              <Clock size={11} />{" "}
              {npcBuilderRoutine ? "Clear Routine" : "Add Daily Routine"}
            </button>
          </div>
        </div>
        {suggestError && (
          <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.72rem" }}>
            {suggestError}
          </div>
        )}
        {suggestRationale && (
          <div className="movement-suggest-rationale">{suggestRationale}</div>
        )}
        {npcBuilderRoutine && (
          <RoutineStopsEditor
            unitKey="npc-party-builder"
            unitLabel={npcBuilderName.trim() || "New NPC Party"}
            entries={npcBuilderRoutine.routine_entries}
            speedInput={speedDraft ?? String(npcBuilderRoutine.unit_speed_modifier)}
            onChangeEntries={(next: RoutineEntry[]) => {
              if (next.length === 0) {
                onSetRoutine(null);
                onClearSuggestUi();
              } else {
                onSetRoutine({
                  routine_entries: next,
                  unit_speed_modifier: clampRoutineSpeed(
                    speedDraft ?? String(npcBuilderRoutine.unit_speed_modifier)
                  ),
                });
              }
            }}
            onChangeSpeed={(raw) => {
              onSetSpeedDraft(raw);
              const parsed = Number(raw);
              if (Number.isFinite(parsed) && parsed > 0) {
                onSetRoutine({
                  routine_entries: npcBuilderRoutine.routine_entries,
                  unit_speed_modifier: Math.max(0.25, Math.min(10, parsed)),
                });
              }
            }}
            onBlurSpeed={() => {
              const eff = clampRoutineSpeed(
                speedDraft ?? String(npcBuilderRoutine.unit_speed_modifier)
              );
              onSetSpeedDraft(String(eff));
              onSetRoutine({
                routine_entries: npcBuilderRoutine.routine_entries,
                unit_speed_modifier: eff,
              });
            }}
            locations={nonSecretReachableLocations ?? availableSpawnLocations}
            containers={containers}
            edges={edges}
            startLocationId={npcBuilderLocationId || startLocId}
            allowEmpty={true}
          />
        )}
      </div>
    )}

    <div style={{ display: "flex", justifyContent: "flex-end" }}>
      <button
        type="button"
        className="btn btn-primary btn-sm"
        disabled={
          npcBuilderMemberIds.length < 2 ||
          (canConfigureStartingRoutines &&
            Boolean(npcBuilderRoutine) &&
            (findRoutineScheduleOverlaps(npcBuilderRoutine!.routine_entries).size > 0 ||
              hasInvalidRoutineTimes(npcBuilderRoutine!.routine_entries)))
        }
        onClick={onSaveParty}
      >
        Add NPC Party
      </button>
    </div>
  </div>
  );
};
