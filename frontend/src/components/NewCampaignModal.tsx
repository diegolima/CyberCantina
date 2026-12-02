import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { useModalDialog } from "../hooks/useModalDialog";
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  ChevronDown,
  ChevronUp,
  Clock,
  FolderPlus,
  Globe,
  Loader2,
  Lock,
  MapPin,
  Plus,
  Search,
  Sparkles,
  Trash2,
  User,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import { api } from "../api";
import {
  CharacterRecord,
  CreateCampaignPayload,
  MovementPlanSuggestPayload,
  MovementPlanSuggestResponse,
  NarrativeVoice,
  PersonaRecord,
  RoutineEntry,
  WorldRecord,
} from "../types";
import {
  hasDuplicateRoutineTimes,
  hasInvalidRoutineTimes,
  isWorldClockParseable,
  normalizeRoutineHhmm,
  sortRoutineEntries,
} from "../utils/movementHelpers";

function clampRoutineSpeed(raw: string): number {
  const parsed = Number(raw);
  if (!Number.isFinite(parsed) || parsed <= 0) return 1.0;
  return Math.max(0.25, Math.min(10, parsed));
}
import { RoutineStopsEditor } from "./party/RoutineStopsEditor";
import { CharacterWorldBadge } from "./shared/CharacterWorldBadge";
import { WorldFilterSelect } from "./shared/WorldFilterSelect";
import {
  buildCharacterWorldFilterOptions,
  buildWorldMap,
  type CharacterWorldFilterValue,
  filterCharactersWithWorld,
  prioritizeCharactersByWorld,
  resolveEffectiveWorldFilter,
} from "../utils/characterWorldFilter";
import {
  createDraftNpcPartyId,
  type DraftStartingNpcParty,
  type DraftStartingRoutine,
  getCharacterStartingLocations,
  getCoLocatedCharacters,
  getPlayerStartingLocation,
  reconcileNpcBuilderOnAssignToPlayerParty,
  reconcileOpeningFocus,
  reconcileStateOnCharDeselect,
  reconcileStateOnWorldChange,
  resolveCharacterEffectiveLocations,
  sanitizeDraftNpcParties,
  toCharacterRoutinesPayload,
  toStartingNpcPartyPayload,
} from "./newCampaignHelpers";

export type CampaignWizardStep = 1 | 2 | 3 | 4;

export const CAMPAIGN_PREFIXES: readonly string[] = [
  "Chronicles of",
  "Adventures in",
  "Tales from",
  "Shadows of",
  "Echoes of",
  "Journey through",
  "Legends of",
  "Secrets of",
  "The Fall of",
  "Whispers of",
] as const;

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

function getRandomPrefix(): string {
  const idx = Math.floor(Math.random() * CAMPAIGN_PREFIXES.length);
  return CAMPAIGN_PREFIXES[idx];
}

export function resolveInitialWorldId(
  worlds: readonly WorldRecord[],
  initialWorldId?: string
): string {
  const selectable = worlds.filter((w) => !w.pending_deletion);
  if (initialWorldId && selectable.some((w) => w.id === initialWorldId)) {
    return initialWorldId;
  }
  return selectable[0]?.id ?? "";
}

export function resolveInitialPersonaId(
  personas: readonly PersonaRecord[],
  initialPersonaId?: string
): string {
  if (initialPersonaId && personas.some((p) => p.id === initialPersonaId)) {
    return initialPersonaId;
  }
  return personas[0]?.id ?? "";
}

export function resolveInitialCharacterIds(
  characters: readonly CharacterRecord[],
  initialCharacterId?: string
): string[] {
  const selectable = characters.filter((c) => !c.pending_deletion);
  if (initialCharacterId && selectable.some((c) => c.id === initialCharacterId)) {
    return [initialCharacterId];
  }
  return selectable.length > 0 ? [selectable[0].id] : [];
}

export function resolveDefaultNarrativeVoice(
  charCount: number,
  startFocus: "world" | "character"
): NarrativeVoice {
  return charCount === 1 && startFocus === "character"
    ? "first_person"
    : "storyteller";
}

export const NewCampaignModal: React.FC<NewCampaignModalProps> = ({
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
  onOpenPersonaModal,
}) => {
  const selectableWorlds = useMemo(
    () => worlds.filter((w) => !w.pending_deletion),
    [worlds]
  );
  const selectableCharacters = useMemo(
    () => characters.filter((c) => !c.pending_deletion),
    [characters]
  );

  const [step, setStep] = useState<CampaignWizardStep>(initialStep);

  // --- Step 1 State: World, Persona, Name ---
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

  // --- Step 2 State: Characters ---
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

  // --- Step 3 State: Starting Locations & Parties ---
  const [startInPartyIds, setStartInPartyIds] = useState<string[]>([]);
  const [draftNpcParties, setDraftNpcParties] = useState<DraftStartingNpcParty[]>([]);
  const [charLocationMap, setCharLocationMap] = useState<Record<string, string>>({});

  // Inline NPC Party Builder state
  const [showNpcBuilder, setShowNpcBuilder] = useState(false);
  const [npcBuilderMemberIds, setNpcBuilderMemberIds] = useState<string[]>([]);
  const [npcBuilderLocationId, setNpcBuilderLocationId] = useState<string>("");
  const [npcBuilderLeaderId, setNpcBuilderLeaderId] = useState<string>("");
  const [npcBuilderName, setNpcBuilderName] = useState<string>("");
  const [npcBuilderGoal, setNpcBuilderGoal] = useState<string>("");
  const [npcBuilderRoutine, setNpcBuilderRoutine] = useState<DraftStartingRoutine | null>(null);
  const [charRoutines, setCharRoutines] = useState<Record<string, DraftStartingRoutine>>({});
  const [routineSpeedDrafts, setRoutineSpeedDrafts] = useState<Record<string, string>>({});
  const [openRoutineKey, setOpenRoutineKey] = useState<string | null>(null);
  const [suggestingKey, setSuggestingKey] = useState<string | null>(null);
  const [suggestErrors, setSuggestErrors] = useState<Record<string, string>>({});
  const [suggestRationales, setSuggestRationales] = useState<Record<string, string>>({});
  const suggestTokenRef = useRef(0);
  const worldEpochRef = useRef(0);
  const draftNpcPartySeqRef = useRef(0);
  const clearRoutineSuggestUiKey = (key: string) => {
    setSuggestErrors((prev) => {
      if (!(key in prev)) return prev;
      const copy = { ...prev };
      delete copy[key];
      return copy;
    });
    setSuggestRationales((prev) => {
      if (!(key in prev)) return prev;
      const copy = { ...prev };
      delete copy[key];
      return copy;
    });
    setRoutineSpeedDrafts((prev) => {
      if (!(key in prev)) return prev;
      const copy = { ...prev };
      delete copy[key];
      return copy;
    });
  };

  // --- Step 4 State: Focus & Preview ---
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
  }, [canConfigureStartingRoutines, showNpcBuilder, npcBuilderRoutine, draftNpcParties, charRoutines]);
  const hasWorldStartMsg = Boolean(startingLoc?.starting_message?.trim());

  const [startFocus, setStartFocus] = useState<"world" | "character">(() =>
    hasWorldStartMsg ? "world" : "character"
  );
  const [focusCharId, setFocusCharId] = useState<string>(() =>
    selectedCharIds[0] || (selectableCharacters[0]?.id ?? "")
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
      }),
    [selectedCharIds, startLocId, startInPartyIds, draftNpcParties, charLocationMap]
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
    if (next.startFocus !== startFocus) {
      setStartFocus(next.startFocus);
    }
    if (next.focusCharId !== focusCharId) {
      setFocusCharId(next.focusCharId);
    }
  }, [coLocatedCharacters, startFocus, focusCharId]);

  const recommendedNarrativeVoice = resolveDefaultNarrativeVoice(
    selectedCharIds.length,
    startFocus
  );
  const effectiveNarrativeVoice: NarrativeVoice =
    hasManualVoiceOverride && narrativeVoiceOverride !== null
      ? narrativeVoiceOverride
      : recommendedNarrativeVoice;

  // --- Submission State ---
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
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
    setNpcBuilderLeaderId("");
    setNpcBuilderName("");
    setNpcBuilderGoal("");
    setNpcBuilderRoutine(null);
    if (suggestingKey === "builder") {
      suggestTokenRef.current += 1;
      setSuggestingKey(null);
    }
    setSuggestErrors((prev) => {
      if (!("builder" in prev)) return prev;
      const copy = { ...prev };
      delete copy.builder;
      return copy;
    });
    setSuggestRationales((prev) => {
      if (!("builder" in prev)) return prev;
      const copy = { ...prev };
      delete copy.builder;
      return copy;
    });
    setRoutineSpeedDrafts((prev) => {
      if (!("builder" in prev)) return prev;
      const copy = { ...prev };
      delete copy.builder;
      return copy;
    });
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
    if (!selectedWorld || !canConfigureStartingRoutines || suggestingKey || isSubmitting) {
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
      if (suggestTokenRef.current !== token || worldEpochRef.current !== epoch) return;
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
      setNpcBuilderMemberIds((prev) => {
        const nextBuilder = prev.filter((id) => id !== charId);
        if (npcBuilderLeaderId === charId) {
          setNpcBuilderLeaderId(nextBuilder[0] ?? "");
        }
        return nextBuilder;
      });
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

  const npcPartyCandidateChars = soloCharacters;

  const focusedCharacter =
    coLocatedCharacters.find((c) => c.id === focusCharId) ||
    coLocatedCharacters[0] ||
    null;

  const toggleBuilderMember = (cid: string) => {
    setNpcBuilderMemberIds((prev) => {
      const next = prev.includes(cid)
        ? prev.filter((id) => id !== cid)
        : [...prev, cid];
      if (!next.includes(npcBuilderLeaderId)) {
        setNpcBuilderLeaderId(next[0] ?? "");
      }
      return next;
    });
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
      for (const mid of nextParty.member_ids) {
        delete copy[mid];
      }
      return copy;
    });
    setCharRoutines((prev) => {
      const copy = { ...prev };
      for (const mid of nextParty.member_ids) {
        delete copy[mid];
      }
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
    const effectiveWorldId = selectedWorld?.id || "";
    if (!effectiveWorldId) {
      setErrorMsg("Please select a world.");
      return;
    }
    const effectiveCharIds = selectedCharIds.filter((cid) =>
      selectableCharacters.some((c) => c.id === cid)
    );
    if (effectiveCharIds.length === 0) {
      setErrorMsg("Please select at least one character in Step 2.");
      return;
    }

    const finalName =
      campaignName.trim() || `${activePrefix} ${selectedWorld?.name ?? "World"}`;
    const effectiveStartInPartyIds = startInPartyIds.filter((cid) =>
      effectiveCharIds.includes(cid)
    );
    const sanitizedNpcParties = sanitizeDraftNpcParties({
      draftNpcParties,
      validCharIds: new Set(effectiveCharIds),
      excludedCharIds: new Set(effectiveStartInPartyIds),
      allowedLocIds: new Set(availableSpawnLocations.map((l) => l.id)),
      fallbackLocId: startLocId,
    });
    const effectiveLocationsPayload = resolveCharacterEffectiveLocations({
      selectedCharIds: effectiveCharIds,
      startLocId,
      startInPartyIds: effectiveStartInPartyIds,
      draftNpcParties: sanitizedNpcParties,
      charLocationMap,
    });
    const coLocatedIds = new Set(
      effectiveCharIds.filter(
        (cid) => (effectiveLocationsPayload[cid] || startLocId) === startLocId
      )
    );
    const effectiveFocus: "world" | "character" =
      startFocus === "character" && coLocatedIds.size > 0 ? "character" : "world";
    const effectiveFocusCharId =
      effectiveFocus === "character" && coLocatedIds.has(focusCharId)
        ? focusCharId
        : effectiveFocus === "character"
          ? effectiveCharIds.find((cid) => coLocatedIds.has(cid)) ?? effectiveCharIds[0]
          : effectiveCharIds[0];

    const allowedSpawnLocIds = new Set(availableSpawnLocations.map((l) => l.id));
    const claimedPartyMembers = new Set<string>(effectiveStartInPartyIds);
    for (const p of sanitizedNpcParties) {
      for (const mid of p.member_ids) claimedPartyMembers.add(mid);
    }
    const soloParticipantIds = new Set(
      effectiveCharIds.filter((cid) => !claimedPartyMembers.has(cid))
    );
    const characterRoutinesPayload = toCharacterRoutinesPayload({
      charRoutines,
      soloCharIds: soloParticipantIds,
      allowedLocIds: allowedSpawnLocIds,
      routinesSupported: canConfigureStartingRoutines,
    });

    setIsSubmitting(true);
    setErrorMsg(null);
    try {
      await onCreate({
        name: finalName,
        world_id: effectiveWorldId,
        character_id: effectiveFocusCharId,
        character_ids: effectiveCharIds,
        start_focus: effectiveFocus,
        focus_character_id: effectiveFocusCharId,
        persona_id: selectedPersona ? selectedPersona.id : undefined,
        character_locations: effectiveLocationsPayload,
        start_in_party_character_ids: effectiveStartInPartyIds,
        starting_npc_parties: toStartingNpcPartyPayload(
          sanitizedNpcParties,
          allowedSpawnLocIds,
          canConfigureStartingRoutines
        ),
        character_routines: characterRoutinesPayload,
        narrative_voice: effectiveNarrativeVoice,
      });
      onClose();
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to start campaign.");
      setIsSubmitting(false);
    }
  };

  const coLocatedParties = draftNpcParties.filter(
    (p) => (p.location_id || startLocId) === startLocId
  );
  const offScreenCharacters = selectedCharacters.filter(
    (c) => (effectiveLocations[c.id] || startLocId) !== startLocId
  );

  return (
    <div
      className="modal-backdrop"
      onClick={() => {
        if (!isSubmitting) onClose();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="modal-panel"
        style={{
          width: "min(660px, 95vw)",
          maxHeight: "92vh",
          display: "flex",
          flexDirection: "column",
          position: "relative",
          overflow: "hidden",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* Preparing Campaign Loading Overlay */}
        {isSubmitting && (
          <div
            style={{
              position: "absolute",
              inset: 0,
              background: "rgba(10, 14, 23, 0.88)",
              backdropFilter: "blur(4px)",
              zIndex: 50,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: 14,
              padding: 24,
              textAlign: "center",
            }}
          >
            <Loader2
              size={36}
              color="var(--accent-emerald)"
              className="spin"
              style={{ animation: "spin 1.2s linear infinite" }}
            />
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <span
                style={{
                  fontSize: "1.05rem",
                  fontWeight: 600,
                  color: "var(--text-primary)",
                }}
              >
                Preparing campaign...
              </span>
              <span
                style={{
                  fontSize: "0.82rem",
                  color: "var(--text-secondary)",
                  maxWidth: 380,
                  lineHeight: 1.45,
                }}
              >
                {startFocus === "world"
                  ? "Staging participant characters into their starting locations. This may take a few moments."
                  : "Initializing world timeline snapshots and baseline states."}
              </span>
            </div>
          </div>
        )}

        {/* Modal Header */}
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--accent-emerald)" }}>
            <FolderPlus size={18} />
            <span id={titleId} style={{ fontWeight: 600 }}>Launch Campaign</span>
          </div>

          {/* 4-Step Badges */}
          <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap" }}>
            <button
              type="button"
              className={`badge ${step === 1 ? "badge--active" : ""}`}
              onClick={() => !isSubmitting && setStep(1)}
              style={{
                cursor: isSubmitting ? "default" : "pointer",
                background: step === 1 ? "var(--accent-emerald)" : "rgba(255, 255, 255, 0.05)",
                color: step === 1 ? "#000" : "var(--text-secondary)",
                fontSize: "0.7rem",
                padding: "2px 7px",
              }}
            >
              1. Setup
            </button>
            <button
              type="button"
              className={`badge ${step === 2 ? "badge--active" : ""}`}
              onClick={() => !isSubmitting && setStep(2)}
              style={{
                cursor: isSubmitting ? "default" : "pointer",
                background: step === 2 ? "var(--accent-emerald)" : "rgba(255, 255, 255, 0.05)",
                color: step === 2 ? "#000" : "var(--text-secondary)",
                fontSize: "0.7rem",
                padding: "2px 7px",
              }}
            >
              2. Characters ({selectedCharIds.length})
            </button>
            <button
              type="button"
              className={`badge ${step === 3 ? "badge--active" : ""}`}
              onClick={() => {
                if (!isSubmitting && selectedCharIds.length > 0) setStep(3);
              }}
              disabled={selectedCharIds.length === 0}
              style={{
                cursor: selectedCharIds.length > 0 && !isSubmitting ? "pointer" : "not-allowed",
                background: step === 3 ? "var(--accent-emerald)" : "rgba(255, 255, 255, 0.05)",
                color: step === 3 ? "#000" : "var(--text-secondary)",
                opacity: selectedCharIds.length === 0 ? 0.5 : 1,
                fontSize: "0.7rem",
                padding: "2px 7px",
              }}
            >
              3. Locations &amp; Parties
            </button>
            <button
              type="button"
              className={`badge ${step === 4 ? "badge--active" : ""}`}
              onClick={() => {
                if (!isSubmitting && selectedCharIds.length > 0) setStep(4);
              }}
              disabled={selectedCharIds.length === 0}
              style={{
                cursor: selectedCharIds.length > 0 && !isSubmitting ? "pointer" : "not-allowed",
                background: step === 4 ? "var(--accent-emerald)" : "rgba(255, 255, 255, 0.05)",
                color: step === 4 ? "#000" : "var(--text-secondary)",
                opacity: selectedCharIds.length === 0 ? 0.5 : 1,
                fontSize: "0.7rem",
                padding: "2px 7px",
              }}
            >
              4. Opening Scene
            </button>
          </div>

          <button type="button" className="btn" onClick={onClose} disabled={isSubmitting}>
            <X size={15} />
          </button>
        </div>

        {/* Modal Body / Steps */}
        <div
          className="modal-body"
          style={{
            flex: 1,
            overflowY: "auto",
            padding: "16px 20px",
            display: "flex",
            flexDirection: "column",
            gap: 16,
          }}
        >
          {errorMsg && (
            <div
              style={{
                color: "#fda4af",
                fontSize: "0.82rem",
                background: "rgba(239, 68, 68, 0.12)",
                border: "1px solid rgba(239, 68, 68, 0.3)",
                padding: "8px 12px",
                borderRadius: 6,
                display: "flex",
                alignItems: "center",
                gap: 8,
              }}
            >
              <AlertCircle size={14} color="#fda4af" />
              <span>{errorMsg}</span>
            </div>
          )}

          {/* STEP 1: CAMPAIGN BASICS (NAME, WORLD, PERSONA) */}
          {step === 1 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div>
                <label style={{ fontSize: "0.82rem", fontWeight: 600, display: "block", marginBottom: 4 }}>
                  Campaign Title
                </label>
                <input
                  type="text"
                  className="field-input"
                  value={campaignName}
                  onChange={(e) => {
                    setCampaignName(e.target.value);
                    setHasUserEditedName(true);
                  }}
                  placeholder="e.g. Chronicles of The Sprawl"
                  required
                />
              </div>

              <div>
                <label style={{ fontSize: "0.82rem", fontWeight: 600, display: "block", marginBottom: 4 }}>
                  World Setting
                </label>
                <select
                  className="field-select"
                  value={selectedWorldId}
                  onChange={(e) => handleWorldChange(e.target.value)}
                  required
                >
                  {selectableWorlds.map((w) => (
                    <option key={w.id} value={w.id}>
                      {w.name} ({w.locations.length} locations)
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 4 }}>
                  <label style={{ fontSize: "0.82rem", fontWeight: 600, display: "flex", alignItems: "center", gap: 6 }}>
                    <UserCheck size={14} color="var(--accent-emerald)" />
                    Player Persona (Your Identity)
                  </label>
                  {onOpenPersonaModal && (
                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        onClose();
                        onOpenPersonaModal();
                      }}
                      style={{ fontSize: "0.72rem", padding: "2px 8px", display: "flex", alignItems: "center", gap: 4 }}
                    >
                      <Plus size={12} />
                      New Persona
                    </button>
                  )}
                </div>

                <select
                  className="field-select"
                  value={selectedPersonaId}
                  onChange={(e) => setSelectedPersonaId(e.target.value)}
                >
                  <option value="">None (Standard Anonymous Protagonist)</option>
                  {personas.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} {p.age ? `(Age ${p.age})` : ""} — {p.inventory?.length ?? 0} items, {p.lore_entries?.length ?? 0} lore
                    </option>
                  ))}
                </select>
              </div>

              {selectedPersona ? (
                <div
                  style={{
                    background: "rgba(16, 185, 129, 0.05)",
                    border: "1px solid rgba(16, 185, 129, 0.2)",
                    borderRadius: 6,
                    padding: "10px 12px",
                    fontSize: "0.78rem",
                    display: "flex",
                    flexDirection: "column",
                    gap: 6,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                      {selectedPersona.portrait_url && (
                        <img
                          src={selectedPersona.portrait_url}
                          alt={selectedPersona.name}
                          style={{
                            width: 28,
                            height: 28,
                            borderRadius: "50%",
                            objectFit: "cover",
                            border: "1px solid rgba(16, 185, 129, 0.4)",
                            flexShrink: 0,
                          }}
                        />
                      )}
                      <strong style={{ color: "var(--accent-emerald)" }}>{selectedPersona.name}</strong>
                    </div>
                    <span style={{ fontSize: "0.7rem", color: "var(--text-secondary)" }}>
                      Frozen snapshot for this campaign
                    </span>
                  </div>
                  <div style={{ color: "var(--text-secondary)", lineHeight: 1.4 }}>
                    {selectedPersona.tagline ||
                      selectedPersona.persona_bio ||
                      selectedPersona.build_and_height ||
                      (selectedPersona.distinctive_features?.length
                        ? selectedPersona.distinctive_features.join(", ")
                        : "") ||
                      selectedPersona.physical_appearance ||
                      "No persona description specified."}
                  </div>
                  <div style={{ display: "flex", gap: 12, marginTop: 2, color: "var(--text-muted)", fontSize: "0.72rem" }}>
                    <span>Equipped: {selectedPersona.equipped?.length ?? 0}</span>
                    <span style={{ display: "flex", alignItems: "center", gap: 3 }}>
                      <Lock size={10} /> Inventory: {selectedPersona.inventory?.length ?? 0}
                    </span>
                  </div>
                </div>
              ) : (
                <div
                  style={{
                    background: "rgba(255, 255, 255, 0.02)",
                    border: "1px dashed var(--border-subtle)",
                    borderRadius: 6,
                    padding: "8px 12px",
                    fontSize: "0.75rem",
                    color: "var(--text-muted)",
                  }}
                >
                  No persona selected. Running with the default anonymous protagonist view.
                </div>
              )}
            </div>
          )}

          {/* STEP 2: PARTICIPANT CHARACTERS */}
          {step === 2 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                <label style={{ fontSize: "0.82rem", fontWeight: 600, display: "flex", alignItems: "center", gap: 6 }}>
                  <Users size={14} color="var(--accent-emerald)" />
                  Select Characters to Include ({selectedCharIds.length} selected)
                </label>
                <span style={{ fontSize: "0.72rem", color: "var(--text-secondary)" }}>
                  At least 1 required
                </span>
              </div>

              {selectableCharacters.length > 0 && (
                <div className="character-filter-row">
                  <div className="ui-search-wrap" style={{ margin: 0 }}>
                    <Search size={13} className="ui-search-icon" />
                    <input
                      type="text"
                      className="ui-search-input ui-search-input--compact ui-search-input--cyan"
                      placeholder="Search characters, tags, or worlds..."
                      value={charSearch}
                      onChange={(e) => setCharSearch(e.target.value)}
                    />
                    {charSearch && (
                      <button
                        type="button"
                        className="ui-search-clear"
                        onClick={() => setCharSearch("")}
                        title="Clear search"
                        aria-label="Clear search"
                      >
                        <X size={12} />
                      </button>
                    )}
                  </div>
                  <WorldFilterSelect
                    compact
                    value={effectiveCharWorldFilter}
                    options={charWorldFilterOptions}
                    onChange={setCharWorldFilter}
                    highlightedWorldId={selectedWorldId}
                  />
                </div>
              )}

              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))",
                  gap: 8,
                  maxHeight: "360px",
                  overflowY: "auto",
                  paddingRight: 4,
                }}
              >
                {visibleSelectableCharacters.map((char) => {
                  const isSelected = selectedCharIds.includes(char.id);
                  const associatedWorld = char.world_id
                    ? selectableWorldMap.get(char.world_id)
                    : undefined;
                  return (
                    <div
                      key={char.id}
                      onClick={() => handleToggleChar(char.id)}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 10,
                        padding: "8px 10px",
                        borderRadius: 6,
                        border: isSelected
                          ? "1px solid var(--accent-emerald)"
                          : "1px solid var(--border-subtle)",
                        background: isSelected
                          ? "rgba(16, 185, 129, 0.08)"
                          : "rgba(255, 255, 255, 0.02)",
                        cursor: "pointer",
                        transition: "all 0.15s ease",
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onClick={(e) => e.stopPropagation()}
                        onChange={() => handleToggleChar(char.id)}
                        style={{ cursor: "pointer" }}
                      />
                      <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 3 }}>
                        <div
                          style={{
                            fontWeight: 600,
                            fontSize: "0.82rem",
                            color: isSelected ? "var(--accent-emerald)" : "var(--text-primary)",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {char.name}
                        </div>
                        <div
                          style={{
                            fontSize: "0.72rem",
                            color: "var(--text-secondary)",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                        >
                          {char.tagline || char.core_persona?.slice(0, 50) || "No description"}
                        </div>
                        {associatedWorld && (
                          <div style={{ display: "flex", alignItems: "center", gap: 4, flexWrap: "wrap" }}>
                            <CharacterWorldBadge
                              compact
                              worldId={associatedWorld.id}
                              worldName={associatedWorld.name}
                              active={effectiveCharWorldFilter === associatedWorld.id}
                              onToggle={toggleStep2WorldFilter}
                            />
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
                {selectableCharacters.length > 0 && visibleSelectableCharacters.length === 0 && (
                  <div
                    className="ui-empty-state ui-empty-state--compact ui-empty-state--dashed"
                    style={{ gridColumn: "1 / -1" }}
                  >
                    <div>
                      {charSearch.trim() && effectiveCharWorldFilter
                        ? `No characters matching "${charSearch}" in the selected world filter.`
                        : charSearch.trim()
                          ? `No characters matching "${charSearch}".`
                          : "No characters match the selected world filter."}
                    </div>
                    <div style={{ marginTop: 8 }}>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          setCharSearch("");
                          setCharWorldFilter("");
                        }}
                      >
                        Clear filters
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {selectedCharIds.length === 0 && (
                <div style={{ fontSize: "0.74rem", color: "#fda4af" }}>
                  Please select at least one character to participate in this campaign.
                </div>
              )}
            </div>
          )}

          {/* STEP 3: STARTING LOCATIONS & PARTIES */}
          {step === 3 && (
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
                      All selected characters are assigned to NPC parties.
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
                                onChange={(e) => {
                                  const checked = e.target.checked;
                                  const nextStartInParty = checked
                                    ? startInPartyIds.includes(c.id)
                                      ? startInPartyIds
                                      : [...startInPartyIds, c.id]
                                    : startInPartyIds.filter((id) => id !== c.id);
                                  setStartInPartyIds(nextStartInParty);
                                  if (checked) {
                                    setCharLocationMap((prev) => {
                                      const copy = { ...prev };
                                      delete copy[c.id];
                                      return copy;
                                    });
                                    setCharRoutines((prev) => {
                                      const copy = { ...prev };
                                      delete copy[c.id];
                                      return copy;
                                    });
                                    if (openRoutineKey === `solo:${c.id}`) {
                                      setOpenRoutineKey(null);
                                    }
                                    clearRoutineSuggestUiKey(`solo:${c.id}`);
                                    const nextAssigned = new Set<string>(nextStartInParty);
                                    for (const p of draftNpcParties) {
                                      for (const mid of p.member_ids) nextAssigned.add(mid);
                                    }
                                    const remainingCandidateCount =
                                      selectedCharacters.filter(
                                        (sc) => !nextAssigned.has(sc.id)
                                      ).length;
                                    if (showNpcBuilder && remainingCandidateCount < 2) {
                                      resetNpcBuilder(npcBuilderLocationId || startLocId);
                                    } else {
                                      const reconciledBuilder =
                                        reconcileNpcBuilderOnAssignToPlayerParty({
                                          charId: c.id,
                                          npcBuilderMemberIds,
                                          npcBuilderLeaderId,
                                        });
                                      setNpcBuilderMemberIds(
                                        reconciledBuilder.npcBuilderMemberIds
                                      );
                                      setNpcBuilderLeaderId(
                                        reconciledBuilder.npcBuilderLeaderId
                                      );
                                    }
                                  }
                                }}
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
                  {!showNpcBuilder && npcPartyCandidateChars.length >= 2 && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        setShowNpcBuilder(true);
                        setNpcBuilderMemberIds([]);
                        setNpcBuilderLocationId(startLocId);
                        setNpcBuilderLeaderId("");
                        setNpcBuilderName("");
                        setNpcBuilderGoal("");
                      }}
                    >
                      <Plus size={12} /> Create NPC Party
                    </button>
                  )}
                </div>

                {showNpcBuilder && (
                  <div className="party-card">
                    <div className="party-card-top">
                      <strong style={{ fontSize: "0.8rem" }}>New Starting NPC Party</strong>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => resetNpcBuilder(startLocId)}
                      >
                        Cancel
                      </button>
                    </div>
                    <div>
                      <div style={{ fontSize: "0.73rem", color: "var(--text-secondary)", marginBottom: 5 }}>
                        Select 2 or more unassigned characters:
                      </div>
                      <div className="party-checkbox-row">
                        {npcPartyCandidateChars.map((ch) => (
                          <label key={ch.id} className="party-checkbox-chip">
                            <input
                              type="checkbox"
                              checked={npcBuilderMemberIds.includes(ch.id)}
                              onChange={() => toggleBuilderMember(ch.id)}
                            />
                            <span>{ch.name}</span>
                          </label>
                        ))}
                      </div>
                    </div>

                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                      <div>
                        <label style={{ fontSize: "0.72rem", fontWeight: 600, display: "block", marginBottom: 3 }}>
                          Starting Location
                        </label>
                        {charStartingLocs.length > 0 ? (
                          <select
                            className="field-select"
                            value={npcBuilderLocationId || startLocId}
                            onChange={(e) => setNpcBuilderLocationId(e.target.value)}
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
                        <label style={{ fontSize: "0.72rem", fontWeight: 600, display: "block", marginBottom: 3 }}>
                          Party Leader
                        </label>
                        <select
                          className="field-select"
                          value={npcBuilderLeaderId}
                          disabled={npcBuilderMemberIds.length === 0}
                          onChange={(e) => setNpcBuilderLeaderId(e.target.value)}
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
                        <label style={{ fontSize: "0.72rem", fontWeight: 600, display: "block", marginBottom: 3 }}>
                          Party Name (Optional)
                        </label>
                        <input
                          type="text"
                          className="field-input"
                          maxLength={120}
                          placeholder="e.g. Harbor Watch Patrol"
                          value={npcBuilderName}
                          onChange={(e) => setNpcBuilderName(e.target.value)}
                        />
                      </div>
                      <div>
                        <label style={{ fontSize: "0.72rem", fontWeight: 600, display: "block", marginBottom: 3 }}>
                          Shared Objective (Optional)
                        </label>
                        <input
                          type="text"
                          className="field-input"
                          maxLength={300}
                          placeholder="e.g. Secure the relay"
                          value={npcBuilderGoal}
                          onChange={(e) => setNpcBuilderGoal(e.target.value)}
                        />
                      </div>
                    </div>

                    {canConfigureStartingRoutines && (
                      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, flexWrap: "wrap" }}>
                          <span style={{ fontSize: "0.72rem", fontWeight: 600, color: "var(--text-secondary)" }}>
                            Starting Daily Routine (Optional)
                          </span>
                          <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                            <button
                              type="button"
                              className="btn btn-sm movement-suggest-wand-btn"
                              disabled={
                                isSubmitting ||
                                Boolean(suggestingKey) ||
                                npcBuilderMemberIds.length < 2
                              }
                              onClick={() =>
                                void runRoutineSuggest(
                                  "builder",
                                  {
                                    unit_kind: "party",
                                    unit_name: npcBuilderName.trim() || null,
                                    member_ids: npcBuilderMemberIds,
                                    start_location_id: npcBuilderLocationId || startLocId,
                                    shared_goal: npcBuilderGoal.trim() || null,
                                    preferred_mode: "routine",
                                  },
                                  (routine, speedStr) => {
                                    setNpcBuilderRoutine(routine);
                                    setRoutineSpeedDrafts((prev) => ({
                                      ...prev,
                                      builder: speedStr,
                                    }));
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
                                  setNpcBuilderRoutine(null);
                                  clearRoutineSuggestUiKey("builder");
                                } else {
                                  const defStop =
                                    availableSpawnLocations.find(
                                      (l) => l.id !== (npcBuilderLocationId || startLocId)
                                    )?.id ?? availableSpawnLocations[0]?.id;
                                  if (defStop) {
                                    setNpcBuilderRoutine({
                                      routine_entries: [{ target_time: "09:00", location_id: defStop, label: null }],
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
                        {suggestErrors.builder && (
                          <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.72rem" }}>
                            {suggestErrors.builder}
                          </div>
                        )}
                        {suggestRationales.builder && (
                          <div className="movement-suggest-rationale">
                            {suggestRationales.builder}
                          </div>
                        )}
                        {npcBuilderRoutine && (
                          <RoutineStopsEditor
                            unitLabel={npcBuilderName.trim() || "New NPC Party"}
                            entries={npcBuilderRoutine.routine_entries}
                            speedInput={
                              routineSpeedDrafts.builder ??
                              String(npcBuilderRoutine.unit_speed_modifier)
                            }
                            onChangeEntries={(next: RoutineEntry[]) => {
                              if (next.length === 0) {
                                setNpcBuilderRoutine(null);
                                clearRoutineSuggestUiKey("builder");
                              } else {
                                setNpcBuilderRoutine({
                                  routine_entries: next,
                                  unit_speed_modifier: clampRoutineSpeed(
                                    routineSpeedDrafts.builder ??
                                      String(npcBuilderRoutine.unit_speed_modifier)
                                  ),
                                });
                              }
                            }}
                            onChangeSpeed={(raw) => {
                              setRoutineSpeedDrafts((prev) => ({ ...prev, builder: raw }));
                              const parsed = Number(raw);
                              if (Number.isFinite(parsed) && parsed > 0) {
                                setNpcBuilderRoutine({
                                  routine_entries: npcBuilderRoutine.routine_entries,
                                  unit_speed_modifier: Math.max(0.25, Math.min(10, parsed)),
                                });
                              }
                            }}
                            onBlurSpeed={() => {
                              const eff = clampRoutineSpeed(
                                routineSpeedDrafts.builder ??
                                  String(npcBuilderRoutine.unit_speed_modifier)
                              );
                              setRoutineSpeedDrafts((prev) => ({
                                ...prev,
                                builder: String(eff),
                              }));
                              setNpcBuilderRoutine({
                                routine_entries: npcBuilderRoutine.routine_entries,
                                unit_speed_modifier: eff,
                              });
                            }}
                            locations={availableSpawnLocations}
                            edges={selectedWorld?.edges ?? []}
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
                            (hasDuplicateRoutineTimes(npcBuilderRoutine!.routine_entries) ||
                              hasInvalidRoutineTimes(npcBuilderRoutine!.routine_entries)))
                        }
                        onClick={handleSaveNpcParty}
                      >
                        Add NPC Party
                      </button>
                    </div>
                  </div>
                )}

                {draftNpcParties.length === 0 && !showNpcBuilder ? (
                  <div className="party-card">
                    <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
                      {npcPartyCandidateChars.length < 2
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
                    return (
                      <div key={party.id} className="party-card">
                        <div className="party-card-top">
                          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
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
                            onClick={() => handleRemoveNpcParty(party.id)}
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
                        {canConfigureStartingRoutines && (() => {
                          const pKey = `party:${party.id}`;
                          const isOpen = openRoutineKey === pKey;
                          const stopCount = party.routine?.routine_entries.length ?? 0;
                          return (
                            <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 4 }}>
                              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  onClick={() => setOpenRoutineKey(isOpen ? null : pKey)}
                                >
                                  <Clock size={11} />
                                  {stopCount > 0 ? `Routine (${stopCount} stops)` : "Add Routine"}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-sm movement-suggest-wand-btn"
                                  disabled={isSubmitting || Boolean(suggestingKey)}
                                  onClick={() =>
                                    void runRoutineSuggest(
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
                                        setDraftNpcParties((prev) =>
                                          prev.map((p) =>
                                            p.id === party.id ? { ...p, routine } : p
                                          )
                                        );
                                        setRoutineSpeedDrafts((prev) => ({
                                          ...prev,
                                          [pKey]: speedStr,
                                        }));
                                        setOpenRoutineKey(pKey);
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
                                <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.72rem" }}>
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
                                    if (next.length === 0) {
                                      clearRoutineSuggestUiKey(pKey);
                                    }
                                    setDraftNpcParties((prev) =>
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
                                    setRoutineSpeedDrafts((prev) => ({ ...prev, [pKey]: raw }));
                                    const parsed = Number(raw);
                                    if (Number.isFinite(parsed) && parsed > 0) {
                                      const eff = Math.max(0.25, Math.min(10, parsed));
                                      setDraftNpcParties((prev) =>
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
                                    setRoutineSpeedDrafts((prev) => ({
                                      ...prev,
                                      [pKey]: String(eff),
                                    }));
                                    setDraftNpcParties((prev) =>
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
                                  locations={availableSpawnLocations}
                                  edges={selectedWorld?.edges ?? []}
                                  startLocationId={party.location_id || startLocId}
                                  allowEmpty={true}
                                />
                              )}
                            </div>
                          );
                        })()}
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
                      : "Daily routines during campaign setup require at least 2 character starting locations on this world."}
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
                        const assignedLocId = charLocationMap[ch.id] || startLocId;
                        const sKey = `solo:${ch.id}`;
                        const soloRoutine = charRoutines[ch.id];
                        const isRoutineOpen = openRoutineKey === sKey;
                        const stopCount = soloRoutine?.routine_entries.length ?? 0;
                        return (
                          <div key={ch.id} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                            <div className="party-member-row">
                              <span className="party-member-name">{ch.name}</span>
                              <div className="party-member-actions">
                                {charStartingLocs.length > 0 ? (
                                  <select
                                    aria-label={`Starting location for ${ch.name}`}
                                    className="field-select party-relocate-select"
                                    value={assignedLocId}
                                    onChange={(e) => {
                                      const nextLid = e.target.value;
                                      setCharLocationMap((prev) => {
                                        const copy = { ...prev };
                                        if (!nextLid || nextLid === startLocId) {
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
                                      onClick={() =>
                                        setOpenRoutineKey(isRoutineOpen ? null : sKey)
                                      }
                                      aria-label={`Daily routine for ${ch.name}`}
                                    >
                                      <Clock size={11} />
                                      <span>
                                        {stopCount > 0 ? `Routine (${stopCount})` : "Routine"}
                                      </span>
                                    </button>
                                    <button
                                      type="button"
                                      className="btn btn-sm movement-suggest-wand-btn"
                                      disabled={isSubmitting || Boolean(suggestingKey)}
                                      onClick={() =>
                                        void runRoutineSuggest(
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
                                            setCharRoutines((prev) => ({
                                              ...prev,
                                              [ch.id]: routine,
                                            }));
                                            setRoutineSpeedDrafts((prev) => ({
                                              ...prev,
                                              [sKey]: speedStr,
                                            }));
                                            setOpenRoutineKey(sKey);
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
                                      <span>
                                        {suggestingKey === sKey ? "Suggesting…" : "Suggest"}
                                      </span>
                                    </button>
                                  </>
                                )}
                              </div>
                            </div>
                            {canConfigureStartingRoutines && suggestErrors[sKey] && (
                              <div role="alert" style={{ color: "var(--accent-rose)", fontSize: "0.72rem" }}>
                                {suggestErrors[sKey]}
                              </div>
                            )}
                            {canConfigureStartingRoutines && suggestRationales[sKey] && (
                              <div className="movement-suggest-rationale">
                                {suggestRationales[sKey]}
                              </div>
                            )}
                            {canConfigureStartingRoutines && isRoutineOpen && (
                              <RoutineStopsEditor
                                unitLabel={ch.name}
                                entries={soloRoutine?.routine_entries ?? []}
                                speedInput={
                                  routineSpeedDrafts[`solo:${ch.id}`] ??
                                  String(soloRoutine?.unit_speed_modifier ?? 1.0)
                                }
                                onChangeEntries={(next: RoutineEntry[]) => {
                                  if (next.length === 0) {
                                    clearRoutineSuggestUiKey(sKey);
                                  }
                                  setCharRoutines((prev) => {
                                    const copy = { ...prev };
                                    if (next.length === 0) {
                                      delete copy[ch.id];
                                    } else {
                                      copy[ch.id] = {
                                        routine_entries: next,
                                        unit_speed_modifier: clampRoutineSpeed(
                                          routineSpeedDrafts[`solo:${ch.id}`] ??
                                            String(prev[ch.id]?.unit_speed_modifier ?? 1.0)
                                        ),
                                      };
                                    }
                                    return copy;
                                  });
                                }}
                                onChangeSpeed={(raw) => {
                                  const draftKey = `solo:${ch.id}`;
                                  setRoutineSpeedDrafts((prev) => ({ ...prev, [draftKey]: raw }));
                                  const parsed = Number(raw);
                                  if (Number.isFinite(parsed) && parsed > 0) {
                                    const eff = Math.max(0.25, Math.min(10, parsed));
                                    setCharRoutines((prev) => {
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
                                  const draftKey = `solo:${ch.id}`;
                                  const eff = clampRoutineSpeed(
                                    routineSpeedDrafts[draftKey] ??
                                      String(soloRoutine?.unit_speed_modifier ?? 1.0)
                                  );
                                  setRoutineSpeedDrafts((prev) => ({
                                    ...prev,
                                    [draftKey]: String(eff),
                                  }));
                                  setCharRoutines((prev) => {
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
                                edges={selectedWorld?.edges ?? []}
                                startLocationId={assignedLocId}
                                allowEmpty={true}
                              />
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </section>
            </div>
          )}

          {/* STEP 4: OPENING SCENE FOCUS */}
          {step === 4 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div>
                <label style={{ fontSize: "0.82rem", fontWeight: 600, display: "block", marginBottom: 6 }}>
                  Campaign Opening Hook
                </label>

                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                  {/* World Atmosphere Option (Always Available) */}
                  <div
                    onClick={() => setStartFocus("world")}
                    style={{
                      border:
                        startFocus === "world"
                          ? "1px solid var(--accent-emerald)"
                          : "1px solid var(--border-subtle)",
                      background:
                        startFocus === "world"
                          ? "rgba(16, 185, 129, 0.08)"
                          : "rgba(255, 255, 255, 0.02)",
                      borderRadius: 8,
                      padding: "12px",
                      cursor: "pointer",
                      display: "flex",
                      flexDirection: "column",
                      gap: 6,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                      <span
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 6,
                          fontWeight: 600,
                          fontSize: "0.84rem",
                          color: startFocus === "world" ? "var(--accent-emerald)" : "var(--text-primary)",
                        }}
                      >
                        <Globe size={15} />
                        World Atmosphere
                      </span>
                      <input
                        type="radio"
                        name="startFocus"
                        checked={startFocus === "world"}
                        onChange={() => setStartFocus("world")}
                      />
                    </div>
                    <div style={{ fontSize: "0.74rem", color: "var(--text-secondary)", lineHeight: 1.4 }}>
                      Opens with {startingLoc?.name ?? "the starting hub"}&apos;s atmosphere.
                      {coLocatedCharacters.length > 0
                        ? " The Clerk stages co-located characters in the room."
                        : " Characters starting elsewhere begin off-screen."}
                    </div>
                    {!hasWorldStartMsg && (
                      <span style={{ fontSize: "0.68rem", color: "var(--text-muted)", marginTop: 2 }}>
                        Uses starting location description
                      </span>
                    )}
                  </div>

                  {/* Character Greeting Option (Gated to >= 1 Co-Located Character) */}
                  <div
                    onClick={() => {
                      if (coLocatedCharacters.length > 0) setStartFocus("character");
                    }}
                    style={{
                      border:
                        startFocus === "character"
                          ? "1px solid var(--accent-emerald)"
                          : "1px solid var(--border-subtle)",
                      background:
                        startFocus === "character"
                          ? "rgba(16, 185, 129, 0.08)"
                          : "rgba(255, 255, 255, 0.02)",
                      borderRadius: 8,
                      padding: "12px",
                      cursor: coLocatedCharacters.length > 0 ? "pointer" : "not-allowed",
                      opacity: coLocatedCharacters.length > 0 ? 1 : 0.5,
                      display: "flex",
                      flexDirection: "column",
                      gap: 6,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                      <span
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 6,
                          fontWeight: 600,
                          fontSize: "0.84rem",
                          color: startFocus === "character" ? "var(--accent-emerald)" : "var(--text-primary)",
                        }}
                      >
                        <User size={15} />
                        Character Greeting
                      </span>
                      <input
                        type="radio"
                        name="startFocus"
                        checked={startFocus === "character"}
                        disabled={coLocatedCharacters.length === 0}
                        onChange={() => {
                          if (coLocatedCharacters.length > 0) setStartFocus("character");
                        }}
                      />
                    </div>
                    <div style={{ fontSize: "0.74rem", color: "var(--text-secondary)", lineHeight: 1.4 }}>
                      Opens with a co-located character&apos;s greeting monologue and in-character interaction.
                    </div>
                    {coLocatedCharacters.length === 0 && (
                      <span style={{ fontSize: "0.68rem", color: "var(--accent-amber)", marginTop: 2 }}>
                        Unavailable: No characters start at {startingLoc?.name ?? "the starting hub"}
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* Character selection if Character Focus is picked */}
              {startFocus === "character" && coLocatedCharacters.length > 0 && (
                <div>
                  <label style={{ fontSize: "0.8rem", fontWeight: 600, display: "block", marginBottom: 4 }}>
                    Focused Character for Opening
                  </label>
                  <select
                    className="field-select"
                    value={focusedCharacter?.id ?? ""}
                    onChange={(e) => setFocusCharId(e.target.value)}
                  >
                    {coLocatedCharacters.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {/* Narrative Voice Selector */}
              <div>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                    marginBottom: 6,
                  }}
                >
                  <label style={{ fontSize: "0.82rem", fontWeight: 600 }}>
                    Narrative Voice
                  </label>
                  <span
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 4,
                      fontSize: "0.7rem",
                      color: "var(--text-secondary)",
                    }}
                  >
                    <Lock size={11} />
                    Locked for this campaign once launched
                  </span>
                </div>

                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
                  <div
                    onClick={() => {
                      setHasManualVoiceOverride(true);
                      setNarrativeVoiceOverride("first_person");
                    }}
                    style={{
                      border:
                        effectiveNarrativeVoice === "first_person"
                          ? "1px solid var(--accent-emerald)"
                          : "1px solid var(--border-subtle)",
                      background:
                        effectiveNarrativeVoice === "first_person"
                          ? "rgba(16, 185, 129, 0.08)"
                          : "rgba(255, 255, 255, 0.02)",
                      borderRadius: 8,
                      padding: "11px 12px",
                      cursor: "pointer",
                      display: "flex",
                      flexDirection: "column",
                      gap: 5,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                      <span
                        style={{
                          fontWeight: 600,
                          fontSize: "0.82rem",
                          color:
                            effectiveNarrativeVoice === "first_person"
                              ? "var(--accent-emerald)"
                              : "var(--text-primary)",
                        }}
                      >
                        1st-Person In-Character
                      </span>
                      <input
                        type="radio"
                        name="narrativeVoice"
                        checked={effectiveNarrativeVoice === "first_person"}
                        onChange={() => {
                          setHasManualVoiceOverride(true);
                          setNarrativeVoiceOverride("first_person");
                        }}
                      />
                    </div>
                    <div style={{ fontSize: "0.73rem", color: "var(--text-secondary)", lineHeight: 1.4 }}>
                      Narrates as &ldquo;I&rdquo; from the character&apos;s perspective while addressing you as &ldquo;you&rdquo;.
                    </div>
                    {recommendedNarrativeVoice === "first_person" && (
                      <span style={{ fontSize: "0.68rem", color: "var(--accent-emerald)", fontWeight: 600 }}>
                        Recommended for 1-character greeting starts
                      </span>
                    )}
                  </div>

                  <div
                    onClick={() => {
                      setHasManualVoiceOverride(true);
                      setNarrativeVoiceOverride("storyteller");
                    }}
                    style={{
                      border:
                        effectiveNarrativeVoice === "storyteller"
                          ? "1px solid var(--accent-emerald)"
                          : "1px solid var(--border-subtle)",
                      background:
                        effectiveNarrativeVoice === "storyteller"
                          ? "rgba(16, 185, 129, 0.08)"
                          : "rgba(255, 255, 255, 0.02)",
                      borderRadius: 8,
                      padding: "11px 12px",
                      cursor: "pointer",
                      display: "flex",
                      flexDirection: "column",
                      gap: 5,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                      <span
                        style={{
                          fontWeight: 600,
                          fontSize: "0.82rem",
                          color:
                            effectiveNarrativeVoice === "storyteller"
                              ? "var(--accent-emerald)"
                              : "var(--text-primary)",
                        }}
                      >
                        3rd-Person Storyteller
                      </span>
                      <input
                        type="radio"
                        name="narrativeVoice"
                        checked={effectiveNarrativeVoice === "storyteller"}
                        onChange={() => {
                          setHasManualVoiceOverride(true);
                          setNarrativeVoiceOverride("storyteller");
                        }}
                      />
                    </div>
                    <div style={{ fontSize: "0.73rem", color: "var(--text-secondary)", lineHeight: 1.4 }}>
                      Portrays the NPC cast in 3rd person while addressing you as &ldquo;you&rdquo;.
                    </div>
                    {recommendedNarrativeVoice === "storyteller" && (
                      <span style={{ fontSize: "0.68rem", color: "var(--accent-emerald)", fontWeight: 600 }}>
                        Recommended for multi-character or world starts
                      </span>
                    )}
                  </div>
                </div>
              </div>

              {/* Collapsed Prose Preview Accordion */}
              <div
                style={{
                  border: "1px solid var(--border-subtle)",
                  borderRadius: 6,
                  overflow: "hidden",
                  background: "rgba(0, 0, 0, 0.2)",
                }}
              >
                <button
                  type="button"
                  onClick={() => setShowProsePreview(!showProsePreview)}
                  style={{
                    width: "100%",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    padding: "8px 12px",
                    background: "rgba(255, 255, 255, 0.03)",
                    border: "none",
                    cursor: "pointer",
                    color: "var(--text-primary)",
                    fontSize: "0.76rem",
                    fontWeight: 600,
                  }}
                >
                  <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <Sparkles size={13} color="var(--accent-emerald)" />
                    Opening Scene Preview (Turn 0)
                  </span>
                  <div style={{ display: "flex", alignItems: "center", gap: 4, color: "var(--text-secondary)" }}>
                    <span style={{ fontSize: "0.7rem" }}>
                      {showProsePreview ? "Hide preview" : "View preview"}
                    </span>
                    {showProsePreview ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                  </div>
                </button>

                {showProsePreview && (
                  <div
                    style={{
                      padding: "10px 12px",
                      fontSize: "0.76rem",
                      lineHeight: 1.5,
                      color: "var(--text-secondary)",
                      maxHeight: "180px",
                      overflowY: "auto",
                      borderTop: "1px solid var(--border-subtle)",
                    }}
                  >
                    {startFocus === "world" ? (
                      <div>
                        <div style={{ fontStyle: "italic", whiteSpace: "pre-wrap" }}>
                          {startingLoc?.starting_message || startingLoc?.description}
                        </div>
                        {coLocatedCharacters.length > 0 ? (
                          <div
                            style={{
                              marginTop: 10,
                              paddingTop: 8,
                              borderTop: "1px dashed rgba(255, 255, 255, 0.1)",
                              color: "var(--accent-emerald)",
                              fontSize: "0.72rem",
                            }}
                          >
                            + Staged in {startingLoc?.name}:{" "}
                            {coLocatedCharacters.map((c) => c.name).join(", ")}
                            {coLocatedParties.length > 0 &&
                              ` (${coLocatedParties
                                .map(
                                  (p) =>
                                    p.name ||
                                    p.member_ids
                                      .map((mid) => charById.get(mid)?.name ?? mid)
                                      .join(" & ")
                                )
                                .join("; ")})`}
                            .
                          </div>
                        ) : (
                          <div
                            style={{
                              marginTop: 10,
                              paddingTop: 8,
                              borderTop: "1px dashed rgba(255, 255, 255, 0.1)",
                              color: "var(--text-muted)",
                              fontSize: "0.72rem",
                            }}
                          >
                            You begin alone at {startingLoc?.name ?? "the starting hub"}.
                          </div>
                        )}
                      </div>
                    ) : (
                      <div style={{ fontStyle: "italic", whiteSpace: "pre-wrap" }}>
                        {focusedCharacter?.initial_message?.trim() ||
                          `*${focusedCharacter?.name} stands inside ${startingLoc?.name ?? "the room"}.*\n\n"You're late," ${focusedCharacter?.name} says quietly.`}
                      </div>
                    )}

                    {offScreenCharacters.length > 0 && (
                      <div
                        style={{
                          marginTop: 8,
                          paddingTop: 6,
                          borderTop: "1px dashed rgba(255, 255, 255, 0.08)",
                          color: "var(--text-secondary)",
                          fontSize: "0.71rem",
                        }}
                      >
                        Starting elsewhere:{" "}
                        {offScreenCharacters
                          .map(
                            (c) =>
                              `${c.name} (${
                                locById.get(effectiveLocations[c.id])?.name ??
                                "Off-screen"
                              })`
                          )
                          .join(", ")}
                        .
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Modal Footer / Navigation Controls */}
        <div
          className="modal-footer"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "12px 20px",
            borderTop: "1px solid var(--border-subtle)",
            background: "rgba(0, 0, 0, 0.15)",
          }}
        >
          {step > 1 ? (
            <button
              type="button"
              className="btn"
              onClick={() => setStep((s) => (s - 1) as CampaignWizardStep)}
              disabled={isSubmitting}
              style={{ display: "flex", alignItems: "center", gap: 6 }}
            >
              <ArrowLeft size={14} />
              Back
            </button>
          ) : (
            <button type="button" className="btn" onClick={onClose} disabled={isSubmitting}>
              Cancel
            </button>
          )}

          <div style={{ display: "flex", gap: 8 }}>
            {step < 4 ? (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setStep((s) => (s + 1) as CampaignWizardStep)}
                disabled={
                  isSubmitting ||
                  (step === 2 && selectedCharIds.length === 0) ||
                  (step === 3 && hasInvalidDraftRoutines)
                }
                style={{ display: "flex", alignItems: "center", gap: 6 }}
              >
                <span>Next</span>
                <ArrowRight size={14} />
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => handleSubmit()}
                disabled={isSubmitting || selectedCharIds.length === 0 || hasInvalidDraftRoutines}
                style={{ display: "flex", alignItems: "center", gap: 6 }}
              >
                <Sparkles size={14} />
                <span>Launch Campaign</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
