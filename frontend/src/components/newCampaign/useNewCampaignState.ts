import type React from "react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { api } from "../../api";
import { useModalDialog } from "../../hooks/useModalDialog";
import type {
  CharacterRecord,
  CreateCampaignPayload,
  MovementPlanSuggestPayload,
  MovementPlanSuggestResponse,
  NarrativeVoice,
  PersonaRecord,
  WorldRecord,
} from "../../types";
import {
  buildCharacterWorldFilterOptions,
  buildWorldMap,
  filterCharactersWithWorld,
  prioritizeCharactersByWorld,
  resolveEffectiveWorldFilter,
  type CharacterWorldFilterValue,
} from "../../utils/characterWorldFilter";
import {
  hasDuplicateRoutineTimes,
  hasInvalidRoutineTimes,
  isWorldClockParseable,
  normalizeRoutineHhmm,
  sortRoutineEntries,
} from "../../utils/movementHelpers";
import {
  createDraftNpcPartyId,
  getCharacterStartingLocations,
  getCoLocatedCharacters,
  getPlayerStartingLocation,
  reconcileNpcBuilderOnAssignToPlayerParty,
  reconcileOpeningFocus,
  reconcileStateOnCharDeselect,
  reconcileStateOnWorldChange,
  resolveCharacterEffectiveLocations,
  resolveSharedDefaultLocationId,
  type DraftStartingNpcParty,
  type DraftStartingRoutine,
} from "../newCampaignHelpers";
import {
  buildCreateCampaignPayload,
  clampRoutineSpeed,
  getRandomPrefix,
  omitRecordKey,
  resolveDefaultNarrativeVoice,
  resolveInitialCharacterIds,
  resolveInitialPersonaId,
  resolveInitialWorldId,
  type CampaignWizardStep,
} from "./newCampaignInitializers";

export interface NewCampaignModalProps {
  worlds: WorldRecord[];
  characters: CharacterRecord[];
  personas: PersonaRecord[];
  initialStep?: CampaignWizardStep;
  initialWorldId?: string;
  initialCharacterId?: string;
  initialPersonaId?: string;
  onClose: () => void;
  onCreate: (payload: CreateCampaignPayload) => Promise<void>;
  onSuggestMovementPlan?: (
    worldId: string,
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
  onOpenPersonaModal?: () => void;
}

export function useNewCampaignState({
  worlds,
  characters,
  personas,
  initialStep = 1,
  initialWorldId,
  initialCharacterId,
  initialPersonaId,
  onClose,
  onCreate,
  onSuggestMovementPlan,
}: NewCampaignModalProps) {
  const selectableWorlds = useMemo(
    () => worlds.filter((w) => !w.pending_deletion),
    [worlds]
  );
  const selectableCharacters = useMemo(
    () => characters.filter((c) => !c.pending_deletion),
    [characters]
  );

  const [step, setStep] = useState<CampaignWizardStep>(initialStep);

  const [selectedWorldId, setSelectedWorldId] = useState(() =>
    resolveInitialWorldId(selectableWorlds, initialWorldId)
  );
  const selectedWorld =
    selectableWorlds.find((w) => w.id === selectedWorldId) || selectableWorlds[0];

  const [activePrefix, setActivePrefix] = useState<string>(() => getRandomPrefix());
  const [hasUserEditedName, setHasUserEditedName] = useState(false);
  const [campaignName, setCampaignName] = useState<string>(() => {
    const wName = selectedWorld?.name ?? "World";
    return `${activePrefix} ${wName}`;
  });

  const [selectedPersonaId, setSelectedPersonaId] = useState(() =>
    resolveInitialPersonaId(personas, initialPersonaId)
  );
  const selectedPersona =
    personas.find((p) => p.id === selectedPersonaId) || null;

  const [selectedCharIds, setSelectedCharIds] = useState<string[]>(() =>
    resolveInitialCharacterIds(selectableCharacters, initialCharacterId)
  );
  const [charSearch, setCharSearch] = useState("");
  const [charWorldFilter, setCharWorldFilter] =
    useState<CharacterWorldFilterValue>("");

  const selectableWorldMap = useMemo(
    () => buildWorldMap(selectableWorlds),
    [selectableWorlds]
  );
  const prioritizedSelectableCharacters = useMemo(
    () => prioritizeCharactersByWorld(selectableCharacters, selectedWorldId),
    [selectableCharacters, selectedWorldId]
  );
  const charWorldFilterOptions = useMemo(
    () =>
      buildCharacterWorldFilterOptions(
        prioritizedSelectableCharacters,
        selectableWorldMap,
        selectedWorldId
      ),
    [prioritizedSelectableCharacters, selectableWorldMap, selectedWorldId]
  );
  const effectiveCharWorldFilter = useMemo(
    () => resolveEffectiveWorldFilter(charWorldFilter, charWorldFilterOptions),
    [charWorldFilter, charWorldFilterOptions]
  );
  const visibleSelectableCharacters = useMemo(
    () =>
      filterCharactersWithWorld(
        prioritizedSelectableCharacters,
        selectableWorldMap,
        {
          query: charSearch,
          worldFilter: effectiveCharWorldFilter,
          includeTagline: true,
        }
      ),
    [
      prioritizedSelectableCharacters,
      selectableWorldMap,
      charSearch,
      effectiveCharWorldFilter,
    ]
  );

  const toggleStep2WorldFilter = (targetWorldId: string) => {
    setCharWorldFilter((prev) =>
      resolveEffectiveWorldFilter(prev, charWorldFilterOptions) === targetWorldId
        ? ""
        : targetWorldId
    );
  };

  const [startInPartyIds, setStartInPartyIds] = useState<string[]>([]);
  const [draftNpcParties, setDraftNpcParties] = useState<DraftStartingNpcParty[]>([]);
  const [charLocationMap, setCharLocationMap] = useState<Record<string, string>>({});

  const [showNpcBuilder, setShowNpcBuilder] = useState(false);
  const [npcBuilderMemberIds, setNpcBuilderMemberIds] = useState<string[]>([]);
  const [npcBuilderLocationId, setNpcBuilderLocationId] = useState<string>("");
  const [hasManualNpcBuilderLocation, setHasManualNpcBuilderLocation] = useState(false);
  const [npcBuilderLeaderId, setNpcBuilderLeaderId] = useState<string>("");
  const [npcBuilderName, setNpcBuilderName] = useState<string>("");
  const [npcBuilderGoal, setNpcBuilderGoal] = useState<string>("");
  const [npcBuilderRoutine, setNpcBuilderRoutine] =
    useState<DraftStartingRoutine | null>(null);
  const [charRoutines, setCharRoutines] = useState<
    Record<string, DraftStartingRoutine>
  >({});
  const [routineSpeedDrafts, setRoutineSpeedDrafts] = useState<
    Record<string, string>
  >({});
  const [openRoutineKey, setOpenRoutineKey] = useState<string | null>(null);
  const [suggestingKey, setSuggestingKey] = useState<string | null>(null);
  const [suggestErrors, setSuggestErrors] = useState<Record<string, string>>({});
  const [suggestRationales, setSuggestRationales] = useState<
    Record<string, string>
  >({});
  const suggestTokenRef = useRef(0);
  const worldEpochRef = useRef(0);
  const draftNpcPartySeqRef = useRef(0);

  const clearRoutineSuggestUiKey = (key: string) => {
    setSuggestErrors((prev) => omitRecordKey(prev, key));
    setSuggestRationales((prev) => omitRecordKey(prev, key));
    setRoutineSpeedDrafts((prev) => omitRecordKey(prev, key));
  };

  const startingLoc = getPlayerStartingLocation(selectedWorld);
  const startLocId = startingLoc?.id ?? "";
  const charStartingLocs = useMemo(
    () => getCharacterStartingLocations(selectedWorld),
    [selectedWorld]
  );
  const availableSpawnLocations = useMemo(
    () => (startingLoc ? [startingLoc, ...charStartingLocs] : charStartingLocs),
    [startingLoc, charStartingLocs]
  );
  const canConfigureStartingRoutines = useMemo(
    () =>
      isWorldClockParseable(selectedWorld?.global_rules?.starting_timestamp) &&
      availableSpawnLocations.length >= 2,
    [selectedWorld, availableSpawnLocations]
  );
  const hasInvalidDraftRoutines = useMemo(() => {
    if (!canConfigureStartingRoutines) return false;
    const isRoutineBroken = (r?: DraftStartingRoutine | null) =>
      Boolean(
        r &&
          r.routine_entries.length > 0 &&
          (hasDuplicateRoutineTimes(r.routine_entries) ||
            hasInvalidRoutineTimes(r.routine_entries))
      );
    if (showNpcBuilder && isRoutineBroken(npcBuilderRoutine)) return true;
    if (draftNpcParties.some((p) => isRoutineBroken(p.routine))) return true;
    return Object.values(charRoutines).some((r) => isRoutineBroken(r));
  }, [
    canConfigureStartingRoutines,
    showNpcBuilder,
    npcBuilderRoutine,
    draftNpcParties,
    charRoutines,
  ]);
  const hasWorldStartMsg = Boolean(startingLoc?.starting_message?.trim());

  const [startFocus, setStartFocus] = useState<"world" | "character">(() =>
    hasWorldStartMsg ? "world" : "character"
  );
  const [focusCharId, setFocusCharId] = useState<string>(
    () => selectedCharIds[0] || (selectableCharacters[0]?.id ?? "")
  );
  const [hasManualVoiceOverride, setHasManualVoiceOverride] = useState(false);
  const [narrativeVoiceOverride, setNarrativeVoiceOverride] =
    useState<NarrativeVoice | null>(null);
  const [showProsePreview, setShowProsePreview] = useState(false);

  const selectedCharacters = useMemo(
    () => selectableCharacters.filter((c) => selectedCharIds.includes(c.id)),
    [selectableCharacters, selectedCharIds]
  );
  const charById = useMemo(() => {
    const m = new Map<string, CharacterRecord>();
    for (const c of selectableCharacters) m.set(c.id, c);
    return m;
  }, [selectableCharacters]);
  const locById = useMemo(() => {
    const m = new Map<string, (typeof availableSpawnLocations)[number]>();
    for (const l of availableSpawnLocations) m.set(l.id, l);
    return m;
  }, [availableSpawnLocations]);

  const effectiveLocations = useMemo(
    () =>
      resolveCharacterEffectiveLocations({
        selectedCharIds,
        startLocId,
        startInPartyIds,
        draftNpcParties,
        charLocationMap,
        selectedCharacters,
        selectedWorld,
      }),
    [
      selectedCharIds,
      startLocId,
      startInPartyIds,
      draftNpcParties,
      charLocationMap,
      selectedCharacters,
      selectedWorld,
    ]
  );
  const coLocatedCharacters = useMemo(
    () => getCoLocatedCharacters(selectedCharacters, effectiveLocations, startLocId),
    [selectedCharacters, effectiveLocations, startLocId]
  );

  useEffect(() => {
    const next = reconcileOpeningFocus({
      currentFocus: startFocus,
      currentFocusCharId: focusCharId,
      coLocatedCharacters,
    });
    if (next.startFocus !== startFocus) setStartFocus(next.startFocus);
    if (next.focusCharId !== focusCharId) setFocusCharId(next.focusCharId);
  }, [coLocatedCharacters, startFocus, focusCharId]);

  const recommendedNarrativeVoice = resolveDefaultNarrativeVoice(
    selectedCharIds.length,
    startFocus
  );
  const effectiveNarrativeVoice: NarrativeVoice =
    hasManualVoiceOverride && narrativeVoiceOverride !== null
      ? narrativeVoiceOverride
      : recommendedNarrativeVoice;

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useModalDialog({
    isOpen: true,
    onClose,
    disableEscape: isSubmitting,
    dialogRef,
  });

  const resetNpcBuilder = (defaultLocId: string) => {
    setShowNpcBuilder(false);
    setNpcBuilderMemberIds([]);
    setNpcBuilderLocationId(defaultLocId);
    setHasManualNpcBuilderLocation(false);
    setNpcBuilderLeaderId("");
    setNpcBuilderName("");
    setNpcBuilderGoal("");
    setNpcBuilderRoutine(null);
    if (suggestingKey === "builder") {
      suggestTokenRef.current += 1;
      setSuggestingKey(null);
    }
    clearRoutineSuggestUiKey("builder");
  };

  const openNpcBuilder = () => {
    setShowNpcBuilder(true);
    setNpcBuilderMemberIds([]);
    setNpcBuilderLocationId(startLocId);
    setHasManualNpcBuilderLocation(false);
    setNpcBuilderLeaderId("");
    setNpcBuilderName("");
    setNpcBuilderGoal("");
  };

  const handleChangeBuilderLocationId = (id: string) => {
    setHasManualNpcBuilderLocation(true);
    setNpcBuilderLocationId(id);
  };

  const handleWorldChange = (worldId: string) => {
    setSelectedWorldId(worldId);
    setCharWorldFilter("");
    const w = selectableWorlds.find((item) => item.id === worldId);
    if (w) {
      worldEpochRef.current += 1;
      suggestTokenRef.current += 1;
      setSuggestingKey(null);
      setSuggestErrors({});
      setSuggestRationales({});
      if (!hasUserEditedName) {
        const nextPrefix = getRandomPrefix();
        setActivePrefix(nextPrefix);
        setCampaignName(`${nextPrefix} ${w.name}`);
      }
      const nextStartLoc = getPlayerStartingLocation(w);
      const nextStartId = nextStartLoc?.id ?? "";
      const reconciled = reconcileStateOnWorldChange({
        world: w,
        charLocationMap,
        draftNpcParties,
        charRoutines,
        characters: selectableCharacters,
      });
      setCharLocationMap(reconciled.charLocationMap);
      setDraftNpcParties(reconciled.draftNpcParties);
      setCharRoutines(reconciled.charRoutines);
      setRoutineSpeedDrafts({});
      setOpenRoutineKey(null);
      resetNpcBuilder(nextStartId);
    }
  };

  const runRoutineSuggest = async (
    targetKey: string,
    payload: MovementPlanSuggestPayload,
    apply: (routine: DraftStartingRoutine, speedStr: string) => void
  ) => {
    if (
      !selectedWorld ||
      !canConfigureStartingRoutines ||
      suggestingKey ||
      isSubmitting
    ) {
      return;
    }
    const suggestFn =
      onSuggestMovementPlan ??
      ((worldId: string, body: MovementPlanSuggestPayload) =>
        api.suggestWorldMovementPlan(worldId, body));
    const token = ++suggestTokenRef.current;
    const epoch = worldEpochRef.current;
    setSuggestingKey(targetKey);
    setSuggestErrors((prev) => {
      if (!(targetKey in prev)) return prev;
      const copy = { ...prev };
      delete copy[targetKey];
      return copy;
    });
    setSuggestRationales((prev) => {
      if (!(targetKey in prev)) return prev;
      const copy = { ...prev };
      delete copy[targetKey];
      return copy;
    });
    try {
      const res = await suggestFn(selectedWorld.id, payload);
      if (suggestTokenRef.current !== token || worldEpochRef.current !== epoch) {
        return;
      }
      const spawnSet = new Set(availableSpawnLocations.map((l) => l.id));
      const cleaned = sortRoutineEntries(
        (res.routine_entries ?? [])
          .filter(
            (e) =>
              spawnSet.has(e.location_id) &&
              Boolean(normalizeRoutineHhmm(e.target_time))
          )
          .map((e) => ({
            target_time: normalizeRoutineHhmm(e.target_time)!,
            location_id: e.location_id,
            label: e.label ?? null,
          }))
      );
      if (cleaned.length === 0) {
        setSuggestErrors((prev) => ({
          ...prev,
          [targetKey]: "Suggested routine had no valid starting locations.",
        }));
        return;
      }
      const effSpeed = clampRoutineSpeed(String(res.unit_speed_modifier ?? 1.0));
      apply(
        { routine_entries: cleaned, unit_speed_modifier: effSpeed },
        String(effSpeed)
      );
      if (res.rationale?.trim()) {
        setSuggestRationales((prev) => ({
          ...prev,
          [targetKey]: res.rationale.trim(),
        }));
      }
    } catch (err) {
      if (suggestTokenRef.current === token && worldEpochRef.current === epoch) {
        setSuggestErrors((prev) => ({
          ...prev,
          [targetKey]: err instanceof Error ? err.message : String(err),
        }));
      }
    } finally {
      if (suggestTokenRef.current === token && worldEpochRef.current === epoch) {
        setSuggestingKey(null);
      }
    }
  };

  const syncAutoNpcBuilderLocation = (nextMembers: readonly string[]) => {
    if (!showNpcBuilder || hasManualNpcBuilderLocation) return;
    const memberChars = nextMembers
      .map((id) => charById.get(id))
      .filter((c): c is CharacterRecord => Boolean(c));
    const sharedDefault = resolveSharedDefaultLocationId(
      memberChars,
      selectedWorld,
      charStartingLocs
    );
    setNpcBuilderLocationId(sharedDefault || startLocId);
  };

  const handleToggleChar = (charId: string) => {
    const exists = selectedCharIds.includes(charId);
    const nextSelected = exists
      ? selectedCharIds.filter((id) => id !== charId)
      : [...selectedCharIds, charId];
    setSelectedCharIds(nextSelected);
    if (exists) {
      const reconciled = reconcileStateOnCharDeselect({
        charId,
        startInPartyIds,
        charLocationMap,
        draftNpcParties,
        charRoutines,
      });
      setStartInPartyIds(reconciled.startInPartyIds);
      setCharLocationMap(reconciled.charLocationMap);
      setDraftNpcParties(reconciled.draftNpcParties);
      setCharRoutines(reconciled.charRoutines);
      if (openRoutineKey === `solo:${charId}`) setOpenRoutineKey(null);
      clearRoutineSuggestUiKey(`solo:${charId}`);
      const nextBuilder = npcBuilderMemberIds.filter((id) => id !== charId);
      setNpcBuilderMemberIds(nextBuilder);
      if (npcBuilderLeaderId === charId) {
        setNpcBuilderLeaderId(nextBuilder[0] ?? "");
      }
      syncAutoNpcBuilderLocation(nextBuilder);
    }
  };

  const assignedToAnyPartyIds = useMemo(() => {
    const set = new Set<string>(startInPartyIds);
    for (const p of draftNpcParties) {
      for (const mid of p.member_ids) set.add(mid);
    }
    return set;
  }, [startInPartyIds, draftNpcParties]);

  const soloCharacters = useMemo(
    () => selectedCharacters.filter((c) => !assignedToAnyPartyIds.has(c.id)),
    [selectedCharacters, assignedToAnyPartyIds]
  );

  const focusedCharacter =
    coLocatedCharacters.find((c) => c.id === focusCharId) ||
    coLocatedCharacters[0] ||
    null;

  const toggleBuilderMember = (cid: string) => {
    const nextMembers = npcBuilderMemberIds.includes(cid)
      ? npcBuilderMemberIds.filter((id) => id !== cid)
      : [...npcBuilderMemberIds, cid];
    setNpcBuilderMemberIds(nextMembers);
    if (!nextMembers.includes(npcBuilderLeaderId)) {
      setNpcBuilderLeaderId(nextMembers[0] ?? "");
    }
    syncAutoNpcBuilderLocation(nextMembers);
  };

  const handleTogglePlayerPartyMember = (charId: string, checked: boolean) => {
    const nextStartInParty = checked
      ? startInPartyIds.includes(charId)
        ? startInPartyIds
        : [...startInPartyIds, charId]
      : startInPartyIds.filter((id) => id !== charId);
    setStartInPartyIds(nextStartInParty);
    if (checked) {
      setCharLocationMap((prev) => {
        const copy = { ...prev };
        delete copy[charId];
        return copy;
      });
      setCharRoutines((prev) => {
        const copy = { ...prev };
        delete copy[charId];
        return copy;
      });
      if (openRoutineKey === `solo:${charId}`) setOpenRoutineKey(null);
      clearRoutineSuggestUiKey(`solo:${charId}`);
      const nextAssigned = new Set<string>(nextStartInParty);
      for (const p of draftNpcParties) {
        for (const mid of p.member_ids) nextAssigned.add(mid);
      }
      const remainingCandidateCount = selectedCharacters.filter(
        (sc) => !nextAssigned.has(sc.id)
      ).length;
      if (showNpcBuilder && remainingCandidateCount < 2) {
        resetNpcBuilder(npcBuilderLocationId || startLocId);
      } else {
        const reconciledBuilder = reconcileNpcBuilderOnAssignToPlayerParty({
          charId,
          npcBuilderMemberIds,
          npcBuilderLeaderId,
        });
        setNpcBuilderMemberIds(reconciledBuilder.npcBuilderMemberIds);
        setNpcBuilderLeaderId(reconciledBuilder.npcBuilderLeaderId);
        syncAutoNpcBuilderLocation(reconciledBuilder.npcBuilderMemberIds);
      }
    }
  };

  const handleSaveNpcParty = () => {
    const eligibleMembers = npcBuilderMemberIds.filter(
      (id) => !assignedToAnyPartyIds.has(id)
    );
    if (eligibleMembers.length < 2) return;
    const effectiveLocId = npcBuilderLocationId || startLocId;
    const leaderId = eligibleMembers.includes(npcBuilderLeaderId)
      ? npcBuilderLeaderId
      : eligibleMembers[0];
    draftNpcPartySeqRef.current += 1;
    const nextParty: DraftStartingNpcParty = {
      id: createDraftNpcPartyId(draftNpcPartySeqRef.current),
      member_ids: [...eligibleMembers],
      location_id: effectiveLocId,
      leader_id: leaderId,
      name: npcBuilderName.trim(),
      shared_goal: npcBuilderGoal.trim(),
      routine:
        canConfigureStartingRoutines && npcBuilderRoutine
          ? {
              routine_entries: npcBuilderRoutine.routine_entries,
              unit_speed_modifier: clampRoutineSpeed(
                routineSpeedDrafts.builder ?? String(npcBuilderRoutine.unit_speed_modifier)
              ),
            }
          : null,
    };
    setDraftNpcParties((prev) => [...prev, nextParty]);
    setCharLocationMap((prev) => {
      const copy = { ...prev };
      for (const mid of nextParty.member_ids) delete copy[mid];
      return copy;
    });
    setCharRoutines((prev) => {
      const copy = { ...prev };
      for (const mid of nextParty.member_ids) delete copy[mid];
      return copy;
    });
    for (const mid of nextParty.member_ids) {
      clearRoutineSuggestUiKey(`solo:${mid}`);
      if (openRoutineKey === `solo:${mid}`) setOpenRoutineKey(null);
    }
    resetNpcBuilder(startLocId);
  };

  const handleRemoveNpcParty = (partyId: string) => {
    setDraftNpcParties((prev) => prev.filter((p) => p.id !== partyId));
    clearRoutineSuggestUiKey(`party:${partyId}`);
    if (openRoutineKey === `party:${partyId}`) setOpenRoutineKey(null);
  };

  const handleSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    const result = buildCreateCampaignPayload({
      worldId: selectedWorld?.id || "",
      worldName: selectedWorld?.name ?? "World",
      selectedWorld,
      activePrefix,
      campaignName,
      selectableCharacters,
      selectedCharIds,
      startInPartyIds,
      draftNpcParties,
      availableSpawnLocations,
      startLocId,
      charLocationMap,
      charRoutines,
      startFocus,
      focusCharId,
      selectedPersonaId: selectedPersona ? selectedPersona.id : undefined,
      canConfigureStartingRoutines,
      effectiveNarrativeVoice,
    });
    if ("error" in result) {
      setErrorMsg(result.error);
      return;
    }

    setIsSubmitting(true);
    setErrorMsg(null);
    try {
      await onCreate(result);
      onClose();
    } catch (err: unknown) {
      const msg =
        err instanceof Error
          ? err.message
          : typeof err === "object" &&
              err !== null &&
              "message" in err &&
              typeof (err as { message?: unknown }).message === "string"
            ? (err as { message: string }).message
            : null;
      setErrorMsg(msg || "Failed to start campaign.");
      setIsSubmitting(false);
    }
  };

  const coLocatedParties = draftNpcParties.filter(
    (p) => (p.location_id || startLocId) === startLocId
  );
  const offScreenCharacters = selectedCharacters.filter(
    (c) => (effectiveLocations[c.id] || startLocId) !== startLocId
  );

  return {
    dialogRef,
    titleId,
    step,
    setStep,
    selectableWorlds,
    selectableCharacters,
    selectedWorldId,
    selectedWorld,
    campaignName,
    setCampaignName,
    setHasUserEditedName,
    selectedPersonaId,
    setSelectedPersonaId,
    selectedPersona,
    selectedCharIds,
    charSearch,
    setCharSearch,
    setCharWorldFilter,
    selectableWorldMap,
    charWorldFilterOptions,
    effectiveCharWorldFilter,
    visibleSelectableCharacters,
    toggleStep2WorldFilter,
    startInPartyIds,
    draftNpcParties,
    setDraftNpcParties,
    charLocationMap,
    setCharLocationMap,
    showNpcBuilder,
    setShowNpcBuilder,
    npcBuilderMemberIds,
    setNpcBuilderMemberIds,
    npcBuilderLocationId,
    setNpcBuilderLocationId,
    npcBuilderLeaderId,
    setNpcBuilderLeaderId,
    npcBuilderName,
    setNpcBuilderName,
    npcBuilderGoal,
    setNpcBuilderGoal,
    npcBuilderRoutine,
    setNpcBuilderRoutine,
    charRoutines,
    setCharRoutines,
    routineSpeedDrafts,
    setRoutineSpeedDrafts,
    openRoutineKey,
    setOpenRoutineKey,
    suggestingKey,
    suggestErrors,
    suggestRationales,
    clearRoutineSuggestUiKey,
    startingLoc,
    startLocId,
    charStartingLocs,
    availableSpawnLocations,
    canConfigureStartingRoutines,
    hasInvalidDraftRoutines,
    hasWorldStartMsg,
    startFocus,
    setStartFocus,
    setFocusCharId,
    setHasManualVoiceOverride,
    setNarrativeVoiceOverride,
    showProsePreview,
    setShowProsePreview,
    selectedCharacters,
    charById,
    locById,
    effectiveLocations,
    coLocatedCharacters,
    recommendedNarrativeVoice,
    effectiveNarrativeVoice,
    isSubmitting,
    errorMsg,
    soloCharacters,
    focusedCharacter,
    coLocatedParties,
    offScreenCharacters,
    resetNpcBuilder,
    openNpcBuilder,
    handleChangeBuilderLocationId,
    handleWorldChange,
    runRoutineSuggest,
    handleToggleChar,
    toggleBuilderMember,
    handleTogglePlayerPartyMember,
    handleSaveNpcParty,
    handleRemoveNpcParty,
    handleSubmit,
  };
}
