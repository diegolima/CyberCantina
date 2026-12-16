import React, { useCallback, useEffect, useLayoutEffect, useRef } from "react";
import { ArrowDown, ChevronUp, GitBranch, Loader2 } from "lucide-react";
import type { UseCampaignLazyTurnsResult } from "../../../hooks/useCampaignLazyTurns";

const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? useLayoutEffect : useEffect;
const EMPTY_SIBLINGS: TurnTreeNodeLike[] = [];
import type {
  CampaignStateBundle,
  CampaignStreamError,
  CampaignTurnSendOptions,
  CharacterRecord,
  LiveStreamState,
  MechanicsTopicId,
  ModelRoutingConfig,
  Phase3TurnProgress,
  Phase4TurnProgress,
  TurnInspectionDetailResponse,
  TurnNodeRecord,
} from "../../../types";
import type { TurnTreeNodeLike } from "../../../utils/turnTree";
import type { useGmTalk } from "../../../hooks/useGmTalk";
import type { ActiveAgentModalTarget } from "../../inspector/AgentChangesModal";
import {
  groupBranchTurnsByChapters,
  isTurnProtectedByChapterBoundary,
} from "../../story/chapterHelpers";
import { ChapterCard } from "../ChapterCard";
import { FastTravelBannerCard } from "../FastTravelBannerCard";
import {
  coalesceFeedSegments,
  groupTurnsWithFastTravelRuns,
} from "../../../utils/fastTravelHelpers";
import {
  resolveActivePovDisplayName,
  resolveBundleDiscoveredState,
} from "../../../utils/actorIdentity";
import {
  computePovFeedProjection,
  countUncachedWitnessedTurns,
  resolveChapterPovBadges,
} from "../../../utils/povFeedHelpers";
import {
  type ChatStageProps,
  isTurnFeedScrolledAwayFromBottom,
  resolveEffectiveTurnError,
} from "../chatHelpers";
import type { ContextHealthTab } from "../ContextHealthModal";
import { GmTalkDrawer } from "../GmTalkDrawer";
import { LiveStreamingTurnCard } from "../LiveStreamingTurnCard";
import { TurnCard } from "../TurnCard";
import { ViewpointSwitchDrawer } from "../ViewpointSwitchDrawer";
import type { useViewpointSwitchState } from "../hooks/useViewpointSwitchState";
import {
  PovCutBannerAndArchive,
  PovOffscreenDigestCard,
  PovPausedTransitFromBundle,
} from "../pov/PovCutFeedElements";
import { ChatFeedErrorBanner } from "./ChatFeedErrorBanner";

export interface ChatTurnFeedProps {
  turnFeedRef: React.RefObject<HTMLDivElement>;
  gmDrawerRef: React.RefObject<HTMLElement>;
  bundle: CampaignStateBundle;
  character: CharacterRecord | null;
  allCampaignCharacters: CharacterRecord[];
  presentCharacterIds: string[];
  siblingsByParent: Record<string, TurnTreeNodeLike[]>;
  childCountByParent: Record<string, number>;
  activeLeafContinuationCount: number;
  lastBranchTurn: TurnNodeRecord | undefined;
  lastTurnId: string | undefined;
  isBusy: boolean;
  isDeletingTurn: boolean;
  isMobileLayout: boolean;
  editingTurn: TurnNodeRecord | null;
  hasDeleteLastHandler: boolean;
  highlightedTurnId: string | null;
  openCognitionIds: Record<string, boolean>;
  openMemoryIds: Record<string, boolean>;
  arrivalManualOverrides: Record<string, boolean>;
  expandedChapterIds: Record<string, boolean>;
  setExpandedChapterIds: React.Dispatch<React.SetStateAction<Record<string, boolean>>>;
  lazyTurns?: UseCampaignLazyTurnsResult;
  inspectionDetailsByTurnId?: Record<string, TurnInspectionDetailResponse>;
  inspectionLoadingByTurnId?: Record<string, boolean>;
  inspectionErrorsByTurnId?: Record<string, string>;
  onRetryInspectionTurn?: (turnId: string) => Promise<unknown> | void;
  phase3Progress: Phase3TurnProgress | null;
  phase4ProgressByTurn: Record<string, Phase4TurnProgress>;
  liveStream: LiveStreamState | null;
  streamError?: CampaignStreamError | string | null;
  routingConfig: ModelRoutingConfig | null;
  openTurnPopover: { turnId: string; kind: "model" | "swipe" } | null;
  setOpenTurnPopover: React.Dispatch<
    React.SetStateAction<{ turnId: string; kind: "model" | "swipe" } | null>
  >;
  showJumpToLatest: boolean;
  setShowJumpToLatest: React.Dispatch<React.SetStateAction<boolean>>;
  onToggleArrivalCard: (cardKey: string, currentlyExpanded: boolean) => void;
  onToggleCognition: (id: string) => void;
  onToggleMemories: (id: string) => void;
  onCheckoutTurn: (turnId: string) => Promise<void> | void;
  onBranchFromTurn: (turn: TurnNodeRecord) => void;
  onStartEdit: (turn: TurnNodeRecord) => void;
  onCancelEdit: () => void;
  onSwipeRegenerate: (turn: TurnNodeRecord) => void;
  onRetryWithRoute: (turn: TurnNodeRecord, ruleId: string) => void;
  onDeleteLast: () => void;
  setActiveAgentModal: React.Dispatch<React.SetStateAction<ActiveAgentModalTarget | null>>;
  onUpdateTurnBookmark?: ChatStageProps["onUpdateTurnBookmark"];
  onSummarizeTurnForBookmark?: ChatStageProps["onSummarizeTurnForBookmark"];
  onOpenContextHealthTurn: (
    turnId: string,
    tab?: ContextHealthTab
  ) => void;
  onOpenChapterInStory?: (chapterId: string) => void;
  onRequestCloseChapter?: (turn: TurnNodeRecord) => void;
  onOpenStoryTimelines?: () => void;
  onSendTurn: (opts: CampaignTurnSendOptions) => Promise<unknown> | void;
  onOpenSettings?: () => void;
  onRetryPhase5?: (turnId: string) => Promise<void> | void;
  onDismissStreamError?: () => void;
  gmTalk: ReturnType<typeof useGmTalk>;
  povSwitch?: ReturnType<typeof useViewpointSwitchState>;
  gmUnlockLore: boolean;
  onOpenCodex?: () => void;
  onOpenPartyModal?: () => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
}

export const ChatTurnFeed: React.FC<ChatTurnFeedProps> = ({
  turnFeedRef,
  gmDrawerRef,
  bundle,
  character,
  allCampaignCharacters,
  presentCharacterIds,
  siblingsByParent,
  childCountByParent,
  activeLeafContinuationCount,
  lastBranchTurn,
  lastTurnId,
  isBusy,
  isDeletingTurn,
  isMobileLayout,
  editingTurn,
  hasDeleteLastHandler,
  highlightedTurnId,
  openCognitionIds,
  openMemoryIds,
  arrivalManualOverrides,
  expandedChapterIds,
  setExpandedChapterIds,
  lazyTurns,
  inspectionDetailsByTurnId,
  inspectionLoadingByTurnId,
  inspectionErrorsByTurnId,
  onRetryInspectionTurn,
  phase3Progress,
  phase4ProgressByTurn,
  liveStream,
  streamError,
  routingConfig,
  openTurnPopover,
  setOpenTurnPopover,
  showJumpToLatest,
  setShowJumpToLatest,
  onToggleArrivalCard,
  onToggleCognition,
  onToggleMemories,
  onCheckoutTurn,
  onBranchFromTurn,
  onStartEdit,
  onCancelEdit,
  onSwipeRegenerate,
  onRetryWithRoute,
  onDeleteLast,
  setActiveAgentModal,
  onUpdateTurnBookmark,
  onSummarizeTurnForBookmark,
  onOpenContextHealthTurn,
  onOpenChapterInStory,
  onRequestCloseChapter,
  onOpenStoryTimelines,
  onSendTurn,
  onOpenSettings,
  onRetryPhase5,
  onDismissStreamError,
  gmTalk,
  povSwitch,
  gmUnlockLore,
  onOpenCodex,
  onOpenPartyModal,
  onOpenMechanicsHelp,
}) => {
  const isSlimMode = bundle.bundle_mode === "slim";
  const povProjection = computePovFeedProjection({
    bundle,
    allCharacters: allCampaignCharacters,
    visibleLocations: bundle.visible_locations,
    gmUnlockLore,
  });
  const postCutBranchTurns = povProjection.isPovCutActive
    ? bundle.active_branch_turns.filter(
        (t) => !povProjection.archivedTurnIds.has(t.id)
      )
    : bundle.active_branch_turns;
  const feedSegments = groupBranchTurnsByChapters(
    postCutBranchTurns,
    bundle.chapters,
    {
      isSlimMode,
      loadedChaptersById: lazyTurns?.loadedChaptersById,
    }
  );
  const hasUnchapteredEarlier = Boolean(
    isSlimMode && bundle.turn_window?.has_more_earlier
  );
  const hiddenEarlierCount = bundle.turn_window?.hidden_unchaptered_count ?? 0;
  const coalescedFeed = coalesceFeedSegments(feedSegments);

  const firstTurnSegmentIdx = coalescedFeed.findIndex((s) => s.kind !== "chapter");
  const unchapteredCount = coalescedFeed.reduce(
    (acc, s) => acc + (s.kind === "chapter" ? 0 : s.kind === "fast_travel_group" ? s.turns.length : 1),
    0
  );
  let unchapteredCursor = 0;

  const prePrependScrollRef = useRef<{
    oldestId: string | null;
    tailId: string | null;
    scrollHeight: number;
    scrollTop: number;
  } | null>(null);

  const capturePrePrependScroll = () => {
    const feed = turnFeedRef.current;
    prePrependScrollRef.current = {
      oldestId: bundle.active_branch_turns[0]?.id ?? null,
      tailId:
        bundle.active_branch_turns[bundle.active_branch_turns.length - 1]?.id ??
        null,
      scrollHeight: feed?.scrollHeight ?? 0,
      scrollTop: feed?.scrollTop ?? 0,
    };
  };

  useIsomorphicLayoutEffect(() => {
    const snap = prePrependScrollRef.current;
    const feed = turnFeedRef.current;
    if (!snap || !feed) return;
    const currOldest = bundle.active_branch_turns[0]?.id ?? null;
    const currTail =
      bundle.active_branch_turns[bundle.active_branch_turns.length - 1]?.id ??
      null;
    if (
      currOldest &&
      snap.oldestId &&
      currOldest !== snap.oldestId &&
      currTail === snap.tailId
    ) {
      const delta = feed.scrollHeight - snap.scrollHeight;
      if (delta > 0) {
        feed.scrollTop = snap.scrollTop + delta;
      }
      prePrependScrollRef.current = null;
    }
  }, [bundle.active_branch_turns, turnFeedRef]);

  const handleCheckoutTurn = useCallback(
    (tid: string) => {
      setOpenTurnPopover(null);
      return onCheckoutTurn(tid);
    },
    [onCheckoutTurn, setOpenTurnPopover]
  );

  const handleToggleModelPopover = useCallback(
    (tid: string) =>
      setOpenTurnPopover((prev) =>
        prev?.turnId === tid && prev.kind === "model"
          ? null
          : { turnId: tid, kind: "model" }
      ),
    [setOpenTurnPopover]
  );

  const handleCloseModelPopover = useCallback(
    () => setOpenTurnPopover((prev) => (prev?.kind === "model" ? null : prev)),
    [setOpenTurnPopover]
  );

  const handleToggleSwipePopover = useCallback(
    (tid: string) =>
      setOpenTurnPopover((prev) =>
        prev?.turnId === tid && prev.kind === "swipe"
          ? null
          : { turnId: tid, kind: "swipe" }
      ),
    [setOpenTurnPopover]
  );

  const handleCloseSwipePopover = useCallback(
    () => setOpenTurnPopover((prev) => (prev?.kind === "swipe" ? null : prev)),
    [setOpenTurnPopover]
  );

  const handleOpenContextHealthForTurn = useCallback(
    (t: TurnNodeRecord, tab?: ContextHealthTab) => {
      setOpenTurnPopover(null);
      onOpenContextHealthTurn(t.id, tab ?? "telemetry");
    },
    [onOpenContextHealthTurn, setOpenTurnPopover]
  );

  const renderLoadEarlierBar = () => {
    if (!hasUnchapteredEarlier) return null;
    const isLoading = Boolean(lazyTurns?.isLoadingEarlier);
    const loadErr = lazyTurns?.loadEarlierError ?? null;
    return (
      <div className="chat-load-earlier-bar" key="load-earlier-bar">
        <button
          type="button"
          className="btn chat-load-earlier-btn"
          data-load-earlier-turns
          disabled={isLoading || !lazyTurns}
          onClick={() => {
            capturePrePrependScroll();
            void lazyTurns?.loadEarlierUnchapteredTurns();
          }}
        >
          {isLoading ? (
            <>
              <Loader2 size={13} className="spin" />
              <span>Loading earlier turns...</span>
            </>
          ) : (
            <>
              <ChevronUp size={13} />
              <span>Load earlier turns ({hiddenEarlierCount} hidden)</span>
            </>
          )}
        </button>
        {loadErr && (
          <div className="chat-load-earlier-error" role="alert">
            {loadErr}
          </div>
        )}
      </div>
    );
  };

  const renderTurnItem = (
    turn: TurnNodeRecord,
    turnIdx: number,
    insideChapter: boolean,
    segmentTurnIndex: number,
    segmentTurnCount: number,
    bypassPovCollapse = false
  ) => {
    if (!bypassPovCollapse) {
      const digest = povProjection.digestByFirstTurnId.get(turn.id);
      if (digest) {
        return (
          <PovOffscreenDigestCard
            key={digest.id}
            digest={digest}
            activePovName={povProjection.activePovName}
          />
        );
      }
      if (povProjection.suppressedUnwitnessedTurnIds.has(turn.id)) {
        return null;
      }
    }
    const isRoot = turn.depth_index === 0;
    const isLastTurn = !isRoot && turn.id === lastTurnId;
    const isEditingThisTurn = isLastTurn && editingTurn?.id === turn.id;
    const defaultCogOpen = !isMobileLayout && turn.id === lastTurnId;
    const cogOpen = openCognitionIds[turn.id] ?? defaultCogOpen;
    const memOpen = openMemoryIds[turn.id] ?? false;
    const siblings = siblingsByParent[turn.parent_turn_id ?? "ROOT"] ?? EMPTY_SIBLINGS;
    const hasDescendants = (childCountByParent[turn.id] ?? 0) > 0;
    const isChapterBoundaryLocked = isTurnProtectedByChapterBoundary(
      turn.id,
      bundle.chapters
    );

    return (
      <TurnCard
        key={turn.id}
        turn={turn}
        turnIdx={turnIdx}
        bundle={bundle}
        character={character}
        allCampaignCharacters={allCampaignCharacters}
        presentCharacterIds={presentCharacterIds}
        siblings={siblings}
        isBusy={isBusy}
        isDeletingTurn={isDeletingTurn}
        isEditingThisTurn={isEditingThisTurn}
        hasActiveEditingTurn={Boolean(editingTurn)}
        hasDeleteLastHandler={hasDeleteLastHandler}
        hasDescendants={hasDescendants}
        isHighlighted={highlightedTurnId === turn.id}
        cogOpen={cogOpen}
        memOpen={memOpen}
        phase4ProgressByTurn={phase4ProgressByTurn}
        lastTurnId={lastTurnId}
        arrivalManualOverrides={arrivalManualOverrides}
        onToggleArrivalCard={onToggleArrivalCard}
        onToggleCognition={onToggleCognition}
        onToggleMemories={onToggleMemories}
        onCheckoutTurn={handleCheckoutTurn}
        onBranchFromTurn={onBranchFromTurn}
        onStartEdit={onStartEdit}
        onCancelEdit={onCancelEdit}
        onSwipeRegenerate={onSwipeRegenerate}
        onRetryWithRoute={onRetryWithRoute}
        routingConfig={routingConfig}
        onDeleteLast={onDeleteLast}
        onOpenAgentModal={setActiveAgentModal}
        onUpdateTurnBookmark={onUpdateTurnBookmark}
        onSummarizeTurnForBookmark={onSummarizeTurnForBookmark}
        childCountByTurnId={childCountByParent}
        isModelPopoverOpen={
          openTurnPopover?.turnId === turn.id && openTurnPopover.kind === "model"
        }
        onToggleModelPopover={handleToggleModelPopover}
        onCloseModelPopover={handleCloseModelPopover}
        isSwipePopoverOpen={
          openTurnPopover?.turnId === turn.id && openTurnPopover.kind === "swipe"
        }
        onToggleSwipePopover={handleToggleSwipePopover}
        onCloseSwipePopover={handleCloseSwipePopover}
        onOpenContextHealthForTurn={handleOpenContextHealthForTurn}
        isInsideClosedChapter={insideChapter}
        segmentTurnIndex={segmentTurnIndex}
        segmentTurnCount={segmentTurnCount}
        isChapterBoundaryLocked={isChapterBoundaryLocked}
        onRequestCloseChapter={onRequestCloseChapter}
        recalledItemsOverride={
          inspectionDetailsByTurnId?.[turn.id]?.turn.recalled_items
        }
        isLoadingMemories={Boolean(inspectionLoadingByTurnId?.[turn.id])}
        memoriesLoadError={inspectionErrorsByTurnId?.[turn.id] ?? null}
        onRetryMemories={onRetryInspectionTurn}
      />
    );
  };

  const renderFastTravelGroup = (
    turns: readonly TurnNodeRecord[],
    insideChapter: boolean
  ) => {
    const lastHop = turns[turns.length - 1];
    const hasDescendants = (childCountByParent[lastHop.id] ?? 0) > 0;
    const isChapterLocked =
      insideChapter || isTurnProtectedByChapterBoundary(lastHop.id, bundle.chapters);
    return (
      <FastTravelBannerCard
        key={lastHop.id}
        turns={turns}
        lastTurnId={lastTurnId}
        highlightedTurnId={highlightedTurnId}
        hasDeleteLastHandler={hasDeleteLastHandler}
        isBusy={isBusy}
        isDeletingTurn={isDeletingTurn}
        lastHopHasDescendants={hasDescendants}
        lastHopChapterLocked={isChapterLocked}
        onDeleteLast={onDeleteLast}
      />
    );
  };

  const { error: normalizedError, isPersistedPending } = resolveEffectiveTurnError(
    streamError,
    bundle.active_branch_turns,
    bundle.campaign.active_leaf_turn_id,
    isBusy || Boolean(liveStream)
  );
  const hidePendingFastTravelStream = Boolean(
    liveStream?.isFastTravelPending &&
      !liveStream.routingDecision &&
      !liveStream.preTurn &&
      !liveStream.proseText
  );

  return (
    <div className="chat-stage-feed-region">
      <div
        className="turn-feed"
        ref={turnFeedRef}
        onScroll={() => {
          const el = turnFeedRef.current;
          if (!el) return;
          const away = isTurnFeedScrolledAwayFromBottom({
            scrollHeight: el.scrollHeight,
            scrollTop: el.scrollTop,
            clientHeight: el.clientHeight,
          });
          setShowJumpToLatest((prev) => (prev === away ? prev : away));
        }}
      >
        <PovCutBannerAndArchive
          projection={povProjection}
          replay={povSwitch?.replay}
          unrewrittenWitnessedCount={countUncachedWitnessedTurns(bundle, gmUnlockLore)}
          hasMoreUncachedHistory={Boolean(
            isSlimMode && (bundle.turn_window?.has_more_earlier || (bundle.chapters?.length ?? 0) > 0)
          )}
          gmUnlockLore={gmUnlockLore}
          renderArchivedTurn={(turn, idx, total) => renderTurnItem(turn, idx, false, idx, total, true)}
        />

        {coalescedFeed.map((seg, segIdx) => {
          if (seg.kind === "turn") {
            const segIdxInUnchaptered = unchapteredCursor++;
            return (
              <React.Fragment key={seg.turn.id}>
                {segIdx === firstTurnSegmentIdx && renderLoadEarlierBar()}
                {renderTurnItem(
                  seg.turn,
                  seg.turnIdx,
                  false,
                  segIdxInUnchaptered,
                  unchapteredCount
                )}
              </React.Fragment>
            );
          }
          if (seg.kind === "fast_travel_group") {
            unchapteredCursor += seg.turns.length;
            const lastHop = seg.turns[seg.turns.length - 1];
            return (
              <React.Fragment key={lastHop.id}>
                {segIdx === firstTurnSegmentIdx && renderLoadEarlierBar()}
                {renderFastTravelGroup(seg.turns, false)}
              </React.Fragment>
            );
          }
          const isExpanded = Boolean(expandedChapterIds[seg.chapter.id]);
          const chapterItems = isExpanded ? groupTurnsWithFastTravelRuns(seg.turns) : [];
          return (
            <ChapterCard
              key={seg.chapter.id}
              chapter={seg.chapter}
              povBadges={resolveChapterPovBadges({ chapter: seg.chapter, bundle, allCharacters: allCampaignCharacters })}
              isExpanded={isExpanded}
              isLoading={Boolean(lazyTurns?.chapterLoadingIds[seg.chapter.id])}
              loadError={lazyTurns?.chapterErrorsById[seg.chapter.id] ?? null}
              onToggleExpand={(cid) => {
                if (lazyTurns) {
                  lazyTurns.toggleChapter(cid);
                } else {
                  setExpandedChapterIds((prev) => ({ ...prev, [cid]: !prev[cid] }));
                }
              }}
              onRetry={lazyTurns?.retryChapter}
              onOpenInStory={(cid) => onOpenChapterInStory?.(cid)}
              onAskNeuromancer={(ch) => gmTalk.openWithChapter(ch)}
            >
              {isExpanded
                ? chapterItems.map((cItem, cIdx) =>
                    cItem.kind === "fast_travel_group"
                      ? renderFastTravelGroup(cItem.turns, true)
                      : renderTurnItem(
                          cItem.turn,
                          cItem.turnIdx,
                          true,
                          cIdx,
                          chapterItems.length
                        )
                  )
                : null}
            </ChapterCard>
          );
        })}
        {firstTurnSegmentIdx === -1 && renderLoadEarlierBar()}

        {/* In-Stage Rewind Continuity Banner when active leaf has preserved future continuations */}
        {!liveStream && lastBranchTurn && activeLeafContinuationCount > 0 && (
          <div className="branch-rewind-banner" role="status">
            <div className="branch-rewind-banner-text">
              <GitBranch size={14} color="var(--accent-violet)" />
              <span>
                <strong>Branched at Turn #{lastBranchTurn.depth_index}</strong> ·{" "}
                {activeLeafContinuationCount === 1
                  ? "Existing continuation preserved"
                  : `${activeLeafContinuationCount} existing continuations preserved`}{" "}
                — prompt below to start a new branch.
              </span>
            </div>
            {onOpenStoryTimelines && (
              <button
                type="button"
                className="btn btn-ghost branch-rewind-banner-btn"
                onClick={onOpenStoryTimelines}
              >
                <GitBranch size={12} />
                <span>Open Branch Graph</span>
              </button>
            )}
          </div>
        )}

        {/* Active Streaming Turn Preview */}
        {liveStream && !hidePendingFastTravelStream && (
          <LiveStreamingTurnCard
            liveStream={liveStream}
            bundle={bundle}
            character={character}
            allCampaignCharacters={allCampaignCharacters}
            presentCharacterIds={presentCharacterIds}
            phase3Progress={phase3Progress}
          />
        )}

        <PovPausedTransitFromBundle
          activePovActorId={povProjection.activePovActorId}
          activePovName={povProjection.activePovName}
          pausedFromId={
            povProjection.activePovActorId
              ? bundle.character_states?.[povProjection.activePovActorId]
                  ?.paused_transit_from_location_id
              : null
          }
          activeLocationName={bundle.active_location.name}
          visibleLocations={bundle.visible_locations}
        />

        {normalizedError && (
          <ChatFeedErrorBanner
            normalizedError={normalizedError}
            isPersistedPending={isPersistedPending}
            isBusy={isBusy}
            onSendTurn={onSendTurn}
            onOpenSettings={onOpenSettings}
            onRetryPhase5={onRetryPhase5}
            onDismissStreamError={onDismissStreamError}
          />
        )}
      </div>

      {showJumpToLatest && !gmTalk.isOpen && !povSwitch?.isOpen && (
        <button
          type="button"
          className="btn turn-feed-jump-btn"
          aria-label="Jump to latest turn"
          title="Jump to latest turn"
          onClick={() => {
            const el = turnFeedRef.current;
            if (!el) return;
            el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
            setShowJumpToLatest(false);
          }}
        >
          <ArrowDown size={14} aria-hidden="true" />
          <span>Latest</span>
        </button>
      )}

      {/* Out-of-Character GM Talk Slide-Out Drawer ("Neuromancer") */}
      {gmTalk.isOpen && (
        <GmTalkDrawer
          drawerRef={gmDrawerRef}
          campaignTitle={bundle.campaign.name}
          worldName={bundle.campaign.world_name || "Active World"}
          unlockLore={gmUnlockLore}
          isClosing={gmTalk.isClosing}
          isExpanded={gmTalk.isExpanded}
          isCampaignStreaming={isBusy}
          messages={gmTalk.messages}
          isLoading={gmTalk.isLoading}
          isStreaming={gmTalk.isStreaming}
          streamingText={gmTalk.streamingText}
          streamingSources={gmTalk.streamingSources}
          toolStatus={gmTalk.toolStatus}
          toolNotice={gmTalk.toolNotice}
          error={gmTalk.error}
          clearConfirm={gmTalk.clearConfirm}
          isClearing={gmTalk.isClearing}
          copiedId={gmTalk.copiedId}
          expandedSources={gmTalk.expandedSources}
          modelMeta={gmTalk.modelMeta}
          draftingMessageId={gmTalk.draftingMessageId}
          savingProposalId={gmTalk.savingProposalId}
          proposalErrors={gmTalk.proposalErrors}
          onInsertAtTrigger={gmTalk.insertAtTrigger}
          onClearChat={() => {
            void gmTalk.handleClearChat();
          }}
          onCopyMessage={gmTalk.copyMessage}
          onToggleSources={gmTalk.toggleSources}
          onDraftCodexEntry={(msgId) => {
            void gmTalk.draftCodexEntry(msgId);
          }}
          onConfirmCodexProposal={(msgId, propId, draft, replaceId) => {
            void gmTalk.confirmCodexProposal(msgId, propId, draft, replaceId);
          }}
          onCancelCodexProposal={(msgId, propId) => {
            void gmTalk.cancelCodexProposal(msgId, propId);
          }}
          visibleLocations={bundle.visible_locations}
          visibleContainers={bundle.containers ?? []}
          visibleEdges={bundle.visible_edges}
          revealedEdgeIds={resolveBundleDiscoveredState(bundle).revealed_edge_ids}
          visitedLocationIds={resolveBundleDiscoveredState(bundle).visited_location_ids}
          activeLocationId={bundle.active_location?.id ?? null}
          worldTimestamp={bundle.current_world_snapshot?.world_timestamp ?? null}
          parties={bundle.current_world_snapshot?.parties ?? []}
          characterStates={bundle.character_states}
          participants={allCampaignCharacters}
          personaName={resolveActivePovDisplayName(bundle, "") || null}
          onConfirmMovementProposal={(msgId, propId, draft) => {
            void gmTalk.confirmMovementProposal(msgId, propId, draft);
          }}
          onCancelMovementProposal={(msgId, propId) => {
            void gmTalk.cancelMovementProposal(msgId, propId);
          }}
          onConfirmChapterProposal={(msgId, prop, selectedIds, editedMap) => {
            void gmTalk.confirmChapterProposal(msgId, prop, selectedIds, editedMap);
          }}
          onCancelChapterProposal={(msgId, propId) => {
            void gmTalk.cancelChapterProposal(msgId, propId);
          }}
          onConfirmSpatialAccessProposal={(msgId, propId, draft) => {
            void gmTalk.confirmSpatialAccessProposal(msgId, propId, draft);
          }}
          onCancelSpatialAccessProposal={(msgId, propId) => {
            void gmTalk.cancelSpatialAccessProposal(msgId, propId);
          }}
          onConfirmCharacterProposal={(msgId, propId, draft) => {
            void gmTalk.confirmCharacterProposal(msgId, propId, draft);
          }}
          onCancelCharacterProposal={(msgId, propId) => {
            void gmTalk.cancelCharacterProposal(msgId, propId);
          }}
          onOpenChapter={
            onOpenChapterInStory
              ? (cid) => {
                  gmTalk.minimize();
                  onOpenChapterInStory(cid);
                }
              : undefined
          }
          modelOverride={gmTalk.modelOverride}
          showChapterSwitchPrompt={gmTalk.showChapterSwitchPrompt}
          pendingChapterSwitch={gmTalk.pendingChapterSwitch}
          chapterModelHint={gmTalk.chapterModelHint}
          toolsUnsupportedNotice={gmTalk.toolsUnsupportedNotice}
          readOnlyChapterNotice={gmTalk.readOnlyChapterNotice}
          onConfirmUseChapterModel={() => {
            void gmTalk.confirmUseChapterModel();
          }}
          onKeepDefaultModel={() => {
            void gmTalk.keepDefaultModel();
          }}
          onSwitchToChapterModel={gmTalk.switchToChapterModel}
          onSwitchBackToDefaultModel={gmTalk.switchBackToDefaultModel}
          onDismissChapterModelHint={gmTalk.dismissChapterModelHint}
          onDismissToolsUnsupportedNotice={gmTalk.dismissToolsUnsupportedNotice}
          onDismissReadOnlyChapterNotice={gmTalk.dismissReadOnlyChapterNotice}
          onOpenCodex={onOpenCodex}
          onOpenPartyModal={
            onOpenPartyModal
              ? () => {
                  gmTalk.minimize();
                  onOpenPartyModal();
                }
              : undefined
          }
          onOpenMechanicsHelp={
            onOpenMechanicsHelp
              ? (topicId) => {
                  gmTalk.minimize();
                  onOpenMechanicsHelp(topicId);
                }
              : undefined
          }
          onDismissToolNotice={gmTalk.dismissToolNotice}
          onDismissError={gmTalk.dismissError}
          onToggleExpanded={gmTalk.toggleExpanded}
          onMinimize={gmTalk.minimize}
        />
      )}

      {/* Dedicated Viewpoint Switch Slide-Up Drawer (Independent of GM Talk) */}
      {povSwitch?.isOpen && (
        <ViewpointSwitchDrawer
          povState={povSwitch}
          isCampaignBusy={isBusy}
          onOpenMechanicsHelp={onOpenMechanicsHelp}
        />
      )}
    </div>
  );
};
