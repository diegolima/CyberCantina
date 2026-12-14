import React from "react";
import {
  ChevronRight,
  Compass,
  Globe,
  Search,
  Settings,
  StickyNote,
  UserCheck,
  Users,
} from "lucide-react";
import type {
  WorkspaceGmMentionCandidate,
  WorkspaceGmMentionCategory,
} from "../../types";
import {
  WORKSPACE_GM_MENTION_CATEGORIES,
  type WorkspaceGmMentionTrigger,
} from "../../utils/workspaceGmHelpers";

export interface WorkspaceGmMentionPopoverProps {
  trigger: WorkspaceGmMentionTrigger;
  items: WorkspaceGmMentionCandidate[];
  loading: boolean;
  selectedIndex: number;
  onHoverIndex: (idx: number) => void;
  onSelectCategory: (category: WorkspaceGmMentionCategory) => void;
  onSelectCandidate: (candidate: WorkspaceGmMentionCandidate) => void;
}

function CategoryIcon({
  category,
  size = 14,
}: {
  category: WorkspaceGmMentionCategory;
  size?: number;
}) {
  switch (category) {
    case "worlds":
      return <Globe size={size} className="gm-mention-icon gm-mention-icon--cyan" />;
    case "characters":
      return <Users size={size} className="gm-mention-icon gm-mention-icon--amber" />;
    case "personas":
      return <UserCheck size={size} className="gm-mention-icon gm-mention-icon--emerald" />;
    case "notes":
      return <StickyNote size={size} className="gm-mention-icon gm-mention-icon--amber" />;
    case "settings":
      return <Settings size={size} className="gm-mention-icon gm-mention-icon--violet" />;
    case "mechanics":
      return <Compass size={size} className="gm-mention-icon gm-mention-icon--cyan" />;
  }
}

export const WorkspaceGmMentionPopover: React.FC<
  WorkspaceGmMentionPopoverProps
> = ({
  trigger,
  items,
  loading,
  selectedIndex,
  onHoverIndex,
  onSelectCategory,
  onSelectCandidate,
}) => {
  const isBrowse = trigger.mode === "browse";
  const categorySpec = trigger.category
    ? WORKSPACE_GM_MENTION_CATEGORIES.find((c) => c.id === trigger.category)
    : undefined;

  return (
    <div
      className="gm-mention-popover wgm-mention-popover"
      role="listbox"
      aria-label={isBrowse ? "Browse workspace categories" : "Workspace mention results"}
    >
      <div className="gm-mention-popover-header">
        <span className="gm-mention-popover-title">
          {isBrowse
            ? "Browse Workspace"
            : categorySpec
              ? `${categorySpec.label}${trigger.query ? ` · "${trigger.query}"` : ""}`
              : `Search · "${trigger.query}"`}
        </span>
        {!isBrowse && (
          <span className="gm-mention-popover-count">
            {loading
              ? "Searching…"
              : `${items.length} result${items.length === 1 ? "" : "s"}`}
          </span>
        )}
      </div>

      {isBrowse ? (
        <div className="gm-mention-list">
          {WORKSPACE_GM_MENTION_CATEGORIES.map((cat, idx) => {
            const active = idx === selectedIndex;
            return (
              <button
                key={cat.id}
                type="button"
                role="option"
                aria-selected={active}
                className={`gm-mention-row ${active ? "gm-mention-row--active" : ""}`}
                onMouseDown={(e) => {
                  e.preventDefault();
                  onSelectCategory(cat.id);
                }}
                onMouseEnter={() => onHoverIndex(idx)}
              >
                <CategoryIcon category={cat.id} />
                <div className="gm-mention-row-body">
                  <span className="gm-mention-row-label">{cat.label}</span>
                  <span className="gm-mention-row-sub">{cat.description}</span>
                </div>
                <ChevronRight size={13} className="gm-mention-row-chevron" />
              </button>
            );
          })}
        </div>
      ) : (
        <div className="gm-mention-list">
          {loading && items.length === 0 ? (
            <div className="gm-mention-empty">
              <Search size={13} />
              <span>Searching workspace…</span>
            </div>
          ) : items.length === 0 ? (
            <div className="gm-mention-empty">
              <span>No matching items found.</span>
            </div>
          ) : (
            items.map((item, idx) => {
              const active = idx === selectedIndex;
              return (
                <button
                  key={`${item.kind}:${item.id}`}
                  type="button"
                  role="option"
                  aria-selected={active}
                  className={`gm-mention-row ${active ? "gm-mention-row--active" : ""}`}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onSelectCandidate(item);
                  }}
                  onMouseEnter={() => onHoverIndex(idx)}
                >
                  <div className="gm-mention-row-body">
                    <span className="gm-mention-row-label">{item.label}</span>
                    {item.subtitle && (
                      <span className="gm-mention-row-sub">{item.subtitle}</span>
                    )}
                  </div>
                  <span className="gm-mention-kind-badge">{item.badge ?? item.kind}</span>
                </button>
              );
            })
          )}
        </div>
      )}
    </div>
  );
};
