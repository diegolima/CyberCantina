import React, { useMemo, useState } from "react";
import { Check, Plus } from "lucide-react";
import {
  ItemFlag,
  LocationNode,
  LoreNode,
  MovementLinkOverride,
  PersonaItemActionPayload,
  PersonaItemInstance,
  PersonaRecord,
} from "../../../types";
import { PlayerAccessOverridesPanel } from "../../PlayerAccessOverridesPanel";
import type { CodexCharacterScheduleContext } from "./CampaignCharacterScheduleTab";
import {
  PersonaInventoryItemCard,
  buildPersonaItemUpdatePayload,
  hasPersonaItemFlag,
  resolveInitialEditLoreId,
} from "./PersonaInventoryItemCard";

export interface CampaignPersonaInventoryTabProps {
  persona: PersonaRecord;
  equippedList: PersonaItemInstance[];
  inventoryList: PersonaItemInstance[];
  worldArtifactNodes: LoreNode[];
  activeWorldName?: string;
  isCampaignMode: boolean;
  isMutatingLocked: boolean;
  isActive: boolean;
  locations?: readonly LocationNode[];
  unlockLore?: boolean;
  scheduleContext?: CodexCharacterScheduleContext;
  onPersonaItemAction?: (payload: PersonaItemActionPayload) => Promise<void> | void;
  onJumpToLore?: (loreId: string) => void;
}

export const CampaignPersonaInventoryTab: React.FC<
  CampaignPersonaInventoryTabProps
> = ({
  persona,
  equippedList,
  inventoryList,
  worldArtifactNodes,
  activeWorldName,
  isCampaignMode,
  isMutatingLocked,
  isActive,
  locations = [],
  unlockLore = true,
  scheduleContext,
  onPersonaItemAction,
  onJumpToLore,
}) => {
  const [newItemName, setNewItemName] = useState("");
  const [newItemTarget, setNewItemTarget] = useState<"inventory" | "equipped">(
    "inventory"
  );
  const [isSubmittingItem, setIsSubmittingItem] = useState(false);

  const [expandedItemId, setExpandedItemId] = useState<string | null>(null);
  const [editItemName, setEditItemName] = useState("");
  const [editItemNote, setEditItemNote] = useState("");
  const [editItemDirectives, setEditItemDirectives] = useState("");
  const [editIsSecret, setEditIsSecret] = useState(true);
  const [editTriggerKeywords, setEditTriggerKeywords] = useState<string[]>([]);
  const [editIsPermanent, setEditIsPermanent] = useState(false);
  const [editIsArtifact, setEditIsArtifact] = useState(false);
  const [editLoreId, setEditLoreId] = useState<string>("");
  const [editUnlocksLinks, setEditUnlocksLinks] = useState<MovementLinkOverride[]>([]);
  const [isSavingItemEdit, setIsSavingItemEdit] = useState(false);
  const [itemError, setItemError] = useState<string | null>(null);
  const [itemSaveSuccess, setItemSaveSuccess] = useState<string | null>(null);

  const canEdit = isCampaignMode && Boolean(onPersonaItemAction);
  const effectiveLocked = isMutatingLocked || !canEdit;

  const artifactTitleById = useMemo(
    () => new Map(worldArtifactNodes.map((ln) => [ln.id, ln.title])),
    [worldArtifactNodes]
  );

  const populateItemEditor = (item: PersonaItemInstance) => {
    setExpandedItemId(item.id);
    setEditItemName(item.name);
    setEditItemNote(item.note || "");
    setEditItemDirectives(item.directives || "");
    setEditIsSecret(Boolean(item.is_secret));
    setEditTriggerKeywords(item.trigger_keywords ?? []);
    setEditIsPermanent(hasPersonaItemFlag(item, "permanent"));
    setEditIsArtifact(hasPersonaItemFlag(item, "artifact"));
    setEditLoreId(resolveInitialEditLoreId(item, worldArtifactNodes));
    setEditUnlocksLinks(item.unlocks_links ?? []);
    setItemError(null);
  };

  const handleAddItem = async (e: React.FormEvent) => {
    e.preventDefault();
    const clean = newItemName.trim();
    if (!clean || effectiveLocked || !onPersonaItemAction) return;
    setIsSubmittingItem(true);
    setItemError(null);
    try {
      await onPersonaItemAction({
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

  const handleToggleExpandItem = (item: PersonaItemInstance) => {
    if (expandedItemId === item.id) {
      setExpandedItemId(null);
      setItemError(null);
      return;
    }
    populateItemEditor(item);
  };

  const handleSaveItemUpdate = async (
    item: PersonaItemInstance,
    bucket: "equipped" | "inventory"
  ) => {
    if (effectiveLocked || !onPersonaItemAction) return;
    const trimmedName = editItemName.trim();
    if (!trimmedName) {
      setItemError("Item name cannot be empty.");
      return;
    }
    if (editItemNote.trim().length > 300) {
      setItemError("Mini-lore note cannot exceed 300 characters.");
      return;
    }
    const canShowDirectives = Boolean(unlockLore && item.directives && item.directives.trim());
    if (canShowDirectives && editItemDirectives.trim().length > 300) {
      setItemError("NPC Directives cannot exceed 300 characters.");
      return;
    }
    if (editIsArtifact && !editLoreId) {
      setItemError(
        "Please select a World Artifact Lore entry when marking an item as an Artifact."
      );
      return;
    }

    const nextFlags: ItemFlag[] = [];
    if (editIsPermanent) nextFlags.push("permanent");
    if (editIsArtifact) nextFlags.push("artifact");

    setIsSavingItemEdit(true);
    setItemError(null);
    try {
      await onPersonaItemAction(
        buildPersonaItemUpdatePayload({
          item,
          bucket,
          trimmedName,
          trimmedNote: editItemNote.trim(),
          trimmedDirectives: editItemDirectives.trim(),
          includeDirectives: canShowDirectives,
          nextFlags,
          isArtifact: editIsArtifact,
          editLoreId,
          isSecret: editIsSecret,
          editTriggerKeywords,
          editUnlocksLinks,
        })
      );
      setExpandedItemId(null);
      setItemSaveSuccess(`Saved "${trimmedName}" details.`);
      setTimeout(() => setItemSaveSuccess(null), 2600);
    } catch (err: any) {
      setItemError(err?.message || String(err));
    } finally {
      setIsSavingItemEdit(false);
    }
  };

  const handleMoveBucket = async (
    item: PersonaItemInstance,
    action: "equip" | "unequip"
  ) => {
    if (effectiveLocked || !onPersonaItemAction) return;
    setItemError(null);
    try {
      await onPersonaItemAction({
        item: item.name,
        item_id: item.id,
        action,
      });
    } catch (err: any) {
      setItemError(err?.message || String(err));
    }
  };

  const handleRemoveItem = async (item: PersonaItemInstance) => {
    if (effectiveLocked || !onPersonaItemAction) return;
    if (
      hasPersonaItemFlag(item, "permanent") &&
      !window.confirm(
        `"${item.name}" is marked Permanent. Remove it from ${persona.name}'s inventory anyway?`
      )
    ) {
      return;
    }
    setItemError(null);
    if (expandedItemId === item.id) {
      setExpandedItemId(null);
    }
    try {
      await onPersonaItemAction({
        item: item.name,
        item_id: item.id,
        action: "remove",
      });
    } catch (err: any) {
      setItemError(err?.message || String(err));
    }
  };

  const renderBucketSection = (
    title: string,
    emptyText: string,
    items: PersonaItemInstance[],
    bucket: "equipped" | "inventory"
  ) => (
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
          {title} ({items.length})
        </span>
      </div>

      {items.length === 0 ? (
        <div
          style={{
            fontSize: "0.75rem",
            color: "var(--text-muted)",
            fontStyle: "italic",
          }}
        >
          {emptyText}
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {items.map((item) => (
            <PersonaInventoryItemCard
              key={`${bucket}-${item.id || item.name}`}
              item={item}
              bucket={bucket}
              canEdit={canEdit}
              effectiveLocked={effectiveLocked}
              isExpanded={expandedItemId === item.id}
              isSavingItemEdit={isSavingItemEdit}
              activeWorldName={activeWorldName}
              worldArtifactNodes={worldArtifactNodes}
              linkedTitle={
                item.lore_id ? artifactTitleById.get(item.lore_id) : undefined
              }
              editItemName={editItemName}
              editItemNote={editItemNote}
              editItemDirectives={editItemDirectives}
              editIsSecret={editIsSecret}
              editTriggerKeywords={editTriggerKeywords}
              editIsPermanent={editIsPermanent}
              editIsArtifact={editIsArtifact}
              editLoreId={editLoreId}
              editUnlocksLinks={editUnlocksLinks}
              edges={scheduleContext?.edges}
              locations={locations}
              containers={scheduleContext?.containers}
              revealedEdgeIds={scheduleContext?.revealedEdgeIds}
              visitedLocationIds={scheduleContext?.visitedLocationIds}
              playerLocationId={scheduleContext?.activeLocationId ?? null}
              edgeBlockOverrides={scheduleContext?.edgeBlockOverrides}
              unlockLore={unlockLore}
              onChangeEditName={setEditItemName}
              onChangeEditNote={setEditItemNote}
              onChangeEditDirectives={setEditItemDirectives}
              onToggleEditSecret={() => setEditIsSecret((prev) => !prev)}
              onChangeEditTriggerKeywords={setEditTriggerKeywords}
              onChangeEditPermanent={setEditIsPermanent}
              onChangeEditArtifact={(checked) => {
                setEditIsArtifact(checked);
                if (checked && !editLoreId && worldArtifactNodes.length > 0) {
                  setEditLoreId(worldArtifactNodes[0].id);
                }
                if (!checked) {
                  setEditLoreId("");
                }
              }}
              onChangeEditLoreId={setEditLoreId}
              onChangeEditUnlocksLinks={setEditUnlocksLinks}
              onToggleExpand={() => handleToggleExpandItem(item)}
              onMoveBucket={(action) => handleMoveBucket(item, action)}
              onRemove={() => handleRemoveItem(item)}
              onCancelEdit={() => {
                setExpandedItemId(null);
                setItemError(null);
              }}
              onSaveEdit={() => handleSaveItemUpdate(item, bucket)}
              onJumpToLore={onJumpToLore}
            />
          ))}
        </div>
      )}
    </div>
  );

  return (
    <div
      style={{
        display: isActive ? "flex" : "none",
        flexDirection: "column",
        gap: 14,
      }}
    >
      {canEdit && (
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
          <strong>Live Campaign Inventory.</strong> Applies next turn · branch state only (does not alter your library Persona).
        </div>
      )}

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

      {canEdit && (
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
            placeholder="Add item name (e.g. Lockpicks, Trenchcoat)..."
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
            style={{ width: "160px" }}
          >
            <option value="inventory">Carried (Secret)</option>
            <option value="equipped">Equipped (Public)</option>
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

      {renderBucketSection(
        "Equipped Attire & Gear",
        "No items currently equipped.",
        equippedList,
        "equipped"
      )}
      {renderBucketSection(
        "Carried Inventory & Objects",
        "No items in carried inventory.",
        inventoryList,
        "inventory"
      )}
      {isCampaignMode && scheduleContext?.onUpdatePlayerAccess && (
        <PlayerAccessOverridesPanel
          value={scheduleContext.playerBypassBlockedLinks ?? []}
          edges={scheduleContext.edges ?? []}
          locations={[...locations]}
          containers={scheduleContext.containers}
          unlockLore={unlockLore}
          revealedEdgeIds={scheduleContext.revealedEdgeIds}
          visitedLocationIds={scheduleContext.visitedLocationIds}
          playerLocationId={scheduleContext.activeLocationId ?? null}
          edgeBlockOverrides={scheduleContext.edgeBlockOverrides}
          disabled={isMutatingLocked}
          saving={scheduleContext.isUpdatingAccess}
          error={scheduleContext.accessActionError}
          onSave={scheduleContext.onUpdatePlayerAccess}
        />
      )}
    </div>
  );
};
