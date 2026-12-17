import React from "react";
import {
  Check,
  ChevronDown,
  ChevronUp,
  CircleMinus,
  CirclePlus,
  Eye,
  EyeOff,
  FileText,
  Lock,
  Pencil,
  ScrollText,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  ItemFlag,
  LocationContainer,
  LocationEdge,
  LocationNode,
  LoreNode,
  MovementLinkOverride,
  PersonaItemActionPayload,
  PersonaItemInstance,
} from "../../../types";
import { ItemUnlockLinksPicker } from "../../ItemUnlockLinksPicker";
import { TagChipsInput } from "../../TagChipsInput";

export function hasPersonaItemFlag(
  item: PersonaItemInstance,
  flag: ItemFlag
): boolean {
  return Array.isArray(item.flags) && item.flags.includes(flag);
}

function normalizeTriggerKeywordsList(keywords: readonly string[] | undefined): string[] {
  const out: string[] = [];
  for (const kw of keywords ?? []) {
    const clean = kw.trim().toLowerCase();
    if (clean && !out.includes(clean)) {
      out.push(clean);
    }
  }
  return out;
}

export function resolveInitialEditLoreId(
  item: PersonaItemInstance,
  worldArtifactNodes: readonly LoreNode[]
): string {
  if (item.lore_id) {
    return worldArtifactNodes.some((ln) => ln.id === item.lore_id)
      ? item.lore_id
      : "";
  }
  if (hasPersonaItemFlag(item, "artifact") && worldArtifactNodes.length > 0) {
    return worldArtifactNodes[0].id;
  }
  return "";
}

export function buildPersonaItemUpdatePayload(args: {
  item: PersonaItemInstance;
  bucket: "equipped" | "inventory";
  trimmedName: string;
  trimmedNote: string;
  trimmedDirectives?: string;
  includeDirectives?: boolean;
  nextFlags: ItemFlag[];
  isArtifact: boolean;
  editLoreId: string;
  isSecret: boolean;
  editTriggerKeywords: string[];
  editUnlocksLinks?: MovementLinkOverride[];
}): PersonaItemActionPayload {
  const {
    item,
    bucket,
    trimmedName,
    trimmedNote,
    trimmedDirectives,
    includeDirectives,
    nextFlags,
    isArtifact,
    editLoreId,
    isSecret,
    editTriggerKeywords,
    editUnlocksLinks,
  } = args;
  const origKeywords = normalizeTriggerKeywordsList(item.trigger_keywords);
  const nextKeywords = normalizeTriggerKeywordsList(editTriggerKeywords);
  const keywordsUnchanged =
    origKeywords.length === nextKeywords.length &&
    origKeywords.every((kw, idx) => kw === nextKeywords[idx]);

  const payload: PersonaItemActionPayload = {
    item: item.name,
    item_id: item.id,
    action: "update",
    target: bucket,
    new_name: trimmedName,
    note: trimmedNote,
    flags: nextFlags,
    lore_id: isArtifact ? editLoreId : null,
    is_secret: isSecret,
  };
  if (includeDirectives && trimmedDirectives !== undefined) {
    payload.directives = trimmedDirectives;
  }
  if (!keywordsUnchanged) {
    payload.trigger_keywords = nextKeywords;
  }
  if (editUnlocksLinks !== undefined) {
    payload.unlocks_links = editUnlocksLinks;
  }
  return payload;
}

export interface PersonaInventoryItemCardProps {
  item: PersonaItemInstance;
  bucket: "equipped" | "inventory";
  canEdit: boolean;
  effectiveLocked: boolean;
  isExpanded: boolean;
  isSavingItemEdit: boolean;
  activeWorldName?: string;
  worldArtifactNodes: LoreNode[];
  linkedTitle?: string;
  editItemName: string;
  editItemNote: string;
  editItemDirectives?: string;
  editIsSecret: boolean;
  editTriggerKeywords: string[];
  editIsPermanent: boolean;
  editIsArtifact: boolean;
  editLoreId: string;
  editUnlocksLinks?: MovementLinkOverride[];
  edges?: readonly LocationEdge[];
  locations?: readonly LocationNode[];
  containers?: readonly LocationContainer[];
  revealedEdgeIds?: readonly string[];
  visitedLocationIds?: readonly string[];
  playerLocationId?: string | null;
  edgeBlockOverrides?: Readonly<Record<string, boolean>> | null;
  unlockLore?: boolean;
  onChangeEditName: (value: string) => void;
  onChangeEditNote: (value: string) => void;
  onChangeEditDirectives?: (value: string) => void;
  onToggleEditSecret: () => void;
  onChangeEditTriggerKeywords: (tags: string[]) => void;
  onChangeEditPermanent: (checked: boolean) => void;
  onChangeEditArtifact: (checked: boolean) => void;
  onChangeEditLoreId: (loreId: string) => void;
  onChangeEditUnlocksLinks?: (next: MovementLinkOverride[]) => void;
  onToggleExpand: () => void;
  onMoveBucket: (action: "equip" | "unequip") => void;
  onRemove: () => void;
  onCancelEdit: () => void;
  onSaveEdit: () => void;
  onJumpToLore?: (loreId: string) => void;
}

export const PersonaInventoryItemCard: React.FC<
  PersonaInventoryItemCardProps
> = ({
  item,
  bucket,
  canEdit,
  effectiveLocked,
  isExpanded,
  isSavingItemEdit,
  activeWorldName,
  worldArtifactNodes,
  linkedTitle,
  editItemName,
  editItemNote,
  editItemDirectives = "",
  editIsSecret,
  editTriggerKeywords,
  editIsPermanent,
  editIsArtifact,
  editLoreId,
  editUnlocksLinks = [],
  edges = [],
  locations = [],
  containers = [],
  revealedEdgeIds = [],
  visitedLocationIds = [],
  playerLocationId = null,
  edgeBlockOverrides,
  unlockLore = true,
  onChangeEditName,
  onChangeEditNote,
  onChangeEditDirectives,
  onToggleEditSecret,
  onChangeEditTriggerKeywords,
  onChangeEditPermanent,
  onChangeEditArtifact,
  onChangeEditLoreId,
  onChangeEditUnlocksLinks,
  onToggleExpand,
  onMoveBucket,
  onRemove,
  onCancelEdit,
  onSaveEdit,
  onJumpToLore,
}) => {
  const isPerm = hasPersonaItemFlag(item, "permanent");
  const isArt = hasPersonaItemFlag(item, "artifact");
  const hasNote = Boolean(item.note && item.note.trim());

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        background:
          bucket === "equipped" ? "rgba(245, 158, 11, 0.08)" : "var(--bg-panel)",
        border: isExpanded
          ? "1px solid var(--accent-amber)"
          : bucket === "equipped"
            ? "1px solid rgba(245, 158, 11, 0.35)"
            : "1px solid var(--border-subtle)",
        borderRadius: 6,
        fontSize: "0.8rem",
        overflow: "hidden",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          padding: "7px 10px",
          cursor: "pointer",
        }}
        onClick={onToggleExpand}
        title={
          canEdit
            ? "Click to edit item lore, visibility, and flags"
            : "Click to inspect item details"
        }
      >
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 3,
            minWidth: 0,
            flex: 1,
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              flexWrap: "wrap",
            }}
          >
            <span
              style={{
                fontWeight: bucket === "equipped" ? 600 : 500,
                color:
                  bucket === "equipped"
                    ? "var(--accent-amber)"
                    : "var(--text-primary)",
              }}
            >
              {item.name}
            </span>
            {item.is_secret ? (
              <span
                className="badge codex-badge--amber"
                title="Secret: hidden from Narrator & NPCs until revealed"
              >
                <Lock size={10} /> Secret
              </span>
            ) : (
              <span
                className="badge codex-badge--emerald"
                title="Public: visible to Narrator & co-present NPCs"
              >
                <Eye size={10} /> Public
              </span>
            )}
            {isPerm && (
              <span
                className="item-flag-pill item-flag-permanent"
                title="Permanent: requires confirmation before removing and guards against future automated removal"
              >
                <Lock size={10} /> Permanent
              </span>
            )}
            {isArt &&
              (item.lore_id && linkedTitle && onJumpToLore ? (
                <button
                  type="button"
                  className="item-flag-pill item-flag-artifact codex-artifact-jump"
                  onClick={(e) => {
                    e.stopPropagation();
                    onJumpToLore(item.lore_id!);
                  }}
                  title={`Open artifact entry: ${linkedTitle}`}
                >
                  <Sparkles size={10} /> Artifact: {linkedTitle} →
                </button>
              ) : (
                <span
                  className="item-flag-pill item-flag-artifact"
                  title={
                    linkedTitle
                      ? `Linked to World Artifact: ${linkedTitle}`
                      : "Linked to World Artifact Lore"
                  }
                >
                  <Sparkles size={10} />{" "}
                  {linkedTitle ? `Artifact · ${linkedTitle}` : "Artifact"}
                </span>
              ))}
            {hasNote && !isExpanded && (
              <span className="item-flag-pill item-flag-note" title={item.note}>
                <FileText size={10} /> Lore Note
              </span>
            )}
            {unlockLore && Boolean(item.directives && item.directives.trim()) && !isExpanded && (
              <span
                className="item-flag-pill"
                style={{ color: "var(--accent-violet)", borderColor: "rgba(139, 92, 246, 0.35)" }}
                title={item.directives}
              >
                <ScrollText size={10} /> Directives (dormant)
              </span>
            )}
          </div>
          {hasNote && !isExpanded && (
            <div
              style={{
                fontSize: "0.73rem",
                color: "var(--text-secondary)",
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
              }}
            >
              {item.note}
            </div>
          )}
        </div>

        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            flexShrink: 0,
          }}
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            className="btn"
            style={{ padding: "3px 7px", fontSize: "0.71rem" }}
            title={
              isExpanded
                ? "Collapse details"
                : canEdit
                  ? "Edit item lore, visibility & flags"
                  : "Inspect item details"
            }
            onClick={onToggleExpand}
          >
            {canEdit ? <Pencil size={11} /> : <Eye size={11} />}
            {isExpanded ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
          </button>
          {canEdit &&
            (bucket === "equipped" ? (
              <button
                type="button"
                className="btn"
                style={{ padding: "3px 8px", fontSize: "0.72rem" }}
                disabled={effectiveLocked}
                title={
                  effectiveLocked
                    ? "Locked while turn/Clerk is running"
                    : "Unequip (moves to Carried and marks Secret)"
                }
                onClick={() => onMoveBucket("unequip")}
              >
                <CircleMinus size={12} /> Unequip
              </button>
            ) : (
              <button
                type="button"
                className="btn"
                style={{ padding: "3px 8px", fontSize: "0.72rem" }}
                disabled={effectiveLocked}
                title={
                  effectiveLocked
                    ? "Locked while turn/Clerk is running"
                    : "Equip (moves to Equipped and marks Public)"
                }
                onClick={() => onMoveBucket("equip")}
              >
                <CirclePlus size={12} /> Equip
              </button>
            ))}
          {canEdit && (
            <button
              type="button"
              className="item-remove-btn"
              disabled={effectiveLocked}
              title={
                effectiveLocked
                  ? "Locked while turn/Clerk is running"
                  : "Remove (delete item)"
              }
              onClick={onRemove}
            >
              <Trash2 size={13} />
            </button>
          )}
        </div>
      </div>

      {isExpanded && (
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
              maxLength={160}
              disabled={isSavingItemEdit || effectiveLocked}
              onChange={(e) => onChangeEditName(e.target.value)}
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
              placeholder="Sensory details, function, or secret properties..."
              value={editItemNote}
              disabled={isSavingItemEdit || effectiveLocked}
              onChange={(e) => onChangeEditNote(e.target.value)}
            />
          </div>

          {unlockLore && Boolean(item.directives && item.directives.trim()) && onChangeEditDirectives && (
            <div className="field-group">
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                }}
              >
                <label>
                  NPC Directives (dormant while player-held){" "}
                  <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>
                    (activates if an NPC obtains this item)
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
                disabled={isSavingItemEdit || effectiveLocked}
                onChange={(e) => onChangeEditDirectives(e.target.value)}
              />
            </div>
          )}

          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: 8,
              flexWrap: "wrap",
            }}
          >
            <button
              type="button"
              className="btn btn-sm"
              disabled={isSavingItemEdit || effectiveLocked}
              style={{
                fontSize: "0.73rem",
                color: editIsSecret
                  ? "var(--accent-amber)"
                  : "var(--accent-emerald)",
              }}
              onClick={onToggleEditSecret}
            >
              {editIsSecret ? <EyeOff size={12} /> : <Eye size={12} />}
              {editIsSecret
                ? "Secret (Concealed from NPCs & Narrator)"
                : "Public (Visible in Scene)"}
            </button>
            {canEdit && (
              <span style={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
                Equip auto-sets Public; Unequip auto-sets Secret (editable here).
              </span>
            )}
          </div>

          <div className="field-group">
            <label>
              Reveal Trigger Keywords{" "}
              <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>
                (used when Secret to reveal on prompt mention or NPC gossip)
              </span>
            </label>
            <TagChipsInput
              value={editTriggerKeywords}
              disabled={isSavingItemEdit || effectiveLocked}
              onChange={onChangeEditTriggerKeywords}
              placeholder="Add trigger keyword..."
            />
          </div>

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
                disabled={isSavingItemEdit || effectiveLocked}
                onChange={(e) => onChangeEditPermanent(e.target.checked)}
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
                <div
                  style={{
                    fontSize: "0.69rem",
                    color: "var(--text-muted)",
                    marginTop: 2,
                  }}
                >
                  Requires confirmation before removing and guards against future automated removal.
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
                disabled={isSavingItemEdit || effectiveLocked}
                onChange={(e) => onChangeEditArtifact(e.target.checked)}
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
                <div
                  style={{
                    fontSize: "0.69rem",
                    color: "var(--text-muted)",
                    marginTop: 2,
                  }}
                >
                  Links this item to a major World Lore artifact entry.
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
                  disabled={isSavingItemEdit || effectiveLocked}
                  onChange={(e) => onChangeEditLoreId(e.target.value)}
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

          {edges.length > 0 && onChangeEditUnlocksLinks && (
            <ItemUnlockLinksPicker
              value={editUnlocksLinks}
              onChange={onChangeEditUnlocksLinks}
              edges={[...edges]}
              locations={[...locations]}
              containers={containers}
              unlockLore={unlockLore}
              revealedEdgeIds={[...revealedEdgeIds]}
              visitedLocationIds={visitedLocationIds}
              playerLocationId={playerLocationId}
              edgeBlockOverrides={edgeBlockOverrides}
              disabled={isSavingItemEdit || effectiveLocked || !canEdit}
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
              onClick={onCancelEdit}
            >
              {canEdit ? "Cancel" : "Close"}
            </button>
            {canEdit && (
              <button
                type="button"
                className="btn btn-amber"
                style={{ padding: "4px 12px", fontSize: "0.74rem" }}
                disabled={
                  isSavingItemEdit ||
                  effectiveLocked ||
                  (editIsArtifact &&
                    (!editLoreId || worldArtifactNodes.length === 0))
                }
                onClick={onSaveEdit}
              >
                <Check size={12} />{" "}
                {isSavingItemEdit ? "Saving..." : "Save Item"}
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
