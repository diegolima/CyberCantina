import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Anchor,
  DoorOpen,
  GitBranch,
  Lock,
  RotateCcw,
  UserCheck,
  X,
} from "lucide-react";
import type {
  LocationContainer,
  LocationEdge,
  LocationNode,
  LocationOverrideOptions,
  UseMagicWandReturn,
  WorldMediaItem,
  WorldPromptContext,
} from "../../../types";
import { LocationOverrideButton } from "../../inspector/LocationOverrideButton";
import { MagicWandButton } from "../../MagicWandButton";
import { TagChipsInput } from "../../TagChipsInput";
import { formatDistanceCompact } from "../../../utils/spatialDistance";
import { resolveMapIconComponent } from "../mapIcons";
import {
  getValidAnchorCandidates,
  type ConsistencyReport,
} from "../spatialConsistency";
import { MapEntityImageSection } from "./MapEntityImageSection";
import { MapIconPicker } from "./MapIconPickerPopover";
import { MapOccupantsSection } from "./MapOccupantsSection";
import type { MapOccupantItem } from "../../../utils/mapPresence";

export interface LocationInspectorFormProps {
  mode: "editor" | "campaign";
  unlockLore: boolean;
  selectedLocation: LocationNode;
  containers: LocationContainer[];
  allLocations: LocationNode[];
  allEdges: LocationEdge[];
  dynamicPortalIds: Set<string>;
  activeLocId?: string;
  worldContext?: WorldPromptContext;
  consistencyReport: ConsistencyReport | null;
  coLocatedPartyNpcs: Array<{ id: string; name: string }>;
  isMutatingLocked: boolean;
  isLocStructuralLocked: boolean;
  isLocNarrativeLocked: boolean;
  isLocationSavedInDb: boolean;
  isSecretOnlyCharStart: boolean;
  usedIconKeys: string[];
  worldMedia: WorldMediaItem[];
  defaultStartingChars?: readonly string[];
  isOverriding: boolean;
  summaryWand: UseMagicWandReturn;
  descriptionWand: UseMagicWandReturn;
  tagsWand: UseMagicWandReturn;
  onClose: () => void;
  onPatchLocation: (locId: string, patch: Partial<LocationNode>) => void;
  onResetCoordinates: (kind: "location" | "container", id: string) => void;
  onOverrideLocation?: (
    locationId: string,
    options?: LocationOverrideOptions
  ) => Promise<void> | void;
  onOpenIconBrowser?: (req: {
    targetKind: "location" | "container";
    targetId: string;
    kind: "location" | "hub" | "container";
    depth?: 1 | 2 | 3 | 4;
    currentIconKey?: string | null;
    name?: string;
    tags?: string[];
  }) => void;
  onOpenLightbox: (img: {
    url: string;
    label: string;
    videoUrl?: string | null;
    videoMimeType?: string | null;
  }) => void;
  occupants?: readonly MapOccupantItem[];
  footer: React.ReactNode;
}

export const LocationInspectorForm: React.FC<LocationInspectorFormProps> = ({
  mode,
  unlockLore,
  selectedLocation,
  containers,
  allLocations,
  allEdges,
  dynamicPortalIds,
  activeLocId,
  worldContext,
  consistencyReport,
  coLocatedPartyNpcs,
  isMutatingLocked,
  isLocStructuralLocked,
  isLocNarrativeLocked,
  isLocationSavedInDb,
  isSecretOnlyCharStart,
  usedIconKeys,
  worldMedia,
  defaultStartingChars = [],
  isOverriding,
  summaryWand,
  descriptionWand,
  tagsWand,
  onClose,
  onPatchLocation,
  onResetCoordinates,
  onOverrideLocation,
  onOpenIconBrowser,
  onOpenLightbox,
  occupants = [],
  footer,
}) => {
  const [nameDraft, setNameDraft] = useState(selectedLocation.name);
  useEffect(() => {
    setNameDraft(selectedLocation.name);
  }, [selectedLocation.id, selectedLocation.name]);

  const isAnchor = selectedLocation.id === activeLocId;
  const isPortal = dynamicPortalIds.has(selectedLocation.id);
  const parentCont = selectedLocation.container_id
    ? containers.find((c) => c.id === selectedLocation.container_id)
    : null;
  const hasCoords =
    selectedLocation.ui_x != null && selectedLocation.ui_y != null;
  const LocIcon = resolveMapIconComponent(
    selectedLocation.icon,
    selectedLocation.is_hub ? "hub" : "location"
  );

  return (
    <div
      aria-label="Map Element Details"
      className="map-details-drawer"
      style={{
        background: "var(--bg-card)",
        borderRadius: 8,
        border: "1px solid var(--border-subtle)",
        padding: 14,
        display: "flex",
        flexDirection: "column",
        gap: 11,
        overflowY: "auto",
        minHeight: 0,
        height: "100%",
        maxHeight: "100%",
      }}
    >
      {/* Top Status & Badges */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "flex-start",
          gap: 6,
        }}
      >
        <div style={{ display: "flex", flexWrap: "wrap", gap: 4, alignItems: "center" }}>
          <span
            className="badge"
            style={{
              fontSize: "0.65rem",
              color: isAnchor ? "#fbbf24" : "var(--accent-cyan)",
              borderColor: isAnchor
                ? "rgba(245, 158, 11, 0.45)"
                : "rgba(6, 182, 212, 0.35)",
            }}
          >
            {isAnchor
              ? mode === "campaign"
                ? "Current Scene"
                : "Starting Hub"
              : selectedLocation.is_starting_location
              ? "Starting Hub"
              : "Location (L0)"}
          </span>

          {selectedLocation.is_hub && (
            <span
              className="badge"
              style={{
                fontSize: "0.62rem",
                color: "#c084fc",
                borderColor: "rgba(168, 85, 247, 0.45)",
              }}
            >
              <GitBranch size={10} style={{ marginRight: 3 }} /> Passage Hub
            </span>
          )}

          {(mode === "editor" || unlockLore) &&
            Boolean(selectedLocation.is_character_starting_location) &&
            !selectedLocation.is_starting_location && (
              <span
                className="badge"
                style={{
                  fontSize: "0.62rem",
                  color: "#34d399",
                  borderColor: "rgba(16, 185, 129, 0.45)",
                }}
              >
                <UserCheck size={10} style={{ marginRight: 3 }} /> Character Spawn
              </span>
            )}

          {isPortal && (
            <span
              className="badge"
              style={{
                fontSize: "0.62rem",
                color: "#22d3ee",
                borderColor: "rgba(6, 182, 212, 0.45)",
              }}
            >
              <DoorOpen size={10} style={{ marginRight: 3 }} /> [Entry/Exit Portal]
            </span>
          )}

          {mode === "campaign" && (
            <span
              className="badge"
              style={{
                fontSize: "0.62rem",
                color: selectedLocation.is_visited ? "#fcd34d" : "#94a3b8",
                borderColor: selectedLocation.is_visited
                  ? "rgba(245, 158, 11, 0.4)"
                  : "rgba(148, 163, 184, 0.3)",
              }}
            >
              {selectedLocation.is_visited ? "Visited" : "Unvisited"}
            </span>
          )}
        </div>

        <button
          type="button"
          className="btn"
          style={{ padding: "2px 7px", fontSize: "0.68rem" }}
          onClick={onClose}
          aria-label="Close details"
        >
          <X size={12} />
        </button>
      </div>

      {mode === "campaign" && !isAnchor && onOverrideLocation && isLocationSavedInDb && (
        <LocationOverrideButton
          targetLocationId={selectedLocation.id}
          targetLocationName={selectedLocation.name}
          coLocatedPartyNpcs={coLocatedPartyNpcs}
          disabled={isOverriding || isMutatingLocked}
          isPending={isOverriding}
          compact
          onOverride={onOverrideLocation}
        />
      )}

      {mode === "campaign" && <MapOccupantsSection occupants={occupants} />}

      {mode === "campaign" && selectedLocation.is_visited && (
        <div
          style={{
            fontSize: "0.7rem",
            color: "#fcd34d",
            background: "rgba(245, 158, 11, 0.1)",
            border: "1px solid rgba(245, 158, 11, 0.3)",
            borderRadius: 5,
            padding: "5px 8px",
            display: "flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          <Lock size={12} />
          Visited location — narrative fields are locked for history consistency. Icon &amp; position remain editable.
        </div>
      )}

      {/* Icon Picker & Coordinates (Cosmetic — always editable) */}
      <div className="field-group" style={{ gap: 4 }}>
        <label style={{ fontSize: "0.71rem" }}>Location Icon (Cosmetic)</label>
        <MapIconPicker
          currentIconKey={selectedLocation.icon}
          kind={selectedLocation.is_hub ? "hub" : "location"}
          genre={worldContext?.genre}
          elementName={selectedLocation.name}
          elementTags={selectedLocation.environmental_tags}
          usedIconKeys={usedIconKeys}
          disabled={isMutatingLocked}
          onSelect={(iconKey) =>
            onPatchLocation(selectedLocation.id, { icon: iconKey })
          }
          onOpenBrowser={
            onOpenIconBrowser
              ? () =>
                  onOpenIconBrowser({
                    targetKind: "location",
                    targetId: selectedLocation.id,
                    kind: selectedLocation.is_hub ? "hub" : "location",
                    currentIconKey: selectedLocation.icon,
                    name: selectedLocation.name,
                    tags: selectedLocation.environmental_tags,
                  })
              : undefined
          }
        />
      </div>

      <MapEntityImageSection
        mode={mode}
        entityName={selectedLocation.name}
        imageMediaId={selectedLocation.image_media_id}
        imageUrl={selectedLocation.image_url}
        imageLabel={selectedLocation.image_label}
        videoUrl={selectedLocation.video_url}
        videoMimeType={selectedLocation.video_mime_type}
        isVisited={Boolean(selectedLocation.is_visited)}
        isDisabled={Boolean(isMutatingLocked)}
        worldMedia={worldMedia}
        onSelectMedia={(item) =>
          onPatchLocation(selectedLocation.id, {
            image_media_id: item ? item.id : null,
            image_url: item ? item.url : null,
            image_label: item ? item.label : null,
            video_url: item ? item.video_url ?? null : null,
            video_mime_type: item ? item.video_mime_type ?? null : null,
          })
        }
        onEnlarge={(url, label, videoUrl, videoMimeType) =>
          onOpenLightbox({ url, label, videoUrl, videoMimeType })
        }
      />

      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          fontSize: "0.7rem",
          color: "var(--text-muted)",
          background: "var(--bg-panel)",
          padding: "5px 8px",
          borderRadius: 5,
          border: "1px solid var(--border-subtle)",
        }}
      >
        <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
          <LocIcon size={12} color="var(--accent-cyan)" />
          {hasCoords
            ? `Pinned (${Math.round(selectedLocation.ui_x!)}, ${Math.round(selectedLocation.ui_y!)})`
            : "Auto-layout position"}
        </span>
        {hasCoords && !isMutatingLocked && (
          <button
            type="button"
            className="btn"
            style={{ padding: "1px 6px", fontSize: "0.66rem" }}
            onClick={() => onResetCoordinates("location", selectedLocation.id)}
          >
            <RotateCcw size={10} /> Auto-Place
          </button>
        )}
      </div>

      {parentCont && (
        <div
          style={{
            fontSize: "0.71rem",
            color: "var(--text-secondary)",
            background: "var(--bg-panel)",
            padding: "5px 8px",
            borderRadius: 5,
            border: "1px solid var(--border-subtle)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          <span>
            Inside: <strong style={{ color: "#fbbf24" }}>{parentCont.name}</strong> (L{parentCont.depth})
          </span>
        </div>
      )}

      {/* External Spatial Anchor (for containerized Level 0 locations in World Editor & GM Mode) */}
      {selectedLocation.container_id && (mode === "editor" || unlockLore) && (() => {
        const candidates = getValidAnchorCandidates(
          selectedLocation,
          containers,
          allLocations,
          allEdges
        );
        const anchorRes =
          consistencyReport?.anchorResolutions[selectedLocation.id] ?? null;
        const currentAnchorId = selectedLocation.anchor_location_id ?? "";
        const anchorTargetName =
          allLocations.find((l) => l.id === currentAnchorId)?.name ?? null;
        return (
          <div className="map-anchor-picker-card" data-testid="location-anchor-picker">
            <div className="map-anchor-picker-header">
              <label htmlFor="location-anchor-select" className="map-anchor-picker-label">
                <Anchor size={11} color="#22d3ee" /> External Spatial Anchor
              </label>
              {currentAnchorId && !isMutatingLocked && (
                <button
                  type="button"
                  className="btn"
                  style={{ padding: "1px 6px", fontSize: "0.64rem" }}
                  onClick={() =>
                    onPatchLocation(selectedLocation.id, {
                      anchor_location_id: null,
                    })
                  }
                >
                  Clear
                </button>
              )}
            </div>
            <select
              id="location-anchor-select"
              aria-label="External spatial anchor"
              className="field-input field-input--compact field-input--cyan"
              disabled={isMutatingLocked}
              value={currentAnchorId}
              onChange={(e) =>
                onPatchLocation(selectedLocation.id, {
                  anchor_location_id: e.target.value || null,
                })
              }
            >
              <option value="">None (Free-floating inside container)</option>
              {candidates.connected.length > 0 && (
                <optgroup label="Connected External Locations">
                  {candidates.connected.map((c) => (
                    <option key={c.location.id} value={c.location.id}>
                      {c.location.name} ({c.breadcrumb} · {formatDistanceCompact(c.edge.distance_meters)})
                    </option>
                  ))}
                </optgroup>
              )}
              {candidates.other.length > 0 && (
                <optgroup label="Other External Locations">
                  {candidates.other.map((c) => (
                    <option key={c.location.id} value={c.location.id}>
                      {c.location.name} ({c.breadcrumb})
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
            {currentAnchorId && (
              <div className="map-anchor-picker-summary">
                {anchorRes?.valid ? (
                  anchorRes.viaEdgeId ? (
                    anchorRes.viaNonEuclidean ? (
                      <>Pinned to <strong>{anchorRes.anchorLocationName}</strong> (0m offset · Non-Euclidean link)</>
                    ) : anchorRes.viaVertical ? (
                      <>Pinned to <strong>{anchorRes.anchorLocationName}</strong> (0m horizontal · vertical {anchorRes.viaDistanceMeters}m)</>
                    ) : (
                      <>Pinned to <strong>{anchorRes.anchorLocationName}</strong> ({anchorRes.viaDirection} {anchorRes.viaDistanceMeters}m)</>
                    )
                  ) : (
                    <>Pinned to <strong>{anchorRes.anchorLocationName}</strong> (co-located reference)</>
                  )
                ) : anchorRes && !anchorRes.valid ? (
                  <span style={{ color: "#fda4af" }}>{anchorRes.reason}</span>
                ) : (
                  <>Pinned to <strong>{anchorTargetName ?? currentAnchorId}</strong></>
                )}
              </div>
            )}
          </div>
        );
      })()}

      {/* Name */}
      <div className="field-group" style={{ gap: 4 }}>
        <label style={{ fontSize: "0.72rem" }}>Location Name</label>
        <input
          className="field-input"
          disabled={isLocNarrativeLocked}
          value={nameDraft}
          onChange={(e) => {
            const nextVal = e.target.value;
            setNameDraft(nextVal);
            if (nextVal.trim() !== "") {
              onPatchLocation(selectedLocation.id, { name: nextVal });
            }
          }}
          onBlur={() => {
            if (nameDraft.trim() === "") {
              setNameDraft(selectedLocation.name);
            }
          }}
        />
      </div>

      {/* Role toggles */}
      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
        <label
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 5,
            fontSize: "0.72rem",
            cursor: isLocStructuralLocked ? "not-allowed" : "pointer",
            color: selectedLocation.is_hub ? "#c084fc" : "var(--text-secondary)",
          }}
        >
          <input
            type="checkbox"
            disabled={isLocStructuralLocked}
            checked={Boolean(selectedLocation.is_hub)}
            onChange={(e) =>
              onPatchLocation(selectedLocation.id, { is_hub: e.target.checked })
            }
          />
          Passage Hub
        </label>

        {selectedLocation.container_id && (
          <label
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
              fontSize: "0.72rem",
              cursor: isMutatingLocked ? "not-allowed" : "pointer",
              color: selectedLocation.is_entry_exit
                ? "var(--accent-cyan)"
                : "var(--text-secondary)",
            }}
          >
            <input
              type="checkbox"
              disabled={isMutatingLocked}
              checked={Boolean(selectedLocation.is_entry_exit)}
              onChange={(e) =>
                onPatchLocation(selectedLocation.id, {
                  is_entry_exit: e.target.checked,
                })
              }
            />
            Entry/Exit Portal
          </label>
        )}

        {mode === "editor" && (
          <label
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
              fontSize: "0.72rem",
              cursor:
                isMutatingLocked || selectedLocation.is_starting_location
                  ? "not-allowed"
                  : "pointer",
              color: selectedLocation.is_character_starting_location
                ? "#34d399"
                : "var(--text-secondary)",
              opacity: selectedLocation.is_starting_location ? 0.55 : 1,
            }}
            title={
              selectedLocation.is_starting_location
                ? "The player's Starting Location is already available as the default spawn."
                : "Allow placing characters here during New Campaign setup."
            }
          >
            <input
              type="checkbox"
              disabled={isMutatingLocked || selectedLocation.is_starting_location}
              checked={
                Boolean(selectedLocation.is_character_starting_location) &&
                !selectedLocation.is_starting_location
              }
              onChange={(e) =>
                onPatchLocation(selectedLocation.id, {
                  is_character_starting_location: e.target.checked,
                })
              }
            />
            Character Starting Location
          </label>
        )}
      </div>

      {mode === "editor" && defaultStartingChars.length > 0 && (
        <div
          role="note"
          style={{
            padding: "6px 9px",
            borderRadius: 6,
            fontSize: "0.71rem",
            lineHeight: 1.4,
            background: "rgba(16, 185, 129, 0.08)",
            border: "1px solid rgba(16, 185, 129, 0.28)",
            color: "var(--text-secondary)",
          }}
        >
          Default starting location for:{" "}
          <strong style={{ color: "#34d399" }}>
            {defaultStartingChars.join(", ")}
          </strong>
          . Unchecking or deleting this room clears their default on save.
        </div>
      )}

      {isSecretOnlyCharStart && (
          <div
            role="status"
            style={{
              display: "flex",
              alignItems: "flex-start",
              gap: 7,
              padding: "7px 9px",
              borderRadius: 6,
              fontSize: "0.71rem",
              lineHeight: 1.4,
              background: "rgba(245, 158, 11, 0.1)",
              border: "1px solid rgba(245, 158, 11, 0.35)",
              color: "var(--accent-amber)",
            }}
          >
            <AlertTriangle size={13} style={{ flexShrink: 0, marginTop: 1 }} />
            <span>
              This Character Starting Location is unreachable or only reachable via
              secret passages from the player&apos;s Starting Hub.
            </span>
          </div>
        )}

      {/* Summary + Compact Magic Wand */}
      <div className="field-group" style={{ gap: 4 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 6,
          }}
        >
          <label style={{ fontSize: "0.72rem", margin: 0 }}>
            1-Sentence Exit Hook / Summary
          </label>
          <MagicWandButton
            wand={summaryWand}
            isInputEmpty={!(selectedLocation.summary || "").trim()}
            isSlashCommand={false}
            variant="compact"
            compactLabel="Draft Summary"
            iconAccent="amber"
          />
        </div>
        <input
          className="field-input"
          disabled={isLocNarrativeLocked}
          value={selectedLocation.summary || ""}
          placeholder="Brief hook visible from adjacent locations..."
          onChange={(e) =>
            onPatchLocation(selectedLocation.id, { summary: e.target.value })
          }
        />
      </div>

      {/* Sensory Description + Compact Magic Wand */}
      <div className="field-group" style={{ gap: 4 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 6,
          }}
        >
          <label style={{ fontSize: "0.72rem", margin: 0 }}>Sensory Description</label>
          <MagicWandButton
            wand={descriptionWand}
            isInputEmpty={!selectedLocation.description.trim()}
            isSlashCommand={false}
            variant="compact"
            compactLabel="Enrich Description"
            iconAccent="amber"
          />
        </div>
        <textarea
          className="field-textarea"
          rows={4}
          disabled={isLocNarrativeLocked}
          value={selectedLocation.description}
          onChange={(e) =>
            onPatchLocation(selectedLocation.id, { description: e.target.value })
          }
        />
      </div>

      {/* Environmental Tags + Compact Magic Wand */}
      <div className="field-group" style={{ gap: 4 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 6,
          }}
        >
          <label style={{ fontSize: "0.72rem", margin: 0 }}>Environmental Tags</label>
          <MagicWandButton
            wand={tagsWand}
            isInputEmpty={selectedLocation.environmental_tags.length === 0}
            isSlashCommand={false}
            variant="compact"
            compactLabel="Suggest Tags"
            iconAccent="violet"
          />
        </div>
        <TagChipsInput
          value={selectedLocation.environmental_tags}
          disabled={isLocNarrativeLocked}
          placeholder="e.g. dim, noisy, neon, smoke"
          accentVariant="cyan"
          onChange={(tags) =>
            onPatchLocation(selectedLocation.id, { environmental_tags: tags })
          }
        />
      </div>

      {/* Starting Message */}
      {(selectedLocation.is_starting_location || selectedLocation.starting_message) && (
        <div className="field-group" style={{ gap: 4 }}>
          <label style={{ fontSize: "0.72rem" }}>Starting Message (Turn 0 Atmosphere)</label>
          <textarea
            className="field-textarea"
            rows={2}
            disabled={isLocStructuralLocked}
            value={selectedLocation.starting_message ?? ""}
            placeholder="Opening prose when starting a campaign here..."
            onChange={(e) =>
              onPatchLocation(selectedLocation.id, {
                starting_message: e.target.value,
              })
            }
          />
        </div>
      )}
      {footer}
    </div>
  );
};
