import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Clock,
  Crown,
  Loader2,
  LogOut,
  MapPin,
  Plus,
  Route,
  Sparkles,
  Trash2,
  UserMinus,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import {
  USER_PARTY_MEMBER_ID,
  type CharacterRecord,
  type CharacterStateSnapshot,
  type CreateNpcPartyPayload,
  type LocationEdge,
  type LocationNode,
  type MechanicsTopicId,
  type MovementPlanSuggestPayload,
  type MovementPlanSuggestResponse,
  type MovementPlanUpdatePayload,
  type PartyActionSpec,
  type PartyRecord,
  type RoutineEntry,
} from "../../types";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import { useModalDialog } from "../../hooks/useModalDialog";
import {
  getCharacterParty,
  getNpcOnlyParties,
  getPlayerParty,
} from "../../utils/partyHelpers";
import {
  computeNonSecretReachableLocationIds,
  evaluateRoutinePlanDisplay,
  formatTransitStatusLabel,
  hasDuplicateRoutineTimes,
  hasInvalidRoutineTimes,
  isCharacterInTransit,
  isSecretRoutineLocationId,
  isWorldClockParseable,
  normalizeRoutineHhmm,
  sortRoutineEntries,
} from "../../utils/movementHelpers";
import { MovementPlanEditor } from "./MovementPlanEditor";
import { RoutineStopsEditor } from "./RoutineStopsEditor";

const EMPTY_EDGES: LocationEdge[] = [];
const EMPTY_IDS: string[] = [];

export interface PartyManagementModalProps {
  isOpen: boolean;
  onClose: () => void;
  campaignId?: string;
  parties: PartyRecord[];
  activeLocationId: string;
  locations: LocationNode[];
  edges?: LocationEdge[];
  revealedEdgeIds?: string[];
  visitedLocationIds?: string[];
  unlockLore?: boolean;
  presentCharacterIds: string[];
  characterRecords: Record<string, CharacterRecord>;
  characterStates: Record<string, CharacterStateSnapshot>;
  worldTimestamp?: string | null;
  personaName?: string | null;
  isMutatingLocked?: boolean;
  onSubmitPartyTurn: (action: PartyActionSpec) => void | Promise<void>;
  onOverrideCharacterLocation: (
    characterId: string,
    locationId: string
  ) => void | Promise<void>;
  onCreateNpcParty: (payload: CreateNpcPartyPayload) => void | Promise<void>;
  onDisbandNpcParty: (partyId: string) => void | Promise<void>;
  onPatchPartyMovementPlan?: (
    partyId: string,
    payload: MovementPlanUpdatePayload
  ) => void | Promise<void>;
  onPatchCharacterMovementPlan?: (
    characterId: string,
    payload: MovementPlanUpdatePayload
  ) => void | Promise<void>;
  onSuggestMovementPlan?: (
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
}

export const PartyManagementModal: React.FC<PartyManagementModalProps> = ({
  isOpen,
  onClose,
  campaignId: _campaignId,
  parties,
  activeLocationId,
  locations,
  edges = EMPTY_EDGES,
  revealedEdgeIds = EMPTY_IDS,
  visitedLocationIds = EMPTY_IDS,
  unlockLore = false,
  presentCharacterIds,
  characterRecords,
  characterStates,
  worldTimestamp = null,
  personaName,
  isMutatingLocked = false,
  onSubmitPartyTurn,
  onOverrideCharacterLocation,
  onCreateNpcParty,
  onDisbandNpcParty,
  onPatchPartyMovementPlan,
  onPatchCharacterMovementPlan,
  onSuggestMovementPlan,
  onOpenMechanicsHelp,
}) => {
  const [actionMessage, setActionMessage] = useState("");
  const [selectedInviteIds, setSelectedInviteIds] = useState<string[]>([]);
  const [confirmDisbandId, setConfirmDisbandId] = useState<string | null>(null);
  const [moveTargets, setMoveTargets] = useState<Record<string, string>>({});
  const [busyAction, setBusyAction] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  // NPC party builder state
  const [showCreateNpcForm, setShowCreateNpcForm] = useState(false);
  const [npcBuilderLocId, setNpcBuilderLocId] = useState("");
  const [npcBuilderMembers, setNpcBuilderMembers] = useState<string[]>([]);
  const [npcBuilderName, setNpcBuilderName] = useState("");
  const [npcBuilderGoal, setNpcBuilderGoal] = useState("");
  const [npcBuilderInheritRoute, setNpcBuilderInheritRoute] = useState(false);
  const [npcBuilderMovementPlan, setNpcBuilderMovementPlan] =
    useState<MovementPlanUpdatePayload | null>(null);
  const [npcBuilderSuggesting, setNpcBuilderSuggesting] = useState(false);
  const [npcBuilderSuggestError, setNpcBuilderSuggestError] = useState<string | null>(null);
  const [npcBuilderSuggestRationale, setNpcBuilderSuggestRationale] = useState<string | null>(null);
  const [npcBuilderSuggestSpeed, setNpcBuilderSuggestSpeed] = useState("1");
  const npcBuilderSuggestTokenRef = useRef(0);
  const [expandedRouteKey, setExpandedRouteKey] = useState<string | null>(null);
  const [showSoloSection, setShowSoloSection] = useState(false);

  const playerLabel = (personaName || "").trim() || "You";
  const playerParty = useMemo(() => getPlayerParty(parties), [parties]);
  const npcParties = useMemo(() => getNpcOnlyParties(parties), [parties]);

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const loc of locations) {
      map[loc.id] = loc.name;
    }
    return map;
  }, [locations]);

  const presentSet = useMemo(
    () => new Set(presentCharacterIds),
    [presentCharacterIds]
  );

  const playerPartyNpcIds = useMemo(
    () =>
      playerParty
        ? playerParty.member_ids.filter((id) => id !== USER_PARTY_MEMBER_ID)
        : [],
    [playerParty]
  );

  const playerReachableIds = useMemo(() => {
    if (unlockLore) return undefined;
    const startId =
      locations.find((l) => l.is_starting_location)?.id ?? locations[0]?.id ?? activeLocationId;
    return computeNonSecretReachableLocationIds(locations, edges, {
      startLocationId: startId,
      revealedEdgeIds,
      visitedLocationIds,
      currentLocationId: activeLocationId,
    });
  }, [unlockLore, locations, edges, revealedEdgeIds, visitedLocationIds, activeLocationId]);

  const renderPlanSummary = (
    plan: NonNullable<PartyRecord["movement_plan"]>,
    currentLocationId: string,
    compact = false
  ) => {
    const isRoutine = plan.mode === "routine" && (plan.routine_entries?.length ?? 0) > 0;
    const display = isRoutine
      ? evaluateRoutinePlanDisplay({
          plan,
          currentLocationId,
          worldTimestamp,
          edges,
          locNameById,
          allowedLocationIds: playerReachableIds,
        })
      : null;
    const statusText = display
      ? display.elsewhereLabel
      : formatTransitStatusLabel(
          plan,
          locNameById,
          playerReachableIds,
          worldTimestamp,
          currentLocationId,
          edges
        );
    return (
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          gap: 4,
          marginTop: 4,
          ...(compact ? { marginLeft: 0 } : {}),
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          <span className="movement-status-badge">
            {isRoutine ? <Clock size={10} /> : <Route size={10} />}
            <span>{statusText}</span>
          </span>
          {display?.herePill && (
            <span
              className={`schedule-pill ${
                display.herePill.tone === "overdue"
                  ? "schedule-pill--overdue"
                  : "schedule-pill--upcoming"
              }`}
              title={display.herePill.title}
            >
              {display.herePill.label}
            </span>
          )}
        </div>
        {isRoutine && (
          <div className="routine-stop-chips">
            {(plan.routine_entries ?? []).map((entry, idx) => {
              const hiddenStop =
                isSecretRoutineLocationId(entry.location_id) ||
                (playerReachableIds !== undefined && !playerReachableIds.has(entry.location_id));
              return (
                <span
                  key={`${entry.target_time}-${entry.location_id}-${idx}`}
                  className={`routine-stop-chip${idx === plan.target_index ? " routine-stop-chip--active" : ""}`}
                >
                  {entry.target_time}{" "}
                  {hiddenStop ? "Secret" : locNameById[entry.location_id] || entry.location_id}
                  {!hiddenStop && entry.label ? ` · ${entry.label}` : ""}
                </span>
              );
            })}
          </div>
        )}
      </div>
    );
  };

  const invitableCoLocatedNpcs = useMemo(() => {
    const memberSet = new Set(playerPartyNpcIds);
    return Object.values(characterRecords).filter(
      (c) =>
        presentSet.has(c.id) &&
        !memberSet.has(c.id) &&
        !isCharacterInTransit(c.id, parties, characterStates)
    );
  }, [characterRecords, presentSet, playerPartyNpcIds, parties, characterStates]);

  const freeNpcsByLocation = useMemo(() => {
    const grouped: Record<string, CharacterRecord[]> = {};
    for (const ch of Object.values(characterRecords)) {
      if (getCharacterParty(parties, ch.id)) continue;
      if (isCharacterInTransit(ch.id, parties, characterStates)) continue;
      const locId =
        characterStates[ch.id]?.current_location_id || activeLocationId;
      if (!grouped[locId]) grouped[locId] = [];
      grouped[locId].push(ch);
    }
    return grouped;
  }, [characterRecords, characterStates, parties, activeLocationId]);

  const eligibleNpcLocations = useMemo(
    () =>
      Object.entries(freeNpcsByLocation).filter(([, chars]) => chars.length >= 2),
    [freeNpcsByLocation]
  );

  const soloCharacters = useMemo(
    () =>
      Object.values(characterRecords).filter(
        (ch) => !getCharacterParty(parties, ch.id)
      ),
    [characterRecords, parties]
  );

  useEffect(() => {
    if (!isOpen) {
      npcBuilderSuggestTokenRef.current += 1;
      setExpandedRouteKey(null);
      setShowCreateNpcForm(false);
      setNpcBuilderName("");
      setNpcBuilderGoal("");
      setNpcBuilderInheritRoute(false);
      setNpcBuilderMembers([]);
      setNpcBuilderMovementPlan(null);
      setNpcBuilderSuggesting(false);
      setNpcBuilderSuggestError(null);
      setNpcBuilderSuggestRationale(null);
      setNpcBuilderSuggestSpeed("1");
      return;
    }
    setConfirmDisbandId(null);
    setLocalError(null);
    setSelectedInviteIds([]);
    if (eligibleNpcLocations.length > 0) {
      const currentValid = eligibleNpcLocations.some(
        ([lid]) => lid === npcBuilderLocId
      );
      if (!currentValid) {
        npcBuilderSuggestTokenRef.current += 1;
        setNpcBuilderLocId(eligibleNpcLocations[0][0]);
        setNpcBuilderMembers([]);
        setNpcBuilderInheritRoute(false);
        setNpcBuilderMovementPlan(null);
        setNpcBuilderSuggesting(false);
        setNpcBuilderSuggestError(null);
        setNpcBuilderSuggestRationale(null);
        setNpcBuilderSuggestSpeed("1");
      } else {
        const candidateIds = new Set(
          (freeNpcsByLocation[npcBuilderLocId] ?? []).map((ch) => ch.id)
        );
        setNpcBuilderMembers((prev) => prev.filter((id) => candidateIds.has(id)));
      }
    } else {
      npcBuilderSuggestTokenRef.current += 1;
      setNpcBuilderLocId("");
      setNpcBuilderMembers([]);
      setNpcBuilderInheritRoute(false);
      setNpcBuilderMovementPlan(null);
      setNpcBuilderSuggesting(false);
      setNpcBuilderSuggestError(null);
      setNpcBuilderSuggestRationale(null);
      setNpcBuilderSuggestSpeed("1");
    }
  }, [isOpen, eligibleNpcLocations, freeNpcsByLocation, npcBuilderLocId]);

  const dialogRef = useRef<HTMLDivElement | null>(null);
  useModalDialog({
    isOpen,
    onClose,
    disableEscape: busyAction,
    dialogRef,
  });

  const clockParseable = useMemo(
    () => isWorldClockParseable(worldTimestamp),
    [worldTimestamp]
  );

  const npcBuilderAllowedLocations = useMemo(() => {
    if (unlockLore) {
      return locations.filter((l) => !isSecretRoutineLocationId(l.id));
    }
    const reachableIds = computeNonSecretReachableLocationIds(locations, edges, {
      startLocationId:
        locations.find((l) => l.is_starting_location)?.id ??
        locations[0]?.id ??
        activeLocationId,
      revealedEdgeIds,
      visitedLocationIds,
      currentLocationId: activeLocationId,
    });
    return locations.filter((l) => reachableIds.has(l.id));
  }, [locations, edges, revealedEdgeIds, visitedLocationIds, activeLocationId, unlockLore]);

  if (!isOpen) return null;

  const isLocked = isMutatingLocked || busyAction || npcBuilderSuggesting;

  const clearBuilderDraft = () => {
    npcBuilderSuggestTokenRef.current += 1;
    setNpcBuilderMovementPlan(null);
    setNpcBuilderSuggesting(false);
    setNpcBuilderSuggestError(null);
    setNpcBuilderSuggestRationale(null);
    setNpcBuilderSuggestSpeed("1");
  };

  const handleSuggestBuilderPlan = async () => {
    if (!onSuggestMovementPlan || npcBuilderMembers.length < 2 || isLocked) return;
    const reqToken = ++npcBuilderSuggestTokenRef.current;
    setNpcBuilderSuggesting(true);
    setNpcBuilderSuggestError(null);
    setNpcBuilderSuggestRationale(null);
    try {
      const res = await onSuggestMovementPlan({
        unit_kind: "party",
        unit_name: npcBuilderName.trim() || null,
        member_ids: npcBuilderMembers,
        start_location_id: npcBuilderLocId || activeLocationId,
        shared_goal: npcBuilderGoal.trim() || null,
        preferred_mode: clockParseable ? "routine" : "manual",
      });
      if (npcBuilderSuggestTokenRef.current !== reqToken) return;
      const allowedSet = new Set(npcBuilderAllowedLocations.map((l) => l.id));
      const speedVal = Math.max(
        0.25,
        Math.min(10, Number(res.unit_speed_modifier ?? 1.0) || 1.0)
      );
      if (res.mode === "routine" && clockParseable && (res.routine_entries?.length ?? 0) > 0) {
        const cleaned = sortRoutineEntries(
          res.routine_entries
            .filter(
              (e) =>
                !isSecretRoutineLocationId(e.location_id) &&
                allowedSet.has(e.location_id) &&
                Boolean(normalizeRoutineHhmm(e.target_time))
            )
            .map((e) => ({
              target_time: normalizeRoutineHhmm(e.target_time)!,
              location_id: e.location_id,
              label: e.label ?? null,
            }))
        );
        if (cleaned.length > 0) {
          setNpcBuilderMovementPlan({
            clear: false,
            mode: "routine",
            routine_entries: cleaned,
            unit_speed_modifier: speedVal,
          });
          setNpcBuilderSuggestSpeed(String(speedVal));
          setNpcBuilderSuggestRationale(res.rationale?.trim() || null);
          setNpcBuilderInheritRoute(false);
          return;
        }
      }
      const cleanedTargets = (res.target_location_ids ?? []).filter((id) =>
        allowedSet.has(id)
      );
      if (cleanedTargets.length > 0) {
        setNpcBuilderMovementPlan({
          clear: false,
          mode: "manual",
          target_location_ids: cleanedTargets,
          loop: Boolean(res.loop && new Set(cleanedTargets).size >= 2),
          dwell_minutes: Math.max(0, Math.min(10080, Math.round(res.dwell_minutes ?? 0))),
          unit_speed_modifier: speedVal,
        });
        setNpcBuilderSuggestSpeed(String(speedVal));
        setNpcBuilderSuggestRationale(res.rationale?.trim() || null);
        setNpcBuilderInheritRoute(false);
      } else {
        setNpcBuilderSuggestError("Suggested stops were outside reachable locations.");
      }
    } catch (err) {
      if (npcBuilderSuggestTokenRef.current === reqToken) {
        setNpcBuilderSuggestError(err instanceof Error ? err.message : String(err));
      }
    } finally {
      if (npcBuilderSuggestTokenRef.current === reqToken) {
        setNpcBuilderSuggesting(false);
      }
    }
  };

  const getCharName = (id: string) =>
    id === USER_PARTY_MEMBER_ID
      ? playerLabel
      : characterRecords[id]?.name || id;

  const getCharCurrentLoc = (id: string) =>
    characterStates[id]?.current_location_id || activeLocationId;

  const getMoveTarget = (id: string) =>
    moveTargets[id] || getCharCurrentLoc(id);

  const handleRelocateChar = async (charId: string) => {
    const targetLocId = getMoveTarget(charId);
    if (!targetLocId || targetLocId === getCharCurrentLoc(charId)) return;
    setBusyAction(true);
    setLocalError(null);
    try {
      await onOverrideCharacterLocation(charId, targetLocId);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const submitInCharacterAction = (action: PartyActionSpec) => {
    onClose();
    void onSubmitPartyTurn(action);
  };

  const handleDisbandNpcGroup = async (partyId: string) => {
    setBusyAction(true);
    setLocalError(null);
    try {
      await onDisbandNpcParty(partyId);
      setConfirmDisbandId(null);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const handleCreateNpcGroupSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (npcBuilderMembers.length < 2) {
      setLocalError("Select at least 2 co-located characters.");
      return;
    }
    const allowedSet = new Set(npcBuilderAllowedLocations.map((l) => l.id));
    let sanitizedPlan: MovementPlanUpdatePayload | null = npcBuilderMovementPlan;
    if (npcBuilderMovementPlan && !npcBuilderMovementPlan.clear) {
      const parsedSpd = Number(npcBuilderSuggestSpeed);
      const effSpeed =
        Number.isFinite(parsedSpd) && parsedSpd > 0
          ? Math.max(0.25, Math.min(10, Math.round(parsedSpd * 100) / 100))
          : 1.0;
      if (npcBuilderMovementPlan.mode === "routine") {
        const rawEntries = npcBuilderMovementPlan.routine_entries ?? [];
        if (rawEntries.length === 0) {
          setLocalError("Daily routine draft must include at least 1 stop (or clear the draft).");
          return;
        }
        if (hasInvalidRoutineTimes(rawEntries)) {
          setLocalError("All routine stop times must be valid 24-hour HH:MM values.");
          return;
        }
        if (hasDuplicateRoutineTimes(rawEntries)) {
          setLocalError("Duplicate routine stop times are not allowed.");
          return;
        }
        if (
          rawEntries.some(
            (entry) =>
              isSecretRoutineLocationId(entry.location_id) ||
              !allowedSet.has(entry.location_id)
          )
        ) {
          setLocalError("All routine stops must point to valid reachable locations.");
          return;
        }
        sanitizedPlan = {
          clear: false,
          mode: "routine",
          routine_entries: sortRoutineEntries(
            rawEntries.map((entry) => ({
              target_time: normalizeRoutineHhmm(entry.target_time)!,
              location_id: entry.location_id,
              label: entry.label?.trim() ? entry.label.trim() : null,
            }))
          ),
          unit_speed_modifier: effSpeed,
        };
      } else {
        const cleanTargets = (npcBuilderMovementPlan.target_location_ids ?? []).filter(
          (id) => !isSecretRoutineLocationId(id) && allowedSet.has(id)
        );
        if (cleanTargets.length === 0) {
          setLocalError("Manual route draft must include at least 1 reachable waypoint (or clear the draft).");
          return;
        }
        sanitizedPlan = {
          clear: false,
          mode: "manual",
          target_location_ids: cleanTargets,
          loop: Boolean(npcBuilderMovementPlan.loop && new Set(cleanTargets).size >= 2),
          dwell_minutes: Math.max(
            0,
            Math.min(10080, Math.round(npcBuilderMovementPlan.dwell_minutes ?? 0))
          ),
          unit_speed_modifier: effSpeed,
        };
      }
    }
    setBusyAction(true);
    setLocalError(null);
    try {
      await onCreateNpcParty({
        member_ids: npcBuilderMembers,
        name: npcBuilderName.trim() || null,
        shared_goal: npcBuilderGoal.trim() || null,
        movement_plan: sanitizedPlan,
        inherit_leader_movement_plan: sanitizedPlan
          ? false
          : npcBuilderInheritRoute,
      });
      setNpcBuilderName("");
      setNpcBuilderGoal("");
      setNpcBuilderInheritRoute(false);
      setNpcBuilderMembers([]);
      clearBuilderDraft();
      setShowCreateNpcForm(false);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const builderCandidates = npcBuilderLocId
    ? freeNpcsByLocation[npcBuilderLocId] ?? []
    : [];

  return (
    <div
      className="modal-backdrop"
      onClick={onClose}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="Party Management"
        tabIndex={-1}
        className="modal-panel party-modal-card"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Users size={18} color="var(--accent-cyan)" />
            <h2 style={{ margin: 0, fontSize: "1.05rem" }}>Party Management</h2>
            <MechanicsHelpButton
              topicId="spatial-parties"
              label="Parties & Strict Co-Location"
              onOpenHelp={onOpenMechanicsHelp}
            />
          </div>
          <button
            type="button"
            className="btn"
            style={{ padding: "4px 6px" }}
            onClick={onClose}
            aria-label="Close Party Management"
          >
            <X size={16} />
          </button>
        </div>

        <div className="modal-body" style={{ overflowY: "auto", display: "flex", flexDirection: "column", gap: 14 }}>

        {localError && (
          <div className="party-modal-error" role="alert">
            {localError}
          </div>
        )}

        {/* Section 1: Player's Party (Focused by Default) */}
        <section className="party-modal-section" aria-label="Your Party">
          <div className="party-modal-section-header">
            <h3 style={{ margin: 0, fontSize: "0.92rem" }}>Your Party</h3>
            {playerParty && (
              <span className="party-pill party-pill--player">
                {playerParty.member_ids.length} members ·{" "}
                {locNameById[playerParty.location_id] || playerParty.location_id}
              </span>
            )}
          </div>

          <div style={{ marginBottom: 10 }}>
            <input
              type="text"
              className="field-input"
              value={actionMessage}
              onChange={(e) => setActionMessage(e.target.value)}
              disabled={isLocked}
              placeholder="Optional in-character note (pitch, farewell, dismissal reason)..."
              style={{ fontSize: "0.8rem", padding: "7px 10px" }}
            />
          </div>

          {playerParty ? (
            <div className="party-card">
              <div className="party-card-top">
                <div style={{ fontWeight: 600, fontSize: "0.88rem" }}>
                  {playerParty.name || "Your Party"}
                </div>
                <span className="party-pill">
                  <Crown size={11} />
                  <span>Leader: {playerLabel}</span>
                </span>
              </div>

              <div className="party-member-list">
                <div className="party-member-row">
                  <span className="party-member-name">
                    {playerLabel} <span style={{ color: "var(--text-muted)" }}>(You)</span>
                  </span>
                  <span className="party-pill party-pill--subtle">
                    <MapPin size={11} />
                    {locNameById[activeLocationId] || activeLocationId}
                  </span>
                </div>

                {playerPartyNpcIds.map((mid) => {
                  const curLoc = getCharCurrentLoc(mid);
                  const targetLoc = getMoveTarget(mid);
                  return (
                    <div key={mid} className="party-member-row">
                      <span className="party-member-name">{getCharName(mid)}</span>
                      <div className="party-member-actions">
                        <select
                          aria-label={`Relocate ${getCharName(mid)}`}
                          className="field-select party-relocate-select"
                          value={targetLoc}
                          disabled={isLocked}
                          onChange={(e) =>
                            setMoveTargets((prev) => ({
                              ...prev,
                              [mid]: e.target.value,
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
                          onClick={() => void handleRelocateChar(mid)}
                          style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                          title="Override this character's location immediately (leaves party if moved away)"
                        >
                          Move
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={isLocked}
                          onClick={() =>
                            submitInCharacterAction({
                              kind: "kick",
                              target_character_ids: [mid],
                              message: actionMessage.trim() || null,
                              source: "party_modal",
                            })
                          }
                          style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                          title={`Kick ${getCharName(mid)} from party (triggers in-character turn)`}
                        >
                          <UserMinus size={12} />
                          <span>Kick</span>
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>

              {invitableCoLocatedNpcs.length > 0 && (
                <div className="party-inline-invite">
                  <div
                    style={{
                      fontSize: "0.76rem",
                      color: "var(--text-secondary)",
                      marginBottom: 6,
                    }}
                  >
                    Invite co-located characters in {locNameById[activeLocationId] || "this room"}:
                  </div>
                  <div className="party-checkbox-row">
                    {invitableCoLocatedNpcs.map((ch) => {
                      const checked = selectedInviteIds.includes(ch.id);
                      return (
                        <label key={ch.id} className="party-checkbox-chip">
                          <input
                            type="checkbox"
                            checked={checked}
                            disabled={isLocked}
                            onChange={() =>
                              setSelectedInviteIds((prev) =>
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
                  <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={isLocked || selectedInviteIds.length === 0}
                      onClick={() =>
                        submitInCharacterAction({
                          kind: "invite",
                          target_character_ids: selectedInviteIds,
                          message: actionMessage.trim() || null,
                          source: "party_modal",
                        })
                      }
                      style={{ fontSize: "0.75rem" }}
                    >
                      <UserPlus size={13} />
                      <span>Invite Selected ({selectedInviteIds.length})</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={isLocked}
                      onClick={() =>
                        submitInCharacterAction({
                          kind: "invite",
                          target_character_ids: invitableCoLocatedNpcs.map((c) => c.id),
                          message: actionMessage.trim() || null,
                          source: "party_modal",
                        })
                      }
                      style={{ fontSize: "0.75rem" }}
                    >
                      <UserPlus size={13} />
                      <span>Invite All Here</span>
                    </button>
                  </div>
                </div>
              )}

              <div className="party-card-footer">
                <div>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={isLocked}
                    onClick={() =>
                      submitInCharacterAction({
                        kind: "leave",
                        target_character_ids: [],
                        message: actionMessage.trim() || null,
                        source: "party_modal",
                      })
                    }
                    style={{ fontSize: "0.76rem" }}
                  >
                    <LogOut size={13} />
                    <span>Leave Party</span>
                  </button>
                  {playerPartyNpcIds.length >= 2 && (
                    <span
                      style={{
                        display: "block",
                        fontSize: "0.7rem",
                        color: "var(--text-muted)",
                        marginTop: 4,
                      }}
                    >
                      Remaining {playerPartyNpcIds.length} companions will stay together as an NPC party.
                    </span>
                  )}
                </div>

                {confirmDisbandId === playerParty.id ? (
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    <button
                      type="button"
                      className="btn party-btn-danger"
                      disabled={isLocked}
                      onClick={() =>
                        submitInCharacterAction({
                          kind: "disband",
                          target_character_ids: [],
                          message: actionMessage.trim() || null,
                          source: "party_modal",
                        })
                      }
                      style={{ fontSize: "0.76rem" }}
                    >
                      Confirm Disband
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={isLocked}
                      onClick={() => setConfirmDisbandId(null)}
                      style={{ fontSize: "0.76rem" }}
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="btn party-btn-danger-outline"
                    disabled={isLocked}
                    onClick={() => setConfirmDisbandId(playerParty.id)}
                    style={{ fontSize: "0.76rem" }}
                  >
                    <Trash2 size={13} />
                    <span>Disband Party</span>
                  </button>
                )}
              </div>
            </div>
          ) : (
            <div className="party-card">
              <div
                style={{
                  fontSize: "0.82rem",
                  color: "var(--text-secondary)",
                  marginBottom: invitableCoLocatedNpcs.length > 0 ? 8 : 0,
                }}
              >
                {invitableCoLocatedNpcs.length > 0
                  ? `You are traveling alone in ${locNameById[activeLocationId] || "this room"}. Invite co-located characters below (triggers an in-character turn):`
                  : `You are not currently in a party, and nobody else is in ${locNameById[activeLocationId] || "this room"} to invite right now.`}
              </div>
              {invitableCoLocatedNpcs.length > 0 && (
                <>
                  <div className="party-checkbox-row">
                    {invitableCoLocatedNpcs.map((ch) => {
                      const checked = selectedInviteIds.includes(ch.id);
                      return (
                        <label key={ch.id} className="party-checkbox-chip">
                          <input
                            type="checkbox"
                            checked={checked}
                            disabled={isLocked}
                            onChange={() =>
                              setSelectedInviteIds((prev) =>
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
                  <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={isLocked || selectedInviteIds.length === 0}
                      onClick={() =>
                        submitInCharacterAction({
                          kind: "invite",
                          target_character_ids: selectedInviteIds,
                          message: actionMessage.trim() || null,
                          source: "party_modal",
                        })
                      }
                      style={{ fontSize: "0.76rem" }}
                    >
                      <UserPlus size={13} />
                      <span>Invite Selected ({selectedInviteIds.length})</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={isLocked}
                      onClick={() =>
                        submitInCharacterAction({
                          kind: "invite",
                          target_character_ids: invitableCoLocatedNpcs.map((c) => c.id),
                          message: actionMessage.trim() || null,
                          source: "party_modal",
                        })
                      }
                      style={{ fontSize: "0.76rem" }}
                    >
                      <UserPlus size={13} />
                      <span>Invite All Here</span>
                    </button>
                  </div>
                </>
              )}
            </div>
          )}
        </section>

        {/* Section 2: NPC-Only Parties */}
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
                      {party.movement_plan &&
                        renderPlanSummary(party.movement_plan, party.location_id)}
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
                      {onPatchPartyMovementPlan && (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={isLocked}
                          onClick={() =>
                            setExpandedRouteKey((prev) =>
                              prev === `party:${party.id}` ? null : `party:${party.id}`
                            )
                          }
                          style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                        >
                          <Route size={11} />
                          <span>{party.movement_plan ? "Edit Route" : "Set Route"}</span>
                        </button>
                      )}
                    </div>
                  </div>

                  {expandedRouteKey === `party:${party.id}` && onPatchPartyMovementPlan && (
                    <MovementPlanEditor
                      unitKind="party"
                      unitId={party.id}
                      unitLabel={party.name || "NPC Party"}
                      currentLocationId={party.location_id}
                      playerLocationId={activeLocationId}
                      existingPlan={party.movement_plan}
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
                                unit_kind: "party",
                                unit_id: party.id,
                                unit_name: party.name,
                                member_ids: party.member_ids,
                                start_location_id: party.location_id,
                                shared_goal: party.shared_goal,
                                preferred_mode: preferredMode,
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

                  <div className="party-member-list">
                    {party.member_ids.map((mid) => {
                      const curLoc = getCharCurrentLoc(mid);
                      const targetLoc = getMoveTarget(mid);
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
                            )}
                          </span>
                          <div className="party-member-actions">
                            <select
                              aria-label={`Relocate ${getCharName(mid)}`}
                              className="field-select party-relocate-select"
                              value={targetLoc}
                              disabled={isLocked}
                              onChange={(e) =>
                                setMoveTargets((prev) => ({
                                  ...prev,
                                  [mid]: e.target.value,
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
                              onClick={() => void handleRelocateChar(mid)}
                              style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                            >
                              Move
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

        {/* Section 3: Collapsible Solo Character Quick Relocate */}
        {soloCharacters.length > 0 && (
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
                            {soloPlan && renderPlanSummary(soloPlan, curLoc, true)}
                          </span>
                          <div className="party-member-actions">
                            {onPatchCharacterMovementPlan && (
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
        )}
        </div>
      </div>
    </div>
  );
};
