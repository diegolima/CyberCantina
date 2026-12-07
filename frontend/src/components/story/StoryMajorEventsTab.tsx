import React, { useState } from "react";
import {
  BookOpen,
  ChevronDown,
  ChevronRight,
  Globe,
  MapPin,
  Navigation,
  Pencil,
  Trash2,
} from "lucide-react";
import type { CampaignMajorEventUpdatePayload } from "../../types";
import { TagChipsInput, normalizeTagList } from "../TagChipsInput";
import {
  groupStoryMajorEvents,
  type StoryMajorEventItem,
} from "./storyMajorEvents";

export interface StoryMajorEventsTabProps {
  majorEvents: readonly StoryMajorEventItem[];
  unlockLore: boolean;
  isMutatingLocked: boolean;
  expandedMajorEventKey: string | null;
  onToggleExpand: (key: string) => void;
  onZoomToTurn: (turnId: string) => void;
  onUpdateMajorEvent?: (
    turnId: string,
    payload: CampaignMajorEventUpdatePayload
  ) => Promise<void> | void;
  onDeleteMajorEvent?: (turnId: string) => Promise<void> | void;
  onOpenInCodex?: (target: {
    scope: "world" | "location";
    loreNodeId: string | null;
    locationId: string | null;
  }) => void;
}

export const StoryMajorEventsTab: React.FC<StoryMajorEventsTabProps> = ({
  majorEvents,
  unlockLore,
  isMutatingLocked,
  expandedMajorEventKey,
  onToggleExpand,
  onZoomToTurn,
  onUpdateMajorEvent,
  onDeleteMajorEvent,
  onOpenInCodex,
}) => {
  const [editingEventKey, setEditingEventKey] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editTimestamp, setEditTimestamp] = useState("");
  const [editSummary, setEditSummary] = useState("");
  const [editKeywords, setEditKeywords] = useState<string[]>([]);
  const [editPendingKwDraft, setEditPendingKwDraft] = useState("");
  const [editLocDescription, setEditLocDescription] = useState("");
  const [editLocTags, setEditLocTags] = useState<string[]>([]);
  const [editPendingLocTagDraft, setEditPendingLocTagDraft] = useState("");
  const [majorEventError, setMajorEventError] = useState<string | null>(null);
  const [busyMajorEventKey, setBusyMajorEventKey] = useState<string | null>(null);

  const grouped = groupStoryMajorEvents(majorEvents);
  const showGroupHeaders =
    grouped.priorHistory.length > 0 && grouped.thisCampaign.length > 0;

  const startEditingMajorEvent = (item: StoryMajorEventItem) => {
    if (expandedMajorEventKey !== item.key) {
      onToggleExpand(item.key);
    }
    setEditingEventKey(item.key);
    setEditTitle(item.title);
    setEditTimestamp(item.eventTimestamp ?? item.dateLabel ?? "");
    setEditSummary(item.summary);
    setEditKeywords([...item.keywords]);
    setEditPendingKwDraft("");
    setEditLocDescription(item.updatedDescription ?? "");
    setEditLocTags([...item.currentLocationTags]);
    setEditPendingLocTagDraft("");
    setMajorEventError(null);
  };

  const handleSaveMajorEvent = async (item: StoryMajorEventItem) => {
    if (!onUpdateMajorEvent || !item.turnId || busyMajorEventKey) return;
    const cleanTitle = editTitle.trim();
    const cleanSummary = editSummary.trim();
    const pendingKws = editPendingKwDraft
      .split(/[,;\n]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const mergedKws = normalizeTagList(editKeywords, pendingKws);
    if (!cleanTitle) {
      setMajorEventError("Event title is required.");
      return;
    }
    if (!cleanSummary) {
      setMajorEventError("Event details are required.");
      return;
    }
    const payload: CampaignMajorEventUpdatePayload = {
      title: cleanTitle,
      summary: cleanSummary,
      keywords: mergedKws,
      event_timestamp: editTimestamp.trim() ? editTimestamp.trim().slice(0, 64) : null,
    };
    if (item.scope === "location") {
      const pendingLocTags = editPendingLocTagDraft
        .split(/[,;\n]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      payload.updated_description = editLocDescription.trim() || null;
      payload.environmental_tags = normalizeTagList(editLocTags, pendingLocTags);
    }
    setBusyMajorEventKey(item.key);
    setMajorEventError(null);
    try {
      await onUpdateMajorEvent(item.turnId, payload);
      setEditingEventKey(null);
    } catch (err) {
      setMajorEventError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyMajorEventKey(null);
    }
  };

  const handleDeleteMajorEvent = async (item: StoryMajorEventItem) => {
    if (!onDeleteMajorEvent || !item.turnId || busyMajorEventKey) return;
    setBusyMajorEventKey(item.key);
    setMajorEventError(null);
    try {
      await onDeleteMajorEvent(item.turnId);
      if (editingEventKey === item.key) setEditingEventKey(null);
      if (expandedMajorEventKey === item.key) onToggleExpand(item.key);
    } catch (err) {
      setMajorEventError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyMajorEventKey(null);
    }
  };

  const canOpenCodex = (item: StoryMajorEventItem): boolean =>
    Boolean(
      onOpenInCodex &&
        (item.loreNodeId || (item.scope === "location" && item.locationId))
    );

  const renderCard = (item: StoryMajorEventItem) => {
    const isExpanded = expandedMajorEventKey === item.key;
    const isEditing = editingEventKey === item.key;
    const isBusy = busyMajorEventKey === item.key;
    const codexTarget = {
      scope: item.scope,
      loreNodeId: item.loreNodeId,
      locationId: item.locationId,
    };

    return (
      <div
        key={item.key}
        className={`story-major-event-card ${isExpanded ? "is-expanded" : ""}`}
        data-major-event-turn-id={item.turnId}
      >
        <div className="story-major-event-header-row">
          <button
            type="button"
            className="story-major-event-header"
            aria-expanded={isExpanded}
            onClick={() => {
              if (isEditing) return;
              onToggleExpand(item.key);
            }}
          >
            <span className="story-major-event-title-wrap">
              {isExpanded ? (
                <ChevronDown size={14} color="var(--accent-amber)" />
              ) : (
                <ChevronRight size={14} color="var(--text-muted)" />
              )}
              <span className="story-major-event-title">{item.title}</span>
            </span>
            <span className="story-major-event-badges">
              {item.dateLabel && (
                <span
                  className="badge codex-badge--muted"
                  title={item.eventTimestamp ?? item.dateLabel}
                >
                  {item.dateLabel}
                </span>
              )}
              <span
                className={`badge ${
                  item.scope === "world" ? "codex-badge--amber" : "codex-badge--location"
                }`}
              >
                {item.scope === "world" ? (
                  <>
                    <Globe size={10} /> World
                  </>
                ) : (
                  <>
                    <MapPin size={10} /> {item.locationName || "Location"}
                  </>
                )}
              </span>
              {item.isPriorHistory || !item.turnId ? (
                <span className="badge codex-badge--muted">Prior History</span>
              ) : (
                item.turnDepthIndex > 0 && (
                  <span className="badge codex-badge--muted">
                    Turn #{item.turnDepthIndex}
                  </span>
                )
              )}
            </span>
          </button>
          {canOpenCodex(item) && (
            <button
              type="button"
              className="story-major-event-codex-icon-btn"
              aria-label={`Open ${item.title} in Codex`}
              title="Open in Codex"
              onClick={() => onOpenInCodex?.(codexTarget)}
            >
              <BookOpen size={13} />
            </button>
          )}
        </div>

        {isExpanded && (
          <div className="story-major-event-body">
            {isEditing ? (
              <div className="story-major-event-edit-form">
                <input
                  className="field-input"
                  value={editTitle}
                  disabled={isBusy || isMutatingLocked}
                  placeholder="Evocative headline..."
                  onChange={(e) => setEditTitle(e.target.value)}
                />
                <input
                  className="field-input"
                  maxLength={64}
                  value={editTimestamp}
                  disabled={isBusy || isMutatingLocked}
                  placeholder="Event date / timestamp (optional)"
                  onChange={(e) => setEditTimestamp(e.target.value)}
                />
                <textarea
                  className="field-textarea"
                  rows={3}
                  value={editSummary}
                  disabled={isBusy || isMutatingLocked}
                  placeholder="Major event summary..."
                  onChange={(e) => setEditSummary(e.target.value)}
                />
                <TagChipsInput
                  value={editKeywords}
                  onChange={setEditKeywords}
                  onDraftChange={setEditPendingKwDraft}
                  disabled={isBusy || isMutatingLocked}
                  placeholder="Add keywords..."
                  accentVariant="amber"
                />
                {item.scope === "location" && (
                  <>
                    <label className="story-major-event-field-label">
                      Updated Location Description
                    </label>
                    <textarea
                      className="field-textarea"
                      rows={3}
                      value={editLocDescription}
                      disabled={isBusy || isMutatingLocked}
                      placeholder="Revised location description..."
                      onChange={(e) => setEditLocDescription(e.target.value)}
                    />
                    <label className="story-major-event-field-label">
                      Location Environmental Tags
                    </label>
                    <TagChipsInput
                      value={editLocTags}
                      onChange={setEditLocTags}
                      onDraftChange={setEditPendingLocTagDraft}
                      disabled={isBusy || isMutatingLocked}
                      placeholder="Environmental tags..."
                      accentVariant="cyan"
                    />
                  </>
                )}
                <div className="story-major-event-actions">
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={isBusy}
                    onClick={() => {
                      setEditingEventKey(null);
                      setMajorEventError(null);
                    }}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="btn btn-amber btn-sm"
                    disabled={isBusy || isMutatingLocked}
                    onClick={() => handleSaveMajorEvent(item)}
                  >
                    {isBusy ? "Saving..." : "Save Changes"}
                  </button>
                </div>
              </div>
            ) : (
              <>
                <p className="story-major-event-summary">{item.summary}</p>
                {item.scope === "world" && item.locationName && (
                  <div className="story-major-event-location-ref">
                    <MapPin size={11} /> Occurred at: <strong>{item.locationName}</strong>
                  </div>
                )}
                {item.scope === "location" && item.updatedDescription && (
                  <div className="story-major-event-loc-change">
                    <div className="story-major-event-loc-change-label">
                      Updated Location Description ({item.locationName || "Location"})
                    </div>
                    <p>{item.updatedDescription}</p>
                    {(item.tagsAdded.length > 0 || item.tagsRemoved.length > 0) && (
                      <div className="codex-chip-list">
                        {item.tagsAdded.map((t) => (
                          <span key={`add-${t}`} className="badge codex-badge--emerald">
                            +{t}
                          </span>
                        ))}
                        {item.tagsRemoved.map((t) => (
                          <span key={`rem-${t}`} className="badge codex-badge--muted">
                            -{t}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}
                {item.keywords.length > 0 && (
                  <div className="codex-chip-list">
                    {item.keywords.map((kw) => (
                      <span key={kw} className="badge codex-tag-chip">
                        {kw}
                      </span>
                    ))}
                  </div>
                )}
                <div className="story-major-event-actions">
                  {canOpenCodex(item) && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => onOpenInCodex?.(codexTarget)}
                    >
                      <BookOpen size={11} />{" "}
                      {unlockLore && (item.isPriorHistory || !item.turnId)
                        ? "Edit / Remove in Codex"
                        : "Open in Codex"}
                    </button>
                  )}
                  {item.turnId && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => onZoomToTurn(item.turnId)}
                    >
                      <Navigation size={11} /> Jump to Turn #{item.turnDepthIndex}
                    </button>
                  )}
                  {unlockLore && !isMutatingLocked && item.turnId && (
                    <div style={{ display: "inline-flex", gap: 6, marginLeft: "auto" }}>
                      {onUpdateMajorEvent && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={isBusy}
                          onClick={() => startEditingMajorEvent(item)}
                        >
                          <Pencil size={11} /> Edit
                        </button>
                      )}
                      {onDeleteMajorEvent && (
                        <button
                          type="button"
                          className="btn btn-sm story-major-event-delete-btn"
                          disabled={isBusy}
                          onClick={() => handleDeleteMajorEvent(item)}
                        >
                          <Trash2 size={11} />{" "}
                          {item.scope === "location" ? "Delete & Revert" : "Delete"}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="story-major-events-panel" role="tabpanel" aria-label="Major Events">
      <div className="story-summary-scope-note">
        Showing major world and location events for the{" "}
        <strong>currently active timeline branch</strong> in chronological order.
        {unlockLore && (
          <span className="story-gm-inline-badge">GM Mode Active — Edit/Remove enabled</span>
        )}
      </div>

      {majorEventError && (
        <div className="story-major-event-error">{majorEventError}</div>
      )}

      {majorEvents.length === 0 ? (
        <div className="inspector-empty ui-empty-state ui-empty-state--dashed-dark">
          No major world-changing or location-changing events have been recorded on this timeline yet.
        </div>
      ) : (
        <div className="story-major-events-list">
          {showGroupHeaders && (
            <div className="story-major-events-group-header">Prior World History</div>
          )}
          {grouped.priorHistory.map(renderCard)}
          {showGroupHeaders && (
            <div className="story-major-events-group-header">This Campaign</div>
          )}
          {grouped.thisCampaign.map(renderCard)}
        </div>
      )}
    </div>
  );
};
