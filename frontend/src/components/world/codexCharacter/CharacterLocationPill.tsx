import React from "react";
import { ArrowUpRight, MapPin } from "lucide-react";
import type {
  CharacterMapFocusTarget,
  MapExternalFocusIntent,
} from "../../../types";

export interface CharacterLocationPillProps {
  characterId: string;
  characterName: string;
  isPresent: boolean;
  isInTransit?: boolean;
  elsewhereLocationName?: string;
  mapFocusTarget?: CharacterMapFocusTarget | null;
  variant: "header" | "state";
  isCampaignMode?: boolean;
  onOpenOnMap?: (req: MapExternalFocusIntent) => void;
}

export const CharacterLocationPill: React.FC<CharacterLocationPillProps> = ({
  characterId,
  characterName,
  isPresent,
  isInTransit = false,
  elsewhereLocationName,
  mapFocusTarget = null,
  variant,
  isCampaignMode = false,
  onOpenOnMap,
}) => {
  const label =
    variant === "state"
      ? isPresent
        ? "Present in Active Scene"
        : isInTransit
        ? "In Transit"
        : `Elsewhere: ${elsewhereLocationName || "Unknown"}`
      : isPresent
      ? "Present"
      : isInTransit
      ? "In Transit"
      : `Elsewhere${elsewhereLocationName ? `: ${elsewhereLocationName}` : ""}`;

  const toneClass = isPresent ? "codex-badge--emerald" : "codex-badge--violet";
  const isClickable = Boolean(isCampaignMode && mapFocusTarget && onOpenOnMap);

  if (isClickable && mapFocusTarget && onOpenOnMap) {
    return (
      <button
        type="button"
        className={`badge ${toneClass} codex-location-pill-btn`}
        onClick={() =>
          onOpenOnMap({
            ...mapFocusTarget,
            highlightCharacterId: characterId,
          })
        }
        aria-label={`Show ${characterName} on Map`}
        title={`Show ${characterName} on Map (${label})`}
      >
        <MapPin size={variant === "state" ? 11 : 10} />
        <span>{label}</span>
        <ArrowUpRight
          size={variant === "state" ? 11 : 10}
          className="codex-location-pill-arrow"
          aria-hidden="true"
        />
      </button>
    );
  }

  return (
    <span className={`badge ${toneClass} codex-location-pill-static`}>
      <MapPin size={variant === "state" ? 11 : 10} />
      <span>{label}</span>
    </span>
  );
};
