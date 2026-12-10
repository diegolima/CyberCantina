import React from "react";
import type { ProseTurnTrendPoint } from "../../../types";

export interface ProseTrendSparklineProps {
  turnTrend: readonly ProseTurnTrendPoint[];
}

export const ProseTrendSparkline: React.FC<ProseTrendSparklineProps> = ({
  turnTrend,
}) => {
  if (!turnTrend || turnTrend.length < 2) return null;

  const width = 440;
  const height = 96;
  const padX = 12;
  const padTop = 10;
  const padBottom = 18;
  const plotW = width - padX * 2;
  const plotH = height - padTop - padBottom;
  const slotW = plotW / turnTrend.length;
  const barW = Math.max(4, Math.min(14, slotW * 0.56));
  const maxHits = Math.max(1, ...turnTrend.map((pt) => pt.hit_count));

  const mattrPoints = turnTrend
    .map((pt, idx) => {
      const cx = padX + (idx + 0.5) * slotW;
      const clampedMattr = Math.max(0, Math.min(1, pt.rolling_mattr));
      const cy = padTop + (1 - clampedMattr) * plotH;
      return `${cx.toFixed(1)},${cy.toFixed(1)}`;
    })
    .join(" ");

  return (
    <div className="prose-trend-card">
      <div className="prose-trend-header">
        <span className="prose-trend-title">Branch Repetition &amp; MATTR Trend</span>
        <div className="prose-trend-legend">
          <span className="prose-trend-legend-item">
            <span className="prose-trend-swatch is-hits" aria-hidden="true" />
            Hits
          </span>
          <span className="prose-trend-legend-item">
            <span className="prose-trend-swatch is-mattr" aria-hidden="true" />
            MATTR
          </span>
          <span className="prose-trend-legend-item">
            <span className="prose-trend-swatch is-auto" aria-hidden="true" />
            Auto
          </span>
          <span className="prose-trend-legend-item">
            <span className="prose-trend-swatch is-manual" aria-hidden="true" />
            Manual
          </span>
        </div>
      </div>

      <svg
        className="prose-trend-svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="Branch prose repetition hits and rolling lexical diversity trend"
      >
        <line
          x1={padX}
          y1={padTop + plotH}
          x2={width - padX}
          y2={padTop + plotH}
          className="prose-trend-baseline"
        />

        {turnTrend.map((pt, idx) => {
          const cx = padX + (idx + 0.5) * slotW;
          const barH =
            pt.hit_count > 0 ? Math.max(4, (pt.hit_count / maxHits) * plotH) : 2;
          const barY = padTop + plotH - barH;
          const mattrPct = Math.round(pt.rolling_mattr * 100);
          const guidanceLabel = [
            pt.has_auto_guidance ? "Auto guided" : "",
            pt.has_manual_guidance ? "Manual guided" : "",
          ]
            .filter(Boolean)
            .join(" + ");
          const tip = `Turn #${pt.depth_index}: ${pt.hit_count} hit${
            pt.hit_count === 1 ? "" : "s"
          } · MATTR ${mattrPct}%${guidanceLabel ? ` · ${guidanceLabel}` : ""}`;

          return (
            <g key={pt.turn_id}>
              <title>{tip}</title>
              <rect
                x={cx - barW / 2}
                y={barY}
                width={barW}
                height={barH}
                rx={2}
                className={
                  pt.hit_count === 0
                    ? "prose-trend-bar is-clean"
                    : pt.hit_count >= 3
                      ? "prose-trend-bar is-high"
                      : "prose-trend-bar is-hit"
                }
              />
              {pt.has_auto_guidance && (
                <circle
                  cx={cx}
                  cy={height - 7}
                  r={3}
                  className="prose-trend-marker is-auto"
                />
              )}
              {pt.has_manual_guidance && (
                <circle
                  cx={pt.has_auto_guidance ? cx + 4.5 : cx}
                  cy={height - 7}
                  r={2.8}
                  className="prose-trend-marker is-manual"
                />
              )}
            </g>
          );
        })}

        <polyline
          fill="none"
          points={mattrPoints}
          className="prose-trend-mattr-line"
        />
      </svg>
    </div>
  );
};
