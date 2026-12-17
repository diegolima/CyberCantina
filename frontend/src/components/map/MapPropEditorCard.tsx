import React from "react";
import { ChevronDown, ChevronRight, Trash2 } from "lucide-react";
import type {
  ItemFlag,
  LocationContainer,
  LocationEdge,
  LocationNode,
  LocationProp,
  LoreNode,
} from "../../types";
import { ItemUnlockLinksPicker } from "../ItemUnlockLinksPicker";

function toggleItemFlag(flags: ItemFlag[], flag: ItemFlag): ItemFlag[] {
  return flags.includes(flag) ? flags.filter((f) => f !== flag) : [...flags, flag];
}

export interface MapPropEditorCardProps {
  prop: LocationProp;
  isExpanded: boolean;
  isMutatingLocked: boolean;
  artifactOptions: LoreNode[];
  allLocations: LocationNode[];
  allContainers?: readonly LocationContainer[];
  allEdges: LocationEdge[];
  onToggleExpand: () => void;
  onDelete: () => void;
  onUpdate: (patch: Partial<LocationProp>) => void;
  cardRef: (el: HTMLDivElement | null) => void;
  nameInputRef: (el: HTMLInputElement | null) => void;
}

export const MapPropEditorCard: React.FC<MapPropEditorCardProps> = ({
  prop,
  isExpanded,
  isMutatingLocked,
  artifactOptions,
  allLocations,
  allContainers = [],
  allEdges,
  onToggleExpand,
  onDelete,
  onUpdate,
  cardRef,
  nameInputRef,
}) => {
  const flags = prop.flags ?? [];
  return (
    <div
      ref={cardRef}
      style={{
        background: "var(--bg-panel)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 6,
        padding: "6px 8px",
        display: "flex",
        flexDirection: "column",
        gap: 6,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 6,
        }}
      >
        <button
          type="button"
          onClick={onToggleExpand}
          style={{
            background: "none",
            border: "none",
            color: "var(--text-primary)",
            fontSize: "0.74rem",
            fontWeight: 600,
            cursor: "pointer",
            display: "flex",
            alignItems: "center",
            gap: 5,
            padding: 0,
            flexWrap: "wrap",
            textAlign: "left",
          }}
        >
          {isExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          <span>{prop.name.trim() || "Untitled Prop"}</span>
          {prop.is_hidden && (
            <span className="badge codex-badge--amber" style={{ fontSize: "0.6rem" }}>
              Hidden
            </span>
          )}
          {flags.includes("artifact") && (
            <span className="badge lore-cat-badge--artifact" style={{ fontSize: "0.6rem" }}>
              artifact
            </span>
          )}
          {Boolean(prop.directives && prop.directives.trim()) && (
            <span
              className="badge"
              style={{ fontSize: "0.6rem", color: "var(--accent-violet)", borderColor: "rgba(139, 92, 246, 0.35)" }}
            >
              Directives
            </span>
          )}
        </button>
        <button
          type="button"
          className="item-remove-btn"
          disabled={isMutatingLocked}
          onClick={onDelete}
          title="Delete prop"
        >
          <Trash2 size={12} />
        </button>
      </div>

      {isExpanded && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <input
            ref={nameInputRef}
            className="field-input"
            placeholder="Prop name (required)"
            value={prop.name}
            disabled={isMutatingLocked}
            onChange={(e) => onUpdate({ name: e.target.value })}
          />
          <textarea
            className="field-textarea"
            rows={2}
            placeholder="Brief item description, clue, or usage hint..."
            value={prop.note}
            disabled={isMutatingLocked}
            onChange={(e) => onUpdate({ note: e.target.value })}
          />
          <label style={{ fontSize: "0.68rem", color: "var(--text-muted)" }}>
            NPC Handling Directives ({(prop.directives ?? "").length}/300)
          </label>
          <textarea
            className="field-textarea"
            rows={2}
            maxLength={300}
            placeholder="Optional instructions for how NPCs handle or react when carrying this item..."
            value={prop.directives ?? ""}
            disabled={isMutatingLocked}
            onChange={(e) => onUpdate({ directives: e.target.value })}
          />
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              gap: 10,
              fontSize: "0.72rem",
              color: "var(--text-secondary)",
            }}
          >
            <label style={{ display: "inline-flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={Boolean(prop.is_hidden)}
                disabled={isMutatingLocked}
                onChange={(e) => onUpdate({ is_hidden: e.target.checked })}
              />
              <span>Hidden</span>
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={flags.includes("artifact")}
                disabled={isMutatingLocked}
                onChange={() => onUpdate({ flags: toggleItemFlag(flags, "artifact") })}
              />
              <span>Artifact</span>
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={flags.includes("permanent")}
                disabled={isMutatingLocked}
                onChange={() => onUpdate({ flags: toggleItemFlag(flags, "permanent") })}
              />
              <span>Permanent</span>
            </label>
          </div>
          {artifactOptions.length > 0 && (
            <select
              className="field-select"
              value={prop.lore_id ?? ""}
              disabled={isMutatingLocked}
              onChange={(e) => onUpdate({ lore_id: e.target.value || null })}
            >
              <option value="">No linked Codex artifact</option>
              {artifactOptions.map((art) => (
                <option key={art.id} value={art.id}>
                  Artifact: {art.title}
                </option>
              ))}
            </select>
          )}
          {allEdges.length > 0 && (
            <ItemUnlockLinksPicker
              value={prop.unlocks_links ?? []}
              onChange={(nextLinks) => onUpdate({ unlocks_links: nextLinks })}
              edges={allEdges}
              locations={allLocations}
              containers={allContainers}
              unlockLore={true}
              disabled={isMutatingLocked}
              compact
            />
          )}
        </div>
      )}
    </div>
  );
};
