import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bookmark,
  BookPlus,
  Clock,
  Edit3,
  Sparkles,
} from "lucide-react";
import type {
  CampaignStateBundle,
  CharacterRecord,
  ModelRoutingConfig,
  Phase4TurnProgress,
  RecalledMemoryItem,
  TurnBookmarkUpdatePayload,
  TurnFeedProseEditConfig,
  TurnNodeRecord,
} from "../../types";
import {
  countTurnDescendantBranches,
  type TurnTreeNodeLike,
} from "../../utils/turnTree";
import { getTurnTreeNodes } from "../../utils/turnTree";
import {
  resolveActivePovActorId,
  resolveActivePovDisplayName,
  resolveActivePovPortraitUrl,
  resolveCampaignPersonaActorId,
} from "../../utils/actorIdentity";
import { resolveEffectiveTurnPovDisplay } from "../../utils/povFeedHelpers";
import { getCharacterEmotionPortrait } from "../../utils/entityImages";
import { isFastTravelTurn } from "../../utils/fastTravelHelpers";
import { isSoloTurnNode } from "../../utils/narratorCognition";
import type { ActiveAgentModalTarget } from "../inspector/AgentChangesModal";
import type { ContextHealthTab } from "./ContextHealthModal";
import { FastTravelBannerCard } from "./FastTravelBannerCard";
import { StandaloneArrivalCard } from "./StandaloneArrivalCard";
import { ProseGuidancePill } from "./ProseGuidancePill";
import { renderFormattedProse, renderUserMessageBubble } from "./chatHelpers";
import { shouldDeferTurnCardRendering } from "./stage/chatStageHelpers";
import { TurnPreTurnBadges } from "./turnCard/TurnPreTurnBadges";
import { TurnCognitionDrawer } from "./turnCard/TurnCognitionDrawer";
import { TurnFooterBar } from "./turnCard/TurnFooterBar";
import { TurnProseEditor } from "./turnCard/TurnProseEditor";

export interface TurnCardProps {
  turn: TurnNodeRecord;
  turnIdx: number;
  bundle: CampaignStateBundle;
  character: CharacterRecord | null;
  allCampaignCharacters: CharacterRecord[];
  presentCharacterIds: string[];
  siblings: TurnTreeNodeLike[];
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
  onOpenContextHealthForTurn?: (
    turn: TurnNodeRecord,
    tab?: ContextHealthTab
  ) => void;
  isInsideClosedChapter?: boolean;
  segmentTurnIndex?: number;
  segmentTurnCount?: number;
  isChapterBoundaryLocked?: boolean;
  onRequestCloseChapter?: (turn: TurnNodeRecord) => void;
  recalledItemsOverride?: RecalledMemoryItem[] | null;
  isLoadingMemories?: boolean;
  memoriesLoadError?: string | null;
  onRetryMemories?: (turnId: string) => Promise<unknown> | void;
  proseEdit?: TurnFeedProseEditConfig;
}

export const TurnCard: React.FC<TurnCardProps> = React.memo(({
  turn,
  turnIdx: _turnIdx,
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
  segmentTurnIndex = 0,
  segmentTurnCount = 1,
  isChapterBoundaryLocked = false,
  onRequestCloseChapter,
  recalledItemsOverride,
  isLoadingMemories = false,
  memoriesLoadError = null,
  onRetryMemories,
  proseEdit,
}) => {
  const [selectedCognitionCharIdByTurn, setSelectedCognitionCharIdByTurn] =
    useState<Record<string, string>>({});
  const [showRetainedIds, setShowRetainedIds] = useState<Record<string, boolean>>({});
  const [brokenPersonaPortraitUrl, setBrokenPersonaPortraitUrl] =
    useState<string | null>(null);
  const [isTogglingBookmark, setIsTogglingBookmark] = useState(false);
  const [localModelPopoverOpen, setLocalModelPopoverOpen] = useState(false);
  const [localSwipePopoverOpen, setLocalSwipePopoverOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<boolean>(
    Boolean(initialDeleteConfirm)
  );
  const [showCanonicalInGm, setShowCanonicalInGm] = useState<boolean>(false);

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

  const activePovName = resolveActivePovDisplayName(bundle);
  const activePovId = resolveActivePovActorId(bundle.campaign);
  const personaCharId = resolveCampaignPersonaActorId(bundle.campaign);
  const bubbleMentionOptions = {
    allowRemote:
      (turn.pre_turn?.remote_comms_character_ids?.length ?? 0) > 0 ||
      (bundle.campaign.world_settings?.remote_comms_enabled ?? true),
    thresholdCharacterIds: turn.pre_turn?.threshold_target_character_ids,
  };
  const isRoot = turn.depth_index === 0;
  const effectiveLastTurnId =
    lastTurnId ??
    bundle.campaign.active_leaf_turn_id ??
    bundle.active_branch_turns[bundle.active_branch_turns.length - 1]?.id;
  const isLastTurn = !isRoot && turn.id === effectiveLastTurnId;
  const isArrivalTurn = turn.actor_id === "__arrival__";
  const isNarratorTurn = turn.actor_id === "__narrator__";
  const isSoloTurn = isSoloTurnNode(turn);
  const firstVisitCards = turn.post_turn?.first_visit_cards ?? [];
  const firstVisitMedia = turn.post_turn?.first_visit_media ?? [];
  const gmUnlockLore = Boolean(bundle.campaign.world_settings?.unlock_lore);
  const povDisplay = resolveEffectiveTurnPovDisplay({
    turn,
    bundle,
    gmUnlockLore,
    preferCanonical: gmUnlockLore && showCanonicalInGm,
    allCharacters: allCampaignCharacters,
  });

  useEffect(() => {
    setShowCanonicalInGm(false);
  }, [turn.id, activePovId]);

  const isTweakingThisTurn = Boolean(proseEdit && proseEdit.tweakingTurnId === turn.id);
  const isPhase5Pending = Boolean(turn.telemetry?.phase5_pending);
  const isProseEdited = Boolean(turn.original_raw_prose);
  const showTweakButton = Boolean(proseEdit && !isInsideClosedChapter && !isArrivalTurn);
  const tweakDisabledReason = povDisplay.isRewrittenView
    ? "Switch to canonical view or original POV to edit prose"
    : isPhase5Pending
    ? "Wait for State Sync to finish before editing prose"
    : null;
  const cancelTweakRef = useRef(proseEdit?.onCancelTweak);
  cancelTweakRef.current = proseEdit?.onCancelTweak;

  useEffect(() => {
    if (isTweakingThisTurn && povDisplay.isRewrittenView) {
      cancelTweakRef.current?.();
    }
  }, [isTweakingThisTurn, povDisplay.isRewrittenView]);

  const sharedBranchCount = isTweakingThisTurn
    ? countTurnDescendantBranches(getTurnTreeNodes(bundle), turn.id)
    : 1;
  const effectiveTurnPovId =
    turn.pov_actor_id?.trim() || (turn.depth_index > 0 ? personaCharId : null) || null;
  let personaPortraitUrl = resolveActivePovPortraitUrl(bundle);
  let promptActorName = activePovName;
  if (
    !povDisplay.isRewrittenView &&
    effectiveTurnPovId &&
    effectiveTurnPovId !== activePovId
  ) {
    if (personaCharId && effectiveTurnPovId === personaCharId) {
      const pRec =
        bundle.character_records?.[effectiveTurnPovId] ??
        allCampaignCharacters.find((c) => c.id === effectiveTurnPovId) ??
        null;
      personaPortraitUrl =
        bundle.campaign.persona_snapshot?.portrait_url ||
        pRec?.portraits?.default ||
        Object.values(pRec?.portraits ?? {}).find((u) => Boolean(u)) ||
        null;
      promptActorName =
        bundle.campaign.persona_snapshot?.name?.trim() ||
        pRec?.name?.trim() ||
        povDisplay.originalPovLabel ||
        activePovName;
    } else {
      const povRec =
        bundle.character_records?.[effectiveTurnPovId] ??
        allCampaignCharacters.find((c) => c.id === effectiveTurnPovId) ??
        (character && character.id === effectiveTurnPovId ? character : null);
      personaPortraitUrl =
        povRec?.portraits?.default ||
        Object.values(povRec?.portraits ?? {}).find((u) => Boolean(u)) ||
        null;
      promptActorName =
        povRec?.name?.trim() || povDisplay.originalPovLabel || activePovName;
    }
  }
  const showPersonaPortrait = Boolean(
    personaPortraitUrl && brokenPersonaPortraitUrl !== personaPortraitUrl
  );
  const effectiveUserMessage = povDisplay.displayUserMessage;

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

  if (isFastTravelTurn(turn)) {
    return (
      <FastTravelBannerCard
        turns={[turn]}
        lastTurnId={effectiveLastTurnId}
        highlightedTurnId={isHighlighted ? turn.id : null}
        hasDeleteLastHandler={hasDeleteLastHandler}
        isBusy={isBusy}
        isDeletingTurn={isDeletingTurn}
        lastHopHasDescendants={hasDescendants}
        lastHopChapterLocked={Boolean(isInsideClosedChapter || isChapterBoundaryLocked)}
        onDeleteLast={onDeleteLast}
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
  const isCueMessage =
    effectiveUserMessage.startsWith("[") && effectiveUserMessage.endsWith("]");

  const handleToggleBookmark = async () => {
    if (isRoot || isArrivalTurn || isTogglingBookmark || !onUpdateTurnBookmark) return;
    setIsTogglingBookmark(true);
    try {
      await onUpdateTurnBookmark(turn.id, {
        is_bookmarked: !turn.is_bookmarked,
      });
    } finally {
      setIsTogglingBookmark(false);
    }
  };

  const renderSpeakerPortraitHeader = () => {
    if (isNarratorTurn || isSoloTurn) return null;
    const actorId = turn.actor_id || character?.id || "";
    const speakerChar =
      (actorId ? bundle.character_records?.[actorId] : undefined) ||
      (character && actorId === character.id ? character : null);
    const speakerState =
      turn.character_states?.[actorId] ||
      (turn.character_state?.character_id === actorId ? turn.character_state : null);
    const activeEmotion =
      speakerState?.care_state?.active_emotion ??
      turn.speaker_display?.active_emotion ??
      "default";
    const speakerSubtitle =
      speakerState?.care_state?.outward_demeanor ||
      speakerState?.mood_label ||
      turn.speaker_display?.outward_demeanor ||
      turn.speaker_display?.mood_label ||
      "";
    const speakerPortrait = getCharacterEmotionPortrait(speakerChar, activeEmotion);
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
          loading="lazy"
          decoding="async"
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
          {speakerSubtitle && (
            <span
              style={{
                fontSize: "0.72rem",
                color: "var(--text-muted)",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {speakerSubtitle}
            </span>
          )}
        </div>
      </div>
    );
  };

  const deferRendering = shouldDeferTurnCardRendering({
    isInsideChapter: isInsideClosedChapter,
    turnIndex: segmentTurnIndex,
    segmentLength: segmentTurnCount,
    isEditing: isEditingThisTurn,
    isHighlighted,
    hasOpenPopover: hasAnyOpenPopover,
  });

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
        } ${deferRendering ? "turn-card--cv-auto" : ""}`}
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
                <Bookmark size={14} fill={turn.is_bookmarked ? "currentColor" : "none"} />
              </button>
              {!isArrivalTurn && !isInsideClosedChapter && onRequestCloseChapter && (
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
                effectiveUserMessage.toLowerCase().includes("advance the story") ||
                effectiveUserMessage.toLowerCase().includes("wait for") ||
                effectiveUserMessage.toLowerCase().includes("minutes elapse") ? (
                  <div className="user-bubble user-bubble-narrator-time">
                    <Clock size={12} color="var(--accent-amber)" />
                    <span>{effectiveUserMessage.replace(/^\[|\]$/g, "")}</span>
                  </div>
                ) : effectiveUserMessage.toLowerCase().includes("complication") ? (
                  <div className="user-bubble user-bubble-narrator-complication">
                    <AlertTriangle size={12} color="var(--accent-rose)" />
                    <span>{effectiveUserMessage.replace(/^\[|\]$/g, "")}</span>
                  </div>
                ) : (
                  <div className="user-bubble user-bubble-narrator-cue">
                    <Sparkles size={12} color="var(--accent-cyan)" />
                    <span>{effectiveUserMessage}</span>
                  </div>
                )
              ) : showPersonaPortrait ? (
                <div className="user-prompt-row">
                  {renderUserMessageBubble(
                    effectiveUserMessage,
                    allCampaignCharacters,
                    presentCharacterIds,
                    turn.whispers,
                    bubbleMentionOptions
                  )}
                  <img
                    src={personaPortraitUrl!}
                    alt={promptActorName}
                    title={promptActorName}
                    className="user-prompt-avatar"
                    loading="lazy"
                    decoding="async"
                    onError={() => setBrokenPersonaPortraitUrl(personaPortraitUrl)}
                  />
                </div>
              ) : (
                renderUserMessageBubble(
                  effectiveUserMessage,
                  allCampaignCharacters,
                  presentCharacterIds,
                  turn.whispers,
                  bubbleMentionOptions
                )
              )}
              {turn.pre_turn?.prose_guidance && (
                <ProseGuidancePill
                  guidance={turn.pre_turn.prose_guidance}
                  appliedHints={turn.pre_turn.applied_prose_hints}
                />
              )}
            </div>
          </div>
        )}

        <TurnPreTurnBadges
          turn={turn}
          bundle={bundle}
          character={character}
          isRoot={isRoot}
          isNarratorTurn={isNarratorTurn}
          isSoloTurn={isSoloTurn}
          memOpen={memOpen}
          recalledItemsOverride={recalledItemsOverride}
          isLoadingMemories={isLoadingMemories}
          memoriesLoadError={memoriesLoadError}
          onRetryMemories={onRetryMemories}
          onToggleMemories={onToggleMemories}
        />

        <TurnCognitionDrawer
          turn={turn}
          bundle={bundle}
          character={character}
          isSoloTurn={isSoloTurn}
          cogOpen={cogOpen}
          selectedCharId={selectedCognitionCharIdByTurn[turn.id] ?? ""}
          showRetained={Boolean(showRetainedIds[turn.id])}
          onToggleCognition={onToggleCognition}
          onSelectCognitionChar={(tid, cid) =>
            setSelectedCognitionCharIdByTurn((prev) => ({ ...prev, [tid]: cid }))
          }
          onToggleRetained={(tid) =>
            setShowRetainedIds((prev) => ({ ...prev, [tid]: !prev[tid] }))
          }
        />

        {renderSpeakerPortraitHeader()}
        {povDisplay.isRewrittenView ? (
          <div className="pov-turn-provenance-row" data-pov-rewritten="true">
            <span className="pov-pill pov-pill--emerald">
              POV Replay · {activePovName}
            </span>
            {povDisplay.originalPovLabel && (
              <span className="pov-turn-provenance-note">
                Rewritten from {povDisplay.originalPovLabel}&apos;s turn
              </span>
            )}
            {gmUnlockLore && (
              <button
                type="button"
                className="btn-ghost pov-gm-canonical-toggle"
                data-pov-gm-canonical-toggle={turn.id}
                onClick={() => setShowCanonicalInGm(true)}
              >
                Show canonical
              </button>
            )}
          </div>
        ) : gmUnlockLore &&
          showCanonicalInGm &&
          povDisplay.hasCachedPovView &&
          povDisplay.witnessMode === "witnessed" &&
          (bundle.campaign.pov_replay_mode ?? "replay") === "replay" ? (
          <div className="pov-turn-provenance-row" data-pov-gm-canonical="true">
            <span className="pov-pill pov-pill--amber">Canonical · GM</span>
            <span className="pov-turn-provenance-note">
              Viewing canonical {povDisplay.originalPovLabel || "Original POV"} turn
            </span>
            <button
              type="button"
              className="btn-ghost pov-gm-canonical-toggle"
              data-pov-gm-canonical-toggle={turn.id}
              onClick={() => setShowCanonicalInGm(false)}
            >
              Show POV replay
            </button>
          </div>
        ) : (
          !gmUnlockLore &&
          povDisplay.witnessMode === "witnessed" &&
          (bundle.campaign.pov_replay_mode ?? "replay") === "replay" && (
            <div className="pov-turn-provenance-row" data-pov-unrewritten="true">
              <span className="pov-pill pov-pill--cyan">
                Viewed as {povDisplay.originalPovLabel || "Original POV"}
              </span>
              <span className="pov-turn-provenance-note">
                Original POV prose (not yet rewritten)
              </span>
            </div>
          )
        )}
        {isTweakingThisTurn && proseEdit ? (
          <TurnProseEditor
            turnId={turn.id}
            initialProse={turn.raw_prose}
            isEdited={isProseEdited}
            isSaving={proseEdit.isSavingProse}
            isReverting={proseEdit.revertingTurnId === turn.id}
            error={proseEdit.proseEditError}
            sharedBranchCount={sharedBranchCount}
            onSave={proseEdit.onSaveTweak}
            onCancel={proseEdit.onCancelTweak}
            onRevert={isProseEdited ? proseEdit.onRevertTweak : undefined}
          />
        ) : (
          <div className="prose-body">{renderFormattedProse(povDisplay.displayProse)}</div>
        )}

        <TurnFooterBar
          turn={turn}
          bundle={bundle}
          siblings={siblings}
          isRoot={isRoot}
          isLastTurn={isLastTurn}
          isBusy={isBusy}
          isDeletingTurn={isDeletingTurn}
          isEditingThisTurn={isEditingThisTurn}
          hasActiveEditingTurn={hasActiveEditingTurn}
          hasDeleteLastHandler={hasDeleteLastHandler}
          hasDescendants={hasDescendants}
          isChapterBoundaryLocked={isChapterBoundaryLocked}
          confirmDelete={confirmDelete}
          setConfirmDelete={setConfirmDelete}
          phase4ProgressByTurn={phase4ProgressByTurn}
          routingConfig={routingConfig}
          childCountByTurnId={childCountByTurnId}
          effectiveModelPopoverOpen={effectiveModelPopoverOpen}
          effectiveSwipePopoverOpen={effectiveSwipePopoverOpen}
          onToggleModelPopover={handleToggleModelPopover}
          onCloseModelPopover={handleCloseModelPopover}
          onToggleSwipePopover={handleToggleSwipePopover}
          onCloseSwipePopover={handleCloseSwipePopover}
          onCheckoutTurn={onCheckoutTurn}
          onBranchFromTurn={onBranchFromTurn}
          onStartEdit={onStartEdit}
          onCancelEdit={onCancelEdit}
          onSwipeRegenerate={onSwipeRegenerate}
          onRetryWithRoute={onRetryWithRoute}
          onDeleteLast={onDeleteLast}
          onOpenAgentModal={onOpenAgentModal}
          onOpenContextHealthForTurn={onOpenContextHealthForTurn}
          onUpdateTurnBookmark={onUpdateTurnBookmark}
          onSummarizeTurnForBookmark={onSummarizeTurnForBookmark}
          showTweakButton={showTweakButton}
          tweakDisabledReason={tweakDisabledReason}
          isTweakingThisTurn={isTweakingThisTurn}
          isProseEdited={isProseEdited}
          isRevertingProse={proseEdit?.revertingTurnId === turn.id}
          isInsideClosedChapter={isInsideClosedChapter}
          onStartTweak={proseEdit ? () => proseEdit.onStartTweak(turn.id) : undefined}
          onCancelTweak={proseEdit?.onCancelTweak}
          onRevertProse={
            proseEdit && isProseEdited
              ? () => {
                  void proseEdit.onRevertTweak(turn.id);
                }
              : undefined
          }
        />
      </div>
      {!isRoot && arrivalNode}
    </>
  );
});
