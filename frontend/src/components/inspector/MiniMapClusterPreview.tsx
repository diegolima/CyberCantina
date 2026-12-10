import React from "react";
import { Compass, DoorOpen, Lock, Maximize2 } from "lucide-react";
import type { LocationNode, LocationOverrideOptions } from "../../types";
import type { VisibleMapPresenceModel } from "../../utils/mapPresence";
import {
  formatDistanceCompact,
  formatExitTravelPhrase,
} from "../../utils/spatialDistance";
import { resolveMapIconComponent } from "../map/mapIcons";
import { LocationOverrideButton } from "./LocationOverrideButton";
import { MiniMapSelectedOccupants } from "./MiniMapSelectedOccupants";
import type { MiniMapSlotGroup } from "./miniMapClusters";
import type { MiniMapOpenIntent } from "./miniMapGeometry";

export interface MiniMapClusterPreviewProps {
  group: MiniMapSlotGroup;
  activeLoc: LocationNode;
  miniDynamicPortalIds: Set<string>;
  coLocatedPartyNpcs: Array<{ id: string; name: string }>;
  isOverriding: boolean;
  onOverrideLocation?: (
    locationId: string,
    options?: LocationOverrideOptions
  ) => Promise<void> | void;
  handleOverrideClick: (
    targetLocId: string,
    options?: LocationOverrideOptions
  ) => Promise<void>;
  onSelectLocation: (locId: string) => void;
  handleOpenFullMap: (intent?: MiniMapOpenIntent) => void;
  mapPresence?: VisibleMapPresenceModel;
}

/**
 * Preview panel rendered directly below the Live Inspector minimap when the user
 * selects a `"N locations"` cluster node. Lets players inspect, jump to, or warp to
 * any grouped exit on that compass slot even when the collapsible Exits list is closed.
 */
export const MiniMapClusterPreview: React.FC<MiniMapClusterPreviewProps> = ({
  group,
  activeLoc,
  miniDynamicPortalIds,
  coLocatedPartyNpcs,
  isOverriding,
  onOverrideLocation,
  handleOverrideClick,
  onSelectLocation,
  handleOpenFullMap,
  mapPresence,
}) => (
  <div
    className="minimap-cluster-preview"
    data-minimap-cluster-preview={group.slot}
  >
    <div
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        gap: 6,
      }}
    >
      <div
        style={{
          fontSize: "0.82rem",
          fontWeight: 700,
          color: "var(--accent-cyan)",
          display: "flex",
          alignItems: "center",
          gap: 5,
          flexWrap: "wrap",
        }}
      >
        <Compass size={13} />
        <span>
          [{group.slot}] · {group.neighbors.length} Exits
        </span>
      </div>
      <div className="inspector-preview-actions">
        <button
          type="button"
          className="btn btn-ghost inspector-preview-focus-btn"
          onClick={() =>
            handleOpenFullMap({
              kind: "location",
              id: activeLoc.id,
            })
          }
          title={`Inspect ${activeLoc.name} exits on full map`}
          aria-label={`Inspect ${activeLoc.name} exits on full map`}
        >
          <Maximize2 size={11} />
        </button>
      </div>
    </div>

    <div className="minimap-cluster-list">
      {group.neighbors.map((nb) => {
        const IconComp = resolveMapIconComponent(nb.destination.icon, "location");
        const occupants =
          mapPresence?.stationaryByLocationId[nb.destination.id] ?? [];
        const isPortal = miniDynamicPortalIds.has(nb.destination.id);
        return (
          <div
            key={nb.edge_id}
            className="minimap-cluster-row"
            onClick={() => onSelectLocation(nb.destination.id)}
            style={{ cursor: "pointer" }}
          >
            <div className="minimap-cluster-row-head">
              <span className="minimap-cluster-row-title">
                <IconComp size={11} />
                <span>{nb.destination.name}</span>
                {isPortal && (
                  <span
                    className="badge"
                    style={{
                      fontSize: "0.58rem",
                      padding: "0 4px",
                      color: "#22d3ee",
                      borderColor: "rgba(6, 182, 212, 0.4)",
                    }}
                  >
                    <DoorOpen size={8} style={{ marginRight: 2 }} /> Portal
                  </span>
                )}
                {nb.destination.is_visited === false && (
                  <span
                    className="badge"
                    style={{
                      fontSize: "0.58rem",
                      padding: "0 4px",
                      color: "#94a3b8",
                    }}
                  >
                    Unvisited
                  </span>
                )}
              </span>
              {onOverrideLocation && (
                <div onClick={(e) => e.stopPropagation()}>
                  <LocationOverrideButton
                    targetLocationId={nb.destination.id}
                    targetLocationName={nb.destination.name}
                    coLocatedPartyNpcs={coLocatedPartyNpcs}
                    disabled={isOverriding}
                    isPending={isOverriding}
                    compact
                    onOverride={handleOverrideClick}
                  />
                </div>
              )}
            </div>
            <div className="minimap-cluster-row-meta">
              <span>
                {formatDistanceCompact(nb.distance_meters)} (
                {formatExitTravelPhrase(
                  nb.distance_meters,
                  nb.speed_modifier,
                  nb.travel_mode
                )}
                )
              </span>
              <span>· Via {nb.direction_label}</span>
              {nb.is_blocked && (
                <span style={{ color: "var(--accent-rose)" }}>
                  <Lock size={9} style={{ display: "inline" }} /> Blocked
                </span>
              )}
              {(nb.obstacles?.length ?? 0) > 0 && (
                <span style={{ color: "var(--accent-amber)" }}>
                  · {nb.obstacles.join(", ")}
                </span>
              )}
            </div>
            {occupants.length > 0 && (
              <MiniMapSelectedOccupants occupants={occupants} />
            )}
          </div>
        );
      })}
    </div>
  </div>
);
