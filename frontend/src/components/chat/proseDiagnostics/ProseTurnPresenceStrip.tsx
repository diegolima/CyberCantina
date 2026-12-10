import React from "react";
import type { ProseTurnTrendPoint } from "../../../types";
import { buildTurnPresenceCells } from "../proseDiagnosticsHelpers";

export interface ProseTurnPresenceStripProps {
  windowTurnDepths: readonly number[];
  hitTurnDepths: readonly number[];
  turnTrend?: readonly ProseTurnTrendPoint[];
  hintId: string;
}

const STATE_TITLE: Record<string, string> = {
  hit: "Hit (unguided)",
  hit_guided: "Hit while guided",
  clean_guided: "Avoided while guided",
  clean: "Clean",
};

export const ProseTurnPresenceStrip: React.FC<ProseTurnPresenceStripProps> = ({
  windowTurnDepths,
  hitTurnDepths,
  turnTrend,
  hintId,
}) => {
  const cells = buildTurnPresenceCells(
    windowTurnDepths,
    hitTurnDepths,
    turnTrend,
    hintId
  );
  if (cells.length === 0) return null;

  return (
    <div
      className="prose-presence-strip"
      aria-label="Per-turn occurrence history"
    >
      {cells.map((cell) => (
        <span
          key={cell.depth}
          className={`prose-presence-dot is-${cell.state}`}
          title={`Turn #${cell.depth}: ${STATE_TITLE[cell.state]}`}
        />
      ))}
    </div>
  );
};
