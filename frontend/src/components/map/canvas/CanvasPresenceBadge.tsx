import React from "react";
import { User, Users } from "lucide-react";

export interface CanvasPresenceBadgeProps {
  x: number;
  y: number;
  count: number;
  isGroup?: boolean;
  tooltip: string;
  variant?: "circle" | "pill";
  isHighlighted?: boolean;
  dataTestAttr?: Record<string, string | undefined>;
}

export const CanvasPresenceBadge: React.FC<CanvasPresenceBadgeProps> = ({
  x,
  y,
  count,
  isGroup,
  tooltip,
  variant = "circle",
  isHighlighted = false,
  dataTestAttr = {},
}) => {
  if (count <= 0) return null;
  const showGroup = isGroup ?? count >= 2;
  const IconComp = showGroup ? Users : User;

  if (variant === "pill") {
    const pillW = count >= 10 ? 31 : 26;
    const pillH = 14;
    return (
      <g
        data-occupant-kind={showGroup ? "group" : "single"}
        data-occupant-count={count}
        {...dataTestAttr}
      >
        <title>{tooltip}</title>
        {isHighlighted && (
          <rect
            x={x - pillW / 2 - 2.5}
            y={y - pillH / 2 - 2.5}
            width={pillW + 5}
            height={pillH + 5}
            rx={6}
            fill="none"
            stroke="var(--accent-emerald)"
            strokeWidth={1.8}
            className="map-focus-highlight-ring"
            pointerEvents="none"
          />
        )}
        <rect
          x={x - pillW / 2}
          y={y - pillH / 2}
          width={pillW}
          height={pillH}
          rx={4}
          fill="var(--bg-deep)"
          stroke="var(--accent-emerald)"
          strokeWidth={1.2}
        />
        <IconComp
          x={x - pillW / 2 + 3.5}
          y={y - 4.5}
          width={9}
          height={9}
          stroke="var(--emerald-fg)"
        />
        <text
          x={x - pillW / 2 + 15}
          y={y + 3}
          fill="var(--emerald-fg)"
          fontSize="8"
          fontWeight="700"
        >
          {count}
        </text>
      </g>
    );
  }

  return (
    <g
      data-occupant-kind={showGroup ? "group" : "single"}
      data-occupant-count={count}
      {...dataTestAttr}
    >
      <title>{tooltip}</title>
      {isHighlighted && (
        <circle
          cx={x}
          cy={y}
          r={10.5}
          fill="none"
          stroke="var(--accent-emerald)"
          strokeWidth={1.8}
          className="map-focus-highlight-ring"
          pointerEvents="none"
        />
      )}
      <circle
        cx={x}
        cy={y}
        r={7}
        fill="var(--bg-deep)"
        stroke="var(--accent-emerald)"
        strokeWidth={1.4}
      />
      <IconComp
        x={x - 4.5}
        y={y - 4.5}
        width={9}
        height={9}
        stroke="var(--emerald-fg)"
      />
    </g>
  );
};
