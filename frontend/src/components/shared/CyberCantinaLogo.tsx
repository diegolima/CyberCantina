import React from "react";

export interface CyberCantinaLogoProps {
  size?: number;
  color?: string;
  coreColor?: string;
  className?: string;
  style?: React.CSSProperties;
}

/**
 * CyberCantina brand mark: a faceted hexagonal tavern lantern with
 * symmetrical inward circuit traces and a glowing diamond spark core.
 */
export const CyberCantinaLogo: React.FC<CyberCantinaLogoProps> = ({
  size = 20,
  color = "var(--accent-amber)",
  coreColor = "var(--accent-cyan)",
  className,
  style,
}) => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    width={size}
    height={size}
    viewBox="0 0 24 24"
    fill="none"
    stroke={color}
    strokeWidth={1.75}
    strokeLinecap="round"
    strokeLinejoin="round"
    className={className}
    style={style}
    aria-hidden="true"
  >
    {/* Top Hanging Ring */}
    <circle cx="12" cy="3.8" r="1.35" />
    {/* Top Faceted Hood */}
    <path d="M 10.6 5.4 L 5.8 8.2 L 18.2 8.2 L 13.4 5.4 Z" />
    {/* Main Closed Lantern Chamber & Tapered Funnel */}
    <path d="M 5.8 8.2 L 5.8 16.2 L 9.1 19.2 L 14.9 19.2 L 18.2 16.2 L 18.2 8.2" />
    <line x1="5.8" y1="16.2" x2="18.2" y2="16.2" />
    {/* Symmetrical Inward Circuit Traces */}
    <path d="M 5.8 12.2 L 7.5 12.2 L 8.8 13.9" strokeWidth={1.35} />
    <path d="M 18.2 12.2 L 16.5 12.2 L 15.2 13.9" strokeWidth={1.35} />
    {/* Pedestal Base */}
    <path d="M 9.1 19.2 L 7.9 21.3 L 16.1 21.3 L 14.9 19.2" />
    {/* Central 4-Point Spark & Cyan Diamond Core */}
    <path
      d="M 12 9.6 Q 12.45 11.75 14.6 12.2 Q 12.45 12.65 12 14.8 Q 11.55 12.65 9.4 12.2 Q 11.55 11.75 12 9.6 Z"
      fill={color}
      stroke="none"
    />
    <path
      d="M 12 11.1 L 13.1 12.2 L 12 13.3 L 10.9 12.2 Z"
      fill={coreColor}
      stroke="none"
    />
  </svg>
);
