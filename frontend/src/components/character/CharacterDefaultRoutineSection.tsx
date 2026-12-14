import React, { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Clock, Loader2, Plus, Sparkles, Trash2 } from "lucide-react";
import { api } from "../../api";
import type {
  CharacterDefaultRoutineSpec,
  LocationEdge,
  MovementPlanSuggestPayload,
  MovementPlanSuggestResponse,
  RoutineEntry,
  WorldRecord,
} from "../../types";
import { isWorldClockParseable } from "../../utils/movementHelpers";
import {
  computeNonSecretReachableLocationIds,
  findRoutineScheduleOverlaps,
  normalizeRoutineDays,
  sortRoutineEntriesWithDays,
  toggleMovementLinkOverride,
} from "../../utils/scheduleHelpers";
import { MapLocationPickerModal } from "../map/MapLocationPickerModal";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";
import { TravelSettingsPanel } from "../party/TravelSettingsPanel";

export interface CharacterDefaultRoutineSectionProps {
  characterId?: string | null;
  characterName: string;
  characterSummary?: string;
  defaultStartingLocationId?: string | null;
  defaultRoutine: CharacterDefaultRoutineSpec | null;
  linkedWorld: WorldRecord | null;
  readOnly?: boolean;
  onChange: (next: CharacterDefaultRoutineSpec | null) => void;
  onSuggestRoutine?: (
    worldId: string,
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
}

function clampSpeed(raw: string): number {
  const num = Number(raw);
  if (!Number.isFinite(num) || num <= 0) return 1.0;
  return Math.max(0.25, Math.min(10, num));
}

export const CharacterDefaultRoutineSection: React.FC<
  CharacterDefaultRoutineSectionProps
> = ({
  characterId,
  characterName,
  characterSummary,
  defaultStartingLocationId,
  defaultRoutine,
  linkedWorld,
  readOnly = false,
  onChange,
  onSuggestRoutine,
}) => {
  const [expanded, setExpanded] = useState(() => Boolean(defaultRoutine?.routine_entries?.length));
  const propSpeed = defaultRoutine?.unit_speed_modifier ?? 1.0;
  const [prevPropSpeed, setPrevPropSpeed] = useState<number>(propSpeed);
  const [speedDraft, setSpeedDraft] = useState<string>(() => String(propSpeed));
  if (propSpeed !== prevPropSpeed) {
    setPrevPropSpeed(propSpeed);
    setSpeedDraft(String(propSpeed));
  }
  const [suggesting, setSuggesting] = useState(false);
  const [suggestError, setSuggestError] = useState<string | null>(null);
  const [suggestRationale, setSuggestRationale] = useState<string | null>(null);
  const [pickerState, setPickerState] = useState<{
    initialLocId: string;
    onSelect: (locId: string) => void;
  } | null>(null);
  const [prevWorldId, setPrevWorldId] = useState<string | null>(linkedWorld?.id ?? null);
  const currentWorldId = linkedWorld?.id ?? null;
  if (currentWorldId !== prevWorldId) {
    setPrevWorldId(currentWorldId);
    if (pickerState) setPickerState(null);
  }
  if ((!expanded || readOnly || !linkedWorld) && pickerState) {
    setPickerState(null);
  }

  const worldLocations = useMemo(() => linkedWorld?.locations ?? [], [linkedWorld]);
  const worldEdges = useMemo(() => linkedWorld?.edges ?? [], [linkedWorld]);
  const worldLocIds = useMemo(
    () => new Set(worldLocations.map((l) => l.id)),
    [worldLocations]
  );

  const hasValidClock = Boolean(
    linkedWorld && isWorldClockParseable(linkedWorld.global_rules?.starting_timestamp)
  );
  const hasEnoughLocations = worldLocations.length >= 2;
  const isEligible = Boolean(linkedWorld && hasValidClock && hasEnoughLocations);

  const playerStartLoc = useMemo(
    () => worldLocations.find((l) => l.is_starting_location) ?? worldLocations[0],
    [worldLocations]
  );
  const effectiveStartLocationId =
    defaultStartingLocationId && worldLocIds.has(defaultStartingLocationId)
      ? defaultStartingLocationId
      : playerStartLoc?.id;

  const hasStaleLocations = useMemo(() => {
    if (!defaultRoutine || !linkedWorld) return false;
    return (
      defaultRoutine.routine_entries.some((e) => !worldLocIds.has(e.location_id)) ||
      defaultRoutine.known_secret_links.some(
        (ov) => !worldLocIds.has(ov.from_location_id) || !worldLocIds.has(ov.to_location_id)
      ) ||
      defaultRoutine.bypass_blocked_links.some(
        (ov) => !worldLocIds.has(ov.from_location_id) || !worldLocIds.has(ov.to_location_id)
      )
    );
  }, [defaultRoutine, linkedWorld, worldLocIds]);

  const stopCount = defaultRoutine?.routine_entries.length ?? 0;
  const overrideCount =
    (defaultRoutine?.known_secret_links.length ?? 0) +
    (defaultRoutine?.bypass_blocked_links.length ?? 0);

  const summaryText =
    stopCount > 0
      ? `${stopCount} stop${stopCount === 1 ? "" : "s"} · ${defaultRoutine?.unit_speed_modifier ?? 1}× speed${overrideCount > 0 ? ` · ${overrideCount} override${overrideCount === 1 ? "" : "s"}` : ""}`
      : "Not configured";

  const commitRoutine = (next: CharacterDefaultRoutineSpec | null) => {
    setSuggestError(null);
    if (!next || next.routine_entries.length === 0) {
      onChange(null);
      return;
    }
    onChange(next);
  };

  const handleInitEmptyRoutine = () => {
    if (!linkedWorld || worldLocations.length === 0) return;
    const firstStop =
      worldLocations.find((l) => l.id !== effectiveStartLocationId) ?? worldLocations[0];
    setSpeedDraft("1");
    setSuggestRationale(null);
    commitRoutine({
      routine_entries: [
        {
          target_time: "09:00",
          location_id: firstStop.id,
          label: null,
          days_of_week: null,
        },
      ],
      unit_speed_modifier: 1.0,
      known_secret_links: [],
      bypass_blocked_links: [],
    });
  };

  const handleSuggest = async () => {
    if (!linkedWorld || !isEligible || readOnly || suggesting) return;
    setSuggesting(true);
    setSuggestError(null);
    setSuggestRationale(null);
    const suggestFn =
      onSuggestRoutine ??
      ((worldId: string, body: MovementPlanSuggestPayload) =>
        api.suggestWorldMovementPlan(worldId, body));
    const currentSecretLinks = defaultRoutine?.known_secret_links ?? [];
    const currentBlockedLinks = defaultRoutine?.bypass_blocked_links ?? [];
    try {
      const res = await suggestFn(linkedWorld.id, {
        unit_kind: "character",
        unit_id: characterId || undefined,
        unit_name: characterName.trim() || "Character",
        member_ids: characterId ? [characterId] : [],
        start_location_id: effectiveStartLocationId,
        preferred_mode: "routine",
        preferred_layer: "routine",
        character_summary: !characterId ? characterSummary?.trim() || undefined : undefined,
        known_secret_links: currentSecretLinks,
        bypass_blocked_links: currentBlockedLinks,
      });
      const allowedSuggestIds = computeNonSecretReachableLocationIds(
        worldLocations,
        worldEdges,
        playerStartLoc?.id,
        {
          knownSecretLinks: currentSecretLinks,
          bypassBlockedLinks: currentBlockedLinks,
        }
      );
      const cleaned: RoutineEntry[] = [];
      for (const e of res.routine_entries ?? []) {
        if (!e.location_id || !allowedSuggestIds.has(e.location_id)) continue;
        cleaned.push({
          target_time: e.target_time,
          location_id: e.location_id,
          label: e.label?.trim() || null,
          days_of_week: normalizeRoutineDays(e.days_of_week),
        });
      }
      const sorted = sortRoutineEntriesWithDays(cleaned);
      if (sorted.length === 0 || findRoutineScheduleOverlaps(sorted).size > 0) {
        setSuggestError("Suggested routine had no valid stops for this world.");
        return;
      }
      const effSpeed = clampSpeed(String(res.unit_speed_modifier ?? 1.0));
      setSpeedDraft(String(effSpeed));
      if (res.rationale?.trim()) {
        setSuggestRationale(res.rationale.trim());
      }
      commitRoutine({
        routine_entries: sorted,
        unit_speed_modifier: effSpeed,
        known_secret_links: currentSecretLinks,
        bypass_blocked_links: currentBlockedLinks,
      });
      setExpanded(true);
    } catch (err) {
      setSuggestError(err instanceof Error ? err.message : String(err));
    } finally {
      setSuggesting(false);
    }
  };

  const disabledReason = !linkedWorld
    ? "Link a Home World above to assign a default daily routine."
    : !hasValidClock
      ? "Default daily routines require a world with a canonical YYYY-MM-DD HH:MM starting clock."
      : !hasEnoughLocations
        ? "At least 2 locations are required in the linked world to configure a daily routine."
        : null;

  const activeSpeedDisplay = speedDraft;

  return (
    <div className="field-group char-default-routine-section">
      <button
        type="button"
        className="char-default-routine-toggle"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
      >
        <span className="char-default-routine-toggle-left">
          {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          <Clock size={13} />
          <span>Default Daily Routine (New Campaign Step 3)</span>
        </span>
        <span className="char-default-routine-summary">{summaryText}</span>
      </button>

      {expanded && (
        <div className="char-default-routine-body">
          {disabledReason && (
            <div className="char-default-routine-hint">
              <span>{disabledReason}</span>
              {defaultRoutine && !readOnly && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => commitRoutine(null)}
                >
                  <Trash2 size={11} />
                  <span>Clear saved routine</span>
                </button>
              )}
            </div>
          )}

          {hasStaleLocations && (
            <div className="char-default-routine-warning" role="note">
              One or more saved stops or link overrides reference removed locations and will be pruned on save.
            </div>
          )}

          {isEligible && !defaultRoutine && (
            <div className="char-default-routine-empty">
              <span style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                Pre-populate a recurring clock schedule when starting campaigns in {linkedWorld?.name}.
              </span>
              {!readOnly && (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={handleInitEmptyRoutine}
                  >
                    <Plus size={12} />
                    <span>Add Routine</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm movement-suggest-wand-btn"
                    disabled={suggesting}
                    onClick={() => void handleSuggest()}
                    aria-label="Suggest default daily routine"
                  >
                    {suggesting ? (
                      <Loader2 size={11} className="spinning" />
                    ) : (
                      <Sparkles size={11} />
                    )}
                    <span>{suggesting ? "Suggesting…" : "Suggest"}</span>
                  </button>
                </div>
              )}
            </div>
          )}

          {suggestError && (
            <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.73rem" }}>
              {suggestError}
            </div>
          )}

          {suggestRationale && (
            <div style={{ fontSize: "0.72rem", color: "var(--text-secondary)" }}>
              {suggestRationale}
            </div>
          )}

          {isEligible && defaultRoutine && (
            <>
              {!readOnly && (
                <div className="char-default-routine-toolbar">
                  <button
                    type="button"
                    className="btn btn-sm movement-suggest-wand-btn"
                    disabled={suggesting}
                    onClick={() => void handleSuggest()}
                    aria-label="Suggest default daily routine"
                  >
                    {suggesting ? (
                      <Loader2 size={11} className="spinning" />
                    ) : (
                      <Sparkles size={11} />
                    )}
                    <span>{suggesting ? "Suggesting…" : "Suggest"}</span>
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      setSuggestRationale(null);
                      commitRoutine(null);
                    }}
                    title="Clear all routine stops"
                    aria-label="Clear all default daily routine stops"
                  >
                    <Trash2 size={11} />
                    <span>Clear Routine</span>
                  </button>
                </div>
              )}

              <RoutineStopsEditor
                unitKey={characterId ?? "__draft__"}
                unitLabel={characterName || "Character"}
                entries={defaultRoutine.routine_entries}
                speedInput={activeSpeedDisplay}
                hideSpeedControl={true}
                allowEmpty={true}
                disabled={readOnly}
                locations={worldLocations}
                containers={linkedWorld?.containers}
                edges={worldEdges}
                startLocationId={effectiveStartLocationId}
                knownSecretLinks={defaultRoutine.known_secret_links}
                bypassBlockedLinks={defaultRoutine.bypass_blocked_links}
                onPickLocation={
                  readOnly
                    ? undefined
                    : (initialLocId, onSelect) =>
                        setPickerState({ initialLocId, onSelect })
                }
                onChangeEntries={(nextEntries) =>
                  commitRoutine(
                    nextEntries.length > 0
                      ? { ...defaultRoutine, routine_entries: nextEntries }
                      : null
                  )
                }
                onChangeSpeed={(raw) => setSpeedDraft(raw)}
              />

              <TravelSettingsPanel
                speedInput={activeSpeedDisplay}
                onChangeSpeed={(raw) => {
                  setSpeedDraft(raw);
                  const num = Number(raw);
                  if (Number.isFinite(num) && num > 0) {
                    commitRoutine({
                      ...defaultRoutine,
                      unit_speed_modifier: clampSpeed(raw),
                    });
                  }
                }}
                onBlurSpeed={() => {
                  const eff = clampSpeed(speedDraft);
                  setSpeedDraft(String(eff));
                  commitRoutine({
                    ...defaultRoutine,
                    unit_speed_modifier: eff,
                  });
                }}
                edges={worldEdges}
                locations={worldLocations}
                unlockLore={true}
                knownSecretLinks={defaultRoutine.known_secret_links}
                bypassBlockedLinks={defaultRoutine.bypass_blocked_links}
                onToggleSecretLink={(edge: LocationEdge) =>
                  commitRoutine({
                    ...defaultRoutine,
                    known_secret_links: toggleMovementLinkOverride(
                      defaultRoutine.known_secret_links,
                      edge
                    ),
                  })
                }
                onToggleBlockedLink={(edge: LocationEdge) =>
                  commitRoutine({
                    ...defaultRoutine,
                    bypass_blocked_links: toggleMovementLinkOverride(
                      defaultRoutine.bypass_blocked_links,
                      edge
                    ),
                  })
                }
                isLocked={Boolean(readOnly)}
              />
            </>
          )}
        </div>
      )}
      {expanded && !readOnly && linkedWorld && (
        <MapLocationPickerModal
          isOpen={Boolean(pickerState)}
          pickerMode="single"
          title="Pick Routine Stop Location"
          confirmLabel="Use Location"
          originLocationId={effectiveStartLocationId ?? null}
          initialSelectedLocationIds={
            pickerState?.initialLocId ? [pickerState.initialLocId] : []
          }
          unitSpeedModifier={defaultRoutine?.unit_speed_modifier ?? 1.0}
          locations={worldLocations}
          containers={linkedWorld.containers ?? []}
          edges={worldEdges}
          unlockLore={true}
          knownSecretLinks={defaultRoutine?.known_secret_links ?? []}
          bypassBlockedLinks={defaultRoutine?.bypass_blocked_links ?? []}
          onConfirmSingle={(locId) => {
            pickerState?.onSelect(locId);
            setPickerState(null);
          }}
          onCancel={() => setPickerState(null)}
        />
      )}
    </div>
  );
};
