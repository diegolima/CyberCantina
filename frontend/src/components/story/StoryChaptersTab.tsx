import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  BookPlus,
  Compass,
  Download,
  GitBranch,
  Loader2,
  Pencil,
  RefreshCw,
  SlidersHorizontal,
  Square,
} from "lucide-react";
import { api } from "../../api";
import { useOverlayBackHandler } from "../../hooks/useOverlayBackHandler";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  ChapterLengthPreset,
  ChapterPovMode,
  ModelRoutingConfig,
  PendingChapterStreamRequest,
} from "../../types";
import {
  computeProseStats,
  evaluateChapterLeaveGuard,
} from "../../utils/markdownEditor";
import { getActiveBranchTreeNodes } from "../../utils/turnTree";
import { ChapterEditWorkspace } from "./ChapterEditWorkspace";
import { ChapterMarkdown } from "./ChapterMarkdown";
import {
  ChapterBoundaryPanel,
  ChapterRegenPanel,
  StoryChaptersEmptyCard,
} from "./ChapterSubpanels";
import {
  formatRoutingSourceLabel,
  isNonPrimaryRoutingDecision,
} from "../chat/routingHelpers";
import {
  type ChapterModelDefaults,
  getEligibleBoundaryEndTurns,
  getEligibleNewChapterEndTurns,
  getEligibleSplitAfterTurns,
  getOpenChapterTurnSpan,
  parseChapterRouteSelection,
} from "./chapterHelpers";
import { useChapterGenerationStream } from "./useChapterGenerationStream";
import { useLazyChapterProse } from "./useLazyChapterProse";
import { useStoryChapterBoundaryActions } from "./useStoryChapterBoundaryActions";
import { useStoryChapterSync } from "./useStoryChapterSync";

export type { PendingChapterStreamRequest } from "../../types";

export interface StoryChaptersTabProps {
  bundle: CampaignStateBundle;
  isMutatingLocked?: boolean;
  selectedChapterId: string | null;
  onSelectChapterId: (chapterId: string | null) => void;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
  onOpenNewChapterModal?: () => void;
  onOpenEpisodicMemory?: () => void;
  onAskNeuromancerChapter?: (chapter: CampaignChapterRecord) => void;
  onDirtyChapterChange?: (chapterId: string | null) => void;
  pendingStreamRequest?: PendingChapterStreamRequest | null;
  onClearPendingStreamRequest?: () => void;
  routingConfig?: ModelRoutingConfig | null;
  chapterModelDefaults?: ChapterModelDefaults | null;
  leaveGuardRef?: React.MutableRefObject<((onProceed: () => void) => boolean) | null>;
  /** Optional initial edit state (helpful in SSR tests). */
  initialIsEditing?: boolean;
  /** Optional initial unsaved-banner state (helpful in SSR tests). */
  initialShowUnsavedBanner?: boolean;
}

export const StoryChaptersTab: React.FC<StoryChaptersTabProps> = ({
  bundle,
  isMutatingLocked = false,
  selectedChapterId,
  onSelectChapterId,
  onCampaignBundleChange,
  onOpenNewChapterModal,
  onOpenEpisodicMemory,
  onAskNeuromancerChapter,
  onDirtyChapterChange,
  pendingStreamRequest = null,
  onClearPendingStreamRequest,
  routingConfig = null,
  chapterModelDefaults = null,
  leaveGuardRef,
  initialIsEditing = false,
  initialShowUnsavedBanner = false,
}) => {
  const chapters = useMemo(() => bundle.chapters ?? [], [bundle.chapters]);
  const selectedChapter: CampaignChapterRecord | null = useMemo(() => {
    if (!chapters.length) return null;
    if (selectedChapterId) {
      const found = chapters.find((c) => c.id === selectedChapterId);
      if (found) return found;
    }
    return chapters[chapters.length - 1] ?? null;
  }, [chapters, selectedChapterId]);

  const activeBranchNodes = useMemo(
    () => getActiveBranchTreeNodes(bundle),
    [bundle]
  );

  const canCreateNew = useMemo(
    () => getEligibleNewChapterEndTurns(activeBranchNodes, chapters).length > 0,
    [activeBranchNodes, chapters]
  );
  const openTurnSpan = useMemo(
    () => getOpenChapterTurnSpan(activeBranchNodes, chapters),
    [activeBranchNodes, chapters]
  );
  const episodicChunkCount = bundle.episodic_chunks.length;

  const initialEditEnabled = Boolean(initialIsEditing && selectedChapter);
  // Edit mode state
  const [isEditing, setIsEditing] = useState(initialEditEnabled);
  const [editTitle, setEditTitle] = useState(() =>
    initialEditEnabled && selectedChapter ? selectedChapter.title : ""
  );
  const [editSummary, setEditSummary] = useState(() =>
    initialEditEnabled && selectedChapter ? selectedChapter.summary : ""
  );
  const [editProse, setEditProse] = useState(() =>
    initialEditEnabled && selectedChapter ? selectedChapter.novel_prose : ""
  );
  const [showMetaFields, setShowMetaFields] = useState(() =>
    initialEditEnabled && selectedChapter ? !selectedChapter.title.trim() : false
  );
  const [savedJustNow, setSavedJustNow] = useState(false);
  const [pendingExitAction, setPendingExitAction] = useState<(() => void) | null>(
    () => (initialEditEnabled && initialShowUnsavedBanner ? () => {} : null)
  );

  // Regenerate options panel state
  const [showRegenPanel, setShowRegenPanel] = useState(false);
  const [regenPov, setRegenPov] = useState<ChapterPovMode>("third_person");
  const [regenLength, setRegenLength] = useState<ChapterLengthPreset>("standard");
  const [regenSteering, setRegenSteering] = useState("");
  const [regenKeepTitle, setRegenKeepTitle] = useState(false);
  const [regenRouteOverride, setRegenRouteOverride] = useState<string>("auto");
  const [confirmOverwriteEdits, setConfirmOverwriteEdits] = useState(false);

  // Boundary tools panel state
  const [showBoundaryTools, setShowBoundaryTools] = useState(false);
  const [boundaryEndTurnId, setBoundaryEndTurnId] = useState("");
  const [splitAfterTurnId, setSplitAfterTurnId] = useState("");
  const [confirmReopen, setConfirmReopen] = useState(false);

  const [busyAction, setBusyAction] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const {
    resolvedProse,
    isLoadingProse,
    isProsePendingLoad,
    proseLoadError,
    retryLoadProse,
    seedChapterProse,
    isExportingMarkdown,
    handleExportMarkdown,
  } = useLazyChapterProse({
    campaignId: bundle.campaign.id,
    campaignName: bundle.campaign.name,
    isSlimBundle: bundle.bundle_mode === "slim",
    chapters,
    selectedChapter,
    onError: setErrorMsg,
  });

  const handleBeforeStreamStart = useCallback(() => {
    setErrorMsg(null);
    setShowRegenPanel(false);
    setIsEditing(false);
    setPendingExitAction(null);
    setSavedJustNow(false);
  }, []);

  const {
    streamingChapterId,
    streamPhaseText,
    streamProse,
    streamTitle,
    streamSummary,
    streamRouting,
    startGenerationStream,
    handleStopStream,
  } = useChapterGenerationStream({
    campaignId: bundle.campaign.id,
    pendingStreamRequest,
    onSelectChapterId,
    onCampaignBundleChange,
    onClearPendingStreamRequest,
    onBeforeStreamStart: handleBeforeStreamStart,
    onChapterGenerated: (ch) =>
      seedChapterProse(ch.id, ch.novel_prose, ch.updated_at),
    onStreamError: setErrorMsg,
  });

  useStoryChapterSync({
    selectedChapter,
    activeBranchTurns: activeBranchNodes,
    setIsEditing,
    setShowMetaFields,
    setSavedJustNow,
    setPendingExitAction,
    setShowRegenPanel,
    setConfirmOverwriteEdits,
    setConfirmReopen,
    setRegenPov,
    setRegenLength,
    setRegenSteering,
    setRegenRouteOverride,
    setBoundaryEndTurnId,
    setSplitAfterTurnId,
  });

  const isDirty = Boolean(
    isEditing &&
      selectedChapter &&
      (editTitle.trim() !== selectedChapter.title.trim() ||
        editSummary.trim() !== selectedChapter.summary.trim() ||
        editProse !== resolvedProse)
  );

  const isSelectedStreaming =
    selectedChapter !== null && streamingChapterId === selectedChapter.id;

  const readerStats = useMemo(
    () =>
      computeProseStats(
        isSelectedStreaming ? streamProse : resolvedProse
      ),
    [isSelectedStreaming, streamProse, resolvedProse]
  );

  const enterEditMode = useCallback(() => {
    if (!selectedChapter) return;
    setEditTitle(selectedChapter.title);
    setEditSummary(selectedChapter.summary);
    setEditProse(resolvedProse);
    setShowMetaFields(!selectedChapter.title.trim());
    setSavedJustNow(false);
    setPendingExitAction(null);
    setShowRegenPanel(false);
    setShowBoundaryTools(false);
    setErrorMsg(null);
    setIsEditing(true);
  }, [selectedChapter, resolvedProse]);

  const performSave = useCallback(
    async (exitAfterSave: boolean): Promise<boolean> => {
      if (!selectedChapter || busyAction || !isDirty) return false;
      const trimmedTitle = editTitle.trim();
      const trimmedSummary = editSummary.trim();
      setBusyAction(true);
      setErrorMsg(null);
      try {
        const updated = await api.updateCampaignChapter(
          bundle.campaign.id,
          selectedChapter.id,
          {
            title: trimmedTitle,
            summary: trimmedSummary,
            novel_prose: editProse,
          }
        );
        const savedChapter = updated.chapters?.find(
          (c) => c.id === selectedChapter.id
        );
        seedChapterProse(
          selectedChapter.id,
          editProse,
          savedChapter?.updated_at
        );
        onCampaignBundleChange?.(updated);
        setEditTitle(trimmedTitle);
        setEditSummary(trimmedSummary);
        setSavedJustNow(!exitAfterSave);
        if (exitAfterSave) {
          setIsEditing(false);
          setPendingExitAction(null);
        }
        return true;
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : String(err));
        return false;
      } finally {
        setBusyAction(false);
      }
    },
    [
      selectedChapter,
      busyAction,
      isDirty,
      editTitle,
      editSummary,
      editProse,
      bundle.campaign.id,
      seedChapterProse,
      onCampaignBundleChange,
    ]
  );

  const clearCleanEditState = useCallback(() => {
    setIsEditing(false);
    setSavedJustNow(false);
    setPendingExitAction(null);
  }, []);

  const requestGuardedAction = useCallback(
    (action: () => void): boolean =>
      evaluateChapterLeaveGuard({
        isEditing,
        isDirty,
        onProceed: action,
        onDeferExit: (deferred) => setPendingExitAction(() => deferred),
        onCleanExitEdit: clearCleanEditState,
        invokeOnClean: true,
      }),
    [isEditing, isDirty, clearCleanEditState]
  );

  useEffect(() => {
    if (!leaveGuardRef) return;
    leaveGuardRef.current = (onProceed) =>
      evaluateChapterLeaveGuard({
        isEditing,
        isDirty,
        onProceed,
        onDeferExit: (deferred) => setPendingExitAction(() => deferred),
        onCleanExitEdit: clearCleanEditState,
        invokeOnClean: false,
      });
    return () => {
      leaveGuardRef.current = null;
    };
  }, [leaveGuardRef, isEditing, isDirty, clearCleanEditState]);

  useEffect(() => {
    if (!onDirtyChapterChange) return;
    onDirtyChapterChange(
      isEditing && isDirty && selectedChapter ? selectedChapter.id : null
    );
  }, [onDirtyChapterChange, isEditing, isDirty, selectedChapter]);

  useEffect(() => {
    return () => {
      onDirtyChapterChange?.(null);
    };
  }, [onDirtyChapterChange]);

  useOverlayBackHandler({
    id: "story-chapter-editor",
    isOpen: isEditing,
    priority: 1,
    isDirty,
    guard: {
      title: "Discard chapter edits?",
      message: "You have unsaved changes to this chapter.",
      confirmLabel: "Discard Changes",
      cancelLabel: "Keep Editing",
    },
    onClose: clearCleanEditState,
  });

  useEffect(() => {
    if (!isEditing || !isDirty || typeof window === "undefined") return;
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, [isEditing, isDirty]);

  // Markdown export handled by useLazyChapterProse

  const {
    handleApplyBoundary,
    handleSplitChapter,
    handleMergeChapter,
    handleReopenChapter,
  } = useStoryChapterBoundaryActions({
    campaignId: bundle.campaign.id,
    selectedChapter,
    boundaryEndTurnId,
    splitAfterTurnId,
    busyAction,
    setBusyAction,
    setErrorMsg,
    setShowBoundaryTools,
    setConfirmReopen,
    onSelectChapterId,
    onCampaignBundleChange,
  });

  const splitEligibleTurns = selectedChapter
    ? getEligibleSplitAfterTurns(activeBranchNodes, selectedChapter)
    : [];
  const boundaryEligibleTurns = selectedChapter
    ? getEligibleBoundaryEndTurns(
        activeBranchNodes,
        chapters,
        selectedChapter
      )
    : [];
  const selectedIdx = selectedChapter
    ? chapters.findIndex((c) => c.id === selectedChapter.id)
    : -1;

  return (
    <div className="story-chapters-panel" role="tabpanel" aria-label="Story Chapters">
      <div className="story-chapters-toolbar">
        <div className="story-summary-scope-note" style={{ flex: 1 }}>
          User-curated chapters on the <strong>active branch</strong>. Chapters do not modify{" "}
          {onOpenEpisodicMemory ? (
            <button
              type="button"
              className="story-inline-link"
              onClick={() => requestGuardedAction(onOpenEpisodicMemory)}
            >
              AI episodic memory
            </button>
          ) : (
            "AI episodic memory"
          )}
          .
        </div>
        <div className="story-chapters-toolbar-actions">
          {chapters.length > 0 && (
            <button
              type="button"
              className="btn"
              onClick={() => void handleExportMarkdown()}
              disabled={isEditing || isExportingMarkdown || Boolean(streamingChapterId)}
              title={
                isEditing
                  ? "Finish or cancel chapter editing first"
                  : "Download all active-branch chapters as a single Markdown file"
              }
            >
              <Download size={13} />
              <span>Export Story (.md)</span>
            </button>
          )}
          {onOpenNewChapterModal && (
            <button
              type="button"
              className="btn btn-amber"
              onClick={onOpenNewChapterModal}
              disabled={
                isEditing ||
                !canCreateNew ||
                isMutatingLocked ||
                Boolean(streamingChapterId)
              }
              title={
                isEditing
                  ? "Finish or cancel chapter editing first"
                  : canCreateNew
                    ? "Close unchaptered turns into the next chapter"
                    : "No open turns beyond Turn #0 available to close"
              }
            >
              <BookPlus size={13} />
              <span>New Chapter</span>
            </button>
          )}
        </div>
      </div>

      {errorMsg && (
        <div className="story-major-event-error" role="alert">
          {errorMsg}
        </div>
      )}

      {chapters.length === 0 ? (
        <StoryChaptersEmptyCard
          openTurnSpan={openTurnSpan}
          canCreateNew={canCreateNew}
          isMutatingLocked={isMutatingLocked}
          isStreaming={Boolean(streamingChapterId)}
          episodicChunkCount={episodicChunkCount}
          onOpenNewChapterModal={onOpenNewChapterModal}
          onOpenEpisodicMemory={onOpenEpisodicMemory}
        />
      ) : (
        <div
          className={`story-chapters-layout ${
            isEditing ? "story-chapters-layout--editing" : ""
          }`}
        >
          {!isEditing && (
            <aside className="story-chapters-sidebar" aria-label="Chapter list">
              {chapters.map((ch) => {
                const active = selectedChapter?.id === ch.id;
                const isStreamingThis = streamingChapterId === ch.id;
                return (
                  <button
                    key={ch.id}
                    type="button"
                    className={`story-chapter-nav-item ${active ? "active" : ""}`}
                    onClick={() => onSelectChapterId(ch.id)}
                  >
                    <div className="story-chapter-nav-top">
                      <span className="story-chapter-nav-num">
                        Ch. {ch.chapter_number}
                      </span>
                      <span className="story-chapter-nav-span">
                        #{ch.start_turn_depth}–#{ch.end_turn_depth}
                      </span>
                    </div>
                    <div className="story-chapter-nav-title">
                      {ch.title.trim() || `Untitled Chapter ${ch.chapter_number}`}
                    </div>
                    {(isStreamingThis || ch.status !== "ready") && (
                      <div className="story-chapter-nav-status">
                        {isStreamingThis || ch.status === "generating"
                          ? "Writing…"
                          : ch.status === "error"
                          ? "Error"
                          : "Draft"}
                      </div>
                    )}
                  </button>
                );
              })}
              {openTurnSpan &&
                (onOpenNewChapterModal ? (
                  <button
                    type="button"
                    className="story-chapter-open-footer"
                    onClick={onOpenNewChapterModal}
                    disabled={isMutatingLocked || Boolean(streamingChapterId)}
                    title="Close trailing unchaptered turns into the next chapter"
                  >
                    <div className="story-chapter-nav-top">
                      <span className="story-chapter-open-label">Open Turns</span>
                      <span className="story-chapter-nav-span">
                        #{openTurnSpan.startTurnDepth}–#{openTurnSpan.endTurnDepth}
                      </span>
                    </div>
                    <div className="story-chapter-open-sub">
                      {openTurnSpan.turnCount} unchaptered{" "}
                      {openTurnSpan.turnCount === 1 ? "turn" : "turns"}
                    </div>
                  </button>
                ) : (
                  <div className="story-chapter-open-footer is-static">
                    <div className="story-chapter-nav-top">
                      <span className="story-chapter-open-label">Open Turns</span>
                      <span className="story-chapter-nav-span">
                        #{openTurnSpan.startTurnDepth}–#{openTurnSpan.endTurnDepth}
                      </span>
                    </div>
                    <div className="story-chapter-open-sub">
                      {openTurnSpan.turnCount} unchaptered{" "}
                      {openTurnSpan.turnCount === 1 ? "turn" : "turns"}
                    </div>
                  </div>
                ))}
            </aside>
          )}

          {selectedChapter && (
            <div
              className={`story-chapters-reader ${
                isEditing ? "story-chapters-reader--editing" : ""
              }`}
            >
              <div className="story-chapter-reader-head">
                <div>
                  <div className="story-chapter-reader-kicker">
                    <span>Chapter {selectedChapter.chapter_number}</span>
                    <span>•</span>
                    <span>
                      Turns #{selectedChapter.start_turn_depth}–#
                      {selectedChapter.end_turn_depth} ({selectedChapter.turn_count}{" "}
                      {selectedChapter.turn_count === 1 ? "turn" : "turns"})
                    </span>
                    {!isEditing && readerStats.wordCount > 0 && (
                      <>
                        <span>•</span>
                        <span>
                          {readerStats.wordCount.toLocaleString()}{" "}
                          {readerStats.wordCount === 1 ? "word" : "words"} ·{" "}
                          {readerStats.readingMinutes} min read
                        </span>
                      </>
                    )}
                    {isSelectedStreaming &&
                    streamRouting &&
                    (isNonPrimaryRoutingDecision(streamRouting) ||
                      streamRouting.warning) ? (
                      <>
                        <span>•</span>
                        <span className="chapter-routing-inline">
                          <GitBranch size={11} aria-hidden="true" />
                          <span>
                            {streamRouting.rule_name || streamRouting.actor_model} (
                            {formatRoutingSourceLabel(streamRouting.source)})
                          </span>
                        </span>
                      </>
                    ) : (
                      selectedChapter.prose_model_name && (
                        <>
                          <span>•</span>
                          <span>{selectedChapter.prose_model_name}</span>
                        </>
                      )
                    )}
                  </div>
                  <h3 className="story-chapter-reader-title">
                    {isEditing
                      ? editTitle.trim() ||
                        `Chapter ${selectedChapter.chapter_number}`
                      : isSelectedStreaming && streamTitle
                        ? streamTitle
                        : selectedChapter.title.trim() ||
                          `Chapter ${selectedChapter.chapter_number}`}
                  </h3>
                  {!isEditing &&
                    (isSelectedStreaming ? streamSummary : selectedChapter.summary) && (
                      <p className="story-chapter-reader-summary">
                        {isSelectedStreaming ? streamSummary : selectedChapter.summary}
                      </p>
                    )}
                </div>

                <div className="story-chapter-reader-actions">
                  {isSelectedStreaming ? (
                    <button
                      type="button"
                      className="btn btn-danger"
                      onClick={handleStopStream}
                    >
                      <Square size={12} />
                      <span>Stop</span>
                    </button>
                  ) : (
                    <>
                      <button
                        type="button"
                        className={`btn ${isEditing ? "btn-amber" : ""}`}
                        onClick={() => {
                          if (!isEditing) {
                            enterEditMode();
                          } else {
                            requestGuardedAction(() => {});
                          }
                        }}
                        disabled={
                          busyAction ||
                          Boolean(streamingChapterId) ||
                          (!isEditing && (isLoadingProse || isProsePendingLoad))
                        }
                      >
                        <Pencil size={12} />
                        <span>{isEditing ? "Cancel Edit" : "Edit"}</span>
                      </button>
                      <button
                        type="button"
                        className="btn"
                        onClick={() =>
                          requestGuardedAction(() => {
                            setConfirmOverwriteEdits(false);
                            setShowRegenPanel((prev) => !prev);
                          })
                        }
                        disabled={busyAction || Boolean(streamingChapterId) || isMutatingLocked}
                      >
                        <RefreshCw size={12} />
                        <span>
                          {selectedChapter.has_prose || resolvedProse.trim()
                            ? "Regenerate"
                            : "Generate"}
                        </span>
                      </button>
                      <button
                        type="button"
                        className={`btn ${showBoundaryTools ? "active" : ""}`}
                        onClick={() => setShowBoundaryTools((prev) => !prev)}
                        disabled={isEditing || busyAction || Boolean(streamingChapterId)}
                        title={
                          isEditing
                            ? "Finish or cancel chapter editing first"
                            : "Split, merge, adjust range, or reopen chapter"
                        }
                      >
                        <SlidersHorizontal size={12} />
                        <span>Boundaries</span>
                      </button>
                      {onAskNeuromancerChapter && (
                        <button
                          type="button"
                          className="btn"
                          onClick={() =>
                            requestGuardedAction(() =>
                              onAskNeuromancerChapter(selectedChapter)
                            )
                          }
                          disabled={busyAction || Boolean(streamingChapterId)}
                          data-story-chapter-ask-gm={selectedChapter.id}
                          title={`Ask Neuromancer about Chapter ${selectedChapter.chapter_number}`}
                        >
                          <Compass size={12} color="var(--accent-violet)" />
                          <span>Ask Neuromancer</span>
                        </button>
                      )}
                    </>
                  )}
                </div>
              </div>

              {isSelectedStreaming && (
                <div className="story-chapter-stream-banner" role="status">
                  <Loader2 size={14} className="spin" />
                  <span>{streamPhaseText || "Generating chapter..."}</span>
                </div>
              )}

              {selectedChapter.status === "error" &&
                selectedChapter.error_message &&
                !isSelectedStreaming && (
                  <div className="story-major-event-error">
                    <AlertTriangle size={13} style={{ marginRight: 6 }} />
                    {selectedChapter.error_message}
                  </div>
                )}

              {showRegenPanel && !isSelectedStreaming && (
                <ChapterRegenPanel
                  selectedChapter={selectedChapter}
                  routingConfig={routingConfig}
                  chapterModelDefaults={chapterModelDefaults}
                  regenPov={regenPov}
                  regenLength={regenLength}
                  regenSteering={regenSteering}
                  regenKeepTitle={regenKeepTitle}
                  regenRouteOverride={regenRouteOverride}
                  confirmOverwriteEdits={confirmOverwriteEdits}
                  onChangePov={setRegenPov}
                  onChangeLength={setRegenLength}
                  onChangeSteering={setRegenSteering}
                  onChangeKeepTitle={setRegenKeepTitle}
                  onChangeRouteOverride={setRegenRouteOverride}
                  onChangeConfirmOverwrite={setConfirmOverwriteEdits}
                  onCancel={() => setShowRegenPanel(false)}
                  onStartGeneration={() =>
                    void startGenerationStream({
                      chapterId: selectedChapter.id,
                      povMode: regenPov,
                      lengthPreset: regenLength,
                      steeringNote: regenSteering.trim(),
                      keepExistingTitle: regenKeepTitle,
                      overwriteUserEdits: selectedChapter.user_edited
                        ? confirmOverwriteEdits
                        : true,
                      ...parseChapterRouteSelection(regenRouteOverride),
                    })
                  }
                />
              )}

              {showBoundaryTools && !isSelectedStreaming && (
                <ChapterBoundaryPanel
                  selectedChapter={selectedChapter}
                  selectedIdx={selectedIdx}
                  totalChapters={chapters.length}
                  boundaryEndTurnId={boundaryEndTurnId}
                  splitAfterTurnId={splitAfterTurnId}
                  boundaryEligibleTurns={boundaryEligibleTurns}
                  splitEligibleTurns={splitEligibleTurns}
                  busyAction={busyAction}
                  confirmReopen={confirmReopen}
                  onChangeBoundaryEndTurnId={setBoundaryEndTurnId}
                  onChangeSplitAfterTurnId={setSplitAfterTurnId}
                  onApplyBoundary={() => void handleApplyBoundary()}
                  onSplitChapter={() => void handleSplitChapter()}
                  onMergeChapter={(dir) => void handleMergeChapter(dir)}
                  onRequestReopen={() => {
                    if (!confirmReopen) {
                      setConfirmReopen(true);
                      return;
                    }
                    void handleReopenChapter();
                  }}
                />
              )}

              {isEditing ? (
                <ChapterEditWorkspace
                  chapterNumber={selectedChapter.chapter_number}
                  editTitle={editTitle}
                  editSummary={editSummary}
                  editProse={editProse}
                  showMetaFields={showMetaFields}
                  isDirty={isDirty}
                  savedJustNow={savedJustNow}
                  busyAction={busyAction}
                  hasPendingExit={pendingExitAction !== null}
                  onChangeTitle={(next) => {
                    setEditTitle(next);
                    setSavedJustNow(false);
                  }}
                  onChangeSummary={(next) => {
                    setEditSummary(next);
                    setSavedJustNow(false);
                  }}
                  onChangeProse={(next) => {
                    setEditProse(next);
                    setSavedJustNow(false);
                  }}
                  onToggleMetaFields={() => setShowMetaFields((prev) => !prev)}
                  onSave={performSave}
                  onCancelEdit={() => requestGuardedAction(() => {})}
                  onKeepEditing={() => setPendingExitAction(null)}
                  onDiscardPendingExit={() => {
                    const next = pendingExitAction;
                    setPendingExitAction(null);
                    setIsEditing(false);
                    setSavedJustNow(false);
                    setErrorMsg(null);
                    next?.();
                  }}
                  onSaveAndLeavePendingExit={() => {
                    const next = pendingExitAction;
                    void performSave(true).then((ok) => {
                      setPendingExitAction(null);
                      if (ok) {
                        next?.();
                      }
                    });
                  }}
                />
              ) : (
                <div className="story-chapter-prose-body prose-body">
                  {isSelectedStreaming ? (
                    streamProse ? (
                      <ChapterMarkdown content={streamProse} variant="reader" />
                    ) : (
                      <div className="story-chapter-prose-empty">
                        Streaming chapter prose…
                      </div>
                    )
                  ) : isLoadingProse || isProsePendingLoad ? (
                    <div className="story-chapter-prose-empty">
                      <Loader2 size={15} className="spin" />
                      <span>Loading chapter prose...</span>
                    </div>
                  ) : proseLoadError ? (
                    <div className="story-major-event-error">
                      <span>{proseLoadError}</span>
                      <button type="button" className="btn btn-sm" onClick={retryLoadProse}>
                        Retry
                      </button>
                    </div>
                  ) : resolvedProse.trim() ? (
                    <ChapterMarkdown content={resolvedProse} variant="reader" />
                  ) : (
                    <div className="story-chapter-prose-empty">
                      <BookOpen size={16} />
                      <span>
                        No novel prose written yet. Click <strong>Generate</strong> to novelize turns #
                        {selectedChapter.start_turn_depth}–#{selectedChapter.end_turn_depth}, or{" "}
                        <strong>Edit</strong> to write manually.
                      </span>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
