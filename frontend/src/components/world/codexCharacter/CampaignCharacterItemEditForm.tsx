import React from "react";
import { Check, Lock, Sparkles } from "lucide-react";
import type {
  ItemInstance,
  LocationContainer,
  LocationEdge,
  LocationNode,
  LoreNode,
  MovementLinkOverride,
} from "../../../types";
import { ItemUnlockLinksPicker } from "../../ItemUnlockLinksPicker";

export interface CampaignCharacterItemEditFormProps {
  item: ItemInstance;
  editItemName: string;
  editItemNote: string;
  editItemDirectives?: string;
  editIsPermanent: boolean;
  editIsArtifact: boolean;
  editLoreId: string;
  editUnlocksLinks: MovementLinkOverride[];
  worldArtifactNodes: LoreNode[];
  activeWorldName?: string;
  locations: readonly LocationNode[];
  containers?: readonly LocationContainer[];
  edges: readonly LocationEdge[];
  revealedEdgeIds: readonly string[];
  visitedLocationIds?: readonly string[];
  playerLocationId?: string | null;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  unlockLore: boolean;
  isPlayerControlledActor?: boolean;
  isSavingItemEdit: boolean;
  effectiveLocked: boolean;
  canEdit: boolean;
  onChangeName: (v: string) => void;
  onChangeNote: (v: string) => void;
  onChangeDirectives?: (v: string) => void;
  onChangePermanent: (v: boolean) => void;
  onChangeArtifact: (checked: boolean) => void;
  onChangeLoreId: (v: string) => void;
  onChangeUnlocksLinks: (next: MovementLinkOverride[]) => void;
  onCancel: () => void;
  onSave: () => void;
}

export const CampaignCharacterItemEditForm: React.FC<
  CampaignCharacterItemEditFormProps
> = ({
  item,
  editItemName,
  editItemNote,
  editItemDirectives = "",
  editIsPermanent,
  editIsArtifact,
  editLoreId,
  editUnlocksLinks,
  worldArtifactNodes,
  activeWorldName,
  locations,
  containers = [],
  edges,
  revealedEdgeIds,
  visitedLocationIds = [],
  playerLocationId = null,
  edgeBlockOverrides,
  unlockLore,
  isPlayerControlledActor = false,
  isSavingItemEdit,
  effectiveLocked,
  canEdit,
  onChangeName,
  onChangeNote,
  onChangeDirectives,
  onChangePermanent,
  onChangeArtifact,
  onChangeLoreId,
  onChangeUnlocksLinks,
  onCancel,
  onSave,
}) => {
  const disabled = isSavingItemEdit || effectiveLocked;
  const canShowDirectives = Boolean(
    unlockLore && (!isPlayerControlledActor || Boolean(item.directives && item.directives.trim()))
  );
  return (
    <div
      style={{
        padding: "10px 12px 12px",
        borderTop: "1px solid var(--border-subtle)",
        background: "rgba(0, 0, 0, 0.24)",
        display: "flex",
        flexDirection: "column",
        gap: 10,
      }}
    >
      <div className="field-group">
        <label>Item Name</label>
        <input
          type="text"
          className="field-input"
          value={editItemName}
          maxLength={120}
          disabled={disabled}
          onChange={(e) => onChangeName(e.target.value)}
        />
      </div>

      <div className="field-group">
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}
        >
          <label>
            Mini-Lore Note{" "}
            <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>
              (recalled conditionally when item is mentioned &amp; absent from recent turns)
            </span>
          </label>
          <span
            style={{
              fontSize: "0.68rem",
              color:
                editItemNote.length > 280
                  ? "var(--accent-amber)"
                  : "var(--text-muted)",
            }}
          >
            {editItemNote.length}/300
          </span>
        </div>
        <textarea
          className="field-textarea"
          rows={2}
          maxLength={300}
          placeholder="e.g. Tarnished silver heirloom left by her mother; smells faintly of cedar..."
          value={editItemNote}
          disabled={disabled}
          onChange={(e) => onChangeNote(e.target.value)}
        />
      </div>

      {canShowDirectives && onChangeDirectives && (
        <div className="field-group">
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            <label>
              {isPlayerControlledActor
                ? "NPC Directives (dormant while player-held)"
                : "NPC Handling Directives"}{" "}
              <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>
                {isPlayerControlledActor
                  ? "(activates if an NPC obtains this item)"
                  : "(injected whenever held by an NPC)"}
              </span>
            </label>
            <span
              style={{
                fontSize: "0.68rem",
                color:
                  editItemDirectives.length > 280
                    ? "var(--accent-amber)"
                    : "var(--text-muted)",
              }}
            >
              {editItemDirectives.length}/300
            </span>
          </div>
          <textarea
            className="field-textarea"
            rows={2}
            maxLength={300}
            placeholder="Optional instructions for how NPCs handle or react when holding this item..."
            value={editItemDirectives}
            disabled={disabled}
            onChange={(e) => onChangeDirectives(e.target.value)}
          />
        </div>
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1fr 1fr",
          gap: 10,
        }}
      >
        <label
          style={{
            display: "flex",
            alignItems: "flex-start",
            gap: 8,
            padding: "8px 10px",
            borderRadius: 6,
            border: editIsPermanent
              ? "1px solid rgba(56, 189, 248, 0.45)"
              : "1px solid var(--border-subtle)",
            background: editIsPermanent
              ? "rgba(56, 189, 248, 0.08)"
              : "var(--bg-card)",
            cursor: effectiveLocked ? "not-allowed" : "pointer",
            fontSize: "0.75rem",
          }}
        >
          <input
            type="checkbox"
            checked={editIsPermanent}
            disabled={disabled}
            onChange={(e) => onChangePermanent(e.target.checked)}
            style={{ marginTop: 2 }}
          />
          <div>
            <div
              style={{
                fontWeight: 600,
                color: editIsPermanent ? "#7dd3fc" : "var(--text-primary)",
                display: "flex",
                alignItems: "center",
                gap: 4,
              }}
            >
              <Lock size={11} /> Permanent
            </div>
            <div style={{ fontSize: "0.69rem", color: "var(--text-muted)", marginTop: 2 }}>
              Prevents Clerk or NPC agents from automatically discarding or stealing this item.
            </div>
          </div>
        </label>

        <label
          style={{
            display: "flex",
            alignItems: "flex-start",
            gap: 8,
            padding: "8px 10px",
            borderRadius: 6,
            border: editIsArtifact
              ? "1px solid rgba(168, 85, 247, 0.5)"
              : "1px solid var(--border-subtle)",
            background: editIsArtifact
              ? "rgba(168, 85, 247, 0.09)"
              : "var(--bg-card)",
            cursor: effectiveLocked ? "not-allowed" : "pointer",
            fontSize: "0.75rem",
          }}
        >
          <input
            type="checkbox"
            checked={editIsArtifact}
            disabled={disabled}
            onChange={(e) => onChangeArtifact(e.target.checked)}
            style={{ marginTop: 2 }}
          />
          <div>
            <div
              style={{
                fontWeight: 600,
                color: editIsArtifact ? "#d8b4fe" : "var(--text-primary)",
                display: "flex",
                alignItems: "center",
                gap: 4,
              }}
            >
              <Sparkles size={11} /> World Artifact
            </div>
            <div style={{ fontSize: "0.69rem", color: "var(--text-muted)", marginTop: 2 }}>
              Links this item to a major World Lore artifact entry (transferable unless also Permanent).
            </div>
          </div>
        </label>
      </div>

      {editIsArtifact && (
        <div className="field-group">
          <label>Linked World Artifact Lore Entry</label>
          {worldArtifactNodes.length === 0 ? (
            <div
              style={{
                fontSize: "0.74rem",
                color: "var(--accent-amber)",
                background: "rgba(245, 158, 11, 0.1)",
                border: "1px solid rgba(245, 158, 11, 0.35)",
                borderRadius: 6,
                padding: "7px 10px",
              }}
            >
              No <code>artifact</code> entries exist in{" "}
              <strong>{activeWorldName || "this world"}</strong>&apos;s World Lore yet. Create a World Lore entry with category{" "}
              <strong>artifact</strong> in the Codex first.
            </div>
          ) : (
            <select
              className="field-select"
              value={editLoreId}
              disabled={disabled}
              onChange={(e) => onChangeLoreId(e.target.value)}
            >
              <option value="">— Select World Artifact Lore —</option>
              {worldArtifactNodes.map((ln) => (
                <option key={ln.id} value={ln.id}>
                  {ln.title}
                </option>
              ))}
            </select>
          )}
        </div>
      )}

      {edges.length > 0 && (
        <ItemUnlockLinksPicker
          value={editUnlocksLinks}
          onChange={onChangeUnlocksLinks}
          edges={[...edges]}
          locations={[...locations]}
          containers={containers}
          unlockLore={unlockLore}
          revealedEdgeIds={[...revealedEdgeIds]}
          visitedLocationIds={visitedLocationIds}
          playerLocationId={playerLocationId}
          edgeBlockOverrides={edgeBlockOverrides}
          disabled={disabled || !canEdit}
          compact
        />
      )}

      <div
        style={{
          display: "flex",
          justifyContent: "flex-end",
          gap: 8,
          marginTop: 2,
        }}
      >
        <button
          type="button"
          className="btn"
          style={{ padding: "4px 10px", fontSize: "0.74rem" }}
          disabled={isSavingItemEdit}
          onClick={onCancel}
        >
          {canEdit ? "Cancel" : "Close"}
        </button>
        {canEdit && (
          <button
            type="button"
            className="btn btn-amber"
            style={{ padding: "4px 12px", fontSize: "0.74rem" }}
            disabled={
              disabled || (editIsArtifact && (!editLoreId || worldArtifactNodes.length === 0))
            }
            onClick={onSave}
          >
            <Check size={12} />{" "}
            {isSavingItemEdit ? "Saving..." : "Save Item Lore"}
          </button>
        )}
      </div>
    </div>
  );
};
