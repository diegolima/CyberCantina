import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Activity,
  BookOpen,
  BookPlus,
  Check,
  Download,
  GitBranch,
  GitMerge,
  Loader2,
  Pencil,
  RefreshCw,
  Scissors,
  SlidersHorizontal,
  Sparkles,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { api, triggerDownload } from "../../api";
import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  ChapterLengthPreset,
  ChapterPovMode,
  ChapterRoutingMode,
  ModelRoutingConfig,
  TurnRoutingDecision,
} from "../../types";
import { renderFormattedProse } from "../chat/chatHelpers";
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

export interface PendingChapterStreamRequest {
  chapterId: string;
  povMode: ChapterPovMode;
  lengthPreset: ChapterLengthPreset;
  steeringNote: string;
  keepExistingTitle: boolean;
  overwriteUserEdits: boolean;
  routingMode?: ChapterRoutingMode;
  routingRuleId?: string | null;
}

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

  // Live SSE streaming state
  const streamAbortRef = useRef<AbortController | null>(null);
  const [streamingChapterId, setStreamingChapterId] = useState<string | null>(null);
  const [streamPhaseText, setStreamPhaseText] = useState<string>("");
  const [streamProse, setStreamProse] = useState<string>("");
  const [streamTitle, setStreamTitle] = useState<string>("");
  const [streamSummary, setStreamSummary] = useState<string>("");
  const [streamRouting, setStreamRouting] =
    useState<TurnRoutingDecision | null>(null);

  // Edit mode state
  const [isEditing, setIsEditing] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editSummary, setEditSummary] = useState("");
  const [editProse, setEditProse] = useState("");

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

  useEffect(() => {
    return () => {
      streamAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!selectedChapter) return;
    setIsEditing(false);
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

  const startGenerationStream = async (req: PendingChapterStreamRequest) => {
    streamAbortRef.current?.abort();
    const ctrl = new AbortController();
    streamAbortRef.current = ctrl;
    setStreamingChapterId(req.chapterId);
    setStreamPhaseText("Preparing chapter transcript...");
    setStreamProse("");
    setStreamTitle("");
    setStreamSummary("");
    setStreamRouting(null);
    setErrorMsg(null);
    setShowRegenPanel(false);
    setIsEditing(false);

    try {
      await api.streamCampaignChapterGeneration(
        bundle.campaign.id,
        req.chapterId,
        {
          pov_mode: req.povMode,
          length_preset: req.lengthPreset,
          steering_note: req.steeringNote,
          keep_existing_title: req.keepExistingTitle,
          overwrite_user_edits: req.overwriteUserEdits,
          routing_mode: req.routingMode ?? "auto",
          routing_rule_id: req.routingRuleId ?? null,
        },
        {
          onPhase: (p) => {
            if (p.detail) setStreamPhaseText(p.detail);
          },
          onRouting: (decision) => {
            setStreamRouting(decision);
          },
          onToken: (delta) => {
            setStreamProse((prev) => prev + delta);
          },
          onMetadata: (meta) => {
            if (meta.title) setStreamTitle(meta.title);
            if (meta.summary) setStreamSummary(meta.summary);
          },
          onDone: (data) => {
            onCampaignBundleChange?.(data.bundle);
            onSelectChapterId(data.chapter_id);
            setStreamingChapterId(null);
          },
          onError: (detail) => {
            setErrorMsg(detail);
            setStreamingChapterId(null);
          },
        },
        ctrl.signal
      );
    } catch (err) {
      if ((err as Error)?.name === "AbortError") {
        // Refresh campaign bundle so cancelled draft state syncs cleanly
        try {
          const fresh = await api.getCampaignState(bundle.campaign.id);
          onCampaignBundleChange?.(fresh);
        } catch {
          // ignore refresh failure after abort
        }
      } else {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      }
      setStreamingChapterId(null);
    } finally {
      if (streamAbortRef.current === ctrl) {
        streamAbortRef.current = null;
      }
    }
  };

  useEffect(() => {
    if (!pendingStreamRequest) return;
    onClearPendingStreamRequest?.();
    onSelectChapterId(pendingStreamRequest.chapterId);
    void startGenerationStream(pendingStreamRequest);
  }, [pendingStreamRequest]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleStopStream = () => {
    streamAbortRef.current?.abort();
  };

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

  const handleSaveManualEdit = async () => {
    if (!selectedChapter || busyAction) return;
    setBusyAction(true);
    setErrorMsg(null);
    try {
      const updated = await api.updateCampaignChapter(
        bundle.campaign.id,
        selectedChapter.id,
        {
          title: editTitle.trim(),
          summary: editSummary.trim(),
          novel_prose: editProse,
        }
      );
      onCampaignBundleChange?.(updated);
      setIsEditing(false);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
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

  const isSelectedStreaming =
    selectedChapter !== null && streamingChapterId === selectedChapter.id;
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
              onClick={onOpenEpisodicMemory}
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
              disabled={Boolean(streamingChapterId)}
              title="Download all active-branch chapters as a single Markdown file"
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
              disabled={!canCreateNew || isMutatingLocked || Boolean(streamingChapterId)}
              title={
                canCreateNew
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
        <div className="story-chapters-layout">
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
                      {isStreamingThis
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

          {selectedChapter && (
            <div className="story-chapters-reader">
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
                    {isSelectedStreaming && streamTitle
                      ? streamTitle
                      : selectedChapter.title.trim() ||
                        `Chapter ${selectedChapter.chapter_number}`}
                  </h3>
                  {(isSelectedStreaming ? streamSummary : selectedChapter.summary) && (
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
                            setEditTitle(selectedChapter.title);
                            setEditSummary(selectedChapter.summary);
                            setEditProse(selectedChapter.novel_prose);
                            setShowRegenPanel(false);
                          }
                          setIsEditing((prev) => !prev);
                        }}
                        disabled={busyAction || Boolean(streamingChapterId)}
                      >
                        <Pencil size={12} />
                        <span>{isEditing ? "Cancel Edit" : "Edit"}</span>
                      </button>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => {
                          setConfirmOverwriteEdits(false);
                          setShowRegenPanel((prev) => !prev);
                          setIsEditing(false);
                        }}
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
                        disabled={busyAction || Boolean(streamingChapterId)}
                        title="Split, merge, adjust range, or reopen chapter"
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
                <div className="story-chapter-subpanel">
                  <div className="chapter-create-options-grid">
                    <div className="form-group">
                      <label>Narrative POV</label>
                      <select
                        className="field-select"
                        value={regenPov}
                        onChange={(e) => setRegenPov(e.target.value as ChapterPovMode)}
                      >
                        <option value="third_person">3rd Person Past</option>
                        <option value="first_person">1st Person Past</option>
                        <option value="second_person">2nd Person</option>
                      </select>
                    </div>
                    <div className="form-group">
                      <label>Pacing &amp; Length</label>
                      <select
                        className="field-select"
                        value={regenLength}
                        onChange={(e) =>
                          setRegenLength(e.target.value as ChapterLengthPreset)
                        }
                      >
                        <option value="concise">Concise</option>
                        <option value="standard">Standard</option>
                        <option value="detailed">Detailed</option>
                      </select>
                    </div>
                  </div>
                  <div className="form-group">
                    <label>Steering Note</label>
                    <input
                      type="text"
                      className="field-input"
                      value={regenSteering}
                      onChange={(e) => setRegenSteering(e.target.value)}
                      placeholder="Optional tone, focus, or pacing direction..."
                    />
                  </div>
                  {routingConfig?.enabled &&
                    routingConfig.rules.some((r) => r.enabled) && (
                      <div className="form-group">
                        <label htmlFor="chapter-regen-route">Model Route</label>
                        <select
                          id="chapter-regen-route"
                          className="field-select"
                          value={regenRouteOverride}
                          onChange={(e) => setRegenRouteOverride(e.target.value)}
                        >
                          <option value="auto">
                            Auto (Inherit turns / Classify)
                          </option>
                          <option value="primary">Force Primary Model</option>
                          {routingConfig.rules
                            .filter((r) => r.enabled)
                            .map((r) => (
                              <option key={r.id} value={r.id}>
                                Rule: {r.name} ({r.actor_profile.model})
                              </option>
                            ))}
                        </select>
                      </div>
                    )}
                  <label className="provider-inline-check" style={{ fontSize: "0.8rem" }}>
                    <input
                      type="checkbox"
                      checked={regenKeepTitle}
                      onChange={(e) => setRegenKeepTitle(e.target.checked)}
                    />
                    Keep existing chapter title
                  </label>
                  {selectedChapter.user_edited && (
                    <label
                      className="provider-inline-check"
                      style={{ fontSize: "0.8rem", color: "var(--accent-amber)" }}
                    >
                      <input
                        type="checkbox"
                        checked={confirmOverwriteEdits}
                        onChange={(e) => setConfirmOverwriteEdits(e.target.checked)}
                      />
                      Overwrite my manual edits to this chapter
                    </label>
                  )}
                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => setShowRegenPanel(false)}
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      className="btn btn-amber"
                      disabled={
                        selectedChapter.user_edited && !confirmOverwriteEdits
                      }
                      onClick={() =>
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
                    >
                      <Sparkles size={13} />
                      <span>Start Generation</span>
                    </button>
                  </div>
                </div>
              )}

              {showBoundaryTools && !isSelectedStreaming && (
                <div className="story-chapter-subpanel">
                  <div className="story-chapter-boundary-grid">
                    <div className="form-group">
                      <label>Closing Turn</label>
                      <div style={{ display: "flex", gap: 6 }}>
                        <select
                          className="field-select"
                          value={boundaryEndTurnId}
                          onChange={(e) => setBoundaryEndTurnId(e.target.value)}
                          disabled={busyAction}
                        >
                          {boundaryEligibleTurns.map((t) => (
                            <option key={t.id} value={t.id}>
                              Turn #{t.depth_index}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          className="btn"
                          disabled={
                            busyAction ||
                            !boundaryEndTurnId ||
                            boundaryEndTurnId === selectedChapter.end_turn_id
                          }
                          onClick={() => void handleApplyBoundary()}
                        >
                          Move
                        </button>
                      </div>
                    </div>

                    {splitEligibleTurns.length > 0 && (
                      <div className="form-group">
                        <label>Split Chapter After</label>
                        <div style={{ display: "flex", gap: 6 }}>
                          <select
                            className="field-select"
                            value={splitAfterTurnId}
                            onChange={(e) => setSplitAfterTurnId(e.target.value)}
                            disabled={busyAction}
                          >
                            {splitEligibleTurns.map((t) => (
                              <option key={t.id} value={t.id}>
                                Turn #{t.depth_index}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            className="btn"
                            disabled={busyAction || !splitAfterTurnId}
                            onClick={() => void handleSplitChapter()}
                          >
                            <Scissors size={12} />
                            <span>Split</span>
                          </button>
                        </div>
                      </div>
                    )}
                  </div>

                  <div className="story-chapter-boundary-actions">
                    {selectedIdx > 0 && (
                      <button
                        type="button"
                        className="btn"
                        disabled={busyAction}
                        onClick={() => void handleMergeChapter("prev")}
                      >
                        <GitMerge size={12} />
                        <span>Merge with Ch. {selectedChapter.chapter_number - 1}</span>
                      </button>
                    )}
                    {selectedIdx >= 0 && selectedIdx < chapters.length - 1 && (
                      <button
                        type="button"
                        className="btn"
                        disabled={busyAction}
                        onClick={() => void handleMergeChapter("next")}
                      >
                        <GitMerge size={12} />
                        <span>Merge with Ch. {selectedChapter.chapter_number + 1}</span>
                      </button>
                    )}
                    {selectedChapter.is_latest_on_branch && (
                      <button
                        type="button"
                        className="btn btn-danger"
                        disabled={busyAction}
                        onClick={() => {
                          if (!confirmReopen) {
                            setConfirmReopen(true);
                            return;
                          }
                          void handleReopenChapter();
                        }}
                      >
                        <Trash2 size={12} />
                        <span>
                          {confirmReopen ? "Confirm Reopen?" : "Reopen Chapter"}
                        </span>
                      </button>
                    )}
                  </div>
                </div>
              )}

              {isEditing ? (
                <div className="story-chapter-edit-form">
                  <div className="form-group">
                    <label>Chapter Title</label>
                    <input
                      type="text"
                      className="field-input"
                      maxLength={120}
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                      disabled={busyAction}
                    />
                  </div>
                  <div className="form-group">
                    <label>One-Line Card Summary</label>
                    <input
                      type="text"
                      className="field-input"
                      maxLength={280}
                      value={editSummary}
                      onChange={(e) => setEditSummary(e.target.value)}
                      disabled={busyAction}
                    />
                  </div>
                  <div className="form-group">
                    <label>Novel Story (Markdown)</label>
                    <textarea
                      className="field-textarea story-chapter-prose-textarea"
                      rows={14}
                      value={editProse}
                      onChange={(e) => setEditProse(e.target.value)}
                      disabled={busyAction}
                    />
                  </div>
                  <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => setIsEditing(false)}
                      disabled={busyAction}
                    >
                      <X size={13} />
                      <span>Cancel</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-amber"
                      onClick={() => void handleSaveManualEdit()}
                      disabled={busyAction}
                    >
                      <Check size={13} />
                      <span>{busyAction ? "Saving..." : "Save Changes"}</span>
                    </button>
                  </div>
                </div>
              ) : (
                <div className="story-chapter-prose-body prose-body">
                  {isSelectedStreaming ? (
                    streamProse ? (
                      renderFormattedProse(streamProse)
                    ) : (
                      <div className="story-chapter-prose-empty">
                        Streaming chapter prose…
                      </div>
                    )
                  ) : selectedChapter.novel_prose.trim() ? (
                    renderFormattedProse(selectedChapter.novel_prose)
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
