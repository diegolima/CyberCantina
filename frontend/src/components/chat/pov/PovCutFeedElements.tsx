import React, { useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  EyeOff,
  Loader2,
  MapPin,
  Pause,
  PauseCircle,
  Play,
  Sparkles,
  X,
} from "lucide-react";
import type { LocationNode, TurnNodeRecord } from "../../../types";
import type {
  PovFeedProjection,
  PovOffscreenDigest,
} from "../../../utils/povFeedHelpers";
import type { PovReplayController } from "../hooks/usePovReplayState";

export const PovOffscreenDigestCard: React.FC<{
  digest: PovOffscreenDigest;
  activePovName: string;
}> = ({ digest, activePovName }) => {
  const depthRange =
    digest.startDepth === digest.endDepth
      ? `Turn #${digest.startDepth}`
      : `Turns #${digest.startDepth}–#${digest.endDepth}`;

  return (
    <div
      className="pov-offscreen-digest-card"
      data-pov-offscreen-digest={digest.id}
    >
      <div className="pov-offscreen-digest-head">
        <span className="pov-offscreen-digest-title">
          <EyeOff size={13} color="var(--text-muted)" />
          <span>
            Offscreen Span for {activePovName} · {depthRange} (
            {digest.turnCount} {digest.turnCount === 1 ? "turn" : "turns"})
          </span>
        </span>
        {(digest.elapsedMinutes !== null || digest.endTimestamp) && (
          <span className="pov-offscreen-digest-time">
            <Clock size={11} />
            {digest.elapsedMinutes !== null && digest.elapsedMinutes > 0
              ? `+${digest.elapsedMinutes} min`
              : digest.endTimestamp}
          </span>
        )}
      </div>

      {digest.locationsVisited.length > 0 && (
        <div className="pov-offscreen-digest-row">
          <MapPin size={11} />
          <span>Locations: {digest.locationsVisited.join(" → ")}</span>
        </div>
      )}

      {digest.movementHighlights.length > 0 ? (
        <ul className="pov-offscreen-digest-list">
          {digest.movementHighlights.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
      ) : (
        <div className="pov-offscreen-digest-note">
          {activePovName} was elsewhere during these turns. Offscreen scene
          events remain hidden to prevent spoilers.
        </div>
      )}
    </div>
  );
};

export const PovSwitchDivider: React.FC<{
  activePovName: string;
  archiveLabels?: readonly string[];
}> = ({ activePovName, archiveLabels = [] }) => (
  <div className="pov-switch-divider" role="separator">
    <span className="pov-switch-divider-line" />
    <span className="pov-switch-divider-pill">
      <ArrowLeftRight size={12} />
      <span>
        POV Cut · Now viewing as <strong>{activePovName}</strong>
        {archiveLabels.length > 0
          ? ` (previously ${archiveLabels.join(", ")})`
          : ""}
      </span>
    </span>
    <span className="pov-switch-divider-line" />
  </div>
);

export const PovPausedTransitNotice: React.FC<{
  activePovName: string;
  fromLocationName: string;
  currentLocationName: string;
}> = ({ activePovName, fromLocationName, currentLocationName }) => (
  <div className="pov-paused-transit-banner" role="status">
    <PauseCircle size={14} color="var(--accent-amber)" />
    <span>
      <strong>Paused Journey:</strong> {activePovName}&apos;s travel from{" "}
      {fromLocationName} was paused at <strong>{currentLocationName}</strong>{" "}
      while under your control.
    </span>
  </div>
);

export const PovCutArchiveShell: React.FC<{
  archiveOriginalPovLabels: readonly string[];
  turnCount: number;
  digestCount: number;
  preCutChapterCount?: number;
  hasOutOfWindowArchive?: boolean;
  onRewritePovNow?: () => void;
  isRewritingNow?: boolean;
  children: React.ReactNode;
}> = ({
  archiveOriginalPovLabels,
  turnCount,
  digestCount,
  preCutChapterCount = 0,
  hasOutOfWindowArchive = false,
  onRewritePovNow,
  isRewritingNow = false,
  children,
}) => {
  const [expanded, setExpanded] = useState(false);
  const labelText =
    archiveOriginalPovLabels.length > 0
      ? archiveOriginalPovLabels.join(", ")
      : "Previous POV";
  const hasAnyArchivedContent =
    turnCount > 0 || preCutChapterCount > 0 || hasOutOfWindowArchive;

  return (
    <div className="pov-cut-archive" data-pov-cut-archive="true">
      <div className="pov-cut-archive-bar">
        <button
          type="button"
          className="pov-cut-archive-toggle"
          aria-expanded={expanded}
          onClick={() => setExpanded((v) => !v)}
        >
          <span className="pov-cut-archive-left">
            {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            <span className="pov-pill pov-pill--cyan">
              Viewed as {labelText}
            </span>
            <span className="pov-cut-archive-counts">
              {turnCount > 0 || preCutChapterCount === 0
                ? `${turnCount} witnessed ${turnCount === 1 ? "turn" : "turns"}`
                : `${preCutChapterCount} archived ${
                    preCutChapterCount === 1 ? "chapter" : "chapters"
                  }`}
              {turnCount > 0 && preCutChapterCount > 0
                ? ` · ${preCutChapterCount} ${
                    preCutChapterCount === 1 ? "chapter" : "chapters"
                  }`
                : ""}
              {digestCount > 0
                ? ` · ${digestCount} offscreen ${
                    digestCount === 1 ? "span" : "spans"
                  }`
                : ""}
            </span>
          </span>
          <span className="pov-cut-archive-hint">
            {expanded ? "Collapse archive" : "Expand read-only archive"}
          </span>
        </button>

        {onRewritePovNow && hasAnyArchivedContent && (
          <button
            type="button"
            className="btn pov-cut-rewrite-btn"
            data-pov-rewrite-now="true"
            disabled={isRewritingNow}
            onClick={onRewritePovNow}
            title="Switch out of POV Cut and rewrite recent witnessed turns for your active protagonist"
          >
            <Sparkles size={12} color="var(--accent-amber)" />
            <span>{isRewritingNow ? "Starting…" : "Rewrite POV now"}</span>
          </button>
        )}
      </div>

      {expanded && (
        <div className="pov-cut-archive-body">
          <div className="pov-cut-consistency-note">
            <AlertTriangle size={12} color="var(--accent-amber)" />
            <span>
              Archived turns remain written from {labelText}&apos;s viewpoint
              (pronouns and inner framing reflect the original perspective).
            </span>
          </div>
          {children}
        </div>
      )}
    </div>
  );
};

export const PovReplayProgressBanner: React.FC<{
  replay: PovReplayController;
  activePovName: string;
  variant?: "feed" | "drawer";
}> = ({ replay, activePovName, variant = "feed" }) => {
  const { status, completed, total, currentTurnDepth, error, isUpdatingMode } = replay;
  if (status === "idle" && !isUpdatingMode) return null;
  if (status === "completed" && total === 0) return null;

  const pct =
    total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : 0;

  return (
    <div
      className={`pov-replay-banner pov-replay-banner--${status} pov-replay-banner--${variant}`}
      role="status"
      data-pov-replay-banner={status}
    >
      <div className="pov-replay-banner-main">
        <div className="pov-replay-banner-row">
          <span className="pov-replay-banner-title">
            {status === "streaming" ? (
              <>
                <Loader2 size={13} className="spin" />
                <span>
                  {total > 0
                    ? `Rewriting witnessed turns ${completed}/${total}…`
                    : `Preparing witnessed turns for ${activePovName}…`}
                </span>
                {currentTurnDepth !== null && (
                  <span className="pov-pill pov-pill--cyan">
                    Turn #{currentTurnDepth}
                  </span>
                )}
              </>
            ) : status === "paused" ? (
              <>
                <PauseCircle size={13} color="var(--accent-amber)" />
                <span>
                  POV rewrite paused ({completed}/{total} saved for {activePovName})
                </span>
              </>
            ) : status === "error" ? (
              <>
                <AlertTriangle size={13} color="var(--accent-rose)" />
                <span>
                  {error || "POV rewrite interrupted"} ({completed}/{total} saved)
                </span>
              </>
            ) : (
              <>
                <CheckCircle2 size={13} color="var(--accent-emerald)" />
                <span>
                  Rewrote {completed} witnessed{" "}
                  {completed === 1 ? "turn" : "turns"} for {activePovName}
                </span>
              </>
            )}
          </span>

          <div className="pov-replay-banner-actions">
            {status === "streaming" && (
              <button
                type="button"
                className="btn btn-sm pov-replay-action-btn"
                data-pov-replay-pause="true"
                onClick={replay.pauseReplay}
              >
                <Pause size={11} />
                <span>Pause</span>
              </button>
            )}
            {(status === "paused" || status === "error") && (
              <button
                type="button"
                className="btn btn-sm pov-replay-action-btn"
                data-pov-replay-resume="true"
                onClick={() => void replay.resumeReplay()}
              >
                <Play size={11} />
                <span>Resume</span>
              </button>
            )}
            <button
              type="button"
              className="btn btn-sm pov-replay-action-btn pov-replay-action-btn--cut"
              data-pov-switch-to-cut="true"
              disabled={isUpdatingMode}
              onClick={() => void replay.switchToPovCut()}
            >
              <ArrowLeftRight size={11} />
              <span>Switch to POV Cut</span>
            </button>
            {status !== "streaming" && (
              <button
                type="button"
                className="btn btn-sm btn-ghost pov-replay-dismiss-btn"
                aria-label="Dismiss POV rewrite status"
                onClick={replay.dismissReplayBanner}
              >
                <X size={12} />
              </button>
            )}
          </div>
        </div>

        {(status === "streaming" || status === "paused") && total > 0 && (
          <div className="pov-replay-progress-track" aria-hidden="true">
            <div
              className="pov-replay-progress-fill"
              style={{ width: `${pct}%` }}
            />
          </div>
        )}
      </div>
    </div>
  );
};

export const PovReplayBackfillBanner: React.FC<{
  activePovName: string;
  unrewrittenWitnessedCount: number;
  hasMoreUncachedHistory: boolean;
  replay: PovReplayController;
  backfillReplayOptions?: {
    scope: "recent_window" | "earlier_backfill" | "all_from_cut";
    recentLimit?: number;
    beforeTurnId?: string | null;
  };
}> = ({
  activePovName,
  unrewrittenWitnessedCount,
  hasMoreUncachedHistory,
  replay,
  backfillReplayOptions,
}) => {
  if (
    replay.status === "streaming" ||
    (unrewrittenWitnessedCount <= 0 && !hasMoreUncachedHistory)
  ) {
    return null;
  }

  return (
    <div
      className="pov-replay-backfill-bar"
      data-pov-backfill-bar="true"
      role="region"
      aria-label="POV replay backfill"
    >
      <div className="pov-replay-backfill-text">
        <Sparkles size={13} color="var(--accent-amber)" />
        <span>
          {unrewrittenWitnessedCount > 0
            ? `${unrewrittenWitnessedCount} witnessed ${
                unrewrittenWitnessedCount === 1 ? "turn" : "turns"
              } still ${
                unrewrittenWitnessedCount === 1 ? "reads" : "read"
              } from the original POV for ${activePovName}.`
            : `Earlier chapters or hidden turns for ${activePovName} can be rewritten on demand.`}
        </span>
      </div>
      <div className="pov-replay-banner-actions">
        <button
          type="button"
          className="btn btn-sm pov-cut-rewrite-btn"
          data-pov-rewrite-earlier="true"
          disabled={replay.isUpdatingMode}
          onClick={() =>
            void replay.startReplay(
              backfillReplayOptions ?? {
                scope: "earlier_backfill",
                recentLimit: 20,
              }
            )
          }
        >
          <Sparkles size={11} color="var(--accent-amber)" />
          <span>Rewrite earlier turns</span>
        </button>
        <button
          type="button"
          className="btn btn-sm pov-replay-action-btn pov-replay-action-btn--cut"
          data-pov-switch-to-cut="true"
          disabled={replay.isUpdatingMode}
          onClick={() => void replay.switchToPovCut()}
        >
          <ArrowLeftRight size={11} />
          <span>Switch to POV Cut</span>
        </button>
      </div>
    </div>
  );
};

export const PovCutBannerAndArchive: React.FC<{
  projection: PovFeedProjection;
  renderArchivedTurn: (turn: TurnNodeRecord, idx: number, total: number) => React.ReactNode;
  preCutChapterCount?: number;
  preCutChapterNodes?: React.ReactNode;
  replay?: PovReplayController;
  unrewrittenWitnessedCount?: number;
  hasMoreUncachedHistory?: boolean;
  backfillReplayOptions?: {
    scope: "recent_window" | "earlier_backfill" | "all_from_cut";
    recentLimit?: number;
    beforeTurnId?: string | null;
  };
  gmUnlockLore?: boolean;
}> = ({
  projection,
  renderArchivedTurn,
  preCutChapterCount = 0,
  preCutChapterNodes = null,
  replay,
  unrewrittenWitnessedCount = 0,
  hasMoreUncachedHistory = false,
  backfillReplayOptions,
  gmUnlockLore = false,
}) => {
  const showReplayBanner = Boolean(replay && replay.status !== "idle");
  const showBackfillBanner = Boolean(
    !gmUnlockLore &&
      !projection.isPovCutActive &&
      projection.hasCrossPovHistory &&
      replay
  );

  if (!projection.isPovCutActive) {
    if (!showReplayBanner && !showBackfillBanner) return null;
    return (
      <>
        {replay && showReplayBanner && (
          <PovReplayProgressBanner
            replay={replay}
            activePovName={projection.activePovName}
          />
        )}
        {replay && showBackfillBanner && (
          <PovReplayBackfillBanner
            activePovName={projection.activePovName}
            unrewrittenWitnessedCount={unrewrittenWitnessedCount}
            hasMoreUncachedHistory={hasMoreUncachedHistory}
            replay={replay}
            backfillReplayOptions={backfillReplayOptions}
          />
        )}
      </>
    );
  }
  const turnCount = projection.archiveEntries.filter((e) => e.kind === "turn").length;
  const digestCount = projection.archiveEntries.filter((e) => e.kind === "digest").length;
  return (
    <>
      {replay && showReplayBanner && (
        <PovReplayProgressBanner
          replay={replay}
          activePovName={projection.activePovName}
        />
      )}
      <PovCutArchiveShell
        archiveOriginalPovLabels={projection.archiveOriginalPovLabels}
        turnCount={turnCount}
        digestCount={digestCount}
        preCutChapterCount={preCutChapterCount}
        hasOutOfWindowArchive={projection.hasOutOfWindowArchive}
        isRewritingNow={Boolean(replay?.isUpdatingMode)}
        onRewritePovNow={
          replay && !gmUnlockLore
            ? () => void replay.switchToReplayNow("recent_window")
            : undefined
        }
      >
        {preCutChapterNodes}
        {projection.archiveEntries.map((entry, idx) =>
          entry.kind === "digest" ? (
            <PovOffscreenDigestCard
              key={entry.digest.id}
              digest={entry.digest}
              activePovName={projection.activePovName}
            />
          ) : (
            <div key={entry.turn.id} className="pov-archived-turn-wrap">
              <div className="pov-archived-turn-header">
                <span className="pov-pill pov-pill--cyan">
                  Viewed as {entry.originalPovLabel}
                </span>
              </div>
              {renderArchivedTurn(entry.turn, idx, projection.archiveEntries.length)}
            </div>
          )
        )}
      </PovCutArchiveShell>
      <PovSwitchDivider
        activePovName={projection.activePovName}
        archiveLabels={projection.archiveOriginalPovLabels}
      />
    </>
  );
};

export const PovPausedTransitFromBundle: React.FC<{
  activePovActorId: string | null;
  activePovName: string;
  pausedFromId?: string | null;
  activeLocationName: string;
  visibleLocations: readonly LocationNode[];
}> = ({
  activePovActorId,
  activePovName,
  pausedFromId,
  activeLocationName,
  visibleLocations,
}) => {
  if (!activePovActorId || !pausedFromId) return null;
  const fromName =
    visibleLocations.find((l) => l.id === pausedFromId)?.name || pausedFromId;
  return (
    <PovPausedTransitNotice
      activePovName={activePovName}
      fromLocationName={fromName}
      currentLocationName={activeLocationName}
    />
  );
};
