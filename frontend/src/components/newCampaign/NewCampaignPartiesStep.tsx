import React, { useMemo, useState } from "react";
import { Clock, Loader2, MapPin, Plus, Sparkles, Trash2 } from "lucide-react";
import type {
  CharacterRecord,
  LocationEdge,
  LocationNode,
  MovementPlanSuggestPayload,
  RoutineEntry,
  WorldRecord,
} from "../../types";
import { isWorldClockParseable } from "../../utils/movementHelpers";
import {
  buildStep3ScheduleCopySources,
  copyRoutineFromSource,
  getEligibleRoutineSources,
} from "../../utils/scheduleImportHelpers";
import type {
  DraftStartingNpcParty,
  DraftStartingRoutine,
} from "../newCampaignHelpers";
import { RoutineStopsEditor } from "../party/RoutineStopsEditor";
import { ScheduleImportPopover } from "../party/ScheduleImportPopover";
import { NewCampaignNpcPartyBuilder } from "./NewCampaignNpcPartyBuilder";
import { NewCampaignSoloRow } from "./NewCampaignSoloRow";
import { clampRoutineSpeed } from "./newCampaignInitializers";

export interface NewCampaignPartiesStepProps {
  selectedWorld?: WorldRecord;
  selectedCharacters: CharacterRecord[];
  soloCharacters: CharacterRecord[];
  startInPartyIds: string[];
  draftNpcParties: DraftStartingNpcParty[];
  charLocationMap: Record<string, string>;
  charRoutines: Record<string, DraftStartingRoutine>;
  charRoutineOverrides?: Record<string, DraftStartingRoutine | null>;
  routineSpeedDrafts: Record<string, string>;
  openRoutineKey: string | null;
  suggestingKey: string | null;
  suggestErrors: Record<string, string>;
  suggestRationales: Record<string, string>;
  showNpcBuilder: boolean;
  npcBuilderMemberIds: string[];
  npcBuilderLocationId: string;
  npcBuilderLeaderId: string;
  npcBuilderName: string;
  npcBuilderGoal: string;
  npcBuilderRoutine: DraftStartingRoutine | null;
  charById: Map<string, CharacterRecord>;
  locById: Map<string, LocationNode>;
  startingLoc?: LocationNode;
  startLocId: string;
  charStartingLocs: LocationNode[];
  availableSpawnLocations: LocationNode[];
  nonSecretReachableLocations?: LocationNode[];
  nonSecretReachableIds?: ReadonlySet<string>;
  canConfigureStartingRoutines: boolean;
  isSubmitting: boolean;
  onTogglePlayerPartyMember: (charId: string, checked: boolean) => void;
  onOpenNpcBuilder: () => void;
  onCancelNpcBuilder: () => void;
  onToggleBuilderMember: (charId: string) => void;
  onChangeBuilderLocationId: (id: string) => void;
  onChangeBuilderLeaderId: (id: string) => void;
  onChangeBuilderName: (name: string) => void;
  onChangeBuilderGoal: (goal: string) => void;
  onSetBuilderRoutine: (routine: DraftStartingRoutine | null) => void;
  onSaveNpcParty: () => void;
  onRemoveNpcParty: (partyId: string) => void;
  onSetDraftNpcParties: React.Dispatch<
    React.SetStateAction<DraftStartingNpcParty[]>
  >;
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
  onClearSuggestUiKey: (key: string) => void;
  onRunRoutineSuggest: (
    targetKey: string,
    payload: MovementPlanSuggestPayload,
    apply: (routine: DraftStartingRoutine, speedStr: string) => void
  ) => void;
}

export const NewCampaignPartiesStep: React.FC<NewCampaignPartiesStepProps> = ({
  selectedWorld,
  selectedCharacters,
  soloCharacters,
  startInPartyIds,
  draftNpcParties,
  charLocationMap,
  charRoutines,
  charRoutineOverrides = {},
  routineSpeedDrafts,
  openRoutineKey,
  suggestingKey,
  suggestErrors,
  suggestRationales,
  showNpcBuilder,
  npcBuilderMemberIds,
  npcBuilderLocationId,
  npcBuilderLeaderId,
  npcBuilderName,
  npcBuilderGoal,
  npcBuilderRoutine,
  charById,
  locById,
  startingLoc,
  startLocId,
  charStartingLocs,
  availableSpawnLocations,
  nonSecretReachableLocations,
  nonSecretReachableIds,
  canConfigureStartingRoutines,
  isSubmitting,
  onTogglePlayerPartyMember,
  onOpenNpcBuilder,
  onCancelNpcBuilder,
  onToggleBuilderMember,
  onChangeBuilderLocationId,
  onChangeBuilderLeaderId,
  onChangeBuilderName,
  onChangeBuilderGoal,
  onSetBuilderRoutine,
  onSaveNpcParty,
  onRemoveNpcParty,
  onSetDraftNpcParties,
  onSetCharLocationMap,
  onSetCharRoutines,
  onSetRoutineSpeedDrafts,
  onSetOpenRoutineKey,
  onClearSuggestUiKey,
  onRunRoutineSuggest,
}) => {
  const edges: LocationEdge[] = selectedWorld?.edges ?? [];
  const [activeImportKey, setActiveImportKey] = useState<string | null>(null);

  const routineLocations = nonSecretReachableLocations ?? availableSpawnLocations;
  const routineLocationIds = useMemo(
    () =>
      nonSecretReachableIds ??
      new Set(routineLocations.map((l) => l.id)),
    [nonSecretReachableIds, routineLocations]
  );

  const step3CopySources = useMemo(
    () =>
      buildStep3ScheduleCopySources({
        soloCharacters,
        charRoutines,
        draftNpcParties,
      }),
    [soloCharacters, charRoutines, draftNpcParties]
  );

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Section A: Your Party */}
      <section className="party-modal-section" aria-label="Your Party">
        <div className="party-modal-section-header">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="party-pill party-pill--player">Your Party</span>
            <span style={{ fontSize: "0.74rem", color: "var(--text-secondary)" }}>
              Starts with you at {startingLoc?.name ?? "Starting Location"}
            </span>
          </div>
        </div>
        <div className="party-card">
          {selectedCharacters.filter(
            (c) => !draftNpcParties.some((p) => p.member_ids.includes(c.id))
          ).length === 0 ? (
            <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
              {selectedCharacters.length === 0
                ? "No main library characters selected — bundled world characters will start at their authored defaults."
                : "All selected characters are assigned to NPC parties."}
            </div>
          ) : (
            <div className="party-checkbox-row">
              {selectedCharacters
                .filter(
                  (c) => !draftNpcParties.some((p) => p.member_ids.includes(c.id))
                )
                .map((c) => {
                  const inPlayerParty = startInPartyIds.includes(c.id);
                  return (
                    <label key={c.id} className="party-checkbox-chip">
                      <input
                        type="checkbox"
                        checked={inPlayerParty}
                        onChange={(e) =>
                          onTogglePlayerPartyMember(c.id, e.target.checked)
                        }
                      />
                      <span>{c.name}</span>
                    </label>
                  );
                })}
            </div>
          )}
        </div>
      </section>

      {/* Section B: NPC Parties */}
      <section className="party-modal-section" aria-label="Starting NPC Parties">
        <div className="party-modal-section-header">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="party-pill party-pill--npc">NPC Parties</span>
            <span style={{ fontSize: "0.74rem", color: "var(--text-secondary)" }}>
              Group 2+ companions together with a leader &amp; goal
            </span>
          </div>
          {!showNpcBuilder && soloCharacters.length >= 2 && (
            <button type="button" className="btn btn-sm" onClick={onOpenNpcBuilder}>
              <Plus size={12} /> Create NPC Party
            </button>
          )}
        </div>

        {showNpcBuilder && (
          <NewCampaignNpcPartyBuilder
            npcPartyCandidateChars={soloCharacters}
            npcBuilderMemberIds={npcBuilderMemberIds}
            npcBuilderLocationId={npcBuilderLocationId}
            npcBuilderLeaderId={npcBuilderLeaderId}
            npcBuilderName={npcBuilderName}
            npcBuilderGoal={npcBuilderGoal}
            npcBuilderRoutine={npcBuilderRoutine}
            charById={charById}
            startingLoc={startingLoc}
            startLocId={startLocId}
            charStartingLocs={charStartingLocs}
            availableSpawnLocations={availableSpawnLocations}
            nonSecretReachableLocations={routineLocations}
            containers={selectedWorld?.containers}
            edges={edges}
            canConfigureStartingRoutines={canConfigureStartingRoutines}
            isSubmitting={isSubmitting}
            suggestingKey={suggestingKey}
            suggestError={suggestErrors.builder}
            suggestRationale={suggestRationales.builder}
            speedDraft={routineSpeedDrafts.builder}
            copySources={step3CopySources}
            allowedLocationIds={routineLocationIds}
            onCancel={onCancelNpcBuilder}
            onToggleMember={onToggleBuilderMember}
            onChangeLocationId={onChangeBuilderLocationId}
            onChangeLeaderId={onChangeBuilderLeaderId}
            onChangeName={onChangeBuilderName}
            onChangeGoal={onChangeBuilderGoal}
            onSetRoutine={onSetBuilderRoutine}
            onSetSpeedDraft={(raw) =>
              onSetRoutineSpeedDrafts((prev) => ({ ...prev, builder: raw }))
            }
            onClearSuggestUi={() => onClearSuggestUiKey("builder")}
            onSuggestRoutine={(payload, apply) =>
              void onRunRoutineSuggest("builder", payload, apply)
            }
            onSaveParty={onSaveNpcParty}
          />
        )}

        {draftNpcParties.length === 0 && !showNpcBuilder ? (
          <div className="party-card">
            <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
              {soloCharacters.length < 2
                ? "Need at least 2 unassigned characters to form a starting NPC party."
                : "No starting NPC parties configured."}
            </div>
          </div>
        ) : (
          draftNpcParties.map((party) => {
            const pLoc = locById.get(party.location_id || startLocId) ?? startingLoc;
            const leaderName =
              charById.get(party.leader_id)?.name ??
              charById.get(party.member_ids[0])?.name ??
              "Leader";
            const pKey = `party:${party.id}`;
            const isOpen = openRoutineKey === pKey;
            const stopCount = party.routine?.routine_entries.length ?? 0;
            const partyImportSources =
              canConfigureStartingRoutines && stopCount === 0
                ? getEligibleRoutineSources({
                    sources: step3CopySources,
                    excludeUnitKind: "party",
                    excludeUnitId: party.id,
                    allowedLocationIds: routineLocationIds,
                  })
                : [];

            return (
              <div
                key={party.id}
                className={`party-card${activeImportKey === pKey ? " has-active-popover" : ""}`}
              >
                <div className="party-card-top">
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      flexWrap: "wrap",
                    }}
                  >
                    <strong style={{ fontSize: "0.82rem" }}>
                      {party.name ||
                        party.member_ids
                          .map((mid) => charById.get(mid)?.name ?? mid)
                          .join(" & ")}
                    </strong>
                    <span className="party-pill party-pill--subtle">
                      <MapPin size={10} /> {pLoc?.name ?? "Starting Location"}
                    </span>
                    <span className="party-pill party-pill--npc">
                      Leader: {leaderName}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm party-btn-danger-outline"
                    onClick={() => onRemoveNpcParty(party.id)}
                    title="Remove starting NPC party"
                  >
                    <Trash2 size={12} /> Remove
                  </button>
                </div>
                <div style={{ fontSize: "0.74rem", color: "var(--text-secondary)" }}>
                  Members:{" "}
                  {party.member_ids
                    .map((mid) => charById.get(mid)?.name ?? mid)
                    .join(", ")}
                </div>
                {party.shared_goal && (
                  <div style={{ fontSize: "0.73rem", color: "var(--accent-emerald)" }}>
                    Objective: {party.shared_goal}
                  </div>
                )}
                {canConfigureStartingRoutines && (
                  <div
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: 6,
                      marginTop: 4,
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 8,
                        flexWrap: "wrap",
                      }}
                    >
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => onSetOpenRoutineKey(isOpen ? null : pKey)}
                      >
                        <Clock size={11} />
                        {stopCount > 0 ? `Routine (${stopCount} stops)` : "Add Routine"}
                      </button>
                      {stopCount === 0 && partyImportSources.length > 0 && (
                        <ScheduleImportPopover
                          category="routine"
                          disabled={isSubmitting}
                          routineSources={partyImportSources}
                          onOpenChange={(open) =>
                            setActiveImportKey((curr) =>
                              open ? pKey : curr === pKey ? null : curr
                            )
                          }
                          onSelectRoutine={(src) => {
                            const res = copyRoutineFromSource(src);
                            if (res.entries.length === 0) return;
                            const speedNum = clampRoutineSpeed(
                              routineSpeedDrafts[pKey] ??
                                String(party.routine?.unit_speed_modifier ?? 1.0)
                            );
                            onSetDraftNpcParties((prev) =>
                              prev.map((p) =>
                                p.id === party.id
                                  ? {
                                      ...p,
                                      routine: {
                                        routine_entries: res.entries,
                                        unit_speed_modifier: speedNum,
                                      },
                                    }
                                  : p
                              )
                            );
                            onClearSuggestUiKey(pKey);
                            onSetOpenRoutineKey(pKey);
                          }}
                        />
                      )}
                      <button
                        type="button"
                        className="btn btn-sm movement-suggest-wand-btn"
                        disabled={isSubmitting || Boolean(suggestingKey)}
                        onClick={() =>
                          void onRunRoutineSuggest(
                            pKey,
                            {
                              unit_kind: "party",
                              unit_name: party.name || null,
                              member_ids: party.member_ids,
                              start_location_id: party.location_id || startLocId,
                              shared_goal: party.shared_goal || null,
                              preferred_mode: "routine",
                            },
                            (routine, speedStr) => {
                              onSetDraftNpcParties((prev) =>
                                prev.map((p) =>
                                  p.id === party.id ? { ...p, routine } : p
                                )
                              );
                              onSetRoutineSpeedDrafts((prev) => ({
                                ...prev,
                                [pKey]: speedStr,
                              }));
                              onSetOpenRoutineKey(pKey);
                            }
                          )
                        }
                        title={`Suggest daily routine for ${party.name || "NPC Party"}`}
                      >
                        {suggestingKey === pKey ? (
                          <Loader2 size={11} className="spinning" />
                        ) : (
                          <Sparkles size={11} />
                        )}
                        <span>
                          {suggestingKey === pKey ? "Suggesting…" : "Suggest Routine"}
                        </span>
                      </button>
                    </div>
                    {suggestErrors[pKey] && (
                      <div
                        role="alert"
                        style={{ color: "var(--accent-rose)", fontSize: "0.72rem" }}
                      >
                        {suggestErrors[pKey]}
                      </div>
                    )}
                    {suggestRationales[pKey] && (
                      <div className="movement-suggest-rationale">
                        {suggestRationales[pKey]}
                      </div>
                    )}
                    {isOpen && (
                      <RoutineStopsEditor
                        unitLabel={party.name || "NPC Party"}
                        entries={party.routine?.routine_entries ?? []}
                        speedInput={
                          routineSpeedDrafts[pKey] ??
                          String(party.routine?.unit_speed_modifier ?? 1.0)
                        }
                        onChangeEntries={(next: RoutineEntry[]) => {
                          if (next.length === 0) onClearSuggestUiKey(pKey);
                          onSetDraftNpcParties((prev) =>
                            prev.map((p) =>
                              p.id === party.id
                                ? {
                                    ...p,
                                    routine:
                                      next.length === 0
                                        ? null
                                        : {
                                            routine_entries: next,
                                            unit_speed_modifier: clampRoutineSpeed(
                                              routineSpeedDrafts[pKey] ??
                                                String(
                                                  p.routine?.unit_speed_modifier ?? 1.0
                                                )
                                            ),
                                          },
                                  }
                                : p
                            )
                          );
                        }}
                        onChangeSpeed={(raw) => {
                          onSetRoutineSpeedDrafts((prev) => ({ ...prev, [pKey]: raw }));
                          const parsed = Number(raw);
                          if (Number.isFinite(parsed) && parsed > 0) {
                            const eff = Math.max(0.25, Math.min(10, parsed));
                            onSetDraftNpcParties((prev) =>
                              prev.map((p) =>
                                p.id === party.id && p.routine
                                  ? {
                                      ...p,
                                      routine: {
                                        ...p.routine,
                                        unit_speed_modifier: eff,
                                      },
                                    }
                                  : p
                              )
                            );
                          }
                        }}
                        onBlurSpeed={() => {
                          const eff = clampRoutineSpeed(
                            routineSpeedDrafts[pKey] ??
                              String(party.routine?.unit_speed_modifier ?? 1.0)
                          );
                          onSetRoutineSpeedDrafts((prev) => ({
                            ...prev,
                            [pKey]: String(eff),
                          }));
                          onSetDraftNpcParties((prev) =>
                            prev.map((p) =>
                              p.id === party.id && p.routine
                                ? {
                                    ...p,
                                    routine: {
                                      ...p.routine,
                                      unit_speed_modifier: eff,
                                    },
                                  }
                                : p
                            )
                          );
                        }}
                        locations={routineLocations}
                        containers={selectedWorld?.containers}
                        edges={edges}
                        startLocationId={party.location_id || startLocId}
                        allowEmpty={true}
                      />
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}
      </section>

      {/* Section C: Solo Characters */}
      <section className="party-modal-section" aria-label="Solo Characters">
        <div className="party-modal-section-header">
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="party-pill">Solo Characters</span>
            <span style={{ fontSize: "0.74rem", color: "var(--text-secondary)" }}>
              {charStartingLocs.length > 0
                ? "Choose where each solo character starts"
                : `All solo characters start at ${startingLoc?.name ?? "Starting Location"}`}
            </span>
          </div>
        </div>
        {!canConfigureStartingRoutines && (
          <div className="movement-clock-lock-note">
            {!isWorldClockParseable(selectedWorld?.global_rules?.starting_timestamp)
              ? "Daily clock routines are disabled on custom-calendar worlds."
              : "Daily routines during campaign setup require at least 2 reachable locations on this world."}
          </div>
        )}
        <div className="party-card">
          {soloCharacters.length === 0 ? (
            <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
              All selected characters are assigned to starting parties above.
            </div>
          ) : (
            <div className="party-member-list">
              {soloCharacters.map((ch) => {
                const sKey = `solo:${ch.id}`;
                return (
                  <NewCampaignSoloRow
                    key={ch.id}
                    character={ch}
                    selectedWorld={selectedWorld}
                    edges={edges}
                    charLocationMap={charLocationMap}
                    soloRoutine={charRoutines[ch.id]}
                    routineOverride={charRoutineOverrides[ch.id]}
                    speedDraft={routineSpeedDrafts[sKey]}
                    isRoutineOpen={openRoutineKey === sKey}
                    isImportActive={activeImportKey === sKey}
                    suggestingKey={suggestingKey}
                    suggestError={suggestErrors[sKey]}
                    suggestRationale={suggestRationales[sKey]}
                    startLocId={startLocId}
                    startingLoc={startingLoc}
                    charStartingLocs={charStartingLocs}
                    availableSpawnLocations={availableSpawnLocations}
                    nonSecretReachableLocations={routineLocations}
                    nonSecretReachableIds={routineLocationIds}
                    canConfigureStartingRoutines={canConfigureStartingRoutines}
                    isSubmitting={isSubmitting}
                    step3CopySources={step3CopySources}
                    onSetCharLocationMap={onSetCharLocationMap}
                    onSetCharRoutines={onSetCharRoutines}
                    onSetRoutineSpeedDrafts={onSetRoutineSpeedDrafts}
                    onSetOpenRoutineKey={onSetOpenRoutineKey}
                    onSetActiveImportKey={setActiveImportKey}
                    onClearSuggestUiKey={onClearSuggestUiKey}
                    onRunRoutineSuggest={onRunRoutineSuggest}
                  />
                );
              })}
            </div>
          )}
        </div>
      </section>
    </div>
  );
};
