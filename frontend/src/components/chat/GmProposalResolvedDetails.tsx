import React from "react";
import {
  BookOpen,
  CheckCircle2,
  ChevronDown,
  Users,
  XCircle,
} from "lucide-react";
import type {
  GmCharacterProposal,
  GmCodexProposal,
  GmMovementProposal,
  GmSpatialAccessProposal,
} from "../../types";
import { isSecretRoutineLocationId } from "../../utils/movementHelpers";
import {
  formatLingerMinutes,
  formatRoutineDaysLabel,
} from "../../utils/scheduleHelpers";
import { getLoreCategoryLabel } from "../world/codexHelpers";

export interface GmCodexResolvedBannerProps {
  proposal: GmCodexProposal;
  isExpanded: boolean;
  onToggleExpanded: () => void;
  onOpenCodex?: () => void;
}

export const GmCodexResolvedBanner: React.FC<GmCodexResolvedBannerProps> = ({
  proposal,
  isExpanded,
  onToggleExpanded,
  onOpenCodex,
}) => {
  const isConfirmed = proposal.status === "confirmed";
  const cardClasses = [
    "gm-codex-proposal-card",
    isConfirmed
      ? "gm-codex-proposal-card--confirmed"
      : "gm-codex-proposal-card--cancelled",
    isExpanded ? "gm-codex-proposal-card--expanded" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={cardClasses}>
      <div className="gm-codex-proposal-status-row">
        {isConfirmed ? (
          <CheckCircle2 size={14} color="var(--accent-emerald)" />
        ) : (
          <XCircle size={13} color="var(--rose-fg)" />
        )}
        <span className="gm-codex-proposal-status-text">
          {isConfirmed ? (
            <>
              Saved to World Codex · <strong>{proposal.draft.title}</strong>
            </>
          ) : (
            <>Codex proposal dismissed ({proposal.draft.title})</>
          )}
        </span>
        {isConfirmed && (
          <span className={`lore-cat-badge lore-cat-badge--${proposal.draft.category}`}>
            {getLoreCategoryLabel(proposal.draft.category)}
          </span>
        )}
        <div className="gm-proposal-resolved-actions">
          {isConfirmed && onOpenCodex && (
            <button
              type="button"
              className="btn gm-codex-open-btn"
              onClick={onOpenCodex}
            >
              <BookOpen size={12} />
              <span>Open Codex</span>
            </button>
          )}
          <button
            type="button"
            className="gm-proposal-expand-btn"
            aria-expanded={isExpanded}
            aria-label={
              isExpanded
                ? "Hide Codex proposal details"
                : "Show Codex proposal details"
            }
            onClick={onToggleExpanded}
          >
            <ChevronDown
              size={12}
              className={`gm-proposal-expand-chevron${
                isExpanded ? " gm-proposal-expand-chevron--open" : ""
              }`}
              aria-hidden="true"
            />
            <span>{isExpanded ? "Hide" : "Details"}</span>
          </button>
        </div>
      </div>

      {isExpanded && (
        <div className="gm-proposal-resolved-details">
          <div className="gm-proposal-resolved-meta">
            <span className="gm-proposal-resolved-chip">
              {getLoreCategoryLabel(proposal.draft.category)}
            </span>
            {proposal.replace_lore_id && (
              <span className="gm-proposal-resolved-chip">
                Updated existing entry
              </span>
            )}
            {proposal.source_turns.length > 0 && (
              <span className="gm-proposal-resolved-chip">
                Grounded in{" "}
                {proposal.source_turns.length === 1 ? "Turn" : "Turns"}{" "}
                {proposal.source_turns.join(", ")}
              </span>
            )}
            {proposal.draft.category === "history" &&
              proposal.draft.event_timestamp && (
                <span className="gm-proposal-resolved-chip">
                  {proposal.draft.event_timestamp}
                </span>
              )}
            {proposal.draft.category === "history" &&
              proposal.draft.is_major_event && (
                <span className="gm-proposal-resolved-chip">Major Event</span>
              )}
          </div>

          {proposal.draft.entity_tags.length > 0 && (
            <div className="gm-proposal-resolved-chips">
              {proposal.draft.entity_tags.map((tag) => (
                <span key={tag} className="gm-proposal-resolved-chip">
                  #{tag}
                </span>
              ))}
            </div>
          )}

          <p className="gm-proposal-resolved-body">{proposal.draft.content}</p>
        </div>
      )}
    </div>
  );
};

export interface GmSpatialAccessResolvedBannerProps {
  proposal: GmSpatialAccessProposal;
  unlockLore: boolean;
  isExpanded: boolean;
  onToggleExpanded: () => void;
}

export const GmSpatialAccessResolvedBanner: React.FC<
  GmSpatialAccessResolvedBannerProps
> = ({ proposal, unlockLore, isExpanded, onToggleExpanded }) => {
  const isConfirmed = proposal.status === "confirmed";
  const isHiddenRedacted = Boolean(!unlockLore && proposal.masked_secret);
  const includedChanges = (proposal.draft.changes ?? []).filter((c) => c.include);
  const cardClasses = [
    "gm-codex-proposal-card",
    isConfirmed
      ? "gm-codex-proposal-card--confirmed"
      : "gm-codex-proposal-card--cancelled",
    isExpanded ? "gm-codex-proposal-card--expanded" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={cardClasses}>
      <div className="gm-codex-proposal-status-row">
        {isConfirmed ? (
          <CheckCircle2 size={14} color="var(--accent-emerald)" />
        ) : (
          <XCircle size={13} color="var(--rose-fg)" />
        )}
        <span className="gm-codex-proposal-status-text">
          {isConfirmed ? (
            <>
              Applied <strong>{proposal.draft.summary}</strong> ({includedChanges.length} change
              {includedChanges.length === 1 ? "" : "s"})
            </>
          ) : (
            <>Spatial access proposal dismissed ({proposal.draft.summary})</>
          )}
        </span>
        <div className="gm-proposal-resolved-actions">
          <button
            type="button"
            className="gm-proposal-expand-btn"
            aria-expanded={isExpanded}
            onClick={onToggleExpanded}
          >
            <ChevronDown
              size={12}
              className={`gm-proposal-expand-chevron${
                isExpanded ? " gm-proposal-expand-chevron--open" : ""
              }`}
              aria-hidden="true"
            />
            <span>{isExpanded ? "Hide" : "Details"}</span>
          </button>
        </div>
      </div>

      {isExpanded && (
        <div className="gm-proposal-resolved-details">
          {proposal.draft.rationale && !isHiddenRedacted && (
            <p className="gm-proposal-resolved-body">{proposal.draft.rationale}</p>
          )}
          {!isHiddenRedacted && includedChanges.length > 0 && (
            <ul className="gm-proposal-resolved-list">
              {includedChanges.map((chg) => (
                <li key={chg.id} className="gm-proposal-resolved-item">
                  <strong>{chg.kind.replace(/_/g, " ")}</strong>:{" "}
                  {chg.from_location_name || chg.from_location_id}{" "}
                  {chg.bidirectional ? "↔" : "→"}{" "}
                  {chg.to_location_name || chg.to_location_id}
                  {chg.actor_name ? ` · ${chg.actor_name}` : ""}
                  {chg.item_name ? ` · ${chg.item_name}` : ""}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
};

export interface GmMovementResolvedBannerProps {
  proposal: GmMovementProposal;
  isExpanded: boolean;
  onToggleExpanded: () => void;
  onOpenPartyModal?: () => void;
  unlockLore: boolean;
  locNameById: Record<string, string>;
  allowedLocationIds: Set<string>;
  hasVisibleLocations: boolean;
}

function getMovementHeadline(proposal: GmMovementProposal): string {
  const { draft } = proposal;
  if (draft.action === "clear") return "Cleared movement plan";
  if (draft.action === "clear_route") return "Cleared waypoint route";
  if (draft.action === "clear_routine") return "Cleared daily routine";
  if (draft.action === "clear_appointments") return "Cleared appointments";
  if (draft.mode === "routine") {
    return (draft.appointments?.length ?? 0) > 0 &&
      draft.routine_entries.length === 0
      ? "Applied dated appointments"
      : "Applied daily schedule";
  }
  return "Applied waypoint route";
}

function getClearActionCopy(proposal: GmMovementProposal): string {
  const { action, unit_name } = proposal.draft;
  if (action === "clear_route") {
    return `Clearing the active Route returns ${unit_name} to their underlying Routine.`;
  }
  if (action === "clear_routine") {
    return `Clearing the underlying Routine removes recurring checkpoints for ${unit_name}.`;
  }
  if (action === "clear_appointments") {
    return `Clearing queued appointments removes one-time dated commitments for ${unit_name} while preserving any Routine.`;
  }
  return `Clearing the schedule leaves ${unit_name} stationary at their current location until assigned a new route or routine.`;
}

export const GmMovementResolvedBanner: React.FC<GmMovementResolvedBannerProps> = ({
  proposal,
  isExpanded,
  onToggleExpanded,
  onOpenPartyModal,
  unlockLore,
  locNameById,
  allowedLocationIds,
  hasVisibleLocations,
}) => {
  const isConfirmed = proposal.status === "confirmed";
  const { draft } = proposal;
  const isClearAction =
    draft.action === "clear" ||
    draft.action === "clear_route" ||
    draft.action === "clear_routine" ||
    draft.action === "clear_appointments";

  const isLocationRedacted = (locId: string): boolean =>
    !unlockLore &&
    (isSecretRoutineLocationId(locId) ||
      (hasVisibleLocations && !allowedLocationIds.has(locId)));

  const resolveLocLabel = (locId: string): string =>
    isLocationRedacted(locId)
      ? "Hidden / Unrevealed Location"
      : locNameById[locId] ?? locId;

  const stops =
    draft.route_stops && draft.route_stops.length > 0
      ? draft.route_stops
      : (draft.target_location_ids ?? []).map((id) => ({
          location_id: id,
          label: null,
          linger_minutes: draft.dwell_minutes ?? 0,
        }));
  const routines = draft.routine_entries ?? [];
  const appointments = draft.appointments ?? [];

  const hasRedactedLocation =
    !isClearAction &&
    (stops.some((s) => isLocationRedacted(s.location_id)) ||
      routines.some((r) => isLocationRedacted(r.location_id)) ||
      appointments.some((a) => isLocationRedacted(a.location_id)));

  const isHiddenRedacted = Boolean(
    !unlockLore && (proposal.has_hidden_secret_stops || hasRedactedLocation)
  );

  const cardClasses = [
    "gm-codex-proposal-card",
    isConfirmed
      ? "gm-codex-proposal-card--confirmed"
      : "gm-codex-proposal-card--cancelled",
    "gm-movement-proposal-card",
    isExpanded ? "gm-codex-proposal-card--expanded" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={cardClasses}>
      <div className="gm-codex-proposal-status-row">
        {isConfirmed ? (
          <CheckCircle2 size={14} color="var(--accent-emerald)" />
        ) : (
          <XCircle size={13} color="var(--rose-fg)" />
        )}
        <span className="gm-codex-proposal-status-text">
          {isConfirmed ? (
            <>
              {getMovementHeadline(proposal)} · <strong>{draft.unit_name}</strong>
            </>
          ) : (
            <>Movement plan proposal dismissed ({draft.unit_name})</>
          )}
        </span>
        <div className="gm-proposal-resolved-actions">
          {isConfirmed && onOpenPartyModal && (
            <button
              type="button"
              className="btn gm-codex-open-btn"
              onClick={onOpenPartyModal}
            >
              <Users size={12} />
              <span>Open Party Modal</span>
            </button>
          )}
          <button
            type="button"
            className="gm-proposal-expand-btn"
            aria-expanded={isExpanded}
            aria-label={
              isExpanded
                ? "Hide movement proposal details"
                : "Show movement proposal details"
            }
            onClick={onToggleExpanded}
          >
            <ChevronDown
              size={12}
              className={`gm-proposal-expand-chevron${
                isExpanded ? " gm-proposal-expand-chevron--open" : ""
              }`}
              aria-hidden="true"
            />
            <span>{isExpanded ? "Hide" : "Details"}</span>
          </button>
        </div>
      </div>

      {isExpanded && (
        <div className="gm-proposal-resolved-details">
          <div className="gm-proposal-resolved-meta">
            <span className="gm-proposal-resolved-chip">
              {draft.unit_kind === "party" ? "Party" : "NPC"} · {draft.unit_name}
            </span>
            <span className="gm-proposal-resolved-chip">
              {isClearAction
                ? draft.action.replace(/_/g, " ")
                : draft.mode === "routine"
                  ? "Daily Routine"
                  : "Waypoint Route"}
            </span>
            {!isClearAction && draft.unit_speed_modifier !== 1 && (
              <span className="gm-proposal-resolved-chip">
                Speed ×{draft.unit_speed_modifier}
              </span>
            )}
            {!isClearAction && draft.mode === "manual" && draft.loop && (
              <span className="gm-proposal-resolved-chip">Loop patrol</span>
            )}
            {!isClearAction &&
              draft.mode === "manual" &&
              draft.depart_next_turn && (
                <span className="gm-proposal-resolved-chip">
                  Depart next turn
                </span>
              )}
          </div>

          {draft.rationale && !isHiddenRedacted && (
            <p className="gm-proposal-resolved-body">{draft.rationale}</p>
          )}

          {isClearAction ? (
            <p className="gm-proposal-resolved-body">
              {getClearActionCopy(proposal)}
            </p>
          ) : (
            <>
              {appointments.length > 0 && (
                <ul className="gm-proposal-resolved-list">
                  {appointments.map((appt, idx) => (
                    <li
                      key={`${appt.id || appt.scheduled_arrival_at}-${appt.location_id}-${idx}`}
                      className="gm-proposal-resolved-item"
                    >
                      <strong>{appt.scheduled_arrival_at}</strong> →{" "}
                      {resolveLocLabel(appt.location_id)}
                      {appt.label ? ` · ${appt.label}` : ""}
                      {appt.linger_minutes
                        ? ` (${formatLingerMinutes(appt.linger_minutes)})`
                        : ""}
                    </li>
                  ))}
                </ul>
              )}
              {routines.length > 0 && (
                <ul className="gm-proposal-resolved-list">
                  {routines.map((entry, idx) => (
                    <li
                      key={`${entry.target_time}-${entry.location_id}-${idx}`}
                      className="gm-proposal-resolved-item"
                    >
                      <strong>{entry.target_time}</strong> (
                      {formatRoutineDaysLabel(entry.days_of_week)}) →{" "}
                      {resolveLocLabel(entry.location_id)}
                      {entry.label ? ` · ${entry.label}` : ""}
                    </li>
                  ))}
                </ul>
              )}
              {stops.length > 0 && (
                <ul className="gm-proposal-resolved-list">
                  {stops.map((stop, idx) => (
                    <li
                      key={`${stop.location_id}-${idx}`}
                      className="gm-proposal-resolved-item"
                    >
                      <strong>{idx + 1}.</strong>{" "}
                      {resolveLocLabel(stop.location_id)}
                      {stop.label ? ` · ${stop.label}` : ""} (
                      {formatLingerMinutes(stop.linger_minutes)})
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
};

export interface GmCharacterResolvedBannerProps {
  proposal: GmCharacterProposal;
  unlockLore: boolean;
  isExpanded: boolean;
  onToggleExpanded: () => void;
}

export const GmCharacterResolvedBanner: React.FC<
  GmCharacterResolvedBannerProps
> = ({ proposal, unlockLore, isExpanded, onToggleExpanded }) => {
  const isConfirmed = proposal.status === "confirmed";
  const isHiddenRedacted = Boolean(proposal.masked_secret) && !unlockLore;
  const cardClasses = [
    "gm-codex-proposal-card",
    isConfirmed
      ? "gm-codex-proposal-card--confirmed"
      : "gm-codex-proposal-card--cancelled",
    isExpanded ? "gm-codex-proposal-card--expanded" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={cardClasses}>
      <div className="gm-codex-proposal-status-row">
        {isConfirmed ? (
          <CheckCircle2 size={14} color="var(--accent-emerald)" />
        ) : (
          <XCircle size={13} color="var(--rose-fg)" />
        )}
        <span className="gm-codex-proposal-status-text">
          {isConfirmed ? (
            <>
              Added NPC · <strong>{proposal.draft.name}</strong>
              {!isHiddenRedacted && proposal.draft.location_name
                ? ` @ ${proposal.draft.location_name}`
                : ""}
            </>
          ) : (
            <>NPC proposal dismissed ({proposal.draft.name})</>
          )}
        </span>
        <div className="gm-proposal-resolved-actions">
          <button
            type="button"
            className="gm-proposal-expand-btn"
            aria-expanded={isExpanded}
            aria-label={
              isExpanded ? "Hide NPC proposal details" : "Show NPC proposal details"
            }
            onClick={onToggleExpanded}
          >
            <ChevronDown
              size={12}
              className={`gm-proposal-expand-chevron${
                isExpanded ? " gm-proposal-expand-chevron--open" : ""
              }`}
              aria-hidden="true"
            />
            <span>{isExpanded ? "Hide" : "Details"}</span>
          </button>
        </div>
      </div>

      {isExpanded && (
        <div className="gm-proposal-resolved-details">
          <div className="gm-proposal-resolved-meta">
            <span className="gm-proposal-resolved-chip">
              {proposal.draft.tagline}
            </span>
            <span className="gm-proposal-resolved-chip">
              {isHiddenRedacted
                ? "Hidden location (GM Mode required)"
                : proposal.draft.location_name || "Current room"}
            </span>
            <span className="gm-proposal-resolved-chip">
              Temperament · {proposal.draft.temperament_archetype}
            </span>
            {proposal.draft.voice_anchors.length > 0 && (
              <span className="gm-proposal-resolved-chip">
                {proposal.draft.voice_anchors.length} voice anchor
                {proposal.draft.voice_anchors.length === 1 ? "" : "s"}
              </span>
            )}
            {proposal.draft.memory_shards.length > 0 && (
              <span className="gm-proposal-resolved-chip">
                {proposal.draft.memory_shards.length} memory shard
                {proposal.draft.memory_shards.length === 1 ? "" : "s"}
              </span>
            )}
          </div>
          {proposal.draft.core_persona && (
            <p className="gm-proposal-resolved-body">
              {proposal.draft.core_persona}
            </p>
          )}
        </div>
      )}
    </div>
  );
};
