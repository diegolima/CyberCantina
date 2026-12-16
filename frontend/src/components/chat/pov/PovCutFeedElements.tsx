import React, { useState } from "react";
import {
  AlertTriangle,
  ArrowLeftRight,
  ChevronDown,
  ChevronRight,
  Clock,
  EyeOff,
  MapPin,
  PauseCircle,
} from "lucide-react";
import type { LocationNode, TurnNodeRecord } from "../../../types";
import type {
  PovFeedProjection,
  PovOffscreenDigest,
} from "../../../utils/povFeedHelpers";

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
  children: React.ReactNode;
}> = ({ archiveOriginalPovLabels, turnCount, digestCount, children }) => {
  const [expanded, setExpanded] = useState(false);
  const labelText =
    archiveOriginalPovLabels.length > 0
      ? archiveOriginalPovLabels.join(", ")
      : "Previous POV";

  return (
    <div className="pov-cut-archive" data-pov-cut-archive="true">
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
            {turnCount} witnessed {turnCount === 1 ? "turn" : "turns"}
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

export const PovCutBannerAndArchive: React.FC<{
  projection: PovFeedProjection;
  renderArchivedTurn: (turn: TurnNodeRecord, idx: number, total: number) => React.ReactNode;
}> = ({ projection, renderArchivedTurn }) => {
  if (!projection.isPovCutActive) return null;
  const turnCount = projection.archiveEntries.filter((e) => e.kind === "turn").length;
  const digestCount = projection.archiveEntries.filter((e) => e.kind === "digest").length;
  return (
    <>
      <PovCutArchiveShell
        archiveOriginalPovLabels={projection.archiveOriginalPovLabels}
        turnCount={turnCount}
        digestCount={digestCount}
      >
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
