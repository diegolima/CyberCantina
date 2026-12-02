import React from "react";
import { Globe } from "lucide-react";

export interface CharacterWorldBadgeProps {
  worldId: string;
  worldName: string;
  active?: boolean;
  compact?: boolean;
  onToggle?: (worldId: string) => void;
}

/**
 * Derived clickable cyan world chip rendered on character rows/cards.
 */
export const CharacterWorldBadge: React.FC<CharacterWorldBadgeProps> = ({
  worldId,
  worldName,
  active = false,
  compact = false,
  onToggle,
}) => {
  const actionLabel = active
    ? `Clear world filter: ${worldName}`
    : `Filter by world: ${worldName}`;

  return (
    <button
      type="button"
      className={[
        "character-world-badge",
        compact ? "character-world-badge--compact" : "",
        active ? "is-active" : "",
      ]
        .filter(Boolean)
        .join(" ")}
      aria-pressed={active}
      aria-label={actionLabel}
      title={actionLabel}
      onClick={(e) => {
        e.stopPropagation();
        onToggle?.(worldId);
      }}
    >
      <Globe size={compact ? 10 : 11} style={{ flexShrink: 0 }} />
      <span className="character-world-badge-label">{worldName}</span>
    </button>
  );
};
