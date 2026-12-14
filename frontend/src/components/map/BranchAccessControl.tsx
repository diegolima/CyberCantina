import React from "react";
import { KeyRound, Lock, LockOpen, RotateCcw, ShieldCheck } from "lucide-react";
import type {
  EdgeBranchLockUpdatePayload,
  LocationEdge,
  MovementLinkOverride,
} from "../../types";
import {
  directedEdgeKey,
  resolvePlayerMapEdgeAccess,
  type AccessCapableItem,
  type EdgeAccessResolution,
} from "../../utils/spatialAccessHelpers";

export interface BranchAccessControlProps {
  primary: LocationEdge;
  reciprocal: LocationEdge | null;
  fromName: string;
  toName: string;
  unlockLore: boolean;
  isMutatingLocked: boolean;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  playerBypassBlockedLinks?: readonly MovementLinkOverride[];
  playerItems?: readonly AccessCapableItem[];
  activePartyEscortItems?: readonly AccessCapableItem[];
  activePartyEscortBypassLinks?: readonly MovementLinkOverride[];
  onUpdateEdgeBranchLock?: (
    edgeId: string,
    payload: EdgeBranchLockUpdatePayload
  ) => Promise<unknown> | void;
}

function renderStatusBadge(res: EdgeAccessResolution, label: string) {
  let cls = "branch-access-pill open";
  let icon = <LockOpen size={11} />;
  if (res.status === "blocked") {
    cls = "branch-access-pill blocked";
    icon = <Lock size={11} />;
  } else if (res.status === "branch_unlocked") {
    cls = "branch-access-pill branch-unlocked";
    icon = <LockOpen size={11} />;
  } else if (
    res.status === "accessible_item" ||
    res.status === "accessible_clearance" ||
    res.status === "accessible_escort"
  ) {
    cls = "branch-access-pill accessible";
    icon = res.status === "accessible_clearance" ? <ShieldCheck size={11} /> : <KeyRound size={11} />;
  }
  return (
    <span className={cls} title={`${label}: ${res.tooltipLabel}`}>
      {icon}
      <span>{res.tooltipLabel}</span>
    </span>
  );
}

export const BranchAccessControl: React.FC<BranchAccessControlProps> = ({
  primary,
  reciprocal,
  fromName,
  toName,
  unlockLore,
  isMutatingLocked,
  edgeBlockOverrides,
  playerBypassBlockedLinks = [],
  playerItems = [],
  activePartyEscortItems = [],
  activePartyEscortBypassLinks = [],
  onUpdateEdgeBranchLock,
}) => {
  const resolveDir = (edge: LocationEdge) =>
    resolvePlayerMapEdgeAccess({
      fromLocationId: edge.from_location_id,
      toLocationId: edge.to_location_id,
      baseIsBlocked: Boolean(edge.is_blocked),
      edgeBlockOverrides,
      playerItems,
      playerBypassLinks: playerBypassBlockedLinks,
      activePartyEscortItems,
      activePartyEscortBypassLinks,
    });

  const fwdRes = resolveDir(primary);
  const revRes = reciprocal ? resolveDir(reciprocal) : null;

  const hasOverrideFor = (edge: LocationEdge): boolean =>
    Boolean(
      edgeBlockOverrides &&
        Object.prototype.hasOwnProperty.call(
          edgeBlockOverrides,
          directedEdgeKey(edge.from_location_id, edge.to_location_id)
        )
    );

  const fwdHasOverride = hasOverrideFor(primary);
  const revHasOverride = reciprocal ? hasOverrideFor(reciprocal) : false;

  const baseStateText = (edge: LocationEdge): string =>
    edge.is_blocked ? "Base: Blocked" : "Base: Open";

  return (
    <div className="branch-access-control">
      <div className="branch-access-header">
        <span className="branch-access-title">Branch Lock &amp; Access</span>
        {!unlockLore && (
          <span className="branch-access-gm-note">GM Mode required to override</span>
        )}
      </div>

      <div className="branch-access-rows">
        <div className="branch-access-dir-row">
          <div className="branch-access-dir-meta">
            <span className="branch-access-dir-label">
              {fromName} → {toName}
            </span>
            <span className="branch-access-base-tag">
              {baseStateText(primary)}
              {fwdHasOverride ? " · Override active" : ""}
            </span>
          </div>
          {renderStatusBadge(fwdRes, `${fromName} → ${toName}`)}
          {unlockLore && onUpdateEdgeBranchLock && (
            <div className="branch-access-actions">
              <button
                type="button"
                className="ui-btn ui-btn-ghost ui-btn-compact"
                disabled={isMutatingLocked || !fwdRes.effectiveBlocked}
                onClick={() =>
                  void onUpdateEdgeBranchLock(primary.id, { primary_override: false })
                }
                title={`Unlock ${fromName} → ${toName} on this branch`}
              >
                Unlock
              </button>
              <button
                type="button"
                className="ui-btn ui-btn-ghost ui-btn-compact"
                disabled={isMutatingLocked || fwdRes.effectiveBlocked}
                onClick={() =>
                  void onUpdateEdgeBranchLock(primary.id, { primary_override: true })
                }
                title={`Lock ${fromName} → ${toName} on this branch`}
              >
                Lock
              </button>
              <button
                type="button"
                className="ui-btn ui-btn-ghost ui-btn-compact"
                disabled={isMutatingLocked || !fwdHasOverride}
                onClick={() =>
                  void onUpdateEdgeBranchLock(primary.id, { primary_override: null })
                }
                title="Reset to base world edge lock"
              >
                <RotateCcw size={11} />
                <span>Reset</span>
              </button>
            </div>
          )}
        </div>

        {reciprocal && revRes && (
          <div className="branch-access-dir-row">
            <div className="branch-access-dir-meta">
              <span className="branch-access-dir-label">
                {toName} → {fromName}
              </span>
              <span className="branch-access-base-tag">
                {baseStateText(reciprocal)}
                {revHasOverride ? " · Override active" : ""}
              </span>
            </div>
            {renderStatusBadge(revRes, `${toName} → ${fromName}`)}
            {unlockLore && onUpdateEdgeBranchLock && (
              <div className="branch-access-actions">
                <button
                  type="button"
                  className="ui-btn ui-btn-ghost ui-btn-compact"
                  disabled={isMutatingLocked || !revRes.effectiveBlocked}
                  onClick={() =>
                    void onUpdateEdgeBranchLock(primary.id, { reciprocal_override: false })
                  }
                  title={`Unlock ${toName} → ${fromName} on this branch`}
                >
                  Unlock
                </button>
                <button
                  type="button"
                  className="ui-btn ui-btn-ghost ui-btn-compact"
                  disabled={isMutatingLocked || revRes.effectiveBlocked}
                  onClick={() =>
                    void onUpdateEdgeBranchLock(primary.id, { reciprocal_override: true })
                  }
                  title={`Lock ${toName} → ${fromName} on this branch`}
                >
                  Lock
                </button>
                <button
                  type="button"
                  className="ui-btn ui-btn-ghost ui-btn-compact"
                  disabled={isMutatingLocked || !revHasOverride}
                  onClick={() =>
                    void onUpdateEdgeBranchLock(primary.id, { reciprocal_override: null })
                  }
                  title="Reset return direction to base world lock"
                >
                  <RotateCcw size={11} />
                  <span>Reset</span>
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {unlockLore && reciprocal && onUpdateEdgeBranchLock && (
        <div className="branch-access-paired-row">
          <span className="branch-access-paired-label">Both Ways:</span>
          <button
            type="button"
            className="ui-btn ui-btn-ghost ui-btn-compact"
            disabled={isMutatingLocked}
            onClick={() =>
              void onUpdateEdgeBranchLock(primary.id, {
                primary_override: false,
                apply_both: true,
              })
            }
          >
            Unlock Both
          </button>
          <button
            type="button"
            className="ui-btn ui-btn-ghost ui-btn-compact"
            disabled={isMutatingLocked}
            onClick={() =>
              void onUpdateEdgeBranchLock(primary.id, {
                primary_override: true,
                apply_both: true,
              })
            }
          >
            Lock Both
          </button>
          <button
            type="button"
            className="ui-btn ui-btn-ghost ui-btn-compact"
            disabled={isMutatingLocked || (!fwdHasOverride && !revHasOverride)}
            onClick={() =>
              void onUpdateEdgeBranchLock(primary.id, {
                primary_override: null,
                apply_both: true,
              })
            }
          >
            Reset Both
          </button>
        </div>
      )}
    </div>
  );
};
