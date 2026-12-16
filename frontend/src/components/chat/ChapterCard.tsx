import React from "react";
import {
  AlertTriangle,
  BookOpen,
  ChevronDown,
  ChevronRight,
  Compass,
  Loader2,
  Sparkles,
} from "lucide-react";
import type { CampaignChapterRecord } from "../../types";
import type { PovActorBadgeMeta } from "../../utils/povFeedHelpers";

export interface ChapterCardProps {
  chapter: CampaignChapterRecord;
  isExpanded: boolean;
  isLoading?: boolean;
  loadError?: string | null;
  povBadges?: readonly PovActorBadgeMeta[];
  onToggleExpand: (chapterId: string) => void;
  onRetry?: (chapterId: string) => void;
  onOpenInStory: (chapterId: string) => void;
  onAskNeuromancer?: (chapter: CampaignChapterRecord) => void;
  children?: React.ReactNode;
}

export const ChapterCard: React.FC<ChapterCardProps> = ({
  chapter,
  isExpanded,
  isLoading = false,
  loadError = null,
  povBadges = [],
  onToggleExpand,
  onRetry,
  onOpenInStory,
  onAskNeuromancer,
  children,
}) => {
  const displayTitle = chapter.title.trim() || `Chapter ${chapter.chapter_number}`;
  const summaryText =
    chapter.summary.trim() ||
    (chapter.status === "generating"
      ? "Writing novel prose for this chapter..."
      : chapter.status === "error"
      ? chapter.error_message || "Chapter generation failed — open to retry or write manually."
      : "No summary yet — open in Story to generate or write novel prose.");

  const spanLabel = `Turns #${chapter.start_turn_depth}–#${chapter.end_turn_depth} · ${chapter.turn_count} ${
    chapter.turn_count === 1 ? "turn" : "turns"
  }`;

  return (
    <section
      className={`chapter-card ${isExpanded ? "chapter-card--expanded" : "chapter-card--collapsed"}`}
      data-chapter-id={chapter.id}
      aria-label={`Chapter ${chapter.chapter_number}: ${displayTitle}`}
    >
      <div className="chapter-card-header">
        <div className="chapter-card-main">
          <div className="chapter-card-title-row">
            <span className="chapter-number-badge">
              Chapter {chapter.chapter_number}
            </span>
            <h3 className="chapter-card-title">{displayTitle}</h3>
            <span className="chapter-span-badge">{spanLabel}</span>
            {povBadges.length > 1 && (
              <span className="pov-pill pov-pill--violet" title="Multiple protagonists lead scenes in this chapter">
                Multi-POV ({povBadges.length})
              </span>
            )}
            {povBadges.length > 1 &&
              povBadges.map((b) => (
                <span
                  key={b.actorId}
                  className="pov-pill"
                  style={{ color: b.color, background: b.bgColor, borderColor: b.borderColor }}
                >
                  {b.label}
                </span>
              ))}
            {chapter.status === "generating" && (
              <span className="chapter-status-pill chapter-status-pill--generating">
                <Loader2 size={11} className="spin" />
                Writing…
              </span>
            )}
            {chapter.status === "draft" && (
              <span className="chapter-status-pill chapter-status-pill--draft">
                Draft
              </span>
            )}
            {chapter.status === "error" && (
              <span className="chapter-status-pill chapter-status-pill--error">
                <AlertTriangle size={11} />
                Error
              </span>
            )}
            {chapter.user_edited && chapter.status === "ready" && (
              <span className="chapter-status-pill chapter-status-pill--edited">
                Edited
              </span>
            )}
          </div>
          <p className="chapter-card-summary" title={summaryText}>
            {summaryText}
          </p>
        </div>

        <div className="chapter-card-actions">
          <button
            type="button"
            className="btn chapter-card-btn"
            onClick={() => onToggleExpand(chapter.id)}
            aria-expanded={isExpanded}
            data-chapter-toggle={chapter.id}
            title={
              isExpanded
                ? "Collapse chapter turns"
                : `Expand ${chapter.turn_count} turns in this chapter`
            }
          >
            {isExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            <span>{isExpanded ? "Collapse" : "Expand"}</span>
          </button>
          <button
            type="button"
            className="btn chapter-card-btn chapter-card-btn--story"
            onClick={() => onOpenInStory(chapter.id)}
            data-chapter-open-story={chapter.id}
            title="Open chapter in Story reader"
          >
            <BookOpen size={14} />
            <span>Open Chapter</span>
            {chapter.status === "ready" && (
              <Sparkles size={11} color="var(--accent-amber)" />
            )}
          </button>
          {onAskNeuromancer && (
            <button
              type="button"
              className="btn chapter-card-btn chapter-card-btn--gm"
              onClick={() => onAskNeuromancer(chapter)}
              data-chapter-ask-gm={chapter.id}
              title={`Ask Neuromancer about Chapter ${chapter.chapter_number}`}
            >
              <Compass size={13} color="var(--accent-violet)" />
              <span>Ask Neuromancer</span>
            </button>
          )}
        </div>
      </div>

      {isExpanded && (
        <div className="chapter-card-turns">
          {isLoading ? (
            <div className="chapter-card-loading" role="status">
              <Loader2 size={14} className="spin" />
              <span>Loading chapter turns...</span>
            </div>
          ) : loadError ? (
            <div className="chapter-card-error" role="alert">
              <AlertTriangle size={14} />
              <span>{loadError}</span>
              {onRetry && (
                <button
                  type="button"
                  className="btn chapter-card-retry-btn"
                  onClick={() => onRetry(chapter.id)}
                >
                  Retry
                </button>
              )}
            </div>
          ) : (
            children
          )}
        </div>
      )}
    </section>
  );
};
