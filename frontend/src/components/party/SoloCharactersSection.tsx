import React from "react";
import { ArrowRight, CalendarClock, ChevronDown, ChevronRight, Route } from "lucide-react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  LocationEdge,
  LocationNode,
  MovementPlanSuggestPayload,
  MovementPlanSuggestResponse,
  MovementPlanUpdatePayload,
} from "../../types";
import { MovementPlanEditor } from "./MovementPlanEditor";
import { PartyPlanSummary } from "./PartyPlanSummary";

export interface SoloCharactersSectionProps {
  soloCharacters: CharacterRecord[];
  showSoloSection: boolean;
  setShowSoloSection: React.Dispatch<React.SetStateAction<boolean>>;
  characterStates: Record<string, CharacterStateSnapshot>;
  expandedRouteKey: string | null;
  setExpandedRouteKey: React.Dispatch<React.SetStateAction<string | null>>;
  setMoveTargets: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  setBusyAction: (next: boolean) => void;
  setLocalError: (next: string | null) => void;
  activeLocationId: string;
  locations: LocationNode[];
  edges: LocationEdge[];
  revealedEdgeIds: string[];
  visitedLocationIds: string[];
  unlockLore: boolean;
  worldTimestamp: string | null;
  locNameById: Record<string, string>;
  playerReachableIds: Set<string> | undefined;
  isLocked: boolean;
  getCharCurrentLoc: (id: string) => string;
  getMoveTarget: (id: string) => string;
  handleRelocateChar: (charId: string) => Promise<void>;
  onPatchCharacterMovementPlan?: (
    characterId: string,
    payload: MovementPlanUpdatePayload
  ) => void | Promise<void>;
  onSuggestMovementPlan?: (
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
  onOpenCharacterSchedule?: (characterId: string) => void;
}

export const SoloCharactersSection: React.FC<SoloCharactersSectionProps> = ({
  soloCharacters,
  showSoloSection,
  setShowSoloSection,
  characterStates,
  expandedRouteKey,
  setExpandedRouteKey,
  setMoveTargets,
  setBusyAction,
  setLocalError,
  activeLocationId,
  locations,
  edges,
  revealedEdgeIds,
  visitedLocationIds,
  unlockLore,
  worldTimestamp,
  locNameById,
  playerReachableIds,
  isLocked,
  getCharCurrentLoc,
  getMoveTarget,
  handleRelocateChar,
  onPatchCharacterMovementPlan,
  onSuggestMovementPlan,
  onOpenCharacterSchedule,
}) => {
  if (soloCharacters.length === 0) return null;

  return (
    <section className="party-modal-section" aria-label="Solo Characters">
      <button
        type="button"
        className="btn btn-secondary"
        style={{
          width: "100%",
          justifyContent: "space-between",
          fontSize: "0.8rem",
        }}
        onClick={() => setShowSoloSection((prev) => !prev)}
      >
        <span>Solo Characters ({soloCharacters.length})</span>
        {showSoloSection ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
      </button>
      {showSoloSection && (
        <div className="party-card" style={{ marginTop: 8 }}>
          <div className="party-member-list">
            {soloCharacters.map((ch) => {
              const curLoc = getCharCurrentLoc(ch.id);
              const targetLoc = getMoveTarget(ch.id);
              const soloPlan = characterStates[ch.id]?.movement_plan ?? null;
              const routeOpen = expandedRouteKey === `solo:${ch.id}`;
              return (
                <div key={ch.id} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <div className="party-member-row">
                    <span className="party-member-name">
                      {ch.name}{" "}
                      <span style={{ fontSize: "0.72rem", color: "var(--text-muted)" }}>
                        ({locNameById[curLoc] || curLoc})
                      </span>
                      {soloPlan && (
                        <PartyPlanSummary
                          plan={soloPlan}
                          currentLocationId={curLoc}
                          compact={true}
                          worldTimestamp={worldTimestamp}
                          edges={edges}
                          locNameById={locNameById}
                          playerReachableIds={playerReachableIds}
                        />
                      )}
                    </span>
                    <div className="party-member-actions">
                      {onOpenCharacterSchedule ? (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={isLocked}
                          onClick={() => onOpenCharacterSchedule(ch.id)}
                          style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                        >
                          <CalendarClock size={11} />
                          <span>Manage Schedule</span>
                          <ArrowRight size={11} />
                        </button>
                      ) : (
                        onPatchCharacterMovementPlan && (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={isLocked}
                            onClick={() =>
                              setExpandedRouteKey((prev) =>
                                prev === `solo:${ch.id}` ? null : `solo:${ch.id}`
                              )
                            }
                            style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                          >
                            <Route size={11} />
                            <span>{soloPlan ? "Edit Route" : "Set Route"}</span>
                          </button>
                        )
                      )}
                      <select
                        aria-label={`Relocate ${ch.name}`}
                        className="field-select party-relocate-select"
                        value={targetLoc}
                        disabled={isLocked}
                        onChange={(e) =>
                          setMoveTargets((prev) => ({
                            ...prev,
                            [ch.id]: e.target.value,
                          }))
                        }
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
                        disabled={isLocked || targetLoc === curLoc}
                        onClick={() => void handleRelocateChar(ch.id)}
                        style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                      >
                        Move
                      </button>
                    </div>
                  </div>
                  {routeOpen && onPatchCharacterMovementPlan && (
                    <MovementPlanEditor
                      unitKind="solo"
                      unitId={ch.id}
                      unitLabel={ch.name}
                      currentLocationId={curLoc}
                      playerLocationId={activeLocationId}
                      existingPlan={soloPlan}
                      locations={locations}
                      edges={edges}
                      revealedEdgeIds={revealedEdgeIds}
                      visitedLocationIds={visitedLocationIds}
                      unlockLore={unlockLore}
                      worldTimestamp={worldTimestamp}
                      isLocked={isLocked}
                      onSuggest={
                        onSuggestMovementPlan
                          ? (preferredMode) =>
                              onSuggestMovementPlan({
                                unit_kind: "character",
                                unit_id: ch.id,
                                unit_name: ch.name,
                                member_ids: [ch.id],
                                start_location_id: curLoc,
                                preferred_mode: preferredMode,
                              })
                          : undefined
                      }
                      onCancel={() => setExpandedRouteKey(null)}
                      onSave={async (payload) => {
                        const expectedKey = `solo:${ch.id}`;
                        setBusyAction(true);
                        setLocalError(null);
                        try {
                          await onPatchCharacterMovementPlan(ch.id, payload);
                          setExpandedRouteKey((curr) =>
                            curr === expectedKey ? null : curr
                          );
                        } catch (err) {
                          setLocalError(err instanceof Error ? err.message : String(err));
                        } finally {
                          setBusyAction(false);
                        }
                      }}
                    />
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
};
