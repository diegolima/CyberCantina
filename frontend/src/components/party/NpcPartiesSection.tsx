import React from "react";
import { Crown, Loader2, MapPin, Plus, Route, Sparkles, Trash2, X } from "lucide-react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  LocationContainer,
  LocationEdge,
  LocationNode,
  MovementPlanSuggestPayload,
  MovementPlanSuggestResponse,
  MovementPlanUpdatePayload,
  PartyRecord,
  RoutineEntry,
  ScheduleCopySource,
} from "../../types";
import { ScheduleEditor } from "./ScheduleEditor";
import { RoutineStopsEditor } from "./RoutineStopsEditor";
import { PartyPlanSummary } from "./PartyPlanSummary";

export interface NpcPartiesSectionProps {
  npcParties: PartyRecord[];
  showCreateNpcForm: boolean;
  setShowCreateNpcForm: React.Dispatch<React.SetStateAction<boolean>>;
  eligibleNpcLocations: [string, CharacterRecord[]][];
  npcBuilderLocId: string;
  setNpcBuilderLocId: (next: string) => void;
  npcBuilderMembers: string[];
  setNpcBuilderMembers: React.Dispatch<React.SetStateAction<string[]>>;
  npcBuilderName: string;
  setNpcBuilderName: (next: string) => void;
  npcBuilderGoal: string;
  setNpcBuilderGoal: (next: string) => void;
  npcBuilderInheritRoute: boolean;
  setNpcBuilderInheritRoute: (next: boolean) => void;
  npcBuilderMovementPlan: MovementPlanUpdatePayload | null;
  setNpcBuilderMovementPlan: React.Dispatch<
    React.SetStateAction<MovementPlanUpdatePayload | null>
  >;
  npcBuilderSuggesting: boolean;
  npcBuilderSuggestError: string | null;
  npcBuilderSuggestRationale: string | null;
  npcBuilderSuggestSpeed: string;
  setNpcBuilderSuggestSpeed: (next: string) => void;
  npcBuilderAllowedLocations: LocationNode[];
  builderCandidates: CharacterRecord[];
  clearBuilderDraft: () => void;
  handleSuggestBuilderPlan: () => Promise<void>;
  handleCreateNpcGroupSubmit: (e: React.FormEvent) => Promise<void>;
  expandedRouteKey: string | null;
  setExpandedRouteKey: React.Dispatch<React.SetStateAction<string | null>>;
  confirmDisbandId: string | null;
  setConfirmDisbandId: (next: string | null) => void;
  setBusyAction: (next: boolean) => void;
  setLocalError: (next: string | null) => void;
  activeLocationId: string;
  containers?: LocationContainer[];
  locations: LocationNode[];
  edges: LocationEdge[];
  revealedEdgeIds: string[];
  visitedLocationIds: string[];
  unlockLore: boolean;
  worldTimestamp: string | null;
  locNameById: Record<string, string>;
  playerReachableIds: Set<string> | undefined;
  isLocked: boolean;
  getCharName: (id: string) => string;
  getCharCurrentLoc: (id: string) => string;
  onOpenRelocateCharacter: (charId: string, partyName: string | null) => void;
  onOpenMoveNpcParty?: (party: PartyRecord) => void;
  onPickBuilderLocation?: (
    initialLocId: string,
    onSelect: (locId: string) => void
  ) => void;
  handleDisbandNpcGroup: (partyId: string) => Promise<void>;
  copySources?: ScheduleCopySource[];
  participants?: readonly CharacterRecord[];
  allParties?: readonly PartyRecord[];
  personaName?: string | null;
  onPatchPartyMovementPlan?: (
    partyId: string,
    payload: MovementPlanUpdatePayload
  ) => void | Promise<void>;
  onSuggestMovementPlan?: (
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
  characterStates?: Record<string, CharacterStateSnapshot>;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
}

export const NpcPartiesSection: React.FC<NpcPartiesSectionProps> = ({
  npcParties,
  showCreateNpcForm,
  setShowCreateNpcForm,
  eligibleNpcLocations,
  npcBuilderLocId,
  setNpcBuilderLocId,
  npcBuilderMembers,
  setNpcBuilderMembers,
  npcBuilderName,
  setNpcBuilderName,
  npcBuilderGoal,
  setNpcBuilderGoal,
  npcBuilderInheritRoute,
  setNpcBuilderInheritRoute,
  npcBuilderMovementPlan,
  setNpcBuilderMovementPlan,
  npcBuilderSuggesting,
  npcBuilderSuggestError,
  npcBuilderSuggestRationale,
  npcBuilderSuggestSpeed,
  setNpcBuilderSuggestSpeed,
  npcBuilderAllowedLocations,
  builderCandidates,
  clearBuilderDraft,
  handleSuggestBuilderPlan,
  handleCreateNpcGroupSubmit,
  expandedRouteKey,
  setExpandedRouteKey,
  confirmDisbandId,
  setConfirmDisbandId,
  setBusyAction,
  setLocalError,
  activeLocationId,
  containers = [],
  locations,
  edges,
  revealedEdgeIds,
  visitedLocationIds,
  unlockLore,
  worldTimestamp,
  locNameById,
  playerReachableIds,
  isLocked,
  getCharName,
  getCharCurrentLoc,
  onOpenRelocateCharacter,
  onOpenMoveNpcParty,
  onPickBuilderLocation,
  handleDisbandNpcGroup,
  copySources,
  participants,
  allParties,
  personaName,
  onPatchPartyMovementPlan,
  onSuggestMovementPlan,
  characterStates = {},
  edgeBlockOverrides = null,
}) => (
  <section className="party-modal-section" aria-label="NPC Parties">
    <div className="party-modal-section-header">
      <h3 style={{ margin: 0, fontSize: "0.92rem" }}>
        NPC Parties ({npcParties.length})
      </h3>
      <button
        type="button"
        className="btn btn-secondary"
        disabled={isLocked}
        onClick={() => {
          setShowCreateNpcForm((prev) => {
            const next = !prev;
            if (!next) {
              setNpcBuilderName("");
              setNpcBuilderGoal("");
              setNpcBuilderInheritRoute(false);
              setNpcBuilderMembers([]);
              clearBuilderDraft();
            }
            return next;
          });
        }}
        style={{ fontSize: "0.74rem", padding: "4px 9px" }}
      >
        <Plus size={12} />
        <span>{showCreateNpcForm ? "Close Builder" : "Create NPC Party"}</span>
      </button>
    </div>

    {showCreateNpcForm && (
      <form className="party-card" onSubmit={handleCreateNpcGroupSubmit}>
        {eligibleNpcLocations.length === 0 ? (
          <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
            At least 2 co-located non-party characters are needed to form an NPC party. Use Solo Characters below or Character Details to move characters together first.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <label
                htmlFor="npc-party-loc-select"
                style={{
                  fontSize: "0.76rem",
                  color: "var(--text-secondary)",
                  whiteSpace: "nowrap",
                }}
              >
                Room:
              </label>
              <select
                id="npc-party-loc-select"
                className="field-select"
                value={npcBuilderLocId}
                disabled={isLocked}
                onChange={(e) => {
                  setNpcBuilderLocId(e.target.value);
                  setNpcBuilderMembers([]);
                  setNpcBuilderInheritRoute(false);
                  clearBuilderDraft();
                }}
                style={{ width: "auto", flex: 1, fontSize: "0.78rem", padding: "5px 8px" }}
              >
                {eligibleNpcLocations.map(([lid, chars]) => (
                  <option key={lid} value={lid}>
                    {locNameById[lid] || lid} ({chars.length} free)
                  </option>
                ))}
              </select>
            </div>

            <div className="party-checkbox-row">
              {builderCandidates.map((ch) => {
                const checked = npcBuilderMembers.includes(ch.id);
                return (
                  <label key={ch.id} className="party-checkbox-chip">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={isLocked}
                      onChange={() =>
                        setNpcBuilderMembers((prev) =>
                          prev.includes(ch.id)
                            ? prev.filter((id) => id !== ch.id)
                            : [...prev, ch.id]
                        )
                      }
                    />
                    <span>{ch.name}</span>
                  </label>
                );
              })}
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
              <input
                type="text"
                className="field-input"
                placeholder="Optional party name..."
                value={npcBuilderName}
                disabled={isLocked}
                onChange={(e) => setNpcBuilderName(e.target.value)}
                style={{ fontSize: "0.76rem", padding: "6px 9px" }}
              />
              <input
                type="text"
                className="field-input"
                placeholder="Optional shared goal..."
                value={npcBuilderGoal}
                disabled={isLocked}
                onChange={(e) => setNpcBuilderGoal(e.target.value)}
                style={{ fontSize: "0.76rem", padding: "6px 9px" }}
              />
            </div>

            {onSuggestMovementPlan && (
              <div className="party-builder-suggest-row">
                <button
                  type="button"
                  className="btn movement-suggest-wand-btn"
                  disabled={isLocked || npcBuilderMembers.length < 2}
                  onClick={() => void handleSuggestBuilderPlan()}
                  title="Generate a draft Route or Daily Routine for this new NPC party"
                >
                  {npcBuilderSuggesting ? (
                    <Loader2 size={12} className="spinning" />
                  ) : (
                    <Sparkles size={12} />
                  )}
                  <span>
                    {npcBuilderSuggesting ? "Suggesting…" : "Suggest Route/Routine"}
                  </span>
                </button>
                {npcBuilderMovementPlan && (
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={isLocked}
                    onClick={clearBuilderDraft}
                    style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                  >
                    Clear Draft
                  </button>
                )}
              </div>
            )}

            {npcBuilderSuggestError && (
              <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.73rem" }}>
                {npcBuilderSuggestError}
              </div>
            )}

            {npcBuilderSuggestRationale && (
              <div className="movement-suggest-rationale">
                {npcBuilderSuggestRationale}
              </div>
            )}

            {npcBuilderMovementPlan && (
              <div className="party-builder-draft-box">
                {npcBuilderMovementPlan.mode === "routine" ? (
                  <RoutineStopsEditor
                    unitLabel={npcBuilderName.trim() || "New NPC Party"}
                    entries={npcBuilderMovementPlan.routine_entries ?? []}
                    speedInput={npcBuilderSuggestSpeed}
                    onChangeEntries={(next: RoutineEntry[]) => {
                      if (next.length === 0) {
                        clearBuilderDraft();
                        return;
                      }
                      setNpcBuilderMovementPlan((prev) =>
                        prev
                          ? {
                              ...prev,
                              routine_entries: next,
                            }
                          : prev
                      );
                    }}
                    onChangeSpeed={(raw) => {
                      setNpcBuilderSuggestSpeed(raw);
                      const parsed = Number(raw);
                      if (Number.isFinite(parsed) && parsed > 0) {
                        setNpcBuilderMovementPlan((prev) =>
                          prev
                            ? {
                                ...prev,
                                unit_speed_modifier: Math.max(0.25, Math.min(10, parsed)),
                              }
                            : prev
                        );
                      }
                    }}
                    onBlurSpeed={() => {
                      const parsed = Number(npcBuilderSuggestSpeed);
                      const clamped =
                        Number.isFinite(parsed) && parsed > 0
                          ? Math.max(0.25, Math.min(10, parsed))
                          : 1.0;
                      setNpcBuilderSuggestSpeed(String(clamped));
                      setNpcBuilderMovementPlan((prev) =>
                        prev ? { ...prev, unit_speed_modifier: clamped } : prev
                      );
                    }}
                    locations={npcBuilderAllowedLocations}
                    edges={edges}
                    startLocationId={npcBuilderLocId || activeLocationId}
                    disabled={isLocked}
                    allowEmpty={true}
                    onPickLocation={onPickBuilderLocation}
                  />
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: "0.75rem", color: "var(--text-secondary)" }}>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                      <strong>Draft Waypoints:</strong>
                      {(npcBuilderMovementPlan.target_location_ids ?? []).map((id, idx) => (
                        <span
                          key={`${id}-${idx}`}
                          className="party-pill party-pill--subtle"
                          style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
                        >
                          <span>{idx + 1}. {locNameById[id] || id}</span>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={isLocked}
                            aria-label={`Remove draft waypoint ${idx + 1}`}
                            onClick={() => {
                              const nextTargets = (npcBuilderMovementPlan.target_location_ids ?? []).filter((_, i) => i !== idx);
                              if (nextTargets.length === 0) {
                                clearBuilderDraft();
                                return;
                              }
                              setNpcBuilderMovementPlan((prev) =>
                                prev
                                  ? {
                                      ...prev,
                                      target_location_ids: nextTargets,
                                      loop: Boolean(prev.loop && new Set(nextTargets).size >= 2),
                                    }
                                  : prev
                              );
                            }}
                            style={{ padding: "1px 4px", lineHeight: 1 }}
                          >
                            <X size={10} />
                          </button>
                        </span>
                      ))}
                    </div>
                    <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
                      <label className="movement-checkbox-label">
                        <input
                          type="checkbox"
                          checked={Boolean(npcBuilderMovementPlan.loop)}
                          disabled={isLocked || new Set(npcBuilderMovementPlan.target_location_ids ?? []).size < 2}
                          onChange={(e) =>
                            setNpcBuilderMovementPlan((prev) =>
                              prev ? { ...prev, loop: e.target.checked } : prev
                            )
                          }
                        />
                        <span>Loop</span>
                      </label>
                      <label style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <span>Dwell (m):</span>
                        <input
                          type="number"
                          min={0}
                          max={10080}
                          value={npcBuilderMovementPlan.dwell_minutes ?? 0}
                          disabled={isLocked}
                          onChange={(e) => {
                            const rawVal = Number(e.target.value);
                            const clamped = Number.isFinite(rawVal)
                              ? Math.max(0, Math.min(10080, Math.round(rawVal)))
                              : 0;
                            setNpcBuilderMovementPlan((prev) =>
                              prev ? { ...prev, dwell_minutes: clamped } : prev
                            );
                          }}
                          style={{ width: 64 }}
                        />
                      </label>
                    </div>
                  </div>
                )}
              </div>
            )}

            <label className="movement-checkbox-label" style={{ fontSize: "0.75rem" }}>
              <input
                type="checkbox"
                checked={!npcBuilderMovementPlan && npcBuilderInheritRoute}
                disabled={isLocked || Boolean(npcBuilderMovementPlan)}
                onChange={(e) => setNpcBuilderInheritRoute(e.target.checked)}
              />
              <span>
                Inherit elected leader's active solo route (if any)
                {npcBuilderMovementPlan ? " — cleared by drafted route" : ""}
              </span>
            </label>

            <div style={{ display: "flex", justifyContent: "flex-end" }}>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={isLocked || npcBuilderMembers.length < 2}
                style={{ fontSize: "0.76rem" }}
              >
                Create NPC Party (Random Leader)
              </button>
            </div>
          </div>
        )}
      </form>
    )}

    {npcParties.length === 0 && !showCreateNpcForm ? (
      <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
        No active NPC-only parties.
      </div>
    ) : (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {npcParties.map((party) => (
          <div key={party.id} className="party-card">
            <div className="party-card-top">
              <div>
                <div style={{ fontWeight: 600, fontSize: "0.86rem" }}>
                  {party.name || "NPC Party"}
                </div>
                {party.shared_goal && (
                  <div style={{ fontSize: "0.72rem", color: "var(--text-secondary)" }}>
                    Goal: {party.shared_goal}
                  </div>
                )}
                {party.movement_plan && (
                  <PartyPlanSummary
                    plan={party.movement_plan}
                    currentLocationId={party.location_id}
                    worldTimestamp={worldTimestamp}
                    edges={edges}
                    locNameById={locNameById}
                    playerReachableIds={playerReachableIds}
                  />
                )}
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                <span className="party-pill party-pill--subtle">
                  <MapPin size={11} />
                  {locNameById[party.location_id] || party.location_id}
                </span>
                <span className="party-pill party-pill--npc">
                  <Crown size={11} />
                  Leader: {getCharName(party.leader_id)}
                </span>
                {onOpenMoveNpcParty && (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={isLocked}
                    onClick={() => onOpenMoveNpcParty(party)}
                    title="Move this entire NPC party to another location on the map"
                  >
                    <MapPin size={11} />
                    <span>Move Party</span>
                  </button>
                )}
                {onPatchPartyMovementPlan && (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={isLocked}
                    onClick={() =>
                      setExpandedRouteKey((prev) =>
                        prev === `party:${party.id}` ? null : `party:${party.id}`
                      )
                    }
                  >
                    <Route size={11} />
                    <span>{party.movement_plan ? "Edit Schedule" : "Set Schedule"}</span>
                  </button>
                )}
              </div>
            </div>

            {expandedRouteKey === `party:${party.id}` && onPatchPartyMovementPlan && (() => {
              const unitKeyItems = (party.member_ids ?? []).flatMap((memberId) => {
                const st = characterStates[memberId];
                return st ? [...(st.equipped ?? []), ...(st.inventory ?? [])] : [];
              });
              return (
              <ScheduleEditor
                unitKind="party"
                unitId={party.id}
                unitLabel={party.name || "NPC Party"}
                currentLocationId={party.location_id}
                playerLocationId={activeLocationId}
                existingPlan={party.movement_plan}
                locations={locations}
                containers={containers}
                edges={edges}
                revealedEdgeIds={revealedEdgeIds}
                visitedLocationIds={visitedLocationIds}
                unlockLore={unlockLore}
                worldTimestamp={worldTimestamp}
                isLocked={isLocked}
                copySources={copySources}
                participants={participants}
                parties={allParties ?? npcParties}
                personaName={personaName}
                edgeBlockOverrides={edgeBlockOverrides}
                unitKeyItems={unitKeyItems}
                onSuggest={
                  onSuggestMovementPlan
                    ? (preferredMode, preferredLayer) =>
                        onSuggestMovementPlan({
                          unit_kind: "party",
                          unit_id: party.id,
                          unit_name: party.name,
                          member_ids: party.member_ids,
                          start_location_id: party.location_id,
                          shared_goal: party.shared_goal,
                          preferred_mode: preferredMode,
                          preferred_layer: preferredLayer,
                        })
                    : undefined
                }
                onCancel={() => setExpandedRouteKey(null)}
                onSave={async (payload) => {
                  const expectedKey = `party:${party.id}`;
                  setBusyAction(true);
                  setLocalError(null);
                  try {
                    await onPatchPartyMovementPlan(party.id, payload);
                    setExpandedRouteKey((curr) => (curr === expectedKey ? null : curr));
                  } catch (err) {
                    setLocalError(err instanceof Error ? err.message : String(err));
                  } finally {
                    setBusyAction(false);
                  }
                }}
              />
              );
            })()}

            <div className="party-member-list">
              {party.member_ids.map((mid) => {
                const curLoc = getCharCurrentLoc(mid);
                return (
                  <div key={mid} className="party-member-row">
                    <span className="party-member-name">
                      {getCharName(mid)}
                      {mid === party.leader_id && (
                        <span
                          style={{
                            fontSize: "0.68rem",
                            color: "var(--accent-amber)",
                            marginLeft: 6,
                          }}
                        >
                          Leader
                        </span>
                      )}{" "}
                      <span style={{ fontSize: "0.72rem", color: "var(--text-muted)", fontWeight: 400 }}>
                        ({locNameById[curLoc] || curLoc})
                      </span>
                    </span>
                    <div className="party-member-actions">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={isLocked}
                        onClick={() =>
                          onOpenRelocateCharacter(mid, party.name || "NPC Party")
                        }
                        title="Pick a new location on the map (removes character from party)"
                      >
                        <MapPin size={12} />
                        <span>Move…</span>
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="party-card-footer">
              <span style={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
                NPC-only groups disband immediately out-of-character.
              </span>
              {confirmDisbandId === party.id ? (
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    type="button"
                    className="btn party-btn-danger"
                    disabled={isLocked}
                    onClick={() => void handleDisbandNpcGroup(party.id)}
                    style={{ fontSize: "0.74rem" }}
                  >
                    Confirm Disband
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={isLocked}
                    onClick={() => setConfirmDisbandId(null)}
                    style={{ fontSize: "0.74rem" }}
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  className="btn party-btn-danger-outline"
                  disabled={isLocked}
                  onClick={() => setConfirmDisbandId(party.id)}
                  style={{ fontSize: "0.74rem" }}
                >
                  <Trash2 size={12} />
                  <span>Disband</span>
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    )}
  </section>
);
