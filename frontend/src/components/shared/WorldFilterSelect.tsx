import React from "react";
import {
  type CharacterWorldFilterOptions,
  type CharacterWorldFilterValue,
  STANDALONE_WORLD_FILTER,
} from "../../utils/characterWorldFilter";

export interface WorldFilterSelectProps {
  value: CharacterWorldFilterValue;
  options: CharacterWorldFilterOptions;
  onChange: (next: CharacterWorldFilterValue) => void;
  highlightedWorldId?: string;
  compact?: boolean;
}

/**
 * Compact world-association filter dropdown for character lists.
 * Hidden automatically when no characters in the list belong to a world.
 */
export const WorldFilterSelect: React.FC<WorldFilterSelectProps> = ({
  value,
  options,
  onChange,
  highlightedWorldId,
  compact = false,
}) => {
  if (!options.hasAnyWorldAssociation) {
    return null;
  }

  return (
    <select
      className={[
        "world-filter-select",
        compact ? "world-filter-select--compact" : "",
      ]
        .filter(Boolean)
        .join(" ")}
      aria-label="Filter characters by world"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">All worlds</option>
      {options.worlds.map((w) => (
        <option key={w.id} value={w.id}>
          {w.name}
          {w.id === highlightedWorldId ? " (Selected)" : ""} ({w.count})
        </option>
      ))}
      {options.standaloneCount > 0 && (
        <option value={STANDALONE_WORLD_FILTER}>
          Standalone ({options.standaloneCount})
        </option>
      )}
    </select>
  );
};
