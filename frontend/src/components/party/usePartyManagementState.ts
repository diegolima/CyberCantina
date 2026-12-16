import { useEffect, useMemo, useRef, useState } from "react";
import {
  type CharacterRecord,
  type CharacterStateSnapshot,
  type CreateNpcPartyPayload,
  type LocationEdge,
  type LocationNode,
  type LocationOverrideOptions,
  type MovementPlanSuggestPayload,
  type MovementPlanSuggestResponse,
  type MovementPlanUpdatePayload,
  type PartyActionSpec,
  type PartyRecord,
} from "../../types";
import { buildCampaignScheduleCopySources } from "../../utils/scheduleImportHelpers";
import {
  filterOutControlledMemberIds,
  isControlledActorId,
  type PovActorContext,
} from "../../utils/actorIdentity";
import { useModalDialog } from "../../hooks/useModalDialog";
import { useOverlayBackHandler } from "../../hooks/useOverlayBackHandler";
import {
  getCharacterParty,
  getNpcOnlyParties,
  getPlayerParty,
} from "../../utils/partyHelpers";
import {
  computeNonSecretReachableLocationIds,
  hasDuplicateRoutineTimes,
  hasInvalidRoutineTimes,
  isCharacterInTransit,
  isSecretRoutineLocationId,
  isWorldClockParseable,
  normalizeRoutineHhmm,
  sortRoutineEntries,
} from "../../utils/movementHelpers";

export type PartyRelocatePickerTarget =
  | {
      kind: "character";
      charId: string;
      charName: string;
      currentLocId: string;
      partyName: string | null;
    }
  | {
      kind: "player_party";
      partyName: string;
      currentLocId: string;
    }
  | {
      kind: "npc_party";
      partyId: string;
      partyName: string;
      currentLocId: string;
    }
  | {
      kind: "builder_routine";
      initialLocId: string;
      onSelect: (locId: string) => void;
    };

export interface UsePartyManagementStateParams {
  isOpen: boolean;
  onClose: () => void;
  parties: PartyRecord[];
  activeLocationId: string;
  locations: LocationNode[];
  edges: LocationEdge[];
  revealedEdgeIds: string[];
  visitedLocationIds: string[];
  unlockLore: boolean;
  presentCharacterIds: string[];
  characterRecords: Record<string, CharacterRecord>;
  characterStates: Record<string, CharacterStateSnapshot>;
  worldTimestamp: string | null;
  personaName?: string | null;
  activePovActorId?: string | null;
  personaCharacterId?: string | null;
  isMutatingLocked: boolean;
  initialFocusPartyId?: string | null;
  focusNonce?: number;
  onSubmitPartyTurn: (action: PartyActionSpec) => void | Promise<void>;
  onOverrideLocation?: (
    locationId: string,
    options?: LocationOverrideOptions
  ) => void | Promise<void>;
  onOverrideCharacterLocation: (
    characterId: string,
    locationId: string
  ) => void | Promise<void>;
  onOverridePartyLocation?: (
    partyId: string,
    locationId: string
  ) => void | Promise<void>;
  onCreateNpcParty: (payload: CreateNpcPartyPayload) => void | Promise<void>;
  onDisbandNpcParty: (partyId: string) => void | Promise<void>;
  onSuggestMovementPlan?: (
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
}

export function usePartyManagementState({
  isOpen,
  onClose,
  parties,
  activeLocationId,
  locations,
  edges,
  revealedEdgeIds,
  visitedLocationIds,
  unlockLore,
  presentCharacterIds,
  characterRecords,
  characterStates,
  worldTimestamp,
  personaName,
  activePovActorId = null,
  personaCharacterId = null,
  isMutatingLocked,
  initialFocusPartyId = null,
  focusNonce = 0,
  onSubmitPartyTurn,
  onOverrideLocation,
  onOverrideCharacterLocation,
  onOverridePartyLocation,
  onCreateNpcParty,
  onDisbandNpcParty,
  onSuggestMovementPlan,
}: UsePartyManagementStateParams) {
  const [actionMessage, setActionMessage] = useState("");
  const [selectedInviteIds, setSelectedInviteIds] = useState<string[]>([]);
  const [confirmDisbandId, setConfirmDisbandId] = useState<string | null>(null);
  const [relocatePickerTarget, setRelocatePickerTarget] =
    useState<PartyRelocatePickerTarget | null>(null);
  const [busyAction, setBusyAction] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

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
  const [expandedRouteKey, setExpandedRouteKey] = useState<string | null>(() =>
    isOpen && initialFocusPartyId ? `party:${initialFocusPartyId}` : null
  );
  const [showSoloSection, setShowSoloSection] = useState(false);

  const povContext: PovActorContext = useMemo(
    () => ({
      active_pov_actor_id: activePovActorId,
      persona_character_id: personaCharacterId,
    }),
    [activePovActorId, personaCharacterId]
  );
  const playerLabel = (personaName || "").trim() || "You";
  const playerParty = useMemo(
    () => getPlayerParty(parties, povContext),
    [parties, povContext]
  );
  const npcParties = useMemo(
    () => getNpcOnlyParties(parties, povContext),
    [parties, povContext]
  );

  const locNameById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const loc of locations) {
      map[loc.id] = loc.name;
    }
    return map;
  }, [locations]);

  const presentSet = useMemo(() => new Set(presentCharacterIds), [presentCharacterIds]);

  const playerPartyNpcIds = useMemo(
    () =>
      playerParty
        ? filterOutControlledMemberIds(playerParty.member_ids, povContext)
        : [],
    [playerParty, povContext]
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

  const invitableCoLocatedNpcs = useMemo(() => {
    const memberSet = new Set(playerPartyNpcIds);
    return Object.values(characterRecords).filter(
      (c) =>
        c.character_scope !== "campaign_persona" &&
        !isControlledActorId(c.id, povContext) &&
        presentSet.has(c.id) &&
        !memberSet.has(c.id) &&
        !isCharacterInTransit(c.id, parties, characterStates, povContext)
    );
  }, [characterRecords, presentSet, playerPartyNpcIds, parties, characterStates, povContext]);

  const freeNpcsByLocation = useMemo(() => {
    const grouped: Record<string, CharacterRecord[]> = {};
    for (const ch of Object.values(characterRecords)) {
      if (
        ch.character_scope === "campaign_persona" ||
        isControlledActorId(ch.id, povContext)
      ) {
        continue;
      }
      if (getCharacterParty(parties, ch.id)) continue;
      if (isCharacterInTransit(ch.id, parties, characterStates, povContext)) continue;
      const locId = characterStates[ch.id]?.current_location_id || activeLocationId;
      if (!grouped[locId]) grouped[locId] = [];
      grouped[locId].push(ch);
    }
    return grouped;
  }, [characterRecords, characterStates, parties, activeLocationId, povContext]);

  const eligibleNpcLocations = useMemo(
    () => Object.entries(freeNpcsByLocation).filter(([, chars]) => chars.length >= 2),
    [freeNpcsByLocation]
  );

  const soloCharacters = useMemo(
    () =>
      Object.values(characterRecords).filter(
        (ch) =>
          ch.character_scope !== "campaign_persona" &&
          !isControlledActorId(ch.id, povContext) &&
          !getCharacterParty(parties, ch.id)
      ),
    [characterRecords, parties, povContext]
  );

  useEffect(() => {
    if (isOpen && initialFocusPartyId) {
      setExpandedRouteKey(`party:${initialFocusPartyId}`);
    }
  }, [isOpen, initialFocusPartyId, focusNonce]);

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
      setRelocatePickerTarget(null);
      return;
    }
    setConfirmDisbandId(null);
    setLocalError(null);
    setSelectedInviteIds([]);
    if (eligibleNpcLocations.length > 0) {
      const currentValid = eligibleNpcLocations.some(([lid]) => lid === npcBuilderLocId);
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

  const { requestClose } = useOverlayBackHandler({
    id: "party-management-modal",
    isOpen,
    priority: 0,
    onClose,
  });

  const dialogRef = useRef<HTMLDivElement>(null);
  useModalDialog({
    isOpen,
    onClose: requestClose,
    disableEscape: busyAction || relocatePickerTarget !== null,
    dialogRef,
  });

  const clockParseable = useMemo(() => isWorldClockParseable(worldTimestamp), [worldTimestamp]);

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
              days_of_week: e.days_of_week ?? null,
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
      const cleanedStops = (res.route_stops ?? [])
        .filter((s) => allowedSet.has(s.location_id))
        .map((s) => ({ ...s }));
      if (cleanedStops.length > 0 || cleanedTargets.length > 0) {
        const effTargets =
          cleanedStops.length > 0 ? cleanedStops.map((s) => s.location_id) : cleanedTargets;
        setNpcBuilderMovementPlan({
          clear: false,
          mode: "manual",
          route_stops: cleanedStops.length > 0 ? cleanedStops : undefined,
          target_location_ids: effTargets,
          loop: Boolean(res.loop && new Set(effTargets).size >= 2),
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
    isControlledActorId(id, povContext) ? playerLabel : characterRecords[id]?.name || id;

  const getCharCurrentLoc = (id: string) =>
    characterStates[id]?.current_location_id || activeLocationId;

  const handleRelocateCharacterTo = async (charId: string, targetLocId: string) => {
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

  const handleRelocatePlayerPartyTo = async (targetLocId: string) => {
    if (!onOverrideLocation || !targetLocId || targetLocId === activeLocationId) return;
    setBusyAction(true);
    setLocalError(null);
    try {
      await onOverrideLocation(targetLocId, { move_mode: "party" });
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const handleRelocateNpcPartyTo = async (
    partyId: string,
    currentLocId: string,
    targetLocId: string
  ) => {
    if (!onOverridePartyLocation || !targetLocId || targetLocId === currentLocId) return;
    setBusyAction(true);
    setLocalError(null);
    try {
      await onOverridePartyLocation(partyId, targetLocId);
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const openRelocateCharacterPicker = (charId: string, partyName: string | null) =>
    setRelocatePickerTarget({
      kind: "character",
      charId,
      charName: getCharName(charId),
      currentLocId: getCharCurrentLoc(charId),
      partyName,
    });

  const openMovePlayerPartyPicker =
    onOverrideLocation && playerParty
      ? () =>
          setRelocatePickerTarget({
            kind: "player_party",
            partyName: playerParty.name || "Your Party",
            currentLocId: activeLocationId,
          })
      : undefined;

  const openMoveNpcPartyPicker = onOverridePartyLocation
    ? (party: PartyRecord) =>
        setRelocatePickerTarget({
          kind: "npc_party",
          partyId: party.id,
          partyName: party.name || "NPC Party",
          currentLocId: party.location_id,
        })
    : undefined;

  const openBuilderRoutinePicker = (initialLocId: string, onSelect: (locId: string) => void) =>
    setRelocatePickerTarget({ kind: "builder_routine", initialLocId, onSelect });

  const closeRelocatePicker = () => setRelocatePickerTarget(null);

  const confirmRelocatePicker = (locId: string) => {
    const current = relocatePickerTarget;
    setRelocatePickerTarget(null);
    if (!current) return;
    if (current.kind === "character") {
      void handleRelocateCharacterTo(current.charId, locId);
    } else if (current.kind === "player_party") {
      void handleRelocatePlayerPartyTo(locId);
    } else if (current.kind === "npc_party") {
      void handleRelocateNpcPartyTo(current.partyId, current.currentLocId, locId);
    } else {
      current.onSelect(locId);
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
        inherit_leader_movement_plan: sanitizedPlan ? false : npcBuilderInheritRoute,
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

  const scheduleParticipants = useMemo(
    () =>
      Object.values(characterRecords).filter(
        (c) =>
          c.character_scope !== "campaign_persona" &&
          !isControlledActorId(c.id, povContext)
      ),
    [characterRecords, povContext]
  );

  const scheduleCopySources = useMemo(
    () =>
      buildCampaignScheduleCopySources({
        characterRecords,
        characterStates,
        parties,
        povContext,
      }),
    [characterRecords, characterStates, parties, povContext]
  );

  return {
    dialogRef,
    requestClose,
    actionMessage,
    setActionMessage,
    selectedInviteIds,
    setSelectedInviteIds,
    confirmDisbandId,
    setConfirmDisbandId,
    relocatePickerTarget,
    setRelocatePickerTarget,
    setBusyAction,
    localError,
    setLocalError,
    showCreateNpcForm,
    setShowCreateNpcForm,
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
    expandedRouteKey,
    setExpandedRouteKey,
    showSoloSection,
    setShowSoloSection,
    playerLabel,
    playerParty,
    npcParties,
    locNameById,
    playerPartyNpcIds,
    playerReachableIds,
    invitableCoLocatedNpcs,
    eligibleNpcLocations,
    soloCharacters,
    npcBuilderAllowedLocations,
    builderCandidates,
    isLocked,
    clearBuilderDraft,
    handleSuggestBuilderPlan,
    getCharName,
    getCharCurrentLoc,
    handleRelocateCharacterTo,
    handleRelocatePlayerPartyTo,
    handleRelocateNpcPartyTo,
    openRelocateCharacterPicker,
    openMovePlayerPartyPicker,
    openMoveNpcPartyPicker,
    openBuilderRoutinePicker,
    closeRelocatePicker,
    confirmRelocatePicker,
    submitInCharacterAction,
    handleDisbandNpcGroup,
    handleCreateNpcGroupSubmit,
    scheduleParticipants,
    scheduleCopySources,
  };
}
