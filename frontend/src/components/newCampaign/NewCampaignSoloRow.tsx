import React from "react";
import { Clock, Loader2, RotateCcw, Sparkles, Trash2 } from "lucide-react";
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
import {
  buildMaskedStep3RoutineDisplay,
  mergeEditedStep3RoutineEntries,
  resolveCharacterDefaultRoutine,
} from "./step3RoutineHelpers";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";
import { ScheduleImportPopover } from "../party/ScheduleImportPopover";
import { clampRoutineSpeed } from "./newCampaignInitializers";

export interface NewCampaignSoloRowProps {
  character: CharacterRecord;
  selectedWorld?: WorldRecord;
  edges: LocationEdge[];
  charLocationMap: Record<string, string>;
  soloRoutine?: DraftStartingRoutine;
  routineOverride?: DraftStartingRoutine | null;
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
  nonSecretReachableLocations?: LocationNode[];
  nonSecretReachableIds?: ReadonlySet<string>;
  canConfigureStartingRoutines: boolean;
  isSubmitting: boolean;
  step3CopySources: ScheduleCopySource[];
  onSetCharLocationMap: React.Dispatch<
    React.SetStateAction<Record<string, string>>
  >;
  onSetCharRoutines: React.Dispatch<
    React.SetStateAction<Record<string, DraftStartingRoutine | null>>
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
  routineOverride,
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
  nonSecretReachableLocations,
  nonSecretReachableIds,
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
  const routineLocations = nonSecretReachableLocations ?? availableSpawnLocations;
  const routineLocationIds =
    nonSecretReachableIds ?? new Set(routineLocations.map((l) => l.id));
  const templateRoutine = resolveCharacterDefaultRoutine(
    ch,
    selectedWorld,
    canConfigureStartingRoutines
  );
  const hasTemplateRoutine = Boolean(templateRoutine);
  const isUsingDefaultRoutine =
    hasTemplateRoutine && routineOverride === undefined;
  const canRestoreDefault =
    hasTemplateRoutine && routineOverride !== undefined;
  const maskedDisplay = buildMaskedStep3RoutineDisplay(
    soloRoutine,
    routineLocationIds
  );
  const sKey = `solo:${ch.id}`;
  const stopCount = soloRoutine?.routine_entries.length ?? 0;
  const soloImportSources =
    canConfigureStartingRoutines && stopCount === 0
      ? getEligibleRoutineSources({
          sources: step3CopySources,
          excludeUnitKind: "solo",
          excludeUnitId: ch.id,
          allowedLocationIds: routineLocationIds,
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
              {isUsingDefaultRoutine && (
                <span
                  className="party-pill party-pill--subtle"
                  title="Character's pre-populated default daily routine"
                >
                  Default
                </span>
              )}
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
              {canRestoreDefault && (
                <button
                  type="button"
                  className="btn btn-sm step3-routine-restore-btn"
                  disabled={isSubmitting}
                  onClick={() => {
                    onSetCharRoutines((prev) => {
                      const copy = { ...prev };
                      delete copy[ch.id];
                      return copy;
                    });
                    onSetRoutineSpeedDrafts((prev) => {
                      if (!(sKey in prev)) return prev;
                      const copy = { ...prev };
                      delete copy[sKey];
                      return copy;
                    });
                    onClearSuggestUiKey(sKey);
                  }}
                  aria-label={`Restore default routine for ${ch.name}`}
                  title="Restore character's pre-populated default routine"
                >
                  <RotateCcw size={11} />
                  <span>Restore</span>
                </button>
              )}
              {stopCount > 0 && (
                <button
                  type="button"
                  className="btn btn-sm step3-routine-clear-btn"
                  disabled={isSubmitting}
                  onClick={() => {
                    onSetCharRoutines((prev) => ({
                      ...prev,
                      [ch.id]: null,
                    }));
                    onSetRoutineSpeedDrafts((prev) => {
                      if (!(sKey in prev)) return prev;
                      const copy = { ...prev };
                      delete copy[sKey];
                      return copy;
                    });
                    onClearSuggestUiKey(sKey);
                  }}
                  aria-label={`Clear routine for ${ch.name}`}
                  title="Clear starting daily routine for this campaign"
                >
                  <Trash2 size={11} />
                  <span>Clear</span>
                </button>
              )}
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
          entries={maskedDisplay.displayEntries}
          hasSecretRedactedStops={maskedDisplay.hasMaskedStops}
          secretLocationDisplay="????"
          secretRedactedNotice="Secret destinations are masked as ???? and preserved when you edit other stops (delete a row or Clear to remove them)."
          lockSecretRowTiming={true}
          speedInput={
            speedDraft ?? String(soloRoutine?.unit_speed_modifier ?? 1.0)
          }
          onChangeEntries={(nextDisplay: RoutineEntry[]) => {
            const prevActual = soloRoutine?.routine_entries ?? [];
            const merged = mergeEditedStep3RoutineEntries(
              prevActual,
              nextDisplay,
              routineLocationIds
            );
            if (merged.length === 0) {
              onSetRoutineSpeedDrafts((prev) => {
                if (!(sKey in prev)) return prev;
                const copy = { ...prev };
                delete copy[sKey];
                return copy;
              });
              onClearSuggestUiKey(sKey);
            }
            onSetCharRoutines((prev) => ({
              ...prev,
              [ch.id]:
                merged.length === 0
                  ? null
                  : {
                      routine_entries: merged,
                      unit_speed_modifier: clampRoutineSpeed(
                        speedDraft ??
                          String(soloRoutine?.unit_speed_modifier ?? 1.0)
                      ),
                      ...(soloRoutine?.inherit_default_link_overrides
                        ? { inherit_default_link_overrides: true }
                        : {}),
                    },
            }));
          }}
          onChangeSpeed={(raw) => {
            onSetRoutineSpeedDrafts((prev) => ({
              ...prev,
              [sKey]: raw,
            }));
            const parsed = Number(raw);
            if (Number.isFinite(parsed) && parsed > 0 && soloRoutine) {
              const eff = Math.max(0.25, Math.min(10, parsed));
              onSetCharRoutines((prev) => ({
                ...prev,
                [ch.id]: {
                  ...soloRoutine,
                  unit_speed_modifier: eff,
                },
              }));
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
            if (soloRoutine) {
              onSetCharRoutines((prev) => ({
                ...prev,
                [ch.id]: {
                  ...soloRoutine,
                  unit_speed_modifier: eff,
                },
              }));
            }
          }}
          locations={routineLocations}
          containers={selectedWorld?.containers}
          edges={edges}
          startLocationId={assignedLocId}
          allowEmpty={true}
        />
      )}
    </div>
  );
};
