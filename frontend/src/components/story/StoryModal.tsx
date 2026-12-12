import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Bookmark,
  BookOpen,
  GitBranch,
  Landmark,
  Navigation,
  ScrollText,
  Search,
  X,
} from "lucide-react";
import type {
  CampaignChapterRecord,
  CampaignMajorEventUpdatePayload,
  CampaignStateBundle,
  MechanicsTopicId,
  ModelRoutingConfig,
  TurnSubtreeDeleteOptions,
} from "../../types";
import {
  getActiveBranchTreeNodes,
  getTurnTreeNodes,
  getTurnWorldTimestamp,
} from "../../utils/turnTree";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import { useModalDialog } from "../../hooks/useModalDialog";
import { BranchGraphCanvas } from "./BranchGraphCanvas";
import { countVisibleTimelines } from "./branchGraphLayout";
import { buildStoryBookmarkItems, filterStoryBookmarkItems } from "./storyBookmarks";
import { buildStoryMajorEvents } from "./storyMajorEvents";
import { StoryMajorEventsTab } from "./StoryMajorEventsTab";
import type { ChapterModelDefaults } from "./chapterHelpers";
import { type PendingChapterStreamRequest, StoryChaptersTab } from "./StoryChaptersTab";

export type StoryModalTab = "chapters" | "major_events" | "timelines" | "bookmarks";

const STORY_TAB_HELP: Record<
  StoryModalTab,
  { topicId: MechanicsTopicId; label: string }
> = {
  chapters: {
    topicId: "timelines-chapters",
    label: "Campaign Chapters & Novelization",
  },
  major_events: {
    topicId: "timelines-major-events",
    label: "Major Events & Copy-on-Write",
  },
  timelines: {
    topicId: "timelines-branching",
    label: "Branching, Swiping & Editing",
  },
  bookmarks: {
    topicId: "timelines-graph-bookmarks",
    label: "Branch Graph & Bookmarks",
  },
};

export interface StoryModalProps {
  isOpen: boolean;
  initialTab?: StoryModalTab;
  onClose: () => void;
  bundle: CampaignStateBundle;
  isMutatingLocked?: boolean;
  /** Optional initial selected node ID for the Branch Graph (helpful in tests). */
  initialSelectedNodeId?: string | null;
  /** Optional initial expanded Major Event key (helpful in tests). */
  initialExpandedMajorEventKey?: string | null;
  onZoomToTurn: (turnId: string) => void;
  onSwitchTimeline: (tipTurnId: string) => Promise<void> | void;
  onBranchFromTurn: (turnId: string) => Promise<void> | void;
  onDeleteTurnSubtree?: (
    turnId: string,
    options?: Omit<TurnSubtreeDeleteOptions, "signal">
  ) => Promise<CampaignStateBundle | undefined | void> | void;
  onUpdateMajorEvent?: (
    turnId: string,
    payload: CampaignMajorEventUpdatePayload
  ) => Promise<void> | void;
  onDeleteMajorEvent?: (turnId: string) => Promise<void> | void;
  onOpenMajorEventInCodex?: (target: {
    scope: "world" | "location";
    loreNodeId: string | null;
    locationId: string | null;
  }) => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  onOpenEpisodicMemory?: () => void;
  onAskNeuromancerChapter?: (chapter: CampaignChapterRecord) => void;
  onDirtyChapterChange?: (chapterId: string | null) => void;
  initialChapterId?: string | null;
  pendingChapterStream?: PendingChapterStreamRequest | null;
  onClearPendingChapterStream?: () => void;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
  onOpenNewChapterModal?: () => void;
  routingConfig?: ModelRoutingConfig | null;
  chapterModelDefaults?: ChapterModelDefaults | null;
}

export const StoryModal: React.FC<StoryModalProps> = ({
  isOpen,
  initialTab = "chapters",
  onClose,
  bundle,
  isMutatingLocked = false,
  initialSelectedNodeId,
  initialExpandedMajorEventKey = null,
  onZoomToTurn,
  onSwitchTimeline,
  onBranchFromTurn,
  onDeleteTurnSubtree,
  onUpdateMajorEvent,
  onDeleteMajorEvent,
  onOpenMajorEventInCodex,
  onOpenMechanicsHelp,
  onOpenEpisodicMemory,
  onAskNeuromancerChapter,
  onDirtyChapterChange,
  initialChapterId = null,
  pendingChapterStream = null,
  onClearPendingChapterStream,
  onCampaignBundleChange,
  onOpenNewChapterModal,
  routingConfig = null,
  chapterModelDefaults = null,
}) => {
  const [activeTab, setActiveTab] = useState<StoryModalTab>(initialTab);
  const [selectedChapterId, setSelectedChapterId] = useState<string | null>(
    initialChapterId
  );
  const [bookmarkQuery, setBookmarkQuery] = useState("");
  const [focusedTimelineTurnId, setFocusedTimelineTurnId] = useState<string | null>(
    null
  );
  const [expandedMajorEventKey, setExpandedMajorEventKey] = useState<string | null>(
    initialExpandedMajorEventKey
  );
  const [isBranchDeleteModalOpen, setIsBranchDeleteModalOpen] = useState(false);

  const unlockLore = Boolean(bundle.campaign.world_settings?.unlock_lore);

  useEffect(() => {
    if (isOpen) {
      setActiveTab(initialTab);
      setSelectedChapterId(initialChapterId);
      setFocusedTimelineTurnId(null);
      setBookmarkQuery("");
      setExpandedMajorEventKey(initialExpandedMajorEventKey);
    } else {
      setIsBranchDeleteModalOpen(false);
    }
  }, [isOpen, initialTab, initialChapterId, initialExpandedMajorEventKey]);

  useEffect(() => {
    if (activeTab !== "timelines") {
      setIsBranchDeleteModalOpen(false);
    }
    if (!isOpen || activeTab !== "chapters") {
      onDirtyChapterChange?.(null);
    }
  }, [isOpen, activeTab, onDirtyChapterChange]);

  const dialogRef = useRef<HTMLDivElement | null>(null);
  const chapterLeaveGuardRef = useRef<((onProceed: () => void) => boolean) | null>(
    null
  );
  const runIfChapterClean = (action: () => void) => {
    if (activeTab === "chapters" && chapterLeaveGuardRef.current?.(action)) {
      return;
    }
    action();
  };
  const handleRequestClose = () => runIfChapterClean(onClose);

  useModalDialog({
    isOpen,
    onClose: handleRequestClose,
    disableEscape: isBranchDeleteModalOpen,
    dialogRef,
  });

  const treeNodes = useMemo(() => getTurnTreeNodes(bundle), [bundle]);
  const activeBranchTreeNodes = useMemo(
    () => getActiveBranchTreeNodes(bundle),
    [bundle]
  );

  const timelineCount = useMemo(
    () =>
      countVisibleTimelines(
        treeNodes,
        activeBranchTreeNodes,
        bundle.campaign.active_leaf_turn_id
      ),
    [treeNodes, activeBranchTreeNodes, bundle.campaign.active_leaf_turn_id]
  );

  const locationNamesById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const loc of bundle.visible_locations ?? []) {
      map[loc.id] = loc.name;
    }
    if (bundle.active_location?.id && bundle.active_location?.name) {
      map[bundle.active_location.id] = bundle.active_location.name;
    }
    return map;
  }, [bundle.visible_locations, bundle.active_location]);

  const bookmarkItems = useMemo(
    () =>
      buildStoryBookmarkItems(
        treeNodes,
        activeBranchTreeNodes,
        locationNamesById
      ),
    [treeNodes, activeBranchTreeNodes, locationNamesById]
  );

  const filteredBookmarks = useMemo(
    () => filterStoryBookmarkItems(bookmarkItems, bookmarkQuery),
    [bookmarkItems, bookmarkQuery]
  );

  const majorEvents = useMemo(() => buildStoryMajorEvents(bundle), [bundle]);

  if (!isOpen) return null;

  return (
    <div
      className="modal-backdrop"
      onClick={handleRequestClose}
      style={{ zIndex: 75 }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="Campaign Story and Timelines"
        tabIndex={-1}
        className="modal-panel story-modal-panel"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="story-modal-header">
          <div className="story-modal-title-group">
            <ScrollText size={18} color="var(--accent-amber)" />
            <div>
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <h2 className="story-modal-title">Story</h2>
                <MechanicsHelpButton
                  topicId={STORY_TAB_HELP[activeTab].topicId}
                  label={STORY_TAB_HELP[activeTab].label}
                  onOpenHelp={
                    onOpenMechanicsHelp
                      ? (topicId) =>
                          runIfChapterClean(() => onOpenMechanicsHelp(topicId))
                      : undefined
                  }
                />
              </div>
              <div className="story-modal-subtitle">{bundle.campaign.name}</div>
            </div>
          </div>

          <div className="story-modal-tabs" role="tablist" aria-label="Story categories">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "chapters"}
              className={`story-modal-tab ${activeTab === "chapters" ? "active" : ""}`}
              onClick={() => setActiveTab("chapters")}
            >
              <BookOpen size={14} />
              <span>Chapters</span>
              {(bundle.chapters?.length ?? 0) > 0 && (
                <span className="story-modal-tab-count">
                  {bundle.chapters?.length}
                </span>
              )}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "major_events"}
              className={`story-modal-tab ${
                activeTab === "major_events" ? "active" : ""
              }`}
              onClick={() =>
                runIfChapterClean(() => setActiveTab("major_events"))
              }
            >
              <Landmark size={14} />
              <span>Major Events</span>
              {majorEvents.length > 0 && (
                <span className="story-modal-tab-count">{majorEvents.length}</span>
              )}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "timelines"}
              className={`story-modal-tab ${activeTab === "timelines" ? "active" : ""}`}
              onClick={() =>
                runIfChapterClean(() => {
                  setFocusedTimelineTurnId(null);
                  setActiveTab("timelines");
                })
              }
            >
              <GitBranch size={14} />
              <span>Timelines</span>
              {timelineCount > 0 && (
                <span className="story-modal-tab-count">{timelineCount}</span>
              )}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "bookmarks"}
              className={`story-modal-tab story-modal-tab--bookmarks ${
                activeTab === "bookmarks" ? "active" : ""
              }`}
              onClick={() => runIfChapterClean(() => setActiveTab("bookmarks"))}
            >
              <Bookmark size={14} />
              <span>Bookmarks</span>
              {bookmarkItems.length > 0 && (
                <span className="story-modal-tab-count">{bookmarkItems.length}</span>
              )}
            </button>
          </div>

          <button
            type="button"
            className="btn btn-ghost"
            onClick={handleRequestClose}
            aria-label="Close Story modal"
            title="Close"
            style={{ padding: "6px" }}
          >
            <X size={16} />
          </button>
        </div>

        <div className="story-modal-body">
          {activeTab === "chapters" ? (
            <StoryChaptersTab
              bundle={bundle}
              isMutatingLocked={isMutatingLocked}
              selectedChapterId={selectedChapterId}
              onSelectChapterId={setSelectedChapterId}
              onCampaignBundleChange={onCampaignBundleChange}
              onOpenNewChapterModal={onOpenNewChapterModal}
              onOpenEpisodicMemory={onOpenEpisodicMemory}
              onAskNeuromancerChapter={onAskNeuromancerChapter}
              onDirtyChapterChange={onDirtyChapterChange}
              pendingStreamRequest={pendingChapterStream}
              onClearPendingStreamRequest={onClearPendingChapterStream}
              routingConfig={routingConfig}
              chapterModelDefaults={chapterModelDefaults}
              leaveGuardRef={chapterLeaveGuardRef}
            />
          ) : activeTab === "major_events" ? (
            <StoryMajorEventsTab
              majorEvents={majorEvents}
              unlockLore={unlockLore}
              isMutatingLocked={isMutatingLocked}
              expandedMajorEventKey={expandedMajorEventKey}
              onToggleExpand={(key) =>
                setExpandedMajorEventKey((prev) => (prev === key ? null : key))
              }
              onZoomToTurn={onZoomToTurn}
              onUpdateMajorEvent={onUpdateMajorEvent}
              onDeleteMajorEvent={onDeleteMajorEvent}
              onOpenInCodex={onOpenMajorEventInCodex}
            />
          ) : activeTab === "bookmarks" ? (
            <div
              className="story-bookmarks-panel"
              role="tabpanel"
              aria-label="Bookmarked Turns"
            >
              <div className="ui-search-bar ui-search-bar--purple">
                <Search size={14} color="var(--accent-purple, #c084fc)" />
                <input
                  type="text"
                  className="ui-search-bar-input"
                  value={bookmarkQuery}
                  onChange={(e) => setBookmarkQuery(e.target.value)}
                  placeholder="Filter bookmarks by note keywords..."
                  aria-label="Filter bookmarks by note keywords"
                />
                {bookmarkQuery && (
                  <button
                    type="button"
                    className="btn btn-ghost"
                    style={{ padding: "2px 6px" }}
                    onClick={() => setBookmarkQuery("")}
                    aria-label="Clear bookmark search"
                    title="Clear search"
                  >
                    <X size={13} />
                  </button>
                )}
              </div>

              {bookmarkItems.length === 0 ? (
                <div className="inspector-empty ui-empty-state ui-empty-state--dashed-dark">
                  No bookmarked turns yet. Click the bookmark icon on the top-left corner
                  of any turn card after Turn #0 to save key moments and add personal notes.
                </div>
              ) : filteredBookmarks.length === 0 ? (
                <div className="inspector-empty ui-empty-state ui-empty-state--dashed-dark">
                  No bookmarked notes match &ldquo;{bookmarkQuery.trim()}&rdquo;.
                </div>
              ) : (
                <div className="story-bookmarks-list">
                  {filteredBookmarks.map((item) => (
                    <button
                      key={item.turn.id}
                      type="button"
                      className={`story-bookmark-card ${
                        item.isOnActiveTimeline
                          ? "story-bookmark-card--active"
                          : "story-bookmark-card--alt"
                      }`}
                      data-bookmark-item-id={item.turn.id}
                      onClick={() => {
                        if (item.isOnActiveTimeline) {
                          onZoomToTurn(item.turn.id);
                        } else {
                          setFocusedTimelineTurnId(item.turn.id);
                          setActiveTab("timelines");
                        }
                      }}
                    >
                      <div className="story-bookmark-card-head">
                        <div className="story-bookmark-card-title-group">
                          <Bookmark
                            size={13}
                            color="var(--accent-purple, #c084fc)"
                            fill="currentColor"
                          />
                          <strong>Turn #{item.turn.depth_index}</strong>
                          {item.swipeIndex !== null && (
                            <span className="story-bookmark-swipe-pill">
                              v{item.swipeIndex}
                            </span>
                          )}
                          <span
                            className={`branch-graph-status-pill ${
                              item.isOnActiveTimeline
                                ? "status-active"
                                : "status-tip"
                            }`}
                          >
                            {item.isOnActiveTimeline
                              ? "Active Timeline"
                              : item.swipeIndex !== null
                              ? "Alternate Swipe"
                              : "Alternate Branch"}
                          </span>
                        </div>
                        <span className="story-bookmark-card-action-hint">
                          {item.isOnActiveTimeline ? (
                            <>
                              <Navigation size={11} />
                              <span>Jump to moment</span>
                            </>
                          ) : (
                            <>
                              <GitBranch size={11} />
                              <span>Focus in Timelines</span>
                            </>
                          )}
                        </span>
                      </div>

                      <div className="story-bookmark-card-meta">
                        <span>{item.locationName}</span>
                        <span>• {getTurnWorldTimestamp(item.turn)}</span>
                      </div>

                      {item.notableSummary && (
                        <div className="story-bookmark-notable-line">
                          ★ {item.notableSummary}
                        </div>
                      )}

                      {item.noteText && (
                        <div className="story-bookmark-note-pill">
                          <Bookmark size={12} fill="currentColor" style={{ flexShrink: 0 }} />
                          <span>{item.noteText}</span>
                        </div>
                      )}

                      <div className="story-bookmark-preview">
                        {item.fallbackPreview}
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="story-timelines-panel" role="tabpanel" aria-label="Branch Graph">
              <BranchGraphCanvas
                bundle={bundle}
                isMutatingLocked={isMutatingLocked}
                initialSelectedNodeId={focusedTimelineTurnId ?? initialSelectedNodeId}
                focusSelectedOnMount={Boolean(focusedTimelineTurnId)}
                onZoomToTurn={onZoomToTurn}
                onSwitchTimeline={onSwitchTimeline}
                onBranchFromTurn={onBranchFromTurn}
                onDeleteTurnSubtree={onDeleteTurnSubtree}
                onDeleteModalOpenChange={setIsBranchDeleteModalOpen}
              />
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
