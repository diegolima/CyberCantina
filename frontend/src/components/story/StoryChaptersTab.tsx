import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Activity,
  BookOpen,
  BookPlus,
  Download,
  GitBranch,
  Loader2,
  Pencil,
  RefreshCw,
  SlidersHorizontal,
  Square,
} from "lucide-react";
import { api, triggerDownload } from "../../api";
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
import { ChapterEditWorkspace } from "./ChapterEditWorkspace";
import { ChapterMarkdown } from "./ChapterMarkdown";
import { ChapterBoundaryPanel, ChapterRegenPanel } from "./ChapterSubpanels";
import {
  formatRoutingSourceLabel,
  isNonPrimaryRoutingDecision,
} from "../chat/routingHelpers";
import {
  formatCampaignStoryMarkdown,
  getEligibleBoundaryEndTurns,
  getEligibleNewChapterEndTurns,
  getEligibleSplitAfterTurns,
  getOpenChapterTurnSpan,
} from "./chapterHelpers";
import { useChapterGenerationStream } from "./useChapterGenerationStream";

export type { PendingChapterStreamRequest } from "../../types";

export interface StoryChaptersTabProps {
  bundle: CampaignStateBundle;
  isMutatingLocked?: boolean;
  selectedChapterId: string | null;
  onSelectChapterId: (chapterId: string | null) => void;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
  onOpenNewChapterModal?: () => void;
  onOpenEpisodicMemory?: () => void;
  pendingStreamRequest?: PendingChapterStreamRequest | null;
  onClearPendingStreamRequest?: () => void;
  routingConfig?: ModelRoutingConfig | null;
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
  pendingStreamRequest = null,
  onClearPendingStreamRequest,
  routingConfig = null,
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

  const canCreateNew = useMemo(
    () => getEligibleNewChapterEndTurns(bundle.active_branch_turns, chapters).length > 0,
    [bundle.active_branch_turns, chapters]
  );
  const openTurnSpan = useMemo(
    () => getOpenChapterTurnSpan(bundle.active_branch_turns, chapters),
    [bundle.active_branch_turns, chapters]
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
    onStreamError: setErrorMsg,
  });

  const prevChapterIdRef = useRef<string | null>(selectedChapter?.id ?? null);
  useEffect(() => {
    if (!selectedChapter) {
      prevChapterIdRef.current = null;
      setIsEditing(false);
      setShowMetaFields(false);
      setSavedJustNow(false);
      setPendingExitAction(null);
      return;
    }
    if (prevChapterIdRef.current !== selectedChapter.id) {
      prevChapterIdRef.current = selectedChapter.id;
      setIsEditing(false);
      setShowMetaFields(false);
      setSavedJustNow(false);
      setPendingExitAction(null);
    }
    setShowRegenPanel(false);
    setConfirmOverwriteEdits(false);
    setConfirmReopen(false);
    setRegenPov(selectedChapter.pov_mode);
    setRegenLength(selectedChapter.length_preset);
    setRegenSteering(selectedChapter.steering_note);
    setRegenRouteOverride("auto");
    setBoundaryEndTurnId(selectedChapter.end_turn_id);
    const splitOpts = getEligibleSplitAfterTurns(
      bundle.active_branch_turns,
      selectedChapter
    );
    setSplitAfterTurnId(splitOpts[0]?.id ?? "");
  }, [selectedChapter?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const isDirty = Boolean(
    isEditing &&
      selectedChapter &&
      (editTitle.trim() !== selectedChapter.title.trim() ||
        editSummary.trim() !== selectedChapter.summary.trim() ||
        editProse !== selectedChapter.novel_prose)
  );

  const isSelectedStreaming =
    selectedChapter !== null && streamingChapterId === selectedChapter.id;

  const readerStats = useMemo(
    () =>
      computeProseStats(
        isSelectedStreaming
          ? streamProse
          : (selectedChapter?.novel_prose ?? "")
      ),
    [isSelectedStreaming, streamProse, selectedChapter?.novel_prose]
  );

  const enterEditMode = useCallback(() => {
    if (!selectedChapter) return;
    setEditTitle(selectedChapter.title);
    setEditSummary(selectedChapter.summary);
    setEditProse(selectedChapter.novel_prose);
    setShowMetaFields(!selectedChapter.title.trim());
    setSavedJustNow(false);
    setPendingExitAction(null);
    setShowRegenPanel(false);
    setShowBoundaryTools(false);
    setErrorMsg(null);
    setIsEditing(true);
  }, [selectedChapter]);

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

  const handleExportMarkdown = () => {
    if (!chapters.length) return;
    const md = formatCampaignStoryMarkdown(bundle.campaign.name, chapters);
    const slug = (bundle.campaign.name || "campaign")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "");
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    triggerDownload(blob, `${slug || "campaign"}-story.md`);
  };

  const handleApplyBoundary = async () => {
    if (!selectedChapter || !boundaryEndTurnId || busyAction) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      const updated = await api.updateCampaignChapterBoundary(
        bundle.campaign.id,
        selectedChapter.id,
        boundaryEndTurnId
      );
      onCampaignBundleChange?.(updated);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const handleSplitChapter = async () => {
    if (!selectedChapter || !splitAfterTurnId || busyAction) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      const updated = await api.splitCampaignChapter(
        bundle.campaign.id,
        selectedChapter.id,
        splitAfterTurnId
      );
      onCampaignBundleChange?.(updated);
      setShowBoundaryTools(false);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const handleMergeChapter = async (dir: "prev" | "next") => {
    if (!selectedChapter || busyAction) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      const updated = await api.mergeCampaignChapters(
        bundle.campaign.id,
        selectedChapter.id,
        dir
      );
      onCampaignBundleChange?.(updated);
      setShowBoundaryTools(false);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const handleReopenChapter = async () => {
    if (!selectedChapter || !selectedChapter.is_latest_on_branch || busyAction) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      const updated = await api.deleteCampaignChapter(
        bundle.campaign.id,
        selectedChapter.id
      );
      onCampaignBundleChange?.(updated);
      setConfirmReopen(false);
      onSelectChapterId(
        updated.chapters?.[updated.chapters.length - 1]?.id ?? null
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const splitEligibleTurns = selectedChapter
    ? getEligibleSplitAfterTurns(bundle.active_branch_turns, selectedChapter)
    : [];
  const boundaryEligibleTurns = selectedChapter
    ? getEligibleBoundaryEndTurns(
        bundle.active_branch_turns,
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
              onClick={handleExportMarkdown}
              disabled={isEditing || Boolean(streamingChapterId)}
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
        <div className="story-chapters-empty-card inspector-empty ui-empty-state ui-empty-state--dashed-dark">
          <p className="story-chapters-empty-text">
            {openTurnSpan ? (
              <>
                No chapters closed on this branch yet.{" "}
                <strong>
                  Turns #{openTurnSpan.startTurnDepth}–#{openTurnSpan.endTurnDepth}
                </strong>{" "}
                ({openTurnSpan.turnCount} open{" "}
                {openTurnSpan.turnCount === 1 ? "turn" : "turns"}) are ready to fold into Chapter 1.
              </>
            ) : (
              <>
                No chapters closed on this branch yet. Play at least one turn beyond Turn #0,
                then click <strong>New Chapter</strong> or use the{" "}
                <strong>Close Chapter</strong> icon on any turn card in chat.
              </>
            )}
          </p>
          {((onOpenNewChapterModal && canCreateNew) || onOpenEpisodicMemory) && (
            <div className="story-chapters-empty-actions">
              {onOpenNewChapterModal && canCreateNew && (
                <button
                  type="button"
                  className="btn btn-amber"
                  onClick={onOpenNewChapterModal}
                  disabled={isMutatingLocked || Boolean(streamingChapterId)}
                >
                  <BookPlus size={13} />
                  <span>New Chapter</span>
                </button>
              )}
              {onOpenEpisodicMemory && (
                <button
                  type="button"
                  className="btn"
                  onClick={onOpenEpisodicMemory}
                >
                  <Activity size={13} />
                  <span>
                    Inspect AI Episodic Memory
                    {episodicChunkCount > 0 ? ` (${episodicChunkCount})` : ""}
                  </span>
                </button>
              )}
            </div>
          )}
        </div>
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
                        disabled={busyAction || Boolean(streamingChapterId)}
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
                          {selectedChapter.novel_prose.trim() ? "Regenerate" : "Generate"}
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
                      routingMode:
                        regenRouteOverride === "primary"
                          ? "primary"
                          : regenRouteOverride === "auto"
                            ? "auto"
                            : "rule",
                      routingRuleId:
                        regenRouteOverride !== "auto" &&
                        regenRouteOverride !== "primary"
                          ? regenRouteOverride
                          : null,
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
                  ) : selectedChapter.novel_prose.trim() ? (
                    <ChapterMarkdown
                      content={selectedChapter.novel_prose}
                      variant="reader"
                    />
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
