import React from "react";
import { User, Users } from "lucide-react";
import type { MapOccupantItem, MapTransitUnit } from "../../../utils/mapPresence";

export interface MapOccupantsSectionProps {
  title?: string;
  occupants?: readonly MapOccupantItem[];
  transitUnits?: readonly MapTransitUnit[];
  showLocationNames?: boolean;
}

export const MapOccupantsSection: React.FC<MapOccupantsSectionProps> = ({
  title = "Visible Occupants",
  occupants = [],
  transitUnits = [],
  showLocationNames = false,
}) => {
  if (occupants.length === 0 && transitUnits.length === 0) return null;

  const totalCount =
    occupants.length +
    transitUnits.reduce((sum, u) => sum + Math.max(1, u.memberIds.length), 0);
  const IconComp = totalCount >= 2 ? Users : User;

  return (
    <div className="map-occupants-box" data-testid="map-drawer-occupants">
      <div className="map-occupants-header">
        <IconComp size={12} color="var(--emerald-fg)" />
        <span>
          {title} ({totalCount})
        </span>
      </div>
      <div className="map-occupants-list">
        {occupants.map((occ) => (
          <div key={`occ-${occ.id}-${occ.locationId}`} className="map-occupants-row">
            <span className="map-occupants-name">{occ.name}</span>
            {(occ.inTransit && occ.transitLabel) ? (
              <span className="map-occupants-meta">{occ.transitLabel}</span>
            ) : (
              <>
                {showLocationNames && occ.locationName && (
                  <span className="map-occupants-meta">@ {occ.locationName}</span>
                )}
                {occ.partyName && (
                  <span className="map-occupants-meta">({occ.partyName})</span>
                )}
              </>
            )}
          </div>
        ))}
        {transitUnits.map((unit) => (
          <div key={`tr-${unit.unitKind}-${unit.unitId}`} className="map-occupants-row">
            <span className="map-occupants-name">{unit.summaryLabel}</span>
          </div>
        ))}
      </div>
    </div>
  );
};
