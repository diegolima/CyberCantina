import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Info,
  Loader2,
  MapPin,
  Search,
  UserPlus,
  X,
} from "lucide-react";
import { useModalDialog } from "../../hooks/useModalDialog";
import type {
  AddCampaignCharacterPayload,
  CampaignStateBundle,
  CharacterJoinEntryMode,
  CharacterRecord,
  MovementPlanSuggestPayload,
  MovementPlanSuggestResponse,
  MovementPlanUpdatePayload,
  WorldRecord,
} from "../../types";
import type { TurnTreeNodeLike } from "../../utils/turnTree";
import {
  buildCharacterWorldFilterOptions,
  buildWorldMap,
  type CharacterWorldFilterValue,
  filterCharactersWithWorld,
  prioritizeCharactersByWorld,
  resolveEffectiveWorldFilter,
} from "../../utils/characterWorldFilter";
import { resolveActivePovDisplayName } from "../../utils/actorIdentity";
import { getEntityPrimaryImage } from "../../utils/entityImages";
import {
  computeContinuousStayInfo,
  getEligibleAddCharacters,
  isCharEligibleForDefaultRoutine,
} from "../../utils/midCampaignCharacter";
import { computeNonSecretReachableLocationIds } from "../../utils/movementHelpers";
import { buildCampaignScheduleCopySources } from "../../utils/scheduleImportHelpers";
import { ScheduleEditor } from "../party/ScheduleEditor";
import { CharacterWorldBadge } from "../shared/CharacterWorldBadge";
import { WorldFilterSelect } from "../shared/WorldFilterSelect";

export interface AddCampaignCharacterModalProps {
  isOpen: boolean;
  onClose: () => void;
  bundle: CampaignStateBundle;
  allCharacters: CharacterRecord[];
  worlds: WorldRecord[];
  branchTurns: readonly TurnTreeNodeLike[];
  isMutatingLocked?: boolean;
  onSubmit: (payload: AddCampaignCharacterPayload) => Promise<void>;
  onSuggestMovementPlan?: (
    payload: MovementPlanSuggestPayload
  ) => Promise<MovementPlanSuggestResponse>;
  /** Optional initial character selection (auto-selects when omitted & single eligible). */
  initialCharacterId?: string;
  /** Optional initial expansion state for the Customize Initial State & Route section. */
  defaultCustomizeOpen?: boolean;
  /** Optional initial movement-plan opt-in state (still gated to off-screen placements). */
  defaultAssignMovementPlan?: boolean;
}

export const AddCampaignCharacterModal: React.FC<AddCampaignCharacterModalProps> = ({
  isOpen,
  onClose,
  bundle,
  allCharacters,
  worlds,
  branchTurns,
  isMutatingLocked = false,
  onSubmit,
  onSuggestMovementPlan,
  initialCharacterId,
  defaultCustomizeOpen = false,
  defaultAssignMovementPlan = false,
}) => {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const titleId = useId();
  const wasOpenRef = useRef(isOpen);

  useModalDialog({
    isOpen,
    onClose,
    dialogRef,
  });

  const eligibleCharacters = useMemo(
    () => getEligibleAddCharacters(allCharacters, bundle.character_states),
    [allCharacters, bundle.character_states]
  );

  const worldMap = useMemo(() => buildWorldMap(worlds), [worlds]);

  const worldFilterOptions = useMemo(
    () =>
      buildCharacterWorldFilterOptions(
        eligibleCharacters,
        worldMap,
        bundle.campaign.world_id
      ),
    [eligibleCharacters, worldMap, bundle.campaign.world_id]
  );

  const defaultWorldFilter = useMemo<CharacterWorldFilterValue>(() => {
    const campaignWorldId = bundle.campaign.world_id;
    if (
      campaignWorldId &&
      eligibleCharacters.some((c) => c.world_id === campaignWorldId)
    ) {
      return campaignWorldId;
    }
    return "";
  }, [bundle.campaign.world_id, eligibleCharacters]);

  const unlockLore = Boolean(bundle.campaign.world_settings?.unlock_lore);
  const visibleLocations = useMemo(
    () => bundle.visible_locations ?? [],
    [bundle.visible_locations]
  );
  const visibleEdges = useMemo(
    () => bundle.visible_edges ?? [],
    [bundle.visible_edges]
  );
  const worldState = bundle.current_world_snapshot;
  const activeLocationId = bundle.active_location.id;

  const scheduleCopySources = useMemo(
    () =>
      buildCampaignScheduleCopySources({
        characterRecords: bundle.character_records,
        characterStates: bundle.character_states,
        fallbackCharacters: allCharacters,
        fallbackCurrentState: bundle.current_character_state,
        parties: worldState?.parties,
      }),
    [
      bundle.character_records,
      bundle.character_states,
      allCharacters,
      bundle.current_character_state,
      worldState?.parties,
    ]
  );

  const selectableLocations = useMemo(() => {
    if (unlockLore) return visibleLocations;
    const reachableIds = computeNonSecretReachableLocationIds(
      visibleLocations,
      visibleEdges,
      {
        startLocationId:
          visibleLocations.find((l) => l.is_starting_location)?.id ??
          activeLocationId,
        revealedEdgeIds: worldState?.revealed_edge_ids,
        visitedLocationIds: worldState?.visited_location_ids,
        currentLocationId: activeLocationId,
      }
    );
    return visibleLocations.filter((loc) => reachableIds.has(loc.id));
  }, [unlockLore, visibleLocations, visibleEdges, worldState, activeLocationId]);

  const defaultLocationId = useMemo(() => {
    if (selectableLocations.some((l) => l.id === activeLocationId)) {
      return activeLocationId;
    }
    return selectableLocations[0]?.id ?? "";
  }, [selectableLocations, activeLocationId]);

  const resolvedInitialChar = useMemo(() => {
    if (initialCharacterId) {
      return eligibleCharacters.find((c) => c.id === initialCharacterId) ?? null;
    }
    if (eligibleCharacters.length === 1) {
      return eligibleCharacters[0];
    }
    return null;
  }, [initialCharacterId, eligibleCharacters]);

  const [searchQuery, setSearchQuery] = useState("");
  const [worldFilter, setWorldFilter] =
    useState<CharacterWorldFilterValue>(defaultWorldFilter);
  const [selectedCharacterId, setSelectedCharacterId] = useState<string>(
    resolvedInitialChar?.id ?? ""
  );
  const [locationId, setLocationId] = useState<string>(defaultLocationId);
  const [entryMode, setEntryMode] = useState<CharacterJoinEntryMode>("arrived");
  const [customizeOpen, setCustomizeOpen] = useState<boolean>(defaultCustomizeOpen);
  const [arcObjectiveSummary, setArcObjectiveSummary] = useState<string>(
    resolvedInitialChar?.baseline_psyche?.default_objective?.summary ?? ""
  );
  const [arcObjectiveDeadline, setArcObjectiveDeadline] = useState<string>(
    resolvedInitialChar?.baseline_psyche?.default_objective?.deadline_cue ?? ""
  );
  const [activeWant, setActiveWant] = useState<string>(
    resolvedInitialChar?.baseline_psyche?.default_want ?? ""
  );
  const [activePlan, setActivePlan] = useState<string>(
    resolvedInitialChar?.baseline_psyche?.default_plan ?? ""
  );
  const campaignWorldId = bundle.campaign.world_id;
  const worldTimestamp = worldState?.world_timestamp;
  const [applyDefaultRoutine, setApplyDefaultRoutine] = useState<boolean>(() =>
    isCharEligibleForDefaultRoutine(resolvedInitialChar, campaignWorldId, worldTimestamp)
  );
  const [assignMovementPlan, setAssignMovementPlan] = useState<boolean>(() =>
    defaultAssignMovementPlan &&
    !isCharEligibleForDefaultRoutine(resolvedInitialChar, campaignWorldId, worldTimestamp)
  );
  const [draftMovementPlan, setDraftMovementPlan] =
    useState<MovementPlanUpdatePayload | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const prefillFromCharacter = (char: CharacterRecord | null) => {
    const obj = char?.baseline_psyche?.default_objective;
    setArcObjectiveSummary(obj?.summary ?? "");
    setArcObjectiveDeadline(obj?.summary ? obj?.deadline_cue ?? "" : "");
    setActiveWant(char?.baseline_psyche?.default_want ?? "");
    setActivePlan(char?.baseline_psyche?.default_plan ?? "");
    const eligible = isCharEligibleForDefaultRoutine(
      char,
      campaignWorldId,
      worldTimestamp
    );
    setApplyDefaultRoutine(eligible);
    if (eligible) {
      setAssignMovementPlan(false);
      setDraftMovementPlan(null);
    }
  };

  useEffect(() => {
    const justOpened = isOpen && !wasOpenRef.current;
    wasOpenRef.current = isOpen;
    if (!justOpened) return;
    setSearchQuery("");
    setWorldFilter(defaultWorldFilter);
    setSelectedCharacterId(resolvedInitialChar?.id ?? "");
    setLocationId(defaultLocationId);
    setEntryMode("arrived");
    setCustomizeOpen(defaultCustomizeOpen);
    const obj = resolvedInitialChar?.baseline_psyche?.default_objective;
    setArcObjectiveSummary(obj?.summary ?? "");
    setArcObjectiveDeadline(obj?.summary ? obj?.deadline_cue ?? "" : "");
    setActiveWant(resolvedInitialChar?.baseline_psyche?.default_want ?? "");
    setActivePlan(resolvedInitialChar?.baseline_psyche?.default_plan ?? "");
    const eligible = isCharEligibleForDefaultRoutine(
      resolvedInitialChar,
      campaignWorldId,
      worldTimestamp
    );
    setApplyDefaultRoutine(eligible);
    setAssignMovementPlan(defaultAssignMovementPlan && !eligible);
    setDraftMovementPlan(null);
    setSubmitError(null);
  }, [
    isOpen,
    defaultWorldFilter,
    resolvedInitialChar,
    defaultLocationId,
    defaultCustomizeOpen,
    defaultAssignMovementPlan,
    campaignWorldId,
    worldTimestamp,
  ]);

  const effectiveWorldFilter = resolveEffectiveWorldFilter(
    worldFilter,
    worldFilterOptions
  );

  const filteredCharacters = useMemo(
    () =>
      prioritizeCharactersByWorld(
        filterCharactersWithWorld(eligibleCharacters, worldMap, {
          query: searchQuery,
          worldFilter: effectiveWorldFilter,
          includeTagline: true,
        }),
        bundle.campaign.world_id
      ),
    [
      eligibleCharacters,
      worldMap,
      searchQuery,
      effectiveWorldFilter,
      bundle.campaign.world_id,
    ]
  );

  const selectedCharacter = useMemo(
    () => eligibleCharacters.find((c) => c.id === selectedCharacterId) ?? null,
    [eligibleCharacters, selectedCharacterId]
  );

  const continuousStay = useMemo(
    () => computeContinuousStayInfo(branchTurns, activeLocationId),
    [branchTurns, activeLocationId]
  );

  if (!isOpen) return null;

  const isSameRoom = Boolean(locationId) && locationId === activeLocationId;
  const isFirstPerson =
    bundle.campaign.world_settings?.narrative_voice === "first_person";
  const disabledAll = isMutatingLocked || submitting;
  const hasEligibleDefaultRoutine = isCharEligibleForDefaultRoutine(
    selectedCharacter,
    campaignWorldId,
    worldTimestamp
  );
  const hasInvalidDraftPlan =
    !isSameRoom && assignMovementPlan && !draftMovementPlan;

  const handleSelectCharacter = (char: CharacterRecord) => {
    setSelectedCharacterId(char.id);
    prefillFromCharacter(char);
    setSubmitError(null);
  };

  const handleLocationChange = (nextLocId: string) => {
    setLocationId(nextLocId);
    if (nextLocId !== activeLocationId) {
      setEntryMode("arrived");
    } else {
      setAssignMovementPlan(false);
      setDraftMovementPlan(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCharacter || !locationId || disabledAll) return;

    const trimmedObjective = arcObjectiveSummary.trim();
    const trimmedDeadline = trimmedObjective ? arcObjectiveDeadline.trim() : "";

    const useCustomPlan = !isSameRoom && assignMovementPlan;
    const payload: AddCampaignCharacterPayload = {
      character_id: selectedCharacter.id,
      location_id: locationId,
      entry_mode: isSameRoom ? entryMode : "arrived",
      arc_objective_summary: trimmedObjective || null,
      arc_objective_deadline: trimmedDeadline || null,
      active_want: activeWant.trim() || null,
      active_plan: activePlan.trim() || null,
      movement_plan: useCustomPlan ? draftMovementPlan : null,
      apply_default_routine: hasEligibleDefaultRoutine && applyDefaultRoutine && !useCustomPlan,
    };

    setSubmitting(true);
    setSubmitError(null);
    try {
      await onSubmit(payload);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="modal-backdrop add-char-modal-backdrop"
      onClick={() => !submitting && onClose()}
    >
      <div
        ref={dialogRef}
        className="modal-panel add-char-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <span
            id={titleId}
            style={{ display: "inline-flex", alignItems: "center", gap: 8 }}
          >
            <UserPlus size={17} color="var(--accent-emerald)" />
            Add Character Mid-Campaign
          </span>
          <button
            type="button"
            className="btn-icon"
            aria-label="Close Add Character modal"
            disabled={submitting}
            onClick={onClose}
          >
            <X size={16} />
          </button>
        </div>

        <form className="add-char-form" onSubmit={(e) => void handleSubmit(e)}>
          <div className="add-char-body">
            {submitError && (
              <div className="add-char-error" role="alert">
                <AlertCircle size={14} style={{ flexShrink: 0 }} />
                <span>{submitError}</span>
              </div>
            )}

            <section className="add-char-section">
              <div className="add-char-section-header">
                <span className="add-char-section-title">1. Choose Character</span>
                <span className="add-char-section-meta">
                  {eligibleCharacters.length} available
                </span>
              </div>

              <div className="add-char-filter-bar">
                <div className="add-char-search-wrap">
                  <Search size={13} className="add-char-search-icon" />
                  <input
                    type="text"
                    className="add-char-search-input"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Filter characters by name, role, or world…"
                    disabled={disabledAll}
                  />
                </div>
                <WorldFilterSelect
                  value={effectiveWorldFilter}
                  options={worldFilterOptions}
                  highlightedWorldId={bundle.campaign.world_id}
                  compact
                  onChange={setWorldFilter}
                />
              </div>

              {eligibleCharacters.length === 0 ? (
                <div className="add-char-empty">
                  All non-archived library characters are already active on this branch.
                </div>
              ) : filteredCharacters.length === 0 ? (
                <div className="add-char-empty">
                  No eligible characters match the current search and world filter.
                </div>
              ) : (
                <div
                  className="add-char-picker-list"
                  role="listbox"
                  aria-label="Eligible characters"
                >
                  {filteredCharacters.map((char) => {
                    const isSelected = char.id === selectedCharacterId;
                    const thumbUrl = getEntityPrimaryImage("characters", char);
                    const assocWorld = char.world_id
                      ? worldMap.get(char.world_id)
                      : undefined;
                    return (
                      <div
                        key={char.id}
                        className={`add-char-picker-row${isSelected ? " is-selected" : ""}`}
                      >
                        <button
                          type="button"
                          role="option"
                          aria-selected={isSelected}
                          className="add-char-picker-select"
                          disabled={disabledAll}
                          onClick={() => handleSelectCharacter(char)}
                        >
                          <span className="add-char-picker-avatar" aria-hidden="true">
                            {thumbUrl ? (
                              <img src={thumbUrl} alt="" loading="lazy" decoding="async" />
                            ) : (
                              char.name.slice(0, 1).toUpperCase()
                            )}
                          </span>
                          <span className="add-char-picker-info">
                            <span className="add-char-picker-name">{char.name}</span>
                            <span className="add-char-picker-role">
                              {char.tagline || char.core_persona}
                            </span>
                          </span>
                        </button>
                        {assocWorld && (
                          <CharacterWorldBadge
                            worldId={assocWorld.id}
                            worldName={assocWorld.name}
                            compact
                            active={effectiveWorldFilter === assocWorld.id}
                            onToggle={(wid) =>
                              setWorldFilter((prev) => (prev === wid ? "" : wid))
                            }
                          />
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            <section className="add-char-section">
              <div className="add-char-section-header">
                <label htmlFor="add-char-location-select" className="add-char-section-title">
                  2. Starting Location (Required)
                </label>
                {!unlockLore && (
                  <span className="add-char-section-meta">
                    Reachable locations only (Player Mode)
                  </span>
                )}
              </div>

              <div className="add-char-location-row">
                <MapPin size={14} color="var(--accent-amber)" style={{ flexShrink: 0 }} />
                <select
                  id="add-char-location-select"
                  className="add-char-select"
                  value={locationId}
                  disabled={disabledAll || selectableLocations.length === 0}
                  onChange={(e) => handleLocationChange(e.target.value)}
                >
                  {selectableLocations.map((loc) => {
                    const isCharDefault =
                      Boolean(selectedCharacter?.default_starting_location_id) &&
                      selectedCharacter?.world_id === bundle.campaign.world_id &&
                      loc.id === selectedCharacter.default_starting_location_id;
                    return (
                      <option key={loc.id} value={loc.id}>
                        {loc.name}
                        {loc.id === activeLocationId ? " (Current location)" : ""}
                        {isCharDefault ? " (Character Default)" : ""}
                      </option>
                    );
                  })}
                </select>
              </div>

              {isSameRoom ? (
                <fieldset className="add-char-entry-fieldset">
                  <legend className="add-char-entry-legend">
                    Scene Knowledge &amp; Arrival Timing
                  </legend>
                  <label className="add-char-radio-option">
                    <input
                      type="radio"
                      name="add-char-entry-mode"
                      value="arrived"
                      checked={entryMode === "arrived"}
                      disabled={disabledAll}
                      onChange={() => setEntryMode("arrived")}
                    />
                    <span className="add-char-radio-copy">
                      <strong>Just arrived</strong>
                      <span>
                        Starts with zero prior turn memory and receives a one-turn arrival cue.
                      </span>
                    </span>
                  </label>
                  <label
                    className={`add-char-radio-option${!continuousStay ? " is-disabled" : ""}`}
                  >
                    <input
                      type="radio"
                      name="add-char-entry-mode"
                      value="present_for_stay"
                      checked={entryMode === "present_for_stay"}
                      disabled={disabledAll || !continuousStay}
                      onChange={() => setEntryMode("present_for_stay")}
                    />
                    <span className="add-char-radio-copy">
                      <strong>Already present in this scene</strong>
                      <span>
                        {continuousStay
                          ? `Sees only this room's unbroken stay (Turn ${continuousStay.startDepth} onward · ${continuousStay.turnCount} ${continuousStay.turnCount === 1 ? "turn" : "turns"}).`
                          : "No unbroken room stay recorded on the active branch."}
                      </span>
                    </span>
                  </label>
                </fieldset>
              ) : (
                <div className="add-char-offscreen-note">
                  <Info size={13} style={{ flexShrink: 0 }} />
                  <span>
                    Placed off-screen — starts with zero prior turn context from this campaign.
                  </span>
                </div>
              )}

              {hasEligibleDefaultRoutine && selectedCharacter && (
                <label className="add-char-checkbox-row" style={{ marginTop: 6 }}>
                  <input
                    type="checkbox"
                    checked={applyDefaultRoutine}
                    disabled={disabledAll}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setApplyDefaultRoutine(checked);
                      if (checked) {
                        setAssignMovementPlan(false);
                        setDraftMovementPlan(null);
                      }
                    }}
                  />
                  <span>
                    Apply character&apos;s default daily routine (
                    {selectedCharacter.default_routine!.routine_entries.length}{" "}
                    {selectedCharacter.default_routine!.routine_entries.length === 1
                      ? "stop"
                      : "stops"}
                    ){isSameRoom ? " — starts paused in current scene" : ""}
                  </span>
                </label>
              )}

              {isFirstPerson && (
                <div className="add-char-pov-note">
                  <Info size={13} style={{ flexShrink: 0 }} />
                  <span>
                    First-person campaign: scenes with the primary character stay in
                    1st-person POV, while scenes meeting this character alone use
                    Storyteller POV.
                  </span>
                </div>
              )}
            </section>

            <section className="add-char-section">
              <button
                type="button"
                className="add-char-customize-toggle"
                aria-expanded={customizeOpen}
                disabled={disabledAll}
                onClick={() => setCustomizeOpen((prev) => !prev)}
              >
                {customizeOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                <span>Customize Initial State &amp; Route</span>
                <span className="add-char-section-meta">
                  {selectedCharacter ? `Pre-filled from ${selectedCharacter.name}` : "Optional"}
                </span>
              </button>

              {customizeOpen && (
                <div className="add-char-customize-body">
                  <div className="add-char-field-grid">
                    <label className="add-char-field">
                      <span>Arc Objective</span>
                      <input
                        type="text"
                        value={arcObjectiveSummary}
                        disabled={disabledAll}
                        placeholder="Long-term personal objective (leave blank for none)"
                        onChange={(e) => {
                          const nextVal = e.target.value;
                          setArcObjectiveSummary(nextVal);
                          if (!nextVal.trim()) {
                            setArcObjectiveDeadline("");
                          }
                        }}
                      />
                    </label>
                    <label className="add-char-field">
                      <span>Objective Deadline</span>
                      <input
                        type="text"
                        value={arcObjectiveDeadline}
                        disabled={disabledAll || !arcObjectiveSummary.trim()}
                        placeholder="e.g., Before midnight curfews lock down the docks"
                        onChange={(e) => setArcObjectiveDeadline(e.target.value)}
                      />
                    </label>
                  </div>

                  <div className="add-char-field-grid">
                    <label className="add-char-field">
                      <span>Scene Want</span>
                      <input
                        type="text"
                        value={activeWant}
                        disabled={disabledAll}
                        placeholder="Immediate goal on entry"
                        onChange={(e) => setActiveWant(e.target.value)}
                      />
                    </label>
                    <label className="add-char-field">
                      <span>Action Plan</span>
                      <textarea
                        rows={2}
                        value={activePlan}
                        disabled={disabledAll}
                        placeholder="Concrete first steps"
                        onChange={(e) => setActivePlan(e.target.value)}
                      />
                    </label>
                  </div>

                  {!isSameRoom && locationId && (
                    <div className="add-char-route-optin">
                      <label className="add-char-checkbox-row">
                        <input
                          type="checkbox"
                          checked={assignMovementPlan}
                          disabled={disabledAll}
                          onChange={(e) => {
                            const checked = e.target.checked;
                            setAssignMovementPlan(checked);
                            if (checked) {
                              setApplyDefaultRoutine(false);
                            } else {
                              setDraftMovementPlan(null);
                            }
                          }}
                        />
                        <span>Assign off-screen movement plan</span>
                      </label>

                      {assignMovementPlan && (
                        <div className="add-char-route-editor-wrap">
                          <ScheduleEditor
                            draftMode
                            unitKind="solo"
                            unitId={selectedCharacter?.id ?? "draft_character"}
                            unitLabel={selectedCharacter?.name ?? "New Character"}
                            currentLocationId={locationId}
                            playerLocationId={activeLocationId}
                            locations={visibleLocations}
                            containers={worldMap.get(bundle.campaign.world_id)?.containers ?? []}
                            edges={visibleEdges}
                            revealedEdgeIds={worldState?.revealed_edge_ids}
                            visitedLocationIds={worldState?.visited_location_ids}
                            unlockLore={unlockLore}
                            isLocked={disabledAll}
                            worldTimestamp={worldState?.world_timestamp ?? null}
                            participants={Object.values(bundle.character_records ?? {})}
                            parties={worldState?.parties ?? []}
                            personaName={resolveActivePovDisplayName(bundle, "") || null}
                            copySources={scheduleCopySources}
                            onDraftChange={setDraftMovementPlan}
                            onSuggest={
                              onSuggestMovementPlan && selectedCharacter
                                ? (preferredMode, preferredLayer) =>
                                    onSuggestMovementPlan({
                                      unit_kind: "character",
                                      unit_id: selectedCharacter.id,
                                      unit_name: selectedCharacter.name,
                                      start_location_id: locationId,
                                      preferred_mode: preferredMode,
                                      preferred_layer: preferredLayer,
                                    })
                                : undefined
                            }
                          />
                        </div>
                      )}
                      {hasInvalidDraftPlan && (
                        <p className="add-char-route-hint">
                          Configure at least one valid destination or uncheck the movement
                          plan option to continue.
                        </p>
                      )}
                    </div>
                  )}
                </div>
              )}
            </section>
          </div>

          <div className="add-char-footer">
            <button
              type="button"
              className="btn"
              disabled={submitting}
              onClick={onClose}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={!selectedCharacter || !locationId || hasInvalidDraftPlan || disabledAll}
            >
              {submitting ? (
                <>
                  <Loader2 size={13} className="spinning" /> Adding…
                </>
              ) : (
                <>
                  <UserPlus size={13} /> Add to Campaign
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
