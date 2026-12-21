import React from "react";
import {
  Bot,
  Clock,
  Edit3,
  GitBranch,
  Globe,
  Pencil,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Trash2,
} from "lucide-react";
import type {
  CampaignStateBundle,
  ModelRoutingConfig,
  Phase4TurnProgress,
  TurnBookmarkUpdatePayload,
  TurnNodeRecord,
} from "../../../types";
import type { TurnTreeNodeLike } from "../../../utils/turnTree";
import {
  getPlayerArrivalEventsFromTurn,
  getThresholdKnockEventsFromTurn,
} from "../../../utils/movementHelpers";
import type { ActiveAgentModalTarget } from "../../inspector/AgentChangesModal";
import type { ContextHealthTab } from "../ContextHealthModal";
import { TurnBookmarkNoteRow } from "../TurnBookmarkNoteRow";
import { TurnProseModelPill } from "../TurnProseModelPill";
import { TurnSwipeSwitcher } from "../TurnSwipeSwitcher";
import { TurnRetryWithRouteMenu } from "./TurnRetryWithRouteMenu";
import {
  computeAgentPillSpecs,
  formatMaskedExcusedDepartures,
} from "./turnCardHelpers";

export interface TurnFooterBarProps {
  turn: TurnNodeRecord;
  bundle: CampaignStateBundle;
  siblings: TurnTreeNodeLike[];
  isRoot: boolean;
  isLastTurn: boolean;
  isBusy: boolean;
  isDeletingTurn: boolean;
  isEditingThisTurn: boolean;
  hasActiveEditingTurn: boolean;
  hasDeleteLastHandler: boolean;
  hasDescendants: boolean;
  isChapterBoundaryLocked: boolean;
  confirmDelete: boolean;
  setConfirmDelete: React.Dispatch<React.SetStateAction<boolean>>;
  phase4ProgressByTurn: Record<string, Phase4TurnProgress>;
  routingConfig?: ModelRoutingConfig | null;
  childCountByTurnId?: Record<string, number>;
  effectiveModelPopoverOpen: boolean;
  effectiveSwipePopoverOpen: boolean;
  onToggleModelPopover: () => void;
  onCloseModelPopover: () => void;
  onToggleSwipePopover: () => void;
  onCloseSwipePopover: () => void;
  onCheckoutTurn: (turnId: string) => Promise<void> | void;
  onBranchFromTurn?: (turn: TurnNodeRecord) => Promise<void> | void;
  onStartEdit: (turn: TurnNodeRecord) => void;
  onCancelEdit: () => void;
  onSwipeRegenerate: (turn: TurnNodeRecord) => void;
  onRetryWithRoute?: (turn: TurnNodeRecord, ruleId: string) => void;
  onDeleteLast: () => void;
  onOpenAgentModal: (target: ActiveAgentModalTarget) => void;
  onOpenContextHealthForTurn?: (
    turn: TurnNodeRecord,
    tab?: ContextHealthTab
  ) => void;
  onUpdateTurnBookmark?: (
    turnId: string,
    payload: TurnBookmarkUpdatePayload
  ) => Promise<TurnNodeRecord | null | void>;
  onSummarizeTurnForBookmark?: (
    turnId: string,
    signal?: AbortSignal
  ) => Promise<string>;
  showTweakButton?: boolean;
  tweakDisabledReason?: string | null;
  isTweakingThisTurn?: boolean;
  isProseEdited?: boolean;
  isRevertingProse?: boolean;
  isInsideClosedChapter?: boolean;
  onStartTweak?: () => void;
  onCancelTweak?: () => void;
  onRevertProse?: () => void;
}

export const TurnFooterBar: React.FC<TurnFooterBarProps> = ({
  turn,
  bundle,
  siblings,
  isRoot,
  isLastTurn,
  isBusy,
  isDeletingTurn,
  isEditingThisTurn,
  hasActiveEditingTurn,
  hasDeleteLastHandler,
  hasDescendants,
  isChapterBoundaryLocked,
  confirmDelete,
  setConfirmDelete,
  phase4ProgressByTurn,
  routingConfig = null,
  childCountByTurnId,
  effectiveModelPopoverOpen,
  effectiveSwipePopoverOpen,
  onToggleModelPopover,
  onCloseModelPopover,
  onToggleSwipePopover,
  onCloseSwipePopover,
  onCheckoutTurn,
  onBranchFromTurn,
  onStartEdit,
  onCancelEdit,
  onSwipeRegenerate,
  onRetryWithRoute,
  onDeleteLast,
  onOpenAgentModal,
  onOpenContextHealthForTurn,
  onUpdateTurnBookmark,
  onSummarizeTurnForBookmark,
  showTweakButton = false,
  tweakDisabledReason = null,
  isTweakingThisTurn = false,
  isProseEdited = false,
  isRevertingProse = false,
  isInsideClosedChapter = false,
  onStartTweak,
  onCancelTweak,
  onRevertProse,
}) => {
  const agentPills = !isRoot
    ? computeAgentPillSpecs(turn, bundle, phase4ProgressByTurn)
    : [];
  const departurePills = !isRoot ? formatMaskedExcusedDepartures(turn, bundle) : [];

  return (
    <div className="turn-card-footer">
      <div className="turn-card-footer-row">
        <div className="turn-card-meta">
          <span className="turn-meta-pill">
            <span className="turn-meta-pill-turn">Turn #{turn.depth_index}</span>
            {turn.world_snapshot.world_timestamp && (
              <>
                <span className="turn-meta-pill-divider" aria-hidden="true" />
                <span className="turn-meta-pill-time">
                  {turn.world_snapshot.world_timestamp}
                </span>
              </>
            )}
          </span>
          {isProseEdited && !isInsideClosedChapter && (
            <span
              className="turn-edited-pill"
              title="Prose was manually edited (simulation state unchanged)"
            >
              <span>Edited</span>
              {onRevertProse && (
                <button
                  type="button"
                  className="turn-edited-revert-btn"
                  disabled={isBusy || isDeletingTurn || isRevertingProse}
                  onClick={onRevertProse}
                  title="Revert prose to the model's original output"
                >
                  <RotateCcw size={10} aria-hidden="true" />
                  <span>{isRevertingProse ? "…" : "Revert"}</span>
                </button>
              )}
            </span>
          )}
          <TurnProseModelPill
            turn={turn}
            routing={turn.routing}
            routingConfig={routingConfig}
            isOpen={effectiveModelPopoverOpen}
            onToggle={onToggleModelPopover}
            onClose={onCloseModelPopover}
            onInspectFullTelemetry={onOpenContextHealthForTurn}
          />
          {turn.post_turn?.notable_event_summary && (
            <span style={{ color: "var(--accent-amber)" }}>
              ★ {turn.post_turn.notable_event_summary}
            </span>
          )}
          {!isRoot &&
            getPlayerArrivalEventsFromTurn(turn.post_turn).map((ev, idx) => (
              <span
                key={`${ev.unit_id}-${idx}`}
                className="turn-arrival-pill"
                title={ev.note || `${ev.unit_name} arrived here`}
              >
                {ev.note || `${ev.unit_name} arrived at scene`}
              </span>
            ))}
          {!isRoot &&
            getThresholdKnockEventsFromTurn(turn.post_turn).map((ev, idx) => (
              <span
                key={`knock-${ev.unit_id}-${idx}`}
                className="turn-arrival-pill"
                style={{
                  borderColor: "var(--amber-border)",
                  color: "var(--amber-fg)",
                }}
                title={ev.note || `${ev.unit_name} knocked at the threshold`}
              >
                {ev.note || `${ev.unit_name} knocked at the door`}
              </span>
            ))}
          {departurePills.map((dp) => (
            <span key={dp.key} className="turn-departure-pill" title={dp.safeText}>
              {dp.safeText}
            </span>
          ))}

          {!isRoot && (
            <div className="agent-pills-row">
              {agentPills.length > 0 &&
                agentPills.map((pill) => {
                  const statusClass = `agent-pill--${pill.status}`;
                  const roleClass = pill.isClerkPill
                    ? "agent-pill--clerk"
                    : "agent-pill--character";
                  const noopClass = pill.isNoop ? "agent-pill--noop" : "";

                  return (
                    <button
                      key={pill.agentKey}
                      type="button"
                      className={`agent-pill ${roleClass} ${statusClass} ${noopClass}`}
                      disabled={!pill.canClick}
                      title={
                        pill.status === "queued"
                          ? `${pill.label}: Queued for Phase 4 evaluation...`
                          : pill.status === "running"
                          ? `${pill.label}: Actively evaluating scene mutations...`
                          : pill.status === "arbitrating"
                          ? `${pill.label}: Contested item dispute arbitration in progress...`
                          : `${pill.label}: Click to inspect ${pill.mutations} state change${
                              pill.mutations === 1 ? "" : "s"
                            }`
                      }
                      onClick={() =>
                        onOpenAgentModal({ turnId: turn.id, agentKey: pill.agentKey })
                      }
                    >
                      {pill.status === "running" && (
                        <RefreshCw size={10} className="spin-slow" />
                      )}
                      {pill.status === "arbitrating" && (
                        <Sparkles size={10} className="pulse-fast" />
                      )}
                      {pill.status === "queued" && (
                        <Clock size={10} style={{ opacity: 0.6 }} />
                      )}
                      {(pill.status === "completed" || pill.status === "failed") &&
                        (pill.isClerkPill ? <Globe size={10} /> : <Bot size={10} />)}
                      <span>{pill.label}</span>
                      {!pill.isClerkPill && pill.channel === "remote_comms" && (
                        <span
                          className="mention-badge-remote"
                          style={{ padding: "0 5px", fontSize: "0.58rem" }}
                        >
                          Remote
                        </span>
                      )}
                      {!pill.isClerkPill && pill.channel === "threshold" && (
                        <span
                          className="mention-badge-threshold"
                          style={{ padding: "0 5px", fontSize: "0.58rem" }}
                        >
                          Threshold
                        </span>
                      )}
                      {pill.status === "completed" && pill.mutations > 0 && (
                        <span className="agent-pill-count">{pill.mutations}</span>
                      )}
                    </button>
                  );
                })}
            </div>
          )}
        </div>

        <div className="turn-card-actions">
          <TurnSwipeSwitcher
            turn={turn}
            siblings={siblings}
            childCountByTurnId={childCountByTurnId}
            isBusy={isBusy}
            isOpen={effectiveSwipePopoverOpen}
            onToggle={onToggleSwipePopover}
            onClose={onCloseSwipePopover}
            onSelectTurn={(sibId) => {
              if (hasActiveEditingTurn) onCancelEdit();
              void onCheckoutTurn(sibId);
            }}
          />

          {!isLastTurn && bundle.active_branch_turns.length > 1 && (
            <button
              type="button"
              className="btn turn-action-btn"
              disabled={isBusy || isDeletingTurn}
              onClick={() => {
                if (hasActiveEditingTurn) onCancelEdit();
                if (onBranchFromTurn) {
                  void onBranchFromTurn(turn);
                } else {
                  void onCheckoutTurn(turn.id);
                }
              }}
              title={`Branch from here — rewind to Turn #${turn.depth_index} without deleting the current timeline`}
            >
              <GitBranch size={12} />
              <span>Branch</span>
            </button>
          )}

          {showTweakButton && onStartTweak && onCancelTweak && (
            <button
              type="button"
              className={`btn turn-action-btn ${isTweakingThisTurn ? "btn-amber" : ""}`}
              disabled={
                isBusy ||
                isDeletingTurn ||
                isRevertingProse ||
                (!isTweakingThisTurn && Boolean(tweakDisabledReason))
              }
              onClick={() => {
                if (isTweakingThisTurn) {
                  onCancelTweak();
                } else {
                  onStartTweak();
                }
              }}
              title={
                isTweakingThisTurn
                  ? "Cancel prose editing"
                  : tweakDisabledReason || "Edit this turn's prose in place (prose only)"
              }
            >
              <Pencil size={12} />
              <span>{isTweakingThisTurn ? "Tweaking..." : "Tweak"}</span>
            </button>
          )}

          {isLastTurn && (
            <button
              type="button"
              className={`btn turn-action-btn ${isEditingThisTurn ? "btn-amber" : ""}`}
              disabled={isBusy || isDeletingTurn}
              onClick={() => {
                if (isEditingThisTurn) {
                  onCancelEdit();
                } else {
                  onStartEdit(turn);
                }
              }}
              title={
                isEditingThisTurn
                  ? "Cancel editing this turn"
                  : "Edit last message in composer and generate a new swipe"
              }
            >
              <Edit3 size={12} />
              <span>
                {isEditingThisTurn
                  ? "Editing..."
                  : showTweakButton
                  ? "Edit Prompt"
                  : "Edit"}
              </span>
            </button>
          )}

          {!isRoot && (
            <button
              type="button"
              className="btn turn-action-btn"
              disabled={isBusy || isDeletingTurn}
              onClick={() => onSwipeRegenerate(turn)}
              title="Swipe / Regenerate this turn from its parent state snapshot"
            >
              <RefreshCw size={12} />
              <span>Swipe</span>
            </button>
          )}

          {!isRoot &&
            onRetryWithRoute &&
            routingConfig?.enabled &&
            routingConfig.rules.some((r) => r.enabled) && (
              <TurnRetryWithRouteMenu
                turn={turn}
                routingConfig={routingConfig}
                disabled={isBusy || isDeletingTurn}
                onRetryWithRoute={onRetryWithRoute}
              />
            )}

          {isLastTurn && hasDeleteLastHandler && (
            <>
              <span className="turn-actions-divider" aria-hidden="true" />
              <button
                type="button"
                className={`btn btn-danger turn-action-btn turn-delete-btn ${
                  confirmDelete ? "turn-delete-btn--confirm" : ""
                }`}
                disabled={
                  isBusy || isDeletingTurn || hasDescendants || isChapterBoundaryLocked
                }
                onClick={() => {
                  if (!confirmDelete) {
                    setConfirmDelete(true);
                    return;
                  }
                  setConfirmDelete(false);
                  onDeleteLast();
                }}
                aria-label={
                  isChapterBoundaryLocked
                    ? "Cannot delete a turn that closes a chapter — reopen or adjust the chapter first"
                    : hasDescendants
                    ? "Cannot delete a turn that has descendant branches"
                    : confirmDelete
                    ? "Confirm delete last turn and unfollowed swipes"
                    : "Delete last message and its unfollowed swipes"
                }
                title={
                  isChapterBoundaryLocked
                    ? "Cannot delete a turn that closes a chapter — reopen or adjust the chapter first"
                    : hasDescendants
                    ? "Cannot delete a turn that has descendant branches"
                    : confirmDelete
                    ? "Tap again to permanently delete last turn and unfollowed swipes"
                    : "Delete last message and its unfollowed swipes"
                }
              >
                <Trash2 size={12} aria-hidden="true" />
                {confirmDelete ? (
                  <span className="turn-delete-confirm-label">Confirm?</span>
                ) : (
                  <span className="turn-delete-label">Delete</span>
                )}
              </button>
            </>
          )}
        </div>
      </div>

      {!isRoot && turn.is_bookmarked && (
        <TurnBookmarkNoteRow
          turn={turn}
          onSaveNote={async (tid, note) => {
            await onUpdateTurnBookmark?.(tid, { user_note: note });
          }}
          onSummarizeTurn={onSummarizeTurnForBookmark}
        />
      )}
    </div>
  );
};
