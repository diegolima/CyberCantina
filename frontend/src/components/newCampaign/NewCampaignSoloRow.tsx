import React from "react";
import { Clock, Loader2, Sparkles } from "lucide-react";
import type {
  CharacterRecord,
  LocationEdge,
  LocationNode,
  MovementPlanSuggestPayload,
  RoutineEntry,
  ScheduleCopySource,
  WorldRecord,
} from "../../types";
import {
  copyRoutineFromSource,
  getEligibleRoutineSources,
} from "../../utils/scheduleImportHelpers";
import {
  resolveCharacterDefaultLocationId,
  type DraftStartingRoutine,
} from "../newCampaignHelpers";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";
import { ScheduleImportPopover } from "../party/ScheduleImportPopover";
import { clampRoutineSpeed } from "./newCampaignInitializers";

export interface NewCampaignSoloRowProps {
  character: CharacterRecord;
  selectedWorld?: WorldRecord;
  edges: LocationEdge[];
  charLocationMap: Record<string, string>;
  soloRoutine?: DraftStartingRoutine;
  speedDraft?: string;
  isRoutineOpen: boolean;
  isImportActive: boolean;
  suggestingKey: string | null;
  suggestError?: string;
  suggestRationale?: string;
  startLocId: string;
  startingLoc?: LocationNode;
  charStartingLocs: LocationNode[];
  availableSpawnLocations: LocationNode[];
  spawnLocationIds: ReadonlySet<string>;
  canConfigureStartingRoutines: boolean;
  isSubmitting: boolean;
  step3CopySources: ScheduleCopySource[];
  onSetCharLocationMap: React.Dispatch<
    React.SetStateAction<Record<string, string>>
  >;
  onSetCharRoutines: React.Dispatch<
    React.SetStateAction<Record<string, DraftStartingRoutine>>
  >;
  onSetRoutineSpeedDrafts: React.Dispatch<
    React.SetStateAction<Record<string, string>>
  >;
  onSetOpenRoutineKey: (key: string | null) => void;
  onSetActiveImportKey: React.Dispatch<React.SetStateAction<string | null>>;
  onClearSuggestUiKey: (key: string) => void;
  onRunRoutineSuggest: (
    targetKey: string,
    payload: MovementPlanSuggestPayload,
    apply: (routine: DraftStartingRoutine, speedStr: string) => void
  ) => void;
}

export const NewCampaignSoloRow: React.FC<NewCampaignSoloRowProps> = ({
  character: ch,
  selectedWorld,
  edges,
  charLocationMap,
  soloRoutine,
  speedDraft,
  isRoutineOpen,
  isImportActive,
  suggestingKey,
  suggestError,
  suggestRationale,
  startLocId,
  startingLoc,
  charStartingLocs,
  availableSpawnLocations,
  spawnLocationIds,
  canConfigureStartingRoutines,
  isSubmitting,
  step3CopySources,
  onSetCharLocationMap,
  onSetCharRoutines,
  onSetRoutineSpeedDrafts,
  onSetOpenRoutineKey,
  onSetActiveImportKey,
  onClearSuggestUiKey,
  onRunRoutineSuggest,
}) => {
  const charDefaultLocId = resolveCharacterDefaultLocationId(
    ch,
    selectedWorld,
    charStartingLocs
  );
  const hasExplicitOverride = Object.prototype.hasOwnProperty.call(
    charLocationMap,
    ch.id
  );
  const assignedLocId = hasExplicitOverride
    ? charLocationMap[ch.id]
    : charDefaultLocId || startLocId;
  const isUsingCharDefault =
    Boolean(charDefaultLocId) &&
    !hasExplicitOverride &&
    assignedLocId === charDefaultLocId;
  const sKey = `solo:${ch.id}`;
  const stopCount = soloRoutine?.routine_entries.length ?? 0;
  const soloImportSources =
    canConfigureStartingRoutines && stopCount === 0
      ? getEligibleRoutineSources({
          sources: step3CopySources,
          excludeUnitKind: "solo",
          excludeUnitId: ch.id,
          allowedLocationIds: spawnLocationIds,
        })
      : [];

  return (
    <div
      className={isImportActive ? "has-active-popover" : undefined}
      style={{ display: "flex", flexDirection: "column", gap: 6 }}
    >
      <div className="party-member-row">
        <span className="party-member-name">{ch.name}</span>
        <div className="party-member-actions">
          {isUsingCharDefault && (
            <span
              className="party-pill party-pill--subtle"
              title="Character's default starting location"
            >
              Default
            </span>
          )}
          {charStartingLocs.length > 0 ? (
            <select
              aria-label={`Starting location for ${ch.name}`}
              className="field-select party-relocate-select"
              value={assignedLocId}
              onChange={(e) => {
                const nextLid = e.target.value;
                const defaultTarget = charDefaultLocId || startLocId;
                onSetCharLocationMap((prev) => {
                  const copy = { ...prev };
                  if (!nextLid || nextLid === defaultTarget) {
                    delete copy[ch.id];
                  } else {
                    copy[ch.id] = nextLid;
                  }
                  return copy;
                });
              }}
            >
              {availableSpawnLocations.map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.name}
                  {loc.id === startLocId ? " (Player Start)" : ""}
                </option>
              ))}
            </select>
          ) : (
            <span className="party-pill party-pill--subtle">
              {startingLoc?.name ?? "Starting Location"}
            </span>
          )}
          {canConfigureStartingRoutines && (
            <>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => onSetOpenRoutineKey(isRoutineOpen ? null : sKey)}
                aria-label={`Daily routine for ${ch.name}`}
              >
                <Clock size={11} />
                <span>
                  {stopCount > 0 ? `Routine (${stopCount})` : "Routine"}
                </span>
              </button>
              {stopCount === 0 && soloImportSources.length > 0 && (
                <ScheduleImportPopover
                  category="routine"
                  disabled={isSubmitting}
                  routineSources={soloImportSources}
                  onOpenChange={(open) =>
                    onSetActiveImportKey((curr) =>
                      open ? sKey : curr === sKey ? null : curr
                    )
                  }
                  onSelectRoutine={(src) => {
                    const res = copyRoutineFromSource(src);
                    if (res.entries.length === 0) return;
                    const speedNum = clampRoutineSpeed(
                      speedDraft ?? String(soloRoutine?.unit_speed_modifier ?? 1.0)
                    );
                    onSetCharRoutines((prev) => ({
                      ...prev,
                      [ch.id]: {
                        routine_entries: res.entries,
                        unit_speed_modifier: speedNum,
                      },
                    }));
                    onClearSuggestUiKey(sKey);
                    onSetOpenRoutineKey(sKey);
                  }}
                />
              )}
              <button
                type="button"
                className="btn btn-sm movement-suggest-wand-btn"
                disabled={isSubmitting || Boolean(suggestingKey)}
                onClick={() =>
                  void onRunRoutineSuggest(
                    sKey,
                    {
                      unit_kind: "character",
                      unit_id: ch.id,
                      unit_name: ch.name,
                      member_ids: [ch.id],
                      start_location_id: assignedLocId,
                      preferred_mode: "routine",
                    },
                    (routine, speedStr) => {
                      onSetCharRoutines((prev) => ({
                        ...prev,
                        [ch.id]: routine,
                      }));
                      onSetRoutineSpeedDrafts((prev) => ({
                        ...prev,
                        [sKey]: speedStr,
                      }));
                      onSetOpenRoutineKey(sKey);
                    }
                  )
                }
                aria-label={`Suggest routine for ${ch.name}`}
                title={`Suggest daily routine for ${ch.name}`}
              >
                {suggestingKey === sKey ? (
                  <Loader2 size={11} className="spinning" />
                ) : (
                  <Sparkles size={11} />
                )}
                <span>{suggestingKey === sKey ? "Suggesting…" : "Suggest"}</span>
              </button>
            </>
          )}
        </div>
      </div>
      {canConfigureStartingRoutines && suggestError && (
        <div
          role="alert"
          style={{ color: "var(--accent-rose)", fontSize: "0.72rem" }}
        >
          {suggestError}
        </div>
      )}
      {canConfigureStartingRoutines && suggestRationale && (
        <div className="movement-suggest-rationale">{suggestRationale}</div>
      )}
      {canConfigureStartingRoutines && isRoutineOpen && (
        <RoutineStopsEditor
          unitLabel={ch.name}
          entries={soloRoutine?.routine_entries ?? []}
          speedInput={
            speedDraft ?? String(soloRoutine?.unit_speed_modifier ?? 1.0)
          }
          onChangeEntries={(next: RoutineEntry[]) => {
            if (next.length === 0) onClearSuggestUiKey(sKey);
            onSetCharRoutines((prev) => {
              const copy = { ...prev };
              if (next.length === 0) {
                delete copy[ch.id];
              } else {
                copy[ch.id] = {
                  routine_entries: next,
                  unit_speed_modifier: clampRoutineSpeed(
                    speedDraft ??
                      String(prev[ch.id]?.unit_speed_modifier ?? 1.0)
                  ),
                };
              }
              return copy;
            });
          }}
          onChangeSpeed={(raw) => {
            onSetRoutineSpeedDrafts((prev) => ({
              ...prev,
              [sKey]: raw,
            }));
            const parsed = Number(raw);
            if (Number.isFinite(parsed) && parsed > 0) {
              const eff = Math.max(0.25, Math.min(10, parsed));
              onSetCharRoutines((prev) => {
                if (!prev[ch.id]) return prev;
                return {
                  ...prev,
                  [ch.id]: {
                    ...prev[ch.id],
                    unit_speed_modifier: eff,
                  },
                };
              });
            }
          }}
          onBlurSpeed={() => {
            const eff = clampRoutineSpeed(
              speedDraft ?? String(soloRoutine?.unit_speed_modifier ?? 1.0)
            );
            onSetRoutineSpeedDrafts((prev) => ({
              ...prev,
              [sKey]: String(eff),
            }));
            onSetCharRoutines((prev) => {
              if (!prev[ch.id]) return prev;
              return {
                ...prev,
                [ch.id]: {
                  ...prev[ch.id],
                  unit_speed_modifier: eff,
                },
              };
            });
          }}
          locations={availableSpawnLocations}
          edges={edges}
          startLocationId={assignedLocId}
          allowEmpty={true}
        />
      )}
    </div>
  );
};
