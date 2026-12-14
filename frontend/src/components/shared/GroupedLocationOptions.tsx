import React, { useMemo } from "react";
import type { LocationContainer, LocationNode } from "../../types";
import { buildGroupedLocationOptions } from "../../utils/locationGrouping";

export interface GroupedLocationOptionsProps {
  locations: readonly LocationNode[];
  containers?: readonly LocationContainer[];
  formatOptionLabel?: (loc: LocationNode) => string;
  topLevelGroupLabel?: string;
}

/** Render `<option>` items grouped by immediate container `<optgroup>` when containers are present. */
export const GroupedLocationOptions: React.FC<GroupedLocationOptionsProps> = ({
  locations,
  containers,
  formatOptionLabel,
  topLevelGroupLabel = "Top-Level / Standalone",
}) => {
  const { hasContainers, groups, topLevelLocations } = useMemo(
    () => buildGroupedLocationOptions(locations, containers),
    [locations, containers]
  );

  const renderOption = (loc: LocationNode) => (
    <option key={loc.id} value={loc.id}>
      {formatOptionLabel ? formatOptionLabel(loc) : loc.name}
    </option>
  );

  if (!hasContainers) {
    return <>{locations.map(renderOption)}</>;
  }

  return (
    <>
      {groups.map((group) => (
        <optgroup key={group.containerId} label={group.label}>
          {group.locations.map(renderOption)}
        </optgroup>
      ))}
      {topLevelLocations.length > 0 && (
        <optgroup label={topLevelGroupLabel}>
          {topLevelLocations.map(renderOption)}
        </optgroup>
      )}
    </>
  );
};
