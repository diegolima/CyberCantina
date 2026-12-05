import React, { useEffect, useState } from "react";
import { MapPin } from "lucide-react";
import type { LocationContainer, LocationEdge, LocationNode } from "../../../types";
import { MapLocationPickerModal } from "../../map/MapLocationPickerModal";

const EMPTY_CONTAINERS: LocationContainer[] = [];
const EMPTY_EDGES: LocationEdge[] = [];
const EMPTY_IDS: string[] = [];

export interface CampaignCharacterRelocateRowProps {
  characterId: string;
  characterName: string;
  currentLocationId: string;
  partyRole?: "player_party" | "npc_leader" | "npc_party" | null;
  partyName?: string | null;
  locations: LocationNode[];
  containers?: LocationContainer[];
  edges?: LocationEdge[];
  revealedEdgeIds?: string[];
  visitedLocationIds?: string[];
  unlockLore?: boolean;
  playerLocationId?: string | null;
  isMutatingLocked: boolean;
  onRelocateCharacter: (
    characterId: string,
    locationId: string
  ) => Promise<void> | void;
}

export const CampaignCharacterRelocateRow: React.FC<
  CampaignCharacterRelocateRowProps
> = ({
  characterId,
  characterName,
  currentLocationId,
  partyRole = null,
  partyName = null,
  locations,
  containers = EMPTY_CONTAINERS,
  edges = EMPTY_EDGES,
  revealedEdgeIds = EMPTY_IDS,
  visitedLocationIds = EMPTY_IDS,
  unlockLore = false,
  playerLocationId = null,
  isMutatingLocked,
  onRelocateCharacter,
}) => {
  const [pickerOpen, setPickerOpen] = useState(false);
  const [isRelocating, setIsRelocating] = useState(false);

  useEffect(() => {
    setPickerOpen(false);
  }, [characterId]);

  const warningBanner = partyRole ? (
    <>
      Moving <strong>{characterName}</strong> to another location removes them from{" "}
      <strong>{partyName || "their party"}</strong>.
    </>
  ) : undefined;

  return (
    <div
      style={{
        marginTop: 10,
        paddingTop: 10,
        borderTop: "1px solid var(--border-subtle)",
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: 8,
        flexWrap: "wrap",
      }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
        <span style={{ fontSize: "0.76rem", fontWeight: 600 }}>
          Relocate Character (Override)
        </span>
        {partyRole && (
          <span style={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
            Moving away from their current room removes them from{" "}
            {partyName || "their party"}.
          </span>
        )}
      </div>
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        disabled={isMutatingLocked || isRelocating}
        onClick={() => setPickerOpen(true)}
        aria-label={`Relocate ${characterName} on map`}
      >
        <MapPin size={12} />
        {isRelocating ? "Moving..." : "Move…"}
      </button>
      <MapLocationPickerModal
        isOpen={pickerOpen}
        pickerMode="single"
        title={`Relocate ${characterName}`}
        confirmLabel="Move Here"
        warningBanner={warningBanner}
        disallowOriginConfirmation={true}
        originLocationId={currentLocationId}
        playerLocationId={playerLocationId ?? currentLocationId}
        initialSelectedLocationIds={currentLocationId ? [currentLocationId] : EMPTY_IDS}
        locations={locations}
        containers={containers}
        edges={edges}
        unlockLore={unlockLore}
        revealedEdgeIds={revealedEdgeIds}
        visitedLocationIds={visitedLocationIds}
        onConfirmSingle={async (locId) => {
          setPickerOpen(false);
          if (!locId || locId === currentLocationId) return;
          setIsRelocating(true);
          try {
            await onRelocateCharacter(characterId, locId);
          } finally {
            setIsRelocating(false);
          }
        }}
        onCancel={() => setPickerOpen(false)}
      />
    </div>
  );
};
