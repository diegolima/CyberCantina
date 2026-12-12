import React from "react";
import { Activity, BookPlus, GitMerge, Scissors, Sparkles, Trash2 } from "lucide-react";
import type {
  CampaignChapterRecord,
  ChapterLengthPreset,
  ChapterPovMode,
  ModelRoutingConfig,
} from "../../types";
import type { TurnTreeNodeLike } from "../../utils/turnTree";
import {
  buildChapterRouteOptions,
  type ChapterModelDefaults,
} from "./chapterHelpers";

export interface ChapterRegenPanelProps {
  selectedChapter: CampaignChapterRecord;
  routingConfig: ModelRoutingConfig | null;
  chapterModelDefaults?: ChapterModelDefaults | null;
  regenPov: ChapterPovMode;
  regenLength: ChapterLengthPreset;
  regenSteering: string;
  regenKeepTitle: boolean;
  regenRouteOverride: string;
  confirmOverwriteEdits: boolean;
  onChangePov: (pov: ChapterPovMode) => void;
  onChangeLength: (len: ChapterLengthPreset) => void;
  onChangeSteering: (note: string) => void;
  onChangeKeepTitle: (keep: boolean) => void;
  onChangeRouteOverride: (route: string) => void;
  onChangeConfirmOverwrite: (confirm: boolean) => void;
  onCancel: () => void;
  onStartGeneration: () => void;
}

export const ChapterRegenPanel: React.FC<ChapterRegenPanelProps> = ({
  selectedChapter,
  routingConfig,
  chapterModelDefaults = null,
  regenPov,
  regenLength,
  regenSteering,
  regenKeepTitle,
  regenRouteOverride,
  confirmOverwriteEdits,
  onChangePov,
  onChangeLength,
  onChangeSteering,
  onChangeKeepTitle,
  onChangeRouteOverride,
  onChangeConfirmOverwrite,
  onCancel,
  onStartGeneration,
}) => {
  const routeOptions = buildChapterRouteOptions(routingConfig, chapterModelDefaults);
  return (
  <div className="story-chapter-subpanel">
    <div className="chapter-create-options-grid">
      <div className="form-group">
        <label>Narrative POV</label>
        <select
          className="field-select"
          value={regenPov}
          onChange={(e) => onChangePov(e.target.value as ChapterPovMode)}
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
          onChange={(e) => onChangeLength(e.target.value as ChapterLengthPreset)}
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
        onChange={(e) => onChangeSteering(e.target.value)}
        placeholder="Optional tone, focus, or pacing direction..."
      />
    </div>
    {routeOptions.length > 0 && (
      <div className="form-group">
        <label htmlFor="chapter-regen-route">Model Route</label>
        <select
          id="chapter-regen-route"
          className="field-select"
          value={regenRouteOverride}
          onChange={(e) => onChangeRouteOverride(e.target.value)}
        >
          {routeOptions.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
      </div>
    )}
    <label className="provider-inline-check" style={{ fontSize: "0.8rem" }}>
      <input
        type="checkbox"
        checked={regenKeepTitle}
        onChange={(e) => onChangeKeepTitle(e.target.checked)}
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
          onChange={(e) => onChangeConfirmOverwrite(e.target.checked)}
        />
        Overwrite my manual edits to this chapter
      </label>
    )}
    <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
      <button type="button" className="btn" onClick={onCancel}>
        Cancel
      </button>
      <button
        type="button"
        className="btn btn-amber"
        disabled={selectedChapter.user_edited && !confirmOverwriteEdits}
        onClick={onStartGeneration}
      >
        <Sparkles size={13} />
        <span>Start Generation</span>
      </button>
    </div>
  </div>
  );
};

export interface ChapterBoundaryPanelProps {
  selectedChapter: CampaignChapterRecord;
  selectedIdx: number;
  totalChapters: number;
  boundaryEndTurnId: string;
  splitAfterTurnId: string;
  boundaryEligibleTurns: readonly TurnTreeNodeLike[];
  splitEligibleTurns: readonly TurnTreeNodeLike[];
  busyAction: boolean;
  confirmReopen: boolean;
  onChangeBoundaryEndTurnId: (id: string) => void;
  onChangeSplitAfterTurnId: (id: string) => void;
  onApplyBoundary: () => void;
  onSplitChapter: () => void;
  onMergeChapter: (dir: "prev" | "next") => void;
  onRequestReopen: () => void;
}

export const ChapterBoundaryPanel: React.FC<ChapterBoundaryPanelProps> = ({
  selectedChapter,
  selectedIdx,
  totalChapters,
  boundaryEndTurnId,
  splitAfterTurnId,
  boundaryEligibleTurns,
  splitEligibleTurns,
  busyAction,
  confirmReopen,
  onChangeBoundaryEndTurnId,
  onChangeSplitAfterTurnId,
  onApplyBoundary,
  onSplitChapter,
  onMergeChapter,
  onRequestReopen,
}) => (
  <div className="story-chapter-subpanel">
    <div className="story-chapter-boundary-grid">
      <div className="form-group">
        <label>Closing Turn</label>
        <div style={{ display: "flex", gap: 6 }}>
          <select
            className="field-select"
            value={boundaryEndTurnId}
            onChange={(e) => onChangeBoundaryEndTurnId(e.target.value)}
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
            onClick={onApplyBoundary}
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
              onChange={(e) => onChangeSplitAfterTurnId(e.target.value)}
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
              onClick={onSplitChapter}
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
          onClick={() => onMergeChapter("prev")}
        >
          <GitMerge size={12} />
          <span>Merge with Ch. {selectedChapter.chapter_number - 1}</span>
        </button>
      )}
      {selectedIdx >= 0 && selectedIdx < totalChapters - 1 && (
        <button
          type="button"
          className="btn"
          disabled={busyAction}
          onClick={() => onMergeChapter("next")}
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
          onClick={onRequestReopen}
        >
          <Trash2 size={12} />
          <span>{confirmReopen ? "Confirm Reopen?" : "Reopen Chapter"}</span>
        </button>
      )}
    </div>
  </div>
);

export interface StoryChaptersEmptyCardProps {
  openTurnSpan: { startTurnDepth: number; endTurnDepth: number; turnCount: number } | null;
  canCreateNew: boolean;
  isMutatingLocked: boolean;
  isStreaming: boolean;
  episodicChunkCount: number;
  onOpenNewChapterModal?: () => void;
  onOpenEpisodicMemory?: () => void;
}

export const StoryChaptersEmptyCard: React.FC<StoryChaptersEmptyCardProps> = ({
  openTurnSpan,
  canCreateNew,
  isMutatingLocked,
  isStreaming,
  episodicChunkCount,
  onOpenNewChapterModal,
  onOpenEpisodicMemory,
}) => (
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
            disabled={isMutatingLocked || isStreaming}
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
);
