import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Bookmark,
  BookPlus,
  Bot,
  Brain,
  ChevronDown,
  ChevronRight,
  Clock,
  Compass,
  Dices,
  Edit3,
  Eye,
  GitBranch,
  Globe,
  ListChecks,
  RefreshCw,
  Sparkles,
  Trash2,
  Users,
} from "lucide-react";
import type {
  CampaignStateBundle,
  CharacterRecord,
  DiceRollResult,
  ModelRoutingConfig,
  Phase4TurnProgress,
  TurnBookmarkUpdatePayload,
  TurnNodeRecord,
} from "../../types";
import { getCharacterEmotionPortrait } from "../../utils/entityImages";
import {
  computeNonSecretReachableLocationIds,
  getExcusedDepartureEventsFromTurn,
  getPlayerArrivalEventsFromTurn,
  isSecretRoutineLocationId,
} from "../../utils/movementHelpers";
import { formatPartyActionBadgeLabel } from "../../utils/partyCommand";
import {
  isNarratorTurnNode,
  isSoloTurnNode,
  isTurnCognitionSkipped,
} from "../../utils/narratorCognition";
import type { ActiveAgentModalTarget } from "../inspector/AgentChangesModal";
import { StandaloneArrivalCard } from "./StandaloneArrivalCard";
import { ProseGuidancePill } from "./ProseGuidancePill";
import { TurnBookmarkNoteRow } from "./TurnBookmarkNoteRow";
import { TurnProseModelPill } from "./TurnProseModelPill";
import { TurnSwipeSwitcher } from "./TurnSwipeSwitcher";
import {
  getTierBadgeClass,
  renderFormattedProse,
  renderUserMessageBubble,
} from "./chatHelpers";

export interface TurnCardProps {
  turn: TurnNodeRecord;
  turnIdx: number;
  bundle: CampaignStateBundle;
  character: CharacterRecord;
  allCampaignCharacters: CharacterRecord[];
  presentCharacterIds: string[];
  siblings: TurnNodeRecord[];
  isBusy: boolean;
  isDeletingTurn: boolean;
  isEditingThisTurn: boolean;
  hasActiveEditingTurn: boolean;
  hasDeleteLastHandler: boolean;
  hasDescendants?: boolean;
  isHighlighted?: boolean;
  cogOpen: boolean;
  memOpen: boolean;
  phase4ProgressByTurn: Record<string, Phase4TurnProgress>;
  lastTurnId?: string;
  arrivalManualOverrides?: Record<string, boolean>;
  onToggleArrivalCard?: (cardKey: string, currentlyExpanded: boolean) => void;
  onToggleCognition: (turnId: string) => void;
  onToggleMemories: (turnId: string) => void;
  onCheckoutTurn: (turnId: string) => Promise<void> | void;
  onBranchFromTurn?: (turn: TurnNodeRecord) => Promise<void> | void;
  onStartEdit: (turn: TurnNodeRecord) => void;
  onCancelEdit: () => void;
  onSwipeRegenerate: (turn: TurnNodeRecord) => void;
  onRetryWithRoute?: (turn: TurnNodeRecord, ruleId: string) => void;
  routingConfig?: ModelRoutingConfig | null;
  onDeleteLast: () => void;
  onOpenAgentModal: (target: ActiveAgentModalTarget) => void;
  onUpdateTurnBookmark?: (
    turnId: string,
    payload: TurnBookmarkUpdatePayload
  ) => Promise<TurnNodeRecord | null | void>;
  onSummarizeTurnForBookmark?: (
    turnId: string,
    signal?: AbortSignal
  ) => Promise<string>;
  isModelPopoverOpen?: boolean;
  onToggleModelPopover?: (turnId: string) => void;
  onCloseModelPopover?: () => void;
  childCountByTurnId?: Record<string, number>;
  isSwipePopoverOpen?: boolean;
  onToggleSwipePopover?: (turnId: string) => void;
  onCloseSwipePopover?: () => void;
  initialDeleteConfirm?: boolean;
  onOpenContextHealthForTurn?: (turn: TurnNodeRecord) => void;
  isInsideClosedChapter?: boolean;
  isChapterBoundaryLocked?: boolean;
  onRequestCloseChapter?: (turn: TurnNodeRecord) => void;
}

const TurnRetryWithRouteMenu: React.FC<{
  turn: TurnNodeRecord;
  routingConfig: ModelRoutingConfig;
  disabled: boolean;
  onRetryWithRoute: (turn: TurnNodeRecord, ruleId: string) => void;
}> = ({ turn, routingConfig, disabled, onRetryWithRoute }) => {
  const [open, setOpen] = useState(false);
  const enabledRules = routingConfig.rules.filter((r) => r.enabled);
  if (enabledRules.length === 0) return null;

  return (
    <div className="turn-retry-route-anchor">
      <button
        type="button"
        className={`btn turn-action-btn${open ? " active" : ""}`}
        disabled={disabled}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
        title="Retry this turn using a specific routing rule or primary model"
      >
        <GitBranch size={12} />
        <span>Retry with…</span>
        <ChevronDown size={11} />
      </button>
      {open && (
        <div
          className="turn-retry-route-menu"
          role="menu"
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            role="menuitem"
            className="turn-retry-route-item"
            onClick={() => {
              setOpen(false);
              onRetryWithRoute(turn, "primary");
            }}
          >
            <strong>Primary Model</strong>
            <span>Bypass routing rules for this swipe</span>
          </button>
          {enabledRules.map((rule) => (
            <button
              key={rule.id}
              type="button"
              role="menuitem"
              className="turn-retry-route-item"
              onClick={() => {
                setOpen(false);
                onRetryWithRoute(turn, rule.id);
              }}
            >
              <strong>{rule.name}</strong>
              <span>{rule.actor_profile.model}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
};

export const TurnCard: React.FC<TurnCardProps> = ({
  turn,
  turnIdx,
  bundle,
  character,
  allCampaignCharacters,
  presentCharacterIds,
  siblings,
  isBusy,
  isDeletingTurn,
  isEditingThisTurn,
  hasActiveEditingTurn,
  hasDeleteLastHandler,
  hasDescendants = false,
  isHighlighted = false,
  cogOpen,
  memOpen,
  phase4ProgressByTurn,
  lastTurnId,
  arrivalManualOverrides = {},
  onToggleArrivalCard = () => {},
  onToggleCognition,
  onToggleMemories,
  onCheckoutTurn,
  onBranchFromTurn,
  onStartEdit,
  onCancelEdit,
  onSwipeRegenerate,
  onRetryWithRoute,
  routingConfig = null,
  onDeleteLast,
  onOpenAgentModal,
  onUpdateTurnBookmark,
  onSummarizeTurnForBookmark,
  isModelPopoverOpen,
  onToggleModelPopover,
  onCloseModelPopover,
  childCountByTurnId,
  isSwipePopoverOpen,
  onToggleSwipePopover,
  onCloseSwipePopover,
  initialDeleteConfirm = false,
  onOpenContextHealthForTurn,
  isInsideClosedChapter = false,
  isChapterBoundaryLocked = false,
  onRequestCloseChapter,
}) => {
  const [selectedCognitionCharIdByTurn, setSelectedCognitionCharIdByTurn] = useState<Record<string, string>>({});
  const [showRetainedIds, setShowRetainedIds] = useState<Record<string, boolean>>({});
  const [brokenPersonaPortraitUrl, setBrokenPersonaPortraitUrl] = useState<string | null>(null);
  const [isTogglingBookmark, setIsTogglingBookmark] = useState(false);
  const [localModelPopoverOpen, setLocalModelPopoverOpen] = useState(false);
  const [localSwipePopoverOpen, setLocalSwipePopoverOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<boolean>(Boolean(initialDeleteConfirm));

  const effectiveModelPopoverOpen = isModelPopoverOpen ?? localModelPopoverOpen;
  const effectiveSwipePopoverOpen = isSwipePopoverOpen ?? localSwipePopoverOpen;
  const hasAnyOpenPopover = effectiveModelPopoverOpen || effectiveSwipePopoverOpen;

  const handleToggleModelPopover = () => {
    if (onToggleModelPopover) {
      onToggleModelPopover(turn.id);
    } else {
      setLocalSwipePopoverOpen(false);
      setLocalModelPopoverOpen((prev) => !prev);
    }
  };
  const handleCloseModelPopover = () => {
    if (onCloseModelPopover) {
      onCloseModelPopover();
    } else {
      setLocalModelPopoverOpen(false);
    }
  };
  const handleToggleSwipePopover = () => {
    if (onToggleSwipePopover) {
      onToggleSwipePopover(turn.id);
    } else {
      setLocalModelPopoverOpen(false);
      setLocalSwipePopoverOpen((prev) => !prev);
    }
  };
  const handleCloseSwipePopover = () => {
    if (onCloseSwipePopover) {
      onCloseSwipePopover();
    } else {
      setLocalSwipePopoverOpen(false);
    }
  };

  useEffect(() => {
    setConfirmDelete(Boolean(initialDeleteConfirm));
  }, [turn.id, isBusy, isDeletingTurn, hasDescendants, initialDeleteConfirm]);

  useEffect(() => {
    if (!confirmDelete) return;
    const timer = window.setTimeout(() => {
      setConfirmDelete(false);
    }, 4000);
    return () => window.clearTimeout(timer);
  }, [confirmDelete]);
  const toggleRetained = (id: string) =>
    setShowRetainedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  const personaPortraitUrl = bundle.campaign.persona_snapshot?.portrait_url || null;
  const showPersonaPortrait = Boolean(
    personaPortraitUrl && brokenPersonaPortraitUrl !== personaPortraitUrl
  );
  const isRoot = turn.depth_index === 0;
  const isLastTurn = !isRoot && turnIdx === bundle.active_branch_turns.length - 1;
  const isArrivalTurn = turn.actor_id === "__arrival__";
  const isNarratorTurn = turn.actor_id === "__narrator__";
  const isSoloTurn = isSoloTurnNode(turn);
  const firstVisitCards = turn.post_turn?.first_visit_cards ?? [];
  const firstVisitMedia = turn.post_turn?.first_visit_media ?? [];
  const effectiveLastTurnId =
    lastTurnId ??
    bundle.active_branch_turns[bundle.active_branch_turns.length - 1]?.id;

  if (isArrivalTurn) {
    return (
      <StandaloneArrivalCard
        turnId={turn.id}
        lastTurnId={effectiveLastTurnId}
        worldTimestamp={turn.world_snapshot.world_timestamp}
        source="map"
        turnDepthIndex={turn.depth_index}
        cards={firstVisitCards}
        mediaItems={firstVisitMedia}
        manualOverrides={arrivalManualOverrides}
        onToggleCard={onToggleArrivalCard}
        isHighlighted={isHighlighted}
        showDelete={isLastTurn && hasDeleteLastHandler}
        deleteDisabled={isBusy || isDeletingTurn || hasDescendants}
        deleteDisabledTitle={
          hasDescendants
            ? "Cannot undo a map move that has descendant branches"
            : undefined
        }
        onDelete={onDeleteLast}
      />
    );
  }
  const hasArrivalContent = firstVisitCards.length > 0 || firstVisitMedia.length > 0;
  const arrivalNode = hasArrivalContent ? (
    <StandaloneArrivalCard
      key="arrival"
      turnId={turn.id}
      lastTurnId={effectiveLastTurnId}
      worldTimestamp={turn.world_snapshot.world_timestamp}
      source={isRoot ? "scene_start" : "clerk"}
      turnDepthIndex={turn.depth_index}
      cards={firstVisitCards}
      mediaItems={firstVisitMedia}
      manualOverrides={arrivalManualOverrides}
      onToggleCard={onToggleArrivalCard}
    />
  ) : null;
  const isCueMessage = turn.user_message.startsWith("[") && turn.user_message.endsWith("]");
  const toggleCognition = onToggleCognition;
  const toggleMemories = onToggleMemories;
  const handleStartEdit = onStartEdit;
  const handleCancelEdit = onCancelEdit;
  const editingTurn = hasActiveEditingTurn;
  const onDeleteLastTurn = hasDeleteLastHandler;
  const handleSwipeRegenerate = onSwipeRegenerate;
  const handleDeleteLast = onDeleteLast;
  const setActiveAgentModal = onOpenAgentModal;

  const handleToggleBookmark = async () => {
    if (isRoot || isArrivalTurn || isTogglingBookmark || !onUpdateTurnBookmark) return;
    setIsTogglingBookmark(true);
    try {
      await onUpdateTurnBookmark(turn.id, {
        is_bookmarked: !Boolean(turn.is_bookmarked),
      });
    } finally {
      setIsTogglingBookmark(false);
    }
  };

  const renderAgentPills = (t: TurnNodeRecord) => {
    const progress = phase4ProgressByTurn[t.id];
    let agentKeys: string[] = [];

    if (progress && progress.orderedAgentKeys && progress.orderedAgentKeys.length > 0) {
      agentKeys = progress.orderedAgentKeys;
    } else if (t.post_turn) {
      agentKeys = ["clerk", ...Object.keys(t.post_turn.character_deltas || {})];
    } else if (progress && Object.keys(progress.agents).length > 0) {
      agentKeys = Object.keys(progress.agents);
    }

    if (agentKeys.length === 0) return null;

    return agentKeys.map((agentKey) => {
      const isClerkPill = agentKey === "clerk";
      const progressItem = progress?.agents[agentKey];
      const status = progressItem?.status ?? (t.post_turn ? "completed" : "queued");

      const label = isClerkPill
        ? "clerk"
        : t.post_turn?.character_names?.[agentKey] ||
          bundle.character_records?.[agentKey]?.name ||
          progressItem?.label ||
          "Agent";

      let mutations = 0;
      if (isClerkPill) {
        const pt = t.post_turn || progressItem?.provisionalWorldDelta;
        if (pt) {
          if ((pt.elapsed_minutes ?? 0) > 0) mutations += 1;
          if (pt.transition_type && pt.transition_type !== "stay") mutations += 1;
          mutations += pt.scene_flags_updated?.length || 0;
          mutations += pt.scene_flags_removed?.length || 0;
          if (pt.notable_event_summary) mutations += 1;
          const ped = "party_event_delta" in pt ? pt.party_event_delta : null;
          if (
            ped &&
            ((ped.notes?.length ?? 0) > 0 ||
              (ped.invite_outcomes?.length ?? 0) > 0 ||
              (ped.formed_party_ids?.length ?? 0) > 0 ||
              (ped.disbanded_party_ids?.length ?? 0) > 0 ||
              (ped.stayed_behind_ids?.length ?? 0) > 0 ||
              (ped.followed_player_ids?.length ?? 0) > 0 ||
              (ped.movement_events?.length ?? 0) > 0)
          ) {
            mutations += 1;
          }
        }
      } else {
        const cd =
          t.post_turn?.character_deltas?.[agentKey] ||
          progressItem?.provisionalCharacterDelta;
        if (cd) {
          if (cd.updated_want) mutations += 1;
          if (cd.valence_delta !== 0) mutations += 1;
          if (cd.arousal_delta !== 0) mutations += 1;
          mutations += Object.keys(cd.stance_updates || {}).length;
          mutations += cd.items_equipped?.length || 0;
          mutations += cd.items_unequipped?.length || 0;
          mutations += cd.items_obtained?.length || 0;
          mutations += cd.items_removed?.length || 0;
          if (cd.location_transition && cd.location_transition !== "stay_here") mutations += 1;
          mutations += cd.new_memories?.length || 0;
        }
      }

      const isNoop = status === "completed" && mutations === 0;
      const canClick =
        status === "completed" ||
        status === "arbitrating" ||
        Boolean(
          progressItem?.provisionalCharacterDelta ||
            progressItem?.provisionalWorldDelta ||
            t.post_turn
        );

      const statusClass = `agent-pill--${status}`;
      const roleClass = isClerkPill ? "agent-pill--clerk" : "agent-pill--character";
      const noopClass = isNoop ? "agent-pill--noop" : "";

      return (
        <button
          key={agentKey}
          type="button"
          className={`agent-pill ${roleClass} ${statusClass} ${noopClass}`}
          disabled={!canClick}
          title={
            status === "queued"
              ? `${label}: Queued for Phase 4 evaluation...`
              : status === "running"
              ? `${label}: Actively evaluating scene mutations...`
              : status === "arbitrating"
              ? `${label}: Contested item dispute arbitration in progress...`
              : `${label}: Click to inspect ${mutations} state change${
                  mutations === 1 ? "" : "s"
                }`
          }
          onClick={() => setActiveAgentModal({ turnId: t.id, agentKey })}
        >
          {status === "running" && <RefreshCw size={10} className="spin-slow" />}
          {status === "arbitrating" && <Sparkles size={10} className="pulse-fast" />}
          {status === "queued" && <Clock size={10} style={{ opacity: 0.6 }} />}
          {(status === "completed" || status === "failed") &&
            (isClerkPill ? <Globe size={10} /> : <Bot size={10} />)}
          <span>{label}</span>
          {status === "completed" && mutations > 0 && (
            <span className="agent-pill-count">{mutations}</span>
          )}
        </button>
      );
    });
  };

  return (
    <>
      {isRoot && arrivalNode}
      <div
        key="turn-body"
        data-turn-id={turn.id}
        className={`turn-card ${isNarratorTurn ? "narrator-turn-card" : ""} ${
          isEditingThisTurn ? "turn-card--editing" : ""
        } ${isHighlighted ? "turn-card--highlighted" : ""} ${
          hasAnyOpenPopover ? "turn-card--popover-open" : ""
        }`}
      >
              {!isRoot && (
                <div className="turn-card-top-row">
                  <div className="turn-bookmark-slot">
                    <button
                      type="button"
                      className={`turn-bookmark-btn ${
                        turn.is_bookmarked ? "turn-bookmark-btn--active" : ""
                      }`}
                      data-turn-bookmark-toggle={turn.id}
                      aria-pressed={Boolean(turn.is_bookmarked)}
                      aria-label={
                        turn.is_bookmarked
                          ? "Remove bookmark from this turn"
                          : "Bookmark this turn"
                      }
                      title={
                        turn.is_bookmarked
                          ? "Bookmarked — click to remove bookmark (any saved note is retained)"
                          : "Bookmark this turn"
                      }
                      disabled={isTogglingBookmark || !onUpdateTurnBookmark}
                      onClick={() => void handleToggleBookmark()}
                    >
                      <Bookmark
                        size={14}
                        fill={turn.is_bookmarked ? "currentColor" : "none"}
                      />
                    </button>
                    {!isArrivalTurn &&
                      !isInsideClosedChapter &&
                      onRequestCloseChapter && (
                        <button
                          type="button"
                          className="turn-chapter-close-btn"
                          data-turn-close-chapter={turn.id}
                          disabled={isBusy || isDeletingTurn}
                          aria-label={`Close chapter at Turn #${turn.depth_index}`}
                          title={`Close chapter ending at Turn #${turn.depth_index}`}
                          onClick={() => onRequestCloseChapter(turn)}
                        >
                          <BookPlus size={14} />
                        </button>
                      )}
                  </div>
                  <div className="turn-prompt-slot">
                    {isEditingThisTurn && (
                      <div className="turn-editing-banner-pill">
                        <Edit3 size={11} color="var(--accent-amber)" />
                        <span>Editing in composer...</span>
                      </div>
                    )}
                    {isCueMessage ? (
                      turn.user_message.toLowerCase().includes("advance the story") ||
                      turn.user_message.toLowerCase().includes("wait for") ||
                      turn.user_message.toLowerCase().includes("minutes elapse") ? (
                        <div className="user-bubble user-bubble-narrator-time">
                          <Clock size={12} color="var(--accent-amber)" />
                          <span>{turn.user_message.replace(/^\[|\]$/g, "")}</span>
                        </div>
                      ) : turn.user_message.toLowerCase().includes("complication") ? (
                        <div className="user-bubble user-bubble-narrator-complication">
                          <AlertTriangle size={12} color="var(--accent-rose)" />
                          <span>{turn.user_message.replace(/^\[|\]$/g, "")}</span>
                        </div>
                      ) : (
                        <div className="user-bubble user-bubble-narrator-cue">
                          <Sparkles size={12} color="var(--accent-cyan)" />
                          <span>{turn.user_message}</span>
                        </div>
                      )
                    ) : showPersonaPortrait ? (
                      <div className="user-prompt-row">
                        {renderUserMessageBubble(
                          turn.user_message,
                          allCampaignCharacters,
                          presentCharacterIds,
                          turn.whispers
                        )}
                        <img
                          src={personaPortraitUrl!}
                          alt={bundle.campaign.persona_snapshot?.name || "Protagonist"}
                          title={bundle.campaign.persona_snapshot?.name || "Protagonist"}
                          className="user-prompt-avatar"
                          onError={() => setBrokenPersonaPortraitUrl(personaPortraitUrl)}
                        />
                      </div>
                    ) : (
                      renderUserMessageBubble(turn.user_message, allCampaignCharacters, presentCharacterIds, turn.whispers)
                    )}
                    {turn.pre_turn?.prose_guidance && (
                      <ProseGuidancePill guidance={turn.pre_turn.prose_guidance} />
                    )}
                  </div>
                </div>
              )}

              {/* Staged Director Choices Badge Strip */}
              {!isRoot &&
                turn.pre_turn?.character_choices &&
                Object.keys(turn.pre_turn.character_choices).length > 0 && (
                  <div
                    style={{
                      display: "flex",
                      gap: 6,
                      flexWrap: "wrap",
                      margin: "4px 0 2px",
                    }}
                  >
                    {Object.entries(turn.pre_turn.character_choices).map(
                      ([cid, cSet]) => {
                        const cName =
                          turn.cognition_character_names?.[cid] ||
                          bundle.character_records?.[cid]?.name ||
                          (cid === character.id ? character.name : "Character");
                        return (
                          <span
                            key={cid}
                            className="badge"
                            style={{
                              background: "var(--emerald-bg-subtle)",
                              borderColor: "var(--emerald-border)",
                              color: "var(--emerald-fg)",
                              fontSize: "0.71rem",
                              display: "inline-flex",
                              alignItems: "center",
                              gap: 4,
                            }}
                            title={cSet.options
                              .map(
                                (o) =>
                                  `${o.label}${
                                    o.gate && o.gate !== "any"
                                      ? ` (${o.gate})`
                                      : ""
                                  }`
                              )
                              .join(" | ")}
                          >
                            <ListChecks size={11} />
                            Director Choices ({cName}): {cSet.options.length}{" "}
                            option{cSet.options.length === 1 ? "" : "s"}
                          </span>
                        );
                      }
                    )}
                  </div>
                )}

              {/* Phase 1 Auxiliary Pre-Turn & RAG Badges */}
              {!isRoot && (
                <div className="meta-strip">
                  {isNarratorTurn && (
                    <span className="badge badge-narrator">
                      <Eye size={12} color="var(--accent-cyan)" />
                      {turn.user_message.toLowerCase().includes("advance") ||
                      turn.user_message.toLowerCase().includes("wait")
                        ? "Narrator (Time Advance)"
                        : turn.user_message.toLowerCase().includes("complication")
                        ? "Narrator (Complication)"
                        : "Narrator (Objective Lens)"}
                    </span>
                  )}
                  {!isNarratorTurn && isSoloTurn && (
                    <span className="badge badge-narrator">
                      <Compass size={12} color="var(--accent-cyan)" />
                      Solo Scene
                    </span>
                  )}
                  <span className="badge" title={turn.pre_turn.subtext_interpretation}>
                    <Sparkles size={12} color="var(--accent-cyan)" />
                    Tone: {turn.pre_turn.user_sentiment}
                  </span>

                  {turn.pre_turn.spatial_intent !== "stay" && (
                    <span className="badge">
                      <Compass size={12} color="var(--accent-amber)" />
                      Intent: {turn.pre_turn.spatial_intent}
                      {turn.pre_turn.target_location_hint
                        ? ` (${turn.pre_turn.target_location_hint})`
                        : ""}
                    </span>
                  )}

                  {turn.pre_turn.party_action && (
                    <span className="badge badge-party">
                      <Users size={12} color="var(--accent-cyan)" />
                      {formatPartyActionBadgeLabel(
                        turn.pre_turn.party_action,
                        turn.cognition_character_names
                      )}
                    </span>
                  )}

                  {(() => {
                    const charRolls = turn.pre_turn.character_rolls;
                    const rollsToRender: Array<{ id: string; roll: DiceRollResult }> = [];
                    if (charRolls && Object.keys(charRolls).length > 0) {
                      const speakerOrder = turn.pre_turn.speaker_order || [];
                      const orderedIds = [
                        ...speakerOrder.filter((id) => id in charRolls),
                        ...Object.keys(charRolls).filter((id) => !speakerOrder.includes(id)),
                      ];
                      for (const cid of orderedIds) {
                        rollsToRender.push({ id: cid, roll: charRolls[cid] });
                      }
                    } else if (turn.pre_turn.resolved_roll) {
                      rollsToRender.push({
                        id: turn.pre_turn.resolved_roll.character_id || "default",
                        roll: turn.pre_turn.resolved_roll,
                      });
                    }

                    return rollsToRender.map(({ id, roll: r }) => {
                      const charName =
                        id === "__solo__"
                          ? r.character_name
                          : r.character_name ||
                            (id !== "default" && turn.cognition_character_names?.[id]) ||
                            (id !== "default" && bundle.character_records?.[id]?.name) ||
                            (id === character.id ? character.name : null);
                      const label = charName && charName !== "Narrator" ? `${charName}: ` : "";
                      return (
                        <span
                          key={id}
                          className={`badge badge-dice ${getTierBadgeClass(r.outcome_tier)}`}
                          title={r.narrative_directive}
                        >
                          <Dices size={13} />
                          {label}{r.skill_or_approach}: d20({r.d20_raw})
                          {r.modifier >= 0 ? `+${r.modifier}` : r.modifier} ={" "}
                          {r.total} vs DC {r.difficulty_class} [{r.outcome_tier}]
                        </span>
                      );
                    });
                  })()}

                  {turn.recalled_items.length > 0 && (
                    <button
                      type="button"
                      className="badge badge-rag"
                      style={{ cursor: "pointer" }}
                      onClick={() => toggleMemories(turn.id)}
                    >
                      RAG Injected: {turn.recalled_items.length} shards
                    </button>
                  )}
                </div>
              )}

              {memOpen && turn.recalled_items.length > 0 && (
                <div
                  style={{
                    background: "rgba(16, 185, 129, 0.07)",
                    border: "1px solid rgba(16, 185, 129, 0.3)",
                    borderRadius: 8,
                    padding: "8px 12px",
                    fontSize: "0.78rem",
                    display: "flex",
                    flexDirection: "column",
                    gap: 6,
                  }}
                >
                  {turn.recalled_items.map((item) => (
                    <div key={item.id}>
                      <strong style={{ color: "#6ee7b7" }}>
                        [{item.source_type.toUpperCase()}] {item.title}
                      </strong>{" "}
                      <span style={{ color: "var(--text-muted)" }}>
                        (score {item.score.toFixed(2)})
                      </span>
                      : {item.content}
                    </div>
                  ))}
                </div>
              )}

              {/* Phase 3 Multi-Step <cognition> Drawer */}
              {(() => {
                if (turn.depth_index === 0 || isSoloTurn) {
                  return null;
                }
                const isNarratorTurn = isNarratorTurnNode(turn);
                const hasMultiCognition = Boolean(
                  turn.cognitions && Object.keys(turn.cognitions).length > 0
                );
                const charIds = hasMultiCognition
                  ? Object.keys(turn.cognitions!)
                  : [character.id];
                const selectedCharId =
                  selectedCognitionCharIdByTurn[turn.id] ??
                  (charIds.includes(character.id) ? character.id : charIds[0]);
                const activeCognition =
                  (turn.cognitions && turn.cognitions[selectedCharId]) ||
                  turn.cognition;
                const activeCharName =
                  (turn.cognition_character_names &&
                    turn.cognition_character_names[selectedCharId]) ||
                  bundle.character_records?.[selectedCharId]?.name ||
                  (selectedCharId === character.id
                    ? character.name
                    : "Character");

                const isSkipped = isTurnCognitionSkipped(turn, activeCognition);
                const showRetained = Boolean(showRetainedIds[turn.id]);

                return (
                  <div
                    className={`cognition-box ${
                      isSkipped ? "cognition-box-skipped" : ""
                    }`}
                  >
                    <div
                      className="cognition-header"
                      onClick={() => toggleCognition(turn.id)}
                    >
                      <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        {isNarratorTurn ? (
                          <Eye size={14} color="var(--accent-cyan)" />
                        ) : isSkipped ? (
                          <AlertTriangle size={14} color="#f59e0b" />
                        ) : (
                          <Brain size={14} />
                        )}
                        {isNarratorTurn ? (
                          <>
                            Objective Scene Observation
                            <span className="cognition-header-detail">
                              {" "}
                              (Detached &amp; Indifferent)
                            </span>
                          </>
                        ) : isSkipped ? (
                          <>
                            {activeCharName} Inner Cognition
                            <span className="cognition-header-detail">
                              {" "}
                              (Skipped by Model)
                            </span>
                          </>
                        ) : charIds.length > 1 ? (
                          <>
                            {activeCharName} Inner Cognition
                            <span className="cognition-header-detail">
                              {" "}
                              ({charIds.length} Characters Evaluated)
                            </span>
                          </>
                        ) : (
                          <>
                            {activeCharName} Inner Cognition
                            <span className="cognition-header-detail">
                              {" "}
                              (Recall → Feel → Want → Plan)
                            </span>
                          </>
                        )}
                      </span>
                      <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        {isSkipped ? (
                          <span className="cognition-skipped-pill">
                            <AlertTriangle size={11} />
                            Skipped by Model
                          </span>
                        ) : (
                          !isNarratorTurn && (
                            <span
                              style={{
                                fontSize: "0.72rem",
                                color: "var(--text-secondary)",
                              }}
                            >
                              {activeCognition.feeling_tone
                                ? `${activeCognition.feeling_tone} · ${activeCognition.feeling_intensity || "moderate"}`
                                : `Valence ${activeCognition.valence >= 0 ? "+" : ""}${activeCognition.valence.toFixed(2)} | Arousal ${activeCognition.arousal.toFixed(2)}`}
                            </span>
                          )
                        )}
                        {cogOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                      </span>
                    </div>

                    {cogOpen && (
                      <>
                        {charIds.length > 1 && !isNarratorTurn && (
                          <div className="cognition-char-tabs">
                            {charIds.map((cid) => {
                              const isSelected = cid === selectedCharId;
                              const cName =
                                turn.cognition_character_names?.[cid] ||
                                bundle.character_records?.[cid]?.name ||
                                (cid === character.id ? character.name : cid);
                              const cBlock = turn.cognitions?.[cid];
                              const isPrimary = cid === character.id;
                              return (
                                <button
                                  key={cid}
                                  type="button"
                                  className={`cognition-char-tab ${
                                    isSelected ? "cognition-char-tab--active" : ""
                                  }`}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setSelectedCognitionCharIdByTurn((prev) => ({
                                      ...prev,
                                      [turn.id]: cid,
                                    }));
                                  }}
                                  title={`View cognition for ${cName}${
                                    isPrimary ? " (Primary Speaker)" : ""
                                  }`}
                                >
                                  <Brain size={11} />
                                  <span>{cName}</span>
                                  {isPrimary && (
                                    <span
                                      style={{
                                        fontSize: "0.62rem",
                                        opacity: 0.75,
                                      }}
                                    >
                                      (Speaker)
                                    </span>
                                  )}
                                  {cBlock && (
                                    <span
                                      style={{
                                        fontSize: "0.65rem",
                                        opacity: 0.65,
                                        marginLeft: 2,
                                      }}
                                    >
                                      [{cBlock.valence >= 0 ? "+" : ""}
                                      {cBlock.valence.toFixed(1)},{" "}
                                      {cBlock.arousal.toFixed(1)}]
                                    </span>
                                  )}
                                </button>
                              );
                            })}
                          </div>
                        )}

                        {(() => {
                          const charRoll =
                            turn.pre_turn?.character_rolls?.[selectedCharId] ??
                            (selectedCharId === character.id ? turn.pre_turn?.resolved_roll : undefined);
                          if (!charRoll) return null;
                          return (
                            <div
                              className={`cognition-roll-banner ${getTierBadgeClass(charRoll.outcome_tier)}`}
                              style={{
                                margin: "6px 12px 10px",
                                padding: "8px 12px",
                                borderRadius: 6,
                                border: "1px solid",
                                fontSize: "0.75rem",
                                display: "flex",
                                flexDirection: "column",
                                gap: 4,
                              }}
                            >
                              <div
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  justifyContent: "space-between",
                                  gap: 8,
                                }}
                              >
                                <span
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 6,
                                    fontWeight: 600,
                                  }}
                                >
                                  <Dices size={13} />
                                  {charRoll.skill_or_approach}: {charRoll.outcome_tier}
                                </span>
                                <span style={{ opacity: 0.85, fontSize: "0.72rem" }}>
                                  Rolled {charRoll.total} (d20: {charRoll.d20_raw}
                                  {charRoll.modifier >= 0 ? `+${charRoll.modifier}` : charRoll.modifier}) vs DC{" "}
                                  {charRoll.difficulty_class}
                                </span>
                              </div>
                              {charRoll.plan_directive && (
                                <div style={{ fontSize: "0.72rem", opacity: 0.9 }}>
                                  <strong>Plan Directive:</strong> {charRoll.plan_directive}
                                </div>
                              )}
                            </div>
                          );
                        })()}

                        {(() => {
                          const choiceRes =
                            turn.pre_turn?.choice_resolutions?.[selectedCharId];
                          const choiceSet =
                            turn.pre_turn?.character_choices?.[selectedCharId];
                          const selectedChoice = activeCognition.selected_choice;
                          const compliance = activeCognition.choice_compliance;
                          const complianceNote =
                            activeCognition.choice_compliance_note;

                          if (!choiceRes && !choiceSet && !selectedChoice)
                            return null;

                          return (
                            <div
                              style={{
                                margin: "6px 12px 10px",
                                padding: "8px 12px",
                                borderRadius: 6,
                                border: "1px solid var(--emerald-border)",
                                background: "var(--emerald-bg-subtle)",
                                fontSize: "0.75rem",
                                display: "flex",
                                flexDirection: "column",
                                gap: 6,
                              }}
                            >
                              <div
                                style={{
                                  display: "flex",
                                  alignItems: "center",
                                  justifyContent: "space-between",
                                  gap: 8,
                                  flexWrap: "wrap",
                                }}
                              >
                                <span
                                  style={{
                                    display: "flex",
                                    alignItems: "center",
                                    gap: 6,
                                    fontWeight: 600,
                                    color: "var(--emerald-fg)",
                                  }}
                                >
                                  <ListChecks size={13} />
                                  Director Choices Guidance
                                </span>
                                {compliance && (
                                  <span
                                    className={`choice-compliance-badge ${
                                      compliance === "followed"
                                        ? "choice-compliance-followed"
                                        : compliance === "coerced"
                                        ? "choice-compliance-coerced"
                                        : "choice-compliance-fallback"
                                    }`}
                                    title={complianceNote || undefined}
                                  >
                                    {compliance === "followed" &&
                                      "✓ Choice Adopted"}
                                    {compliance === "coerced" &&
                                      "⚡ Directorial Intervention"}
                                    {compliance === "free_fallback" &&
                                      "○ Gated Out — Decided Freely"}
                                  </span>
                                )}
                              </div>

                              {selectedChoice && (
                                <div
                                  style={{
                                    fontSize: "0.74rem",
                                    color: "var(--text-primary)",
                                  }}
                                >
                                  <strong style={{ color: "var(--emerald-fg)" }}>
                                    Selected Option:
                                  </strong>{" "}
                                  “{selectedChoice}”
                                </div>
                              )}

                              {complianceNote && compliance === "coerced" && (
                                <div
                                  style={{
                                    fontSize: "0.70rem",
                                    color: "#fde047",
                                    opacity: 0.9,
                                    fontStyle: "italic",
                                  }}
                                >
                                  Notice: {complianceNote}
                                </div>
                              )}

                              {choiceRes &&
                                choiceRes.options_evaluated &&
                                choiceRes.options_evaluated.length > 0 && (
                                  <div
                                    style={{
                                      display: "flex",
                                      gap: 4,
                                      flexWrap: "wrap",
                                      marginTop: 2,
                                    }}
                                  >
                                    {choiceRes.options_evaluated.map((opt) => {
                                      const isChosen =
                                        opt.label === selectedChoice;
                                      const isEliminated =
                                        opt.status === "eliminated";
                                      return (
                                        <span
                                          key={opt.id}
                                          style={{
                                            fontSize: "0.69rem",
                                            padding: "2px 6px",
                                            borderRadius: 4,
                                            border: "1px solid",
                                            textDecoration: isEliminated
                                              ? "line-through"
                                              : "none",
                                            opacity: isEliminated ? 0.5 : 1,
                                            background: isChosen
                                              ? "rgba(34, 197, 94, 0.2)"
                                              : isEliminated
                                              ? "rgba(239, 68, 68, 0.1)"
                                              : "rgba(255, 255, 255, 0.05)",
                                            borderColor: isChosen
                                              ? "rgba(34, 197, 94, 0.5)"
                                              : isEliminated
                                              ? "rgba(239, 68, 68, 0.3)"
                                              : "var(--border-subtle)",
                                            color: isChosen
                                              ? "#86efac"
                                              : isEliminated
                                              ? "var(--text-muted)"
                                              : "var(--text-secondary)",
                                          }}
                                        >
                                          {isChosen
                                            ? "✓ "
                                            : isEliminated
                                            ? "✕ "
                                            : ""}
                                          {opt.label}
                                          {opt.gate && opt.gate !== "any"
                                            ? ` [${opt.gate}]`
                                            : ""}
                                        </span>
                                      );
                                    })}
                                  </div>
                                )}
                            </div>
                          );
                        })()}

                        {isNarratorTurn ? (
                          <div className="cognition-steps">
                            <div className="cog-step">
                              <div className="cog-step-label">Focus Area</div>
                              <div>
                                {activeCognition.recall || bundle.active_location.name}
                              </div>
                            </div>
                            <div className="cog-step">
                              <div className="cog-step-label">Stance</div>
                              <div>
                                Impersonal, neutral, zero emotional puppeteering or
                                helpful hints.
                              </div>
                            </div>
                            <div className="cog-step">
                              <div className="cog-step-label">Directorial Plan</div>
                              <div>
                                {activeCognition.plan ||
                                  "Sensory environmental description"}
                              </div>
                            </div>
                          </div>
                        ) : isSkipped ? (
                          <div className="cognition-skipped-content">
                            <div className="cognition-skipped-banner">
                              <div className="cognition-skipped-banner-title">
                                <AlertTriangle size={15} />
                                <span>Cognitive Introspection Skipped</span>
                              </div>
                              <div className="cognition-skipped-banner-desc">
                                The model bypassed the <code>&lt;cognition&gt;</code> block
                                and generated narrative prose directly. Emotional stance
                                and tactical intentions were retained from prior context to
                                maintain continuity, but no new inner thoughts were
                                generated for this turn.
                              </div>
                              <button
                                type="button"
                                className="cognition-retained-toggle"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggleRetained(turn.id);
                                }}
                              >
                                {showRetained
                                  ? "Hide retained state values"
                                  : "Inspect retained state values"}
                              </button>
                            </div>

                            {showRetained && (
                              <div className="cognition-steps cognition-steps-retained">
                                <div className="cog-step cog-step-muted">
                                  <div className="cog-step-label">
                                    1. Memory Recall (Retained)
                                  </div>
                                  <div>
                                    {activeCognition.recall || "None (Omitted)"}
                                  </div>
                                </div>
                                <div className="cog-step cog-step-muted">
                                  <div className="cog-step-label">
                                    2. Affect & Feeling (Retained)
                                  </div>
                                  <div>
                                    {activeCognition.feeling || "Unchanged"}
                                    <div
                                      style={{
                                        fontSize: "0.7rem",
                                        marginTop: 4,
                                        color: "var(--text-secondary)",
                                      }}
                                    >
                                      Valence:{" "}
                                      {activeCognition.valence >= 0 ? "+" : ""}
                                      {activeCognition.valence.toFixed(2)} | Arousal:{" "}
                                      {activeCognition.arousal.toFixed(2)}
                                    </div>
                                  </div>
                                </div>
                                <div className="cog-step cog-step-muted">
                                  <div className="cog-step-label">
                                    3. Immediate Want (Retained)
                                  </div>
                                  <div>{activeCognition.want || "Unchanged"}</div>
                                </div>
                                <div className="cog-step cog-step-muted">
                                  <div className="cog-step-label">
                                    4. Tactical Plan (Retained)
                                  </div>
                                  <div>{activeCognition.plan || "Unchanged"}</div>
                                </div>
                              </div>
                            )}
                          </div>
                        ) : (
                          <div className="cognition-steps">
                            <div className="cog-step">
                              <div className="cog-step-label">1. Memory Recall</div>
                              <div>
                                {activeCognition.recall || "Present in the moment."}
                              </div>
                            </div>
                            <div className="cog-step">
                              <div className="cog-step-label">2. Affect & Feeling</div>
                              <div>{activeCognition.feeling}</div>
                            </div>
                            <div className="cog-step">
                              <div className="cog-step-label">3. Immediate Want</div>
                              <div>{activeCognition.want}</div>
                            </div>
                            <div className="cog-step">
                              <div className="cog-step-label">4. Tactical Plan</div>
                              <div>{activeCognition.plan}</div>
                            </div>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                );
              })()}

              {/* Speaker Emotion Portrait Header (when available) & Narrative Prose */}
              {!isNarratorTurn &&
                !isSoloTurn &&
                (() => {
                  const actorId = turn.actor_id || character.id;
                  const speakerChar =
                    bundle.character_records?.[actorId] ||
                    (actorId === character.id ? character : null);
                  const speakerState =
                    turn.character_states?.[actorId] ||
                    (turn.character_state?.character_id === actorId
                      ? turn.character_state
                      : null);
                  const activeEmotion =
                    speakerState?.care_state?.active_emotion ?? "default";
                  const speakerPortrait = getCharacterEmotionPortrait(
                    speakerChar,
                    activeEmotion
                  );
                  if (!speakerPortrait) return null;
                  return (
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 10,
                        marginBottom: 8,
                      }}
                    >
                      <img
                        src={speakerPortrait}
                        alt={`${speakerChar?.name || "Speaker"} (${activeEmotion})`}
                        title={`Expression: ${activeEmotion}`}
                        style={{
                          width: 36,
                          height: 36,
                          borderRadius: "50%",
                          objectFit: "cover",
                          border: "1px solid var(--border-subtle)",
                          flexShrink: 0,
                        }}
                      />
                      <div style={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                          <span style={{ fontWeight: 600, fontSize: "0.82rem" }}>
                            {speakerChar?.name}
                          </span>
                          {activeEmotion !== "default" && (
                            <span
                              className="badge"
                              style={{
                                fontSize: "0.64rem",
                                padding: "0px 6px",
                                textTransform: "capitalize",
                              }}
                            >
                              {activeEmotion}
                            </span>
                          )}
                        </div>
                        {(speakerState?.care_state?.outward_demeanor ||
                          speakerState?.mood_label) && (
                          <span
                            style={{
                              fontSize: "0.72rem",
                              color: "var(--text-muted)",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                            }}
                          >
                            {speakerState?.care_state?.outward_demeanor ||
                              speakerState?.mood_label}
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })()}
              <div className="prose-body">{renderFormattedProse(turn.raw_prose)}</div>

              {/* Turn Footer: Clock, Post-Turn Delta, Phase 4 Agent Mutation Pills, Swipe/Regenerate */}
              <div className="turn-card-footer">
                <div className="turn-card-footer-row">
                  <div className="turn-card-meta">
                    <span className="turn-meta-pill">
                      <span className="turn-meta-pill-turn">
                        Turn #{turn.depth_index}
                      </span>
                      {turn.world_snapshot.world_timestamp && (
                        <>
                          <span
                            className="turn-meta-pill-divider"
                            aria-hidden="true"
                          />
                          <span className="turn-meta-pill-time">
                            {turn.world_snapshot.world_timestamp}
                          </span>
                        </>
                      )}
                    </span>
                    <TurnProseModelPill
                      turn={turn}
                      routing={turn.routing}
                      isOpen={effectiveModelPopoverOpen}
                      onToggle={handleToggleModelPopover}
                      onClose={handleCloseModelPopover}
                      onInspectFullTelemetry={onOpenContextHealthForTurn}
                    />
                    {turn.post_turn?.notable_event_summary && (
                      <span style={{ color: "var(--accent-amber)" }}>
                        ★ {turn.post_turn.notable_event_summary}
                      </span>
                    )}
                    {!isRoot &&
                      getPlayerArrivalEventsFromTurn(turn.post_turn).map((ev, idx) => (
                        <span
                          key={`${ev.unit_id}-${idx}`}
                          className="turn-arrival-pill"
                          title={ev.note || `${ev.unit_name} arrived here`}
                        >
                          {ev.note || `${ev.unit_name} arrived at scene`}
                        </span>
                      ))}
                    {!isRoot &&
                      (() => {
                        const departureEvents = getExcusedDepartureEventsFromTurn(
                          turn.post_turn
                        );
                        if (departureEvents.length === 0) return null;
                        const unlockLore = Boolean(
                          bundle.campaign.world_settings?.unlock_lore
                        );
                        const reachableIds = unlockLore
                          ? null
                          : computeNonSecretReachableLocationIds(
                              bundle.visible_locations ?? [],
                              bundle.visible_edges ?? [],
                              {
                                startLocationId:
                                  (bundle.visible_locations ?? []).find(
                                    (l) => l.is_starting_location
                                  )?.id ??
                                  bundle.visible_locations?.[0]?.id ??
                                  bundle.active_location?.id,
                                revealedEdgeIds:
                                  turn.world_snapshot?.revealed_edge_ids ??
                                  bundle.current_world_snapshot?.revealed_edge_ids ??
                                  [],
                                visitedLocationIds:
                                  turn.world_snapshot?.visited_location_ids ??
                                  bundle.current_world_snapshot?.visited_location_ids ??
                                  [],
                                currentLocationId:
                                  turn.world_snapshot?.active_location_id ??
                                  bundle.active_location?.id,
                              }
                            );
                        return departureEvents.map((ev, idx) => {
                          const fromHidden = Boolean(
                            ev.from_location_id &&
                              (isSecretRoutineLocationId(ev.from_location_id) ||
                                (reachableIds !== null &&
                                  !reachableIds.has(ev.from_location_id)))
                          );
                          const toHidden = Boolean(
                            ev.to_location_id &&
                              (isSecretRoutineLocationId(ev.to_location_id) ||
                                (reachableIds !== null &&
                                  !reachableIds.has(ev.to_location_id)))
                          );
                          const nextHidden = Boolean(
                            ev.next_waypoint_id &&
                              (isSecretRoutineLocationId(ev.next_waypoint_id) ||
                                (reachableIds !== null &&
                                  !reachableIds.has(ev.next_waypoint_id)))
                          );
                          const maskNote =
                            !unlockLore &&
                            ((!ev.to_location_id && !ev.next_waypoint_id) ||
                              fromHidden ||
                              toHidden ||
                              nextHidden);
                          const safeText = maskNote
                            ? `${ev.unit_name} excused themselves and left.`
                            : (ev.note || "").trim() ||
                              `${ev.unit_name} excused themselves and left.`;
                          return (
                            <span
                              key={`dep-${ev.unit_id}-${idx}`}
                              className="turn-departure-pill"
                              title={safeText}
                            >
                              {safeText}
                            </span>
                          );
                        });
                      })()}

                    {/* Phase 4 Clerk & Character Agent Badges ("Pills") */}
                    {!isRoot && (
                      <div className="agent-pills-row">
                        {renderAgentPills(turn)}
                      </div>
                    )}
                  </div>

                  <div className="turn-card-actions">
                    <TurnSwipeSwitcher
                      turn={turn}
                      siblings={siblings}
                      childCountByTurnId={childCountByTurnId}
                      isBusy={isBusy}
                      isOpen={effectiveSwipePopoverOpen}
                      onToggle={handleToggleSwipePopover}
                      onClose={handleCloseSwipePopover}
                      onSelectTurn={(sibId) => {
                        if (editingTurn) handleCancelEdit();
                        void onCheckoutTurn(sibId);
                      }}
                    />

                    {!isLastTurn && bundle.active_branch_turns.length > 1 && (
                      <button
                        type="button"
                        className="btn turn-action-btn"
                        disabled={isBusy || isDeletingTurn}
                        onClick={() => {
                          if (editingTurn) handleCancelEdit();
                          if (onBranchFromTurn) {
                            void onBranchFromTurn(turn);
                          } else {
                            void onCheckoutTurn(turn.id);
                          }
                        }}
                        title={`Branch from here — rewind to Turn #${turn.depth_index} without deleting the current timeline`}
                      >
                        <GitBranch size={12} />
                        <span>Branch</span>
                      </button>
                    )}

                    {isLastTurn && (
                      <button
                        type="button"
                        className={`btn turn-action-btn ${isEditingThisTurn ? "btn-amber" : ""}`}
                        disabled={isBusy || isDeletingTurn}
                        onClick={() => {
                          if (isEditingThisTurn) {
                            handleCancelEdit();
                          } else {
                            handleStartEdit(turn);
                          }
                        }}
                        title={
                          isEditingThisTurn
                            ? "Cancel editing this turn"
                            : "Edit last message in composer and generate a new swipe"
                        }
                      >
                        <Edit3 size={12} />
                        <span>{isEditingThisTurn ? "Editing..." : "Edit"}</span>
                      </button>
                    )}

                    {!isRoot && (
                      <button
                        type="button"
                        className="btn turn-action-btn"
                        disabled={isBusy || isDeletingTurn}
                        onClick={() => handleSwipeRegenerate(turn)}
                        title="Swipe / Regenerate this turn from its parent state snapshot"
                      >
                        <RefreshCw size={12} />
                        <span>Swipe</span>
                      </button>
                    )}

                    {!isRoot &&
                      onRetryWithRoute &&
                      routingConfig?.enabled &&
                      routingConfig.rules.some((r) => r.enabled) && (
                        <TurnRetryWithRouteMenu
                          turn={turn}
                          routingConfig={routingConfig}
                          disabled={isBusy || isDeletingTurn}
                          onRetryWithRoute={onRetryWithRoute}
                        />
                      )}

                    {isLastTurn && onDeleteLastTurn && (
                      <>
                        <span className="turn-actions-divider" aria-hidden="true" />
                        <button
                          type="button"
                          className={`btn btn-danger turn-action-btn turn-delete-btn ${
                            confirmDelete ? "turn-delete-btn--confirm" : ""
                          }`}
                          disabled={isBusy || isDeletingTurn || hasDescendants || isChapterBoundaryLocked}
                          onClick={() => {
                            if (!confirmDelete) {
                              setConfirmDelete(true);
                              return;
                            }
                            setConfirmDelete(false);
                            handleDeleteLast();
                          }}
                          aria-label={
                            isChapterBoundaryLocked
                              ? "Cannot delete a turn that closes a chapter — reopen or adjust the chapter first"
                              : hasDescendants
                              ? "Cannot delete a turn that has descendant branches"
                              : confirmDelete
                              ? "Confirm delete last turn and unfollowed swipes"
                              : "Delete last message and its unfollowed swipes"
                          }
                          title={
                            isChapterBoundaryLocked
                              ? "Cannot delete a turn that closes a chapter — reopen or adjust the chapter first"
                              : hasDescendants
                              ? "Cannot delete a turn that has descendant branches"
                              : confirmDelete
                              ? "Tap again to permanently delete last turn and unfollowed swipes"
                              : "Delete last message and its unfollowed swipes"
                          }
                        >
                          <Trash2 size={12} aria-hidden="true" />
                          {confirmDelete ? (
                            <span className="turn-delete-confirm-label">Confirm?</span>
                          ) : (
                            <span className="turn-delete-label">Delete</span>
                          )}
                        </button>
                      </>
                    )}
                  </div>
                </div>

                {/* Bookmark Note Display / Inline Editor (strictly below notable_event_summary) */}
                {!isRoot && turn.is_bookmarked && (
                  <TurnBookmarkNoteRow
                    turn={turn}
                    onSaveNote={async (tid, note) => {
                      await onUpdateTurnBookmark?.(tid, { user_note: note });
                    }}
                    onSummarizeTurn={onSummarizeTurnForBookmark}
                  />
                )}
              </div>
            </div>
      {!isRoot && arrivalNode}
    </>
  );
};
