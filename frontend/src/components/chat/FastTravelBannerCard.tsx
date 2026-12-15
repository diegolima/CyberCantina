import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Footprints,
  KeyRound,
  Undo2,
  Users,
} from "lucide-react";
import type { FastTravelSummary, TurnNodeRecord } from "../../types";

export interface FastTravelBannerCardProps {
  turns: readonly TurnNodeRecord[];
  lastTurnId?: string;
  highlightedTurnId?: string | null;
  hasDeleteLastHandler?: boolean;
  isBusy?: boolean;
  isDeletingTurn?: boolean;
  lastHopHasDescendants?: boolean;
  lastHopChapterLocked?: boolean;
  onDeleteLast?: () => void;
}

function formatAccessPill(ft: FastTravelSummary): string | null {
  if (ft.access_status === "accessible_item") {
    return ft.via_item_name ? `via ${ft.via_item_name}` : "Key used";
  }
  if (ft.access_status === "accessible_clearance") return "Clearance";
  if (ft.access_status === "accessible_escort") {
    return ft.via_item_name ? `Escort (${ft.via_item_name})` : "Escort";
  }
  if (ft.access_status === "branch_unlocked") return "Unlocked";
  return null;
}

export const FastTravelBannerCard: React.FC<FastTravelBannerCardProps> = ({
  turns,
  lastTurnId,
  highlightedTurnId = null,
  hasDeleteLastHandler = false,
  isBusy = false,
  isDeletingTurn = false,
  lastHopHasDescendants = false,
  lastHopChapterLocked = false,
  onDeleteLast,
}) => {
  const isMultiHop = turns.length > 1;
  const hasHighlightedHop = Boolean(
    highlightedTurnId && turns.some((t) => t.id === highlightedTurnId)
  );
  const [expanded, setExpanded] = useState<boolean>(hasHighlightedHop);

  useEffect(() => {
    if (hasHighlightedHop) {
      setExpanded(true);
    }
  }, [hasHighlightedHop]);

  if (turns.length === 0) return null;

  const lastHop = turns[turns.length - 1];
  const lastSummary = lastHop.post_turn?.fast_travel ?? null;
  const firstSummary = turns[0].post_turn?.fast_travel ?? null;

  const routeNames: string[] = [];
  if (firstSummary?.from_location_name) {
    routeNames.push(firstSummary.from_location_name);
  }
  for (const t of turns) {
    const destName = t.post_turn?.fast_travel?.to_location_name;
    if (destName) routeNames.push(destName);
  }
  const routeText =
    routeNames.length > 0
      ? routeNames.join(" → ")
      : lastHop.user_message || "Fast Move";

  const totalMinutes = turns.reduce(
    (sum, t) =>
      sum + Math.max(1, t.post_turn?.fast_travel?.elapsed_minutes ?? t.post_turn?.elapsed_minutes ?? 1),
    0
  );
  const endTimestamp =
    lastSummary?.new_world_timestamp || lastHop.world_snapshot.world_timestamp;

  const accessLabels = Array.from(
    new Set(
      turns
        .map((t) => (t.post_turn?.fast_travel ? formatAccessPill(t.post_turn.fast_travel) : null))
        .filter((v): v is string => Boolean(v))
    )
  );
  const companionNames = lastSummary?.companion_names ?? [];
  const missedNotes = Array.from(
    new Set(
      turns.flatMap((t) => t.post_turn?.fast_travel?.missed_appointment_notes ?? [])
    )
  );

  const isTrailingLeaf = lastHop.depth_index > 0 && lastHop.id === lastTurnId;
  const showUndo = Boolean(isTrailingLeaf && hasDeleteLastHandler && onDeleteLast);
  const undoDisabled =
    isBusy || isDeletingTurn || lastHopHasDescendants || lastHopChapterLocked;
  const undoDisabledTitle = lastHopHasDescendants
    ? "Cannot undo a fast move that has descendant branches"
    : lastHopChapterLocked
    ? "Protected inside a closed chapter"
    : undefined;

  return (
    <div
      data-turn-id={!expanded || !isMultiHop ? lastHop.id : undefined}
      className={`turn-card fast-travel-banner ${
        hasHighlightedHop ? "turn-card--highlighted" : ""
      }`}
    >
      <div className="fast-travel-banner-row">
        {isMultiHop ? (
          <button
            type="button"
            className="fast-travel-banner-toggle"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
          >
            {expanded ? (
              <ChevronDown size={13} className="fast-travel-chevron" />
            ) : (
              <ChevronRight size={13} className="fast-travel-chevron" />
            )}
            <Footprints size={13} className="fast-travel-icon" />
            <span className="fast-travel-route" title={routeText}>
              Moved: {routeText}
            </span>
            <span className="fast-travel-duration">
              · {totalMinutes} min ({turns.length} hops)
            </span>
          </button>
        ) : (
          <div className="fast-travel-banner-title">
            <Footprints size={13} className="fast-travel-icon" />
            <span className="fast-travel-route" title={routeText}>
              Moved: {routeText}
            </span>
            <span className="fast-travel-duration">· {totalMinutes} min</span>
          </div>
        )}

        <div className="fast-travel-banner-meta">
          {accessLabels.map((lbl) => (
            <span key={lbl} className="fast-travel-pill fast-travel-pill--access">
              <KeyRound size={10} />
              {lbl}
            </span>
          ))}
          {companionNames.length > 0 && (
            <span className="fast-travel-pill fast-travel-pill--party">
              <Users size={10} />
              with {companionNames.join(", ")}
            </span>
          )}
          <span className="fast-travel-clock">• {endTimestamp}</span>
          {showUndo && (
            <button
              type="button"
              className="btn fast-travel-undo-btn"
              disabled={undoDisabled}
              onClick={onDeleteLast}
              title={undoDisabledTitle || "Undo latest fast move"}
            >
              <Undo2 size={11} />
              Undo
            </button>
          )}
        </div>
      </div>

      {missedNotes.length > 0 && (
        <div className="fast-travel-missed-list">
          {missedNotes.map((note) => (
            <span key={note} className="fast-travel-pill fast-travel-pill--warn">
              <AlertCircle size={10} />
              {note}
            </span>
          ))}
        </div>
      )}

      {isMultiHop && expanded && (
        <div className="fast-travel-hop-list">
          {turns.map((hop) => {
            const ft = hop.post_turn?.fast_travel;
            const hopAccess = ft ? formatAccessPill(ft) : null;
            const hopMins = Math.max(
              1,
              ft?.elapsed_minutes ?? hop.post_turn?.elapsed_minutes ?? 1
            );
            const hopLabel = ft
              ? `${ft.from_location_name} → ${ft.to_location_name}`
              : hop.user_message;
            const isHopHighlighted = highlightedTurnId === hop.id;
            return (
              <div
                key={hop.id}
                data-turn-id={hop.id}
                className={`fast-travel-hop-item ${
                  isHopHighlighted ? "fast-travel-hop-item--highlighted" : ""
                }`}
              >
                <span className="fast-travel-hop-route">
                  {hopLabel}
                  {ft?.direction_label ? ` (${ft.direction_label})` : ""}
                </span>
                <span className="fast-travel-hop-meta">
                  {hopAccess && (
                    <span className="fast-travel-pill fast-travel-pill--access">
                      {hopAccess}
                    </span>
                  )}
                  <span>
                    {hopMins} min • {ft?.new_world_timestamp || hop.world_snapshot.world_timestamp}
                  </span>
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
