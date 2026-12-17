import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronUp,
  CircleMinus,
  CirclePlus,
  EyeOff,
  FileText,
  Lock,
  Pencil,
  Plus,
  ScrollText,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  CharacterRecord,
  ItemEquipActionPayload,
  ItemInstance,
  LocationNode,
  LoreNode,
  MovementLinkOverride,
  hasItemFlag,
} from "../../../types";
import type { CodexCharacterScheduleContext } from "./CampaignCharacterScheduleTab";
import { CampaignCharacterItemEditForm } from "./CampaignCharacterItemEditForm";
import {
  buildItemEditDraft,
  resolveInitialExpandedItemMatch,
  validateItemUpdateDraft,
} from "./inventoryHelpers";

export interface CampaignCharacterInventoryTabProps {
  character: CharacterRecord;
  equippedList: ItemInstance[];
  inventoryList: ItemInstance[];
  worldArtifactNodes: LoreNode[];
  activeWorldName?: string;
  isMutatingLocked: boolean;
  initialExpandedItemId: string | null;
  isActive: boolean;
  locations?: readonly LocationNode[];
  unlockLore?: boolean;
  scheduleContext?: CodexCharacterScheduleContext;
  isPlayerControlledActor?: boolean;
  onItemAction?: (payload: ItemEquipActionPayload) => Promise<void> | void;
  onJumpToLore?: (loreId: string) => void;
}

export const CampaignCharacterInventoryTab: React.FC<CampaignCharacterInventoryTabProps> = ({
  character,
  equippedList,
  inventoryList,
  worldArtifactNodes,
  activeWorldName,
  isMutatingLocked,
  initialExpandedItemId,
  isActive,
  locations = [],
  unlockLore = true,
  scheduleContext,
  isPlayerControlledActor = false,
  onItemAction,
  onJumpToLore,
}) => {
  const [newItemName, setNewItemName] = useState("");
  const [newItemTarget, setNewItemTarget] = useState<"inventory" | "equipped">("inventory");
  const [isSubmittingItem, setIsSubmittingItem] = useState(false);

  const [expandedItemId, setExpandedItemId] = useState<string | null>(initialExpandedItemId);
  const [editItemName, setEditItemName] = useState("");
  const [editItemNote, setEditItemNote] = useState("");
  const [editItemDirectives, setEditItemDirectives] = useState("");
  const [editIsPermanent, setEditIsPermanent] = useState(false);
  const [editIsArtifact, setEditIsArtifact] = useState(false);
  const [editLoreId, setEditLoreId] = useState<string>("");
  const [editUnlocksLinks, setEditUnlocksLinks] = useState<MovementLinkOverride[]>([]);
  const [isSavingItemEdit, setIsSavingItemEdit] = useState(false);
  const [itemError, setItemError] = useState<string | null>(null);
  const [itemSaveSuccess, setItemSaveSuccess] = useState<string | null>(null);

  const effectiveLocked = isMutatingLocked || !onItemAction;

  const allItems = useMemo(
    () => [...equippedList, ...inventoryList],
    [equippedList, inventoryList]
  );
  const artifactTitleById = useMemo(
    () => new Map(worldArtifactNodes.map((ln) => [ln.id, ln.title])),
    [worldArtifactNodes]
  );

  const populateItemEditor = useCallback(
    (item: ItemInstance) => {
      const draft = buildItemEditDraft(item, worldArtifactNodes);
      setExpandedItemId(draft.expandedItemId);
      setEditItemName(draft.editItemName);
      setEditItemNote(draft.editItemNote);
      setEditItemDirectives(draft.editItemDirectives);
      setEditIsPermanent(draft.editIsPermanent);
      setEditIsArtifact(draft.editIsArtifact);
      setEditLoreId(draft.editLoreId);
      setEditUnlocksLinks(item.unlocks_links ?? []);
      setItemError(null);
    },
    [worldArtifactNodes]
  );

  const lastAppliedInitialIdRef = useRef<string | null>(null);
  useEffect(() => {
    const { match, nextLastAppliedId } = resolveInitialExpandedItemMatch(
      initialExpandedItemId,
      lastAppliedInitialIdRef.current,
      allItems
    );
    lastAppliedInitialIdRef.current = nextLastAppliedId;
    if (match) {
      populateItemEditor(match);
    }
  }, [initialExpandedItemId, allItems, populateItemEditor]);

  const handleAddItem = async (e: React.FormEvent) => {
    e.preventDefault();
    const clean = newItemName.trim();
    if (!clean || effectiveLocked || !onItemAction) return;
    setIsSubmittingItem(true);
    setItemError(null);
    try {
      await onItemAction({
        character_id: character.id,
        item: clean,
        action: "add",
        target: newItemTarget,
      });
      setNewItemName("");
    } catch (err: any) {
      setItemError(err?.message || String(err));
    } finally {
      setIsSubmittingItem(false);
    }
  };

  const handleToggleExpandItem = (item: ItemInstance) => {
    if (expandedItemId === item.id) {
      setExpandedItemId(null);
      setItemError(null);
      return;
    }
    populateItemEditor(item);
  };

  const handleSaveItemUpdate = async (item: ItemInstance) => {
    if (!onItemAction) return;
    const canShowDirectives = Boolean(
      unlockLore && (!isPlayerControlledActor || Boolean(item.directives && item.directives.trim()))
    );
    const result = validateItemUpdateDraft({
      name: editItemName,
      note: editItemNote,
      directives: editItemDirectives,
      includeDirectives: canShowDirectives,
      isPermanent: editIsPermanent,
      isArtifact: editIsArtifact,
      loreId: editLoreId,
    });
    if (!result.ok) {
      setItemError(result.error);
      return;
    }

    setIsSavingItemEdit(true);
    setItemError(null);
    try {
      await onItemAction({
        character_id: character.id,
        item: item.name,
        item_id: item.id,
        action: "update",
        ...result.update,
        unlocks_links: editUnlocksLinks,
      });
      setExpandedItemId(null);
      setItemSaveSuccess(`Saved "${result.update.new_name}" details.`);
      setTimeout(() => setItemSaveSuccess(null), 2600);
    } catch (err: any) {
      setItemError(err?.message || String(err));
    } finally {
      setIsSavingItemEdit(false);
    }
  };

  const handleRemoveItem = async (item: ItemInstance) => {
    if (effectiveLocked || !onItemAction) return;
    if (
      hasItemFlag(item, "permanent") &&
      !window.confirm(
        `"${item.name}" is marked Permanent. Remove it from ${character.name}'s inventory anyway?`
      )
    ) {
      return;
    }
    setItemError(null);
    if (expandedItemId === item.id) {
      setExpandedItemId(null);
    }
    await onItemAction({
      character_id: character.id,
      item: item.name,
      item_id: item.id,
      action: "remove",
    });
  };

  const renderItemCard = (
    item: ItemInstance,
    bucket: "equipped" | "inventory"
  ) => {
    const isExpanded = expandedItemId === item.id;
    const isPerm = hasItemFlag(item, "permanent");
    const isArt = hasItemFlag(item, "artifact");
    const linkedTitle = item.lore_id ? artifactTitleById.get(item.lore_id) : undefined;
    const hasNote = Boolean(item.note && item.note.trim());
    const hasDirectives = Boolean(unlockLore && item.directives && item.directives.trim());

    return (
      <div
        key={item.id}
        style={{
          display: "flex",
          flexDirection: "column",
          background:
            bucket === "equipped"
              ? "rgba(245, 158, 11, 0.08)"
              : "var(--bg-panel)",
          border:
            isExpanded
              ? "1px solid var(--accent-amber)"
              : bucket === "equipped"
                ? "1px solid rgba(245, 158, 11, 0.35)"
                : "1px solid var(--border-subtle)",
          borderRadius: 6,
          fontSize: "0.8rem",
          overflow: "hidden",
        }}
      >
        {/* Main clickable item row */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
            padding: "7px 10px",
            cursor: "pointer",
          }}
          onClick={() => handleToggleExpandItem(item)}
          title="Click to edit mini-lore note and item flags"
        >
          <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0, flex: 1 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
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
              {item.is_secret && (
                <span
                  className="item-flag-pill"
                  style={{ color: "var(--accent-amber)", borderColor: "rgba(245, 158, 11, 0.35)" }}
                  title="Concealed from other characters until disclosed"
                >
                  <EyeOff size={10} /> Secret
                </span>
              )}
              {isPerm && (
                <span
                  className="item-flag-pill item-flag-permanent"
                  title="Permanent: Clerk & NPC agents cannot automatically discard or steal this item"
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
                <span
                  className="item-flag-pill item-flag-note"
                  title={item.note}
                >
                  <FileText size={10} /> Lore Note
                </span>
              )}
              {hasDirectives && !isExpanded && (
                <span
                  className="item-flag-pill"
                  style={{ color: "var(--accent-violet)", borderColor: "rgba(139, 92, 246, 0.35)" }}
                  title={item.directives}
                >
                  <ScrollText size={10} />{" "}
                  {isPlayerControlledActor ? "Directives (dormant)" : "Directives"}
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
            style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              className="btn"
              style={{ padding: "3px 7px", fontSize: "0.71rem" }}
              title={isExpanded ? "Collapse editor" : "Edit item lore & flags"}
              onClick={() => handleToggleExpandItem(item)}
            >
              <Pencil size={11} />
              {isExpanded ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
            </button>
            {onItemAction &&
              (bucket === "equipped" ? (
                <button
                  type="button"
                  className="btn"
                  style={{ padding: "3px 8px", fontSize: "0.72rem" }}
                  disabled={effectiveLocked}
                  title={
                    effectiveLocked
                      ? "Locked while turn/Clerk is running"
                      : "Unequip (move to carried inventory)"
                  }
                  onClick={() =>
                    onItemAction({
                      character_id: character.id,
                      item: item.name,
                      item_id: item.id,
                      action: "unequip",
                    })
                  }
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
                      : "Equip (move to equipped gear)"
                  }
                  onClick={() =>
                    onItemAction({
                      character_id: character.id,
                      item: item.name,
                      item_id: item.id,
                      action: "equip",
                    })
                  }
                >
                  <CirclePlus size={12} /> Equip
                </button>
              ))}
            {onItemAction && (
              <button
                type="button"
                className="item-remove-btn"
                disabled={effectiveLocked}
                title={
                  effectiveLocked
                    ? "Locked while turn/Clerk is running"
                    : "Remove (delete item)"
                }
                onClick={() => handleRemoveItem(item)}
              >
                <Trash2 size={13} />
              </button>
            )}
          </div>
        </div>

        {/* Inline Mini-Lore, Flags & Passage Key Editor */}
        {isExpanded && (
          <CampaignCharacterItemEditForm
            item={item}
            editItemName={editItemName}
            editItemNote={editItemNote}
            editItemDirectives={editItemDirectives}
            editIsPermanent={editIsPermanent}
            editIsArtifact={editIsArtifact}
            editLoreId={editLoreId}
            editUnlocksLinks={editUnlocksLinks}
            worldArtifactNodes={worldArtifactNodes}
            activeWorldName={activeWorldName}
            locations={locations}
            containers={scheduleContext?.containers ?? []}
            edges={scheduleContext?.edges ?? []}
            revealedEdgeIds={scheduleContext?.revealedEdgeIds ?? []}
            visitedLocationIds={scheduleContext?.visitedLocationIds ?? []}
            playerLocationId={scheduleContext?.activeLocationId ?? null}
            edgeBlockOverrides={scheduleContext?.edgeBlockOverrides}
            unlockLore={unlockLore}
            isPlayerControlledActor={isPlayerControlledActor}
            isSavingItemEdit={isSavingItemEdit}
            effectiveLocked={effectiveLocked}
            canEdit={Boolean(onItemAction)}
            onChangeName={setEditItemName}
            onChangeNote={setEditItemNote}
            onChangeDirectives={setEditItemDirectives}
            onChangePermanent={setEditIsPermanent}
            onChangeArtifact={(checked) => {
              setEditIsArtifact(checked);
              if (checked && !editLoreId && worldArtifactNodes.length > 0) {
                setEditLoreId(worldArtifactNodes[0].id);
              }
              if (!checked) setEditLoreId("");
            }}
            onChangeLoreId={setEditLoreId}
            onChangeUnlocksLinks={setEditUnlocksLinks}
            onCancel={() => {
              setExpandedItemId(null);
              setItemError(null);
            }}
            onSave={() => handleSaveItemUpdate(item)}
          />
        )}
      </div>
    );
  };

  return (
    <div
      style={{
        display: isActive ? "flex" : "none",
        flexDirection: "column",
        gap: 14,
      }}
    >
      <div
        style={{
          fontSize: "0.76rem",
          color: "var(--text-secondary)",
          background: "var(--bg-card)",
          padding: "8px 12px",
          borderRadius: 6,
          border: "1px solid var(--border-subtle)",
        }}
      >
        <strong>Campaign Equipment &amp; Inventory.</strong> Click any item to attach a brief mini-lore note (injected only when relevant and absent from recent context) or set <strong>Permanent</strong> / <strong>World Artifact</strong> flags.
      </div>

      {itemError && (
        <div
          style={{
            fontSize: "0.75rem",
            color: "#fda4af",
            background: "rgba(244, 63, 94, 0.12)",
            border: "1px solid rgba(244, 63, 94, 0.35)",
            borderRadius: 6,
            padding: "6px 10px",
          }}
        >
          {itemError}
        </div>
      )}

      {itemSaveSuccess && (
        <div
          style={{
            fontSize: "0.75rem",
            color: "#6ee7b7",
            background: "rgba(16, 185, 129, 0.12)",
            border: "1px solid rgba(16, 185, 129, 0.35)",
            borderRadius: 6,
            padding: "6px 10px",
            display: "flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          <Check size={13} />
          {itemSaveSuccess}
        </div>
      )}

      {/* Quick Add Item Form */}
      {onItemAction && (
        <form
          onSubmit={handleAddItem}
          style={{
            background: "var(--bg-card)",
            border: "1px solid var(--border-subtle)",
            borderRadius: 8,
            padding: "10px 12px",
            display: "flex",
            gap: 8,
            alignItems: "center",
            flexWrap: "wrap",
          }}
        >
          <input
            type="text"
            className="field-input"
            placeholder="Add item name (e.g. Tarnished Locket, Plasma cutter)..."
            value={newItemName}
            disabled={effectiveLocked}
            onChange={(e) => setNewItemName(e.target.value)}
            style={{ flex: 1, minWidth: 160 }}
          />
          <select
            className="field-select"
            value={newItemTarget}
            disabled={effectiveLocked}
            onChange={(e) =>
              setNewItemTarget(e.target.value as "inventory" | "equipped")
            }
            style={{ width: "130px" }}
          >
            <option value="inventory">Carried</option>
            <option value="equipped">Equipped</option>
          </select>
          <button
            type="submit"
            className="btn btn-amber"
            disabled={!newItemName.trim() || isSubmittingItem || effectiveLocked}
            style={{ whiteSpace: "nowrap" }}
          >
            <Plus size={13} /> Add Item
          </button>
        </form>
      )}

      {/* Equipped Gear Section */}
      <div
        style={{
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 8,
          padding: 12,
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}
        >
          <span className="sidebar-label">
            Equipped Attire &amp; Gear ({equippedList.length})
          </span>
        </div>

        {equippedList.length === 0 ? (
          <div
            style={{
              fontSize: "0.75rem",
              color: "var(--text-muted)",
              fontStyle: "italic",
            }}
          >
            No items currently equipped.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {equippedList.map((item) => renderItemCard(item, "equipped"))}
          </div>
        )}
      </div>

      {/* Carried Inventory Section */}
      <div
        style={{
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 8,
          padding: 12,
          display: "flex",
          flexDirection: "column",
          gap: 10,
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}
        >
          <span className="sidebar-label">
            Carried Inventory &amp; Objects ({inventoryList.length})
          </span>
        </div>

        {inventoryList.length === 0 ? (
          <div
            style={{
              fontSize: "0.75rem",
              color: "var(--text-muted)",
              fontStyle: "italic",
            }}
          >
            No items in carried inventory.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {inventoryList.map((item) => renderItemCard(item, "inventory"))}
          </div>
        )}
      </div>
    </div>
  );
};
