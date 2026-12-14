import React from "react";
import {
  ArrowUpRight,
  Layers,
  Lock,
  LogIn,
  RotateCcw,
  Trash2,
  X,
} from "lucide-react";
import type {
  LocationContainer,
  LocationLoreNodeDraft,
  UseMagicWandReturn,
  WorldMediaItem,
  WorldPromptContext,
} from "../../../types";
import { MagicWandButton } from "../../MagicWandButton";
import { TagChipsInput } from "../../TagChipsInput";
import { resolveMapIconComponent } from "../mapIcons";
import { MapLoreSection } from "../MapLoreSection";
import type { ContainerSupernodeStats } from "./drawerTypes";
import { MapEntityImageSection } from "./MapEntityImageSection";
import { MapIconPicker } from "./MapIconPickerPopover";
import { MapOccupantsSection } from "./MapOccupantsSection";
import type { ContainerDepthOptionsResult } from "../topologySnapshotOps";
import type { MapOccupantItem } from "../../../utils/mapPresence";

export interface ContainerInspectorFormProps {
  mode: "editor" | "campaign";
  selectedContainer: LocationContainer;
  depthLabels: Record<1 | 2 | 3 | 4, string>;
  worldContext?: WorldPromptContext;
  usedIconKeys: string[];
  worldMedia: WorldMediaItem[];
  containerStats: ContainerSupernodeStats | null;
  parentContainerName: string | null;
  isMutatingLocked: boolean;
  isContVisited: boolean;
  isContNarrativeLocked: boolean;
  isLevel1ContainerSelected: boolean;
  isContainerSavedInDb: boolean;
  unlockLore: boolean;
  revealedLoreIds: readonly string[];
  descriptionWand: UseMagicWandReturn;
  tagsWand: UseMagicWandReturn;
  onClose: () => void;
  onPatchContainer: (contId: string, patch: Partial<LocationContainer>) => void;
  onResetCoordinates: (kind: "location" | "container", id: string) => void;
  onDrillIntoContainer: (contId: string) => void;
  onOpenIconBrowser?: (req: {
    targetKind: "location" | "container";
    targetId: string;
    kind: "location" | "container";
    depth?: 1 | 2 | 3 | 4;
    currentIconKey?: string | null;
    name?: string;
    tags?: string[];
  }) => void;
  onSaveCampaignContainerLore?: (
    containerId: string,
    drafts: LocationLoreNodeDraft[]
  ) => Promise<void> | void;
  onToggleLoreReveal?: (loreId: string, revealed: boolean) => Promise<void> | void;
  canMoveOutToParent?: (
    kind: "location" | "container",
    id: string
  ) => { allowed: boolean; reason?: string; parentLabel?: string };
  canDeleteContainer?: (contId: string) => { allowed: boolean; reason?: string };
  onMoveOutToParent?: (kind: "location" | "container", id: string) => void;
  onDeleteContainer?: (contId: string) => void;
  depthOptions?: ContainerDepthOptionsResult | null;
  onChangeContainerDepth?: (contId: string, nextDepth: 1 | 2 | 3 | 4) => void;
  onOpenLightbox: (img: {
    url: string;
    label: string;
    videoUrl?: string | null;
    videoMimeType?: string | null;
  }) => void;
  occupants?: readonly MapOccupantItem[];
}

export const ContainerInspectorForm: React.FC<ContainerInspectorFormProps> = ({
  mode,
  selectedContainer,
  depthLabels,
  worldContext,
  usedIconKeys,
  worldMedia,
  containerStats,
  parentContainerName,
  isMutatingLocked,
  isContVisited,
  isContNarrativeLocked,
  isLevel1ContainerSelected,
  isContainerSavedInDb,
  unlockLore,
  revealedLoreIds,
  descriptionWand,
  tagsWand,
  onClose,
  onPatchContainer,
  onResetCoordinates,
  onDrillIntoContainer,
  onOpenIconBrowser,
  onSaveCampaignContainerLore,
  onToggleLoreReveal,
  canMoveOutToParent,
  canDeleteContainer,
  onMoveOutToParent,
  onDeleteContainer,
  depthOptions = null,
  onChangeContainerDepth,
  onOpenLightbox,
  occupants = [],
}) => {
    const ContIcon = resolveMapIconComponent(
      selectedContainer.icon,
      "container",
      selectedContainer.depth
    );
    const hasCoords =
      selectedContainer.ui_x != null && selectedContainer.ui_y != null;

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
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}
        >
          <div
            style={{
              fontSize: "0.68rem",
              textTransform: "uppercase",
              letterSpacing: "0.06em",
              color: "#fbbf24",
              fontWeight: 700,
              display: "flex",
              alignItems: "center",
              gap: 5,
            }}
          >
            <Layers size={13} />
            Level {selectedContainer.depth} · {depthLabels[selectedContainer.depth]}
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

        <button
          type="button"
          className="btn btn-cyan"
          style={{ width: "100%", justifyContent: "center", padding: "7px 12px", fontSize: "0.78rem" }}
          onClick={() => onDrillIntoContainer(selectedContainer.id)}
        >
          <LogIn size={13} />
          Enter Container ➔
        </button>

        {mode === "campaign" && <MapOccupantsSection occupants={occupants} showLocationNames />}

        {mode === "editor" && depthOptions && (
          <div className="field-group" style={{ gap: 5 }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 6,
              }}
            >
              <label style={{ fontSize: "0.71rem", margin: 0 }}>
                Container Layer Level
              </label>
              <span style={{ fontSize: "0.69rem", color: "var(--amber-fg)" }}>
                L{selectedContainer.depth} · {depthLabels[selectedContainer.depth]}
              </span>
            </div>
            <div
              className="map-depth-segmented"
              role="group"
              aria-label="Container Layer Level"
            >
              {depthOptions.options.map((opt) => {
                const isActive = opt.depth === selectedContainer.depth;
                const isDisabled = isMutatingLocked || (!opt.allowed && !isActive);
                const tooltip =
                  opt.reason ?? `L${opt.depth} · ${depthLabels[opt.depth]}`;
                return (
                  <button
                    key={opt.depth}
                    type="button"
                    className={`btn map-depth-btn${isActive ? " is-active" : ""}`}
                    aria-pressed={isActive}
                    disabled={isDisabled}
                    title={tooltip}
                    onClick={() => {
                      if (!isActive && opt.allowed && !isMutatingLocked) {
                        onChangeContainerDepth?.(selectedContainer.id, opt.depth);
                      }
                    }}
                  >
                    L{opt.depth}
                  </button>
                );
              })}
            </div>
            <div className="map-depth-hint">{depthOptions.constraintHint}</div>
          </div>
        )}

        {/* Cosmetic Icon & Coords (Always editable unless turn busy) */}
        <div className="field-group" style={{ gap: 4 }}>
          <label style={{ fontSize: "0.71rem" }}>Container Icon (Cosmetic)</label>
          <MapIconPicker
            currentIconKey={selectedContainer.icon}
            kind="container"
            depth={selectedContainer.depth}
            genre={worldContext?.genre}
            elementName={selectedContainer.name}
            elementTags={selectedContainer.environmental_tags}
            usedIconKeys={usedIconKeys}
            disabled={isMutatingLocked}
            onSelect={(iconKey) =>
              onPatchContainer(selectedContainer.id, { icon: iconKey })
            }
            onOpenBrowser={
              onOpenIconBrowser
                ? () =>
                    onOpenIconBrowser({
                      targetKind: "container",
                      targetId: selectedContainer.id,
                      kind: "container",
                      depth: selectedContainer.depth,
                      currentIconKey: selectedContainer.icon,
                      name: selectedContainer.name,
                      tags: selectedContainer.environmental_tags,
                    })
                : undefined
            }
          />
        </div>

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
            <ContIcon size={12} color="#fbbf24" />
            {hasCoords
              ? `Pinned (${Math.round(selectedContainer.ui_x!)}, ${Math.round(selectedContainer.ui_y!)})`
              : "Auto-layout position"}
          </span>
          {hasCoords && !isMutatingLocked && (
            <button
              type="button"
              className="btn"
              style={{ padding: "1px 6px", fontSize: "0.66rem" }}
              onClick={() => onResetCoordinates("container", selectedContainer.id)}
            >
              <RotateCcw size={10} /> Reset
            </button>
          )}
        </div>

        {containerStats && (
          <div
            style={{
              display: "flex",
              gap: 8,
              flexWrap: "wrap",
              fontSize: "0.72rem",
              color: "var(--text-secondary)",
              background: "var(--bg-panel)",
              padding: "6px 9px",
              borderRadius: 6,
              border: "1px solid var(--border-subtle)",
            }}
          >
            <span>
              Locations: <strong>{containerStats.descendantLocationCount}</strong>
            </span>
            <span>·</span>
            <span>
              Portals: <strong>{containerStats.externalPortalsCount}</strong>
            </span>
            {containerStats.hasActivePlayer && (
              <span style={{ color: "var(--accent-amber)", fontWeight: 600 }}>
                {mode === "editor" ? "· Contains Starting Hub" : "· Party Present"}
              </span>
            )}
          </div>
        )}

        {isContNarrativeLocked && mode === "campaign" && (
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
            Contains visited locations — name, description, and tags are locked. Icon and coordinates remain editable.
          </div>
        )}

        <div className="field-group" style={{ gap: 4 }}>
          <label style={{ fontSize: "0.72rem" }}>Container Name</label>
          <input
            className="field-input"
            disabled={isContNarrativeLocked}
            value={selectedContainer.name}
            onChange={(e) =>
              onPatchContainer(selectedContainer.id, { name: e.target.value })
            }
          />
        </div>

        <MapEntityImageSection
          mode={mode}
          entityName={selectedContainer.name}
          imageMediaId={selectedContainer.image_media_id}
          imageUrl={selectedContainer.image_url}
          imageLabel={selectedContainer.image_label}
          videoUrl={selectedContainer.video_url}
          videoMimeType={selectedContainer.video_mime_type}
          isVisited={isContVisited}
          isDisabled={Boolean(isMutatingLocked)}
          worldMedia={worldMedia}
          onSelectMedia={(item) =>
            onPatchContainer(selectedContainer.id, {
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
              Atmospheric Description
            </label>
            {isLevel1ContainerSelected && (
              <MagicWandButton
                wand={descriptionWand}
                isInputEmpty={!selectedContainer.description.trim()}
                isSlashCommand={false}
                variant="compact"
                compactLabel="Enrich Description"
                iconAccent="amber"
              />
            )}
          </div>
          <textarea
            className="field-textarea"
            rows={3}
            disabled={isContNarrativeLocked}
            value={selectedContainer.description}
            onChange={(e) =>
              onPatchContainer(selectedContainer.id, { description: e.target.value })
            }
          />
        </div>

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
              Environmental Tags
            </label>
            {isLevel1ContainerSelected && (
              <MagicWandButton
                wand={tagsWand}
                isInputEmpty={(selectedContainer.environmental_tags ?? []).length === 0}
                isSlashCommand={false}
                variant="compact"
                compactLabel="Suggest Tags"
                iconAccent="violet"
              />
            )}
          </div>
          <TagChipsInput
            value={selectedContainer.environmental_tags || []}
            disabled={isContNarrativeLocked}
            placeholder="e.g. humid, bass, neon..."
            accentVariant="cyan"
            onChange={(tags) =>
              onPatchContainer(selectedContainer.id, { environmental_tags: tags })
            }
          />
        </div>

        {selectedContainer.depth === 1 ? (
          <MapLoreSection
            mode={mode}
            isMutatingLocked={isMutatingLocked}
            targetId={selectedContainer.id}
            targetName={selectedContainer.name}
            worldId={selectedContainer.world_id}
            scopeLabel="Container Lore & Secrets"
            emptyText="No container-wide lore attached."
            loreList={selectedContainer.lore_nodes ?? []}
            canEditDraftLore={mode === "editor"}
            savedInDb={isContainerSavedInDb}
            onDraftUpdate={
              mode === "editor"
                ? (nextLore) =>
                    onPatchContainer(selectedContainer.id, { lore_nodes: nextLore })
                : undefined
            }
            onCampaignSave={onSaveCampaignContainerLore}
            unlockLore={unlockLore}
            revealedLoreIds={revealedLoreIds}
            onToggleLoreReveal={onToggleLoreReveal}
            worldContext={worldContext}
            entityKind="container"
            parentContainerName={parentContainerName}
            targetDescription={selectedContainer.description}
            targetTags={selectedContainer.environmental_tags ?? []}
          />
        ) : (
          <div style={{ fontSize: "0.7rem", color: "var(--text-muted)", fontStyle: "italic" }}>
            Only Level 1 landmarks hold scoped container lore.
          </div>
        )}

        {/* Touch-Accessible Container Actions (parity with right-click / Delete key) */}
        {!isMutatingLocked && (onMoveOutToParent || onDeleteContainer) && (() => {
          const moveOutCheck = canMoveOutToParent
            ? canMoveOutToParent("container", selectedContainer.id)
            : { allowed: false, parentLabel: "Parent" };
          const delCheck = canDeleteContainer
            ? canDeleteContainer(selectedContainer.id)
            : { allowed: true };
          return (
            <div className="map-drawer-actions">
              <div className="map-drawer-actions-label">Container Actions</div>
              <div className="map-drawer-actions-grid">
                {selectedContainer.parent_container_id && onMoveOutToParent && (
                  <button
                    type="button"
                    className="btn"
                    disabled={!moveOutCheck.allowed}
                    title={moveOutCheck.reason}
                    onClick={() => {
                      if (moveOutCheck.allowed) {
                        onMoveOutToParent("container", selectedContainer.id);
                      }
                    }}
                  >
                    <ArrowUpRight size={13} />
                    <span>Move Out to {moveOutCheck.parentLabel ?? "Parent"}</span>
                  </button>
                )}
                {onDeleteContainer && (
                  <button
                    type="button"
                    className="btn map-drawer-action-danger"
                    disabled={!delCheck.allowed}
                    title={delCheck.reason}
                    onClick={() => {
                      if (delCheck.allowed) {
                        onDeleteContainer(selectedContainer.id);
                      }
                    }}
                  >
                    <Trash2 size={13} />
                    <span>
                      Delete Container
                      {!delCheck.allowed && delCheck.reason ? " (Locked)" : ""}
                    </span>
                  </button>
                )}
              </div>
              {!delCheck.allowed && delCheck.reason && (
                <div className="map-drawer-action-hint">{delCheck.reason}</div>
              )}
            </div>
          );
        })()}
      </div>
    );
};
