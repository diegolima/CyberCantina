import React from "react";
import type {
  ItemFlag,
  LocationContainer,
  LocationEdge,
  LocationNode,
  LoreNode,
  MovementLinkOverride,
} from "../../types";
import { ItemUnlockLinksPicker } from "../ItemUnlockLinksPicker";

function toggleItemFlag(flags: ItemFlag[], flag: ItemFlag): ItemFlag[] {
  return flags.includes(flag) ? flags.filter((f) => f !== flag) : [...flags, flag];
}

export interface MapPropCampaignFormProps {
  mode: "add" | "edit";
  locationName: string;
  name: string;
  onChangeName: (v: string) => void;
  note: string;
  onChangeNote: (v: string) => void;
  directives?: string;
  onChangeDirectives?: (v: string) => void;
  isHidden: boolean;
  onChangeHidden: (v: boolean) => void;
  flags: ItemFlag[];
  onChangeFlags: (next: ItemFlag[]) => void;
  loreId: string;
  onChangeLoreId: (v: string) => void;
  unlocksLinks: MovementLinkOverride[];
  onChangeUnlocksLinks: (next: MovementLinkOverride[]) => void;
  artifactOptions: LoreNode[];
  allLocations: LocationNode[];
  allContainers?: readonly LocationContainer[];
  allEdges: LocationEdge[];
  revealedEdgeIds: readonly string[];
  unlockLore: boolean;
  isSaving: boolean;
  isLocked: boolean;
  error: string | null;
  onCancel: () => void;
  onSubmit: () => void;
}

export const MapPropCampaignForm: React.FC<MapPropCampaignFormProps> = ({
  mode,
  locationName,
  name,
  onChangeName,
  note,
  onChangeNote,
  directives = "",
  onChangeDirectives,
  isHidden,
  onChangeHidden,
  flags,
  onChangeFlags,
  loreId,
  onChangeLoreId,
  unlocksLinks,
  onChangeUnlocksLinks,
  artifactOptions,
  allLocations,
  allContainers = [],
  allEdges,
  revealedEdgeIds,
  unlockLore,
  isSaving,
  isLocked,
  error,
  onCancel,
  onSubmit,
}) => {
  const disabled = isSaving || isLocked;
  return (
    <div
      style={{
        border: "1px solid var(--amber-border)",
        borderRadius: 6,
        padding: 9,
        background: "var(--bg-panel)",
        display: "flex",
        flexDirection: "column",
        gap: 7,
      }}
    >
      <div
        style={{
          fontSize: "0.74rem",
          fontWeight: 700,
          color: "var(--accent-amber)",
        }}
      >
        {mode === "add" ? `New Prop in ${locationName}` : "Edit Prop"}
      </div>
      <input
        className="field-input"
        placeholder="Prop name (required)"
        value={name}
        disabled={disabled}
        onChange={(e) => onChangeName(e.target.value)}
      />
      <textarea
        className="field-textarea"
        rows={2}
        placeholder="Brief description, clue, or usage hint..."
        value={note}
        disabled={disabled}
        onChange={(e) => onChangeNote(e.target.value)}
      />
      {unlockLore && onChangeDirectives && (
        <>
          <label style={{ fontSize: "0.68rem", color: "var(--text-muted)" }}>
            NPC Handling Directives ({directives.length}/300)
          </label>
          <textarea
            className="field-textarea"
            rows={2}
            maxLength={300}
            placeholder="Optional instructions for how NPCs handle or react when carrying this item..."
            value={directives}
            disabled={disabled}
            onChange={(e) => onChangeDirectives(e.target.value)}
          />
        </>
      )}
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
            checked={isHidden}
            disabled={disabled}
            onChange={(e) => onChangeHidden(e.target.checked)}
          />
          <span>Hidden</span>
        </label>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
          <input
            type="checkbox"
            checked={flags.includes("artifact")}
            disabled={disabled}
            onChange={() => onChangeFlags(toggleItemFlag(flags, "artifact"))}
          />
          <span>Artifact</span>
        </label>
        <label style={{ display: "inline-flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
          <input
            type="checkbox"
            checked={flags.includes("permanent")}
            disabled={disabled}
            onChange={() => onChangeFlags(toggleItemFlag(flags, "permanent"))}
          />
          <span>Permanent</span>
        </label>
      </div>
      {artifactOptions.length > 0 && (
        <select
          className="field-select"
          value={loreId}
          disabled={disabled}
          onChange={(e) => onChangeLoreId(e.target.value)}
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
          value={unlocksLinks}
          onChange={onChangeUnlocksLinks}
          edges={allEdges}
          locations={allLocations}
          containers={allContainers}
          unlockLore={unlockLore}
          revealedEdgeIds={[...revealedEdgeIds]}
          disabled={disabled}
          compact
        />
      )}
      {error && <div style={{ fontSize: "0.7rem", color: "#fda4af" }}>{error}</div>}
      <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
        <button
          type="button"
          className="btn"
          style={{ padding: "3px 9px", fontSize: "0.72rem" }}
          onClick={onCancel}
        >
          Cancel
        </button>
        <button
          type="button"
          className="btn btn-amber"
          style={{ padding: "3px 10px", fontSize: "0.72rem" }}
          disabled={disabled}
          onClick={onSubmit}
        >
          {isSaving ? "Saving..." : "Save Prop"}
        </button>
      </div>
    </div>
  );
};
