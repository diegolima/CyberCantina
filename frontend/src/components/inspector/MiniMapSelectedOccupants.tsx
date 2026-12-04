import React from "react";
import { User, Users } from "lucide-react";
import type { MapOccupantItem } from "../../utils/mapPresence";

export interface MiniMapSelectedOccupantsProps {
  occupants: readonly MapOccupantItem[];
}

export const MiniMapSelectedOccupants: React.FC<
  MiniMapSelectedOccupantsProps
> = ({ occupants }) => {
  if (occupants.length === 0) return null;
  const isGroup = occupants.length >= 2;
  const IconComp = isGroup ? Users : User;

  return (
    <div
      className="minimap-selected-occupants"
      data-testid="minimap-selected-occupants"
    >
      <span className="minimap-selected-occupants-label">
        <IconComp size={11} color="var(--emerald-fg)" />
        <span>Occupants ({occupants.length}):</span>
      </span>
      <span className="minimap-selected-occupants-names">
        {occupants
          .map((o) => (o.partyName ? `${o.name} (${o.partyName})` : o.name))
          .join(", ")}
      </span>
    </div>
  );
};
