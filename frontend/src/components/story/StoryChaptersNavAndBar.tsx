import React, { useEffect, useRef } from "react";
import { BookPlus, Compass, Download } from "lucide-react";
import type { CampaignChapterRecord } from "../../types";
import type { OpenChapterTurnSpan } from "./chapterHelpers";

export interface StoryChaptersSidebarProps {
  chapters: readonly CampaignChapterRecord[];
  selectedChapterId: string | null;
  streamingChapterId: string | null;
  openTurnSpan: OpenChapterTurnSpan | null;
  isMutatingLocked: boolean;
  onSelectChapterId: (chapterId: string) => void;
  onOpenNewChapterModal?: () => void;
}

export const StoryChaptersSidebar: React.FC<StoryChaptersSidebarProps> = ({
  chapters,
  selectedChapterId,
  streamingChapterId,
  openTurnSpan,
  isMutatingLocked,
  onSelectChapterId,
  onOpenNewChapterModal,
}) => {
  const activeChipRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    const el = activeChipRef.current;
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({
        inline: "center",
        block: "nearest",
        behavior: "smooth",
      });
    }
  }, [selectedChapterId]);

  return (
    <aside className="story-chapters-sidebar" aria-label="Chapter list">
      {chapters.map((ch) => {
        const active = selectedChapterId === ch.id;
        const isStreamingThis = streamingChapterId === ch.id;
        const hasStatus = isStreamingThis || ch.status !== "ready";
        const statusVariant =
          isStreamingThis || ch.status === "generating"
            ? "generating"
            : ch.status === "error"
            ? "error"
            : "draft";
        const statusLabel =
          statusVariant === "generating"
            ? "Writing…"
            : statusVariant === "error"
            ? "Error"
            : "Draft";

        return (
          <button
            key={ch.id}
            ref={active ? activeChipRef : undefined}
            type="button"
            className={`story-chapter-nav-item ${active ? "active" : ""}`}
            onClick={() => onSelectChapterId(ch.id)}
          >
            <div className="story-chapter-nav-top">
              <span className="story-chapter-nav-num">
                Ch. {ch.chapter_number}
              </span>
              {hasStatus && (
                <span
                  className={`story-chapter-nav-dot story-chapter-nav-dot--${statusVariant}`}
                  title={statusLabel}
                  aria-hidden="true"
                />
              )}
              <span className="story-chapter-nav-span">
                #{ch.start_turn_depth}–#{ch.end_turn_depth}
              </span>
            </div>
            <div className="story-chapter-nav-title">
              {ch.title.trim() || `Untitled Chapter ${ch.chapter_number}`}
            </div>
            {hasStatus && (
              <div className="story-chapter-nav-status">{statusLabel}</div>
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
  );
};

export interface StoryChaptersMobileBarProps {
  selectedChapter: CampaignChapterRecord | null;
  canCreateNew: boolean;
  isMutatingLocked: boolean;
  busyAction: boolean;
  isExportingMarkdown: boolean;
  isStreaming: boolean;
  onAskNeuromancerChapter?: (chapter: CampaignChapterRecord) => void;
  onOpenNewChapterModal?: () => void;
  onExportMarkdown: () => void;
}

export const StoryChaptersMobileBar: React.FC<StoryChaptersMobileBarProps> = ({
  selectedChapter,
  canCreateNew,
  isMutatingLocked,
  busyAction,
  isExportingMarkdown,
  isStreaming,
  onAskNeuromancerChapter,
  onOpenNewChapterModal,
  onExportMarkdown,
}) => {
  return (
    <div
      className="story-chapters-mobile-bar"
      role="toolbar"
      aria-label="Chapter actions"
    >
      {onAskNeuromancerChapter && selectedChapter && (
        <button
          type="button"
          className="btn story-chapters-mobile-bar-btn"
          onClick={() => onAskNeuromancerChapter(selectedChapter)}
          disabled={busyAction || isStreaming}
          title={`Ask Neuromancer about Chapter ${selectedChapter.chapter_number}`}
        >
          <Compass size={13} color="var(--accent-violet)" />
          <span>Ask Neuromancer</span>
        </button>
      )}
      {onOpenNewChapterModal && (
        <button
          type="button"
          className="btn btn-amber story-chapters-mobile-bar-btn"
          onClick={onOpenNewChapterModal}
          disabled={!canCreateNew || isMutatingLocked || isStreaming}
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
      <button
        type="button"
        className="btn story-chapters-mobile-bar-btn"
        onClick={onExportMarkdown}
        disabled={isExportingMarkdown || isStreaming}
        title="Download all active-branch chapters as a single Markdown file"
      >
        <Download size={13} />
        <span>Export</span>
      </button>
    </div>
  );
};
