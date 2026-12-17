import {
  hasItemFlag,
  type ItemFlag,
  type ItemInstance,
  type LoreNode,
} from "../../../types";

export interface ItemEditDraft {
  expandedItemId: string;
  editItemName: string;
  editItemNote: string;
  editItemDirectives: string;
  editIsPermanent: boolean;
  editIsArtifact: boolean;
  editLoreId: string;
}

/** Build the editor form draft for an inventory/equipped item instance. */
export function buildItemEditDraft(
  item: ItemInstance,
  worldArtifactNodes: readonly LoreNode[]
): ItemEditDraft {
  const isArtifact = hasItemFlag(item, "artifact");
  return {
    expandedItemId: item.id,
    editItemName: item.name,
    editItemNote: item.note || "",
    editItemDirectives: item.directives || "",
    editIsPermanent: hasItemFlag(item, "permanent"),
    editIsArtifact: isArtifact,
    editLoreId:
      item.lore_id ||
      (isArtifact && worldArtifactNodes.length > 0 ? worldArtifactNodes[0].id : ""),
  };
}

/** Resolve whether `initialExpandedItemId` should open an item editor on this render. */
export function resolveInitialExpandedItemMatch(
  initialExpandedItemId: string | null,
  lastAppliedInitialId: string | null,
  allItems: readonly ItemInstance[]
): { match: ItemInstance | null; nextLastAppliedId: string | null } {
  if (!initialExpandedItemId) {
    return { match: null, nextLastAppliedId: null };
  }
  if (lastAppliedInitialId === initialExpandedItemId) {
    return { match: null, nextLastAppliedId: lastAppliedInitialId };
  }
  const match = allItems.find((it) => it.id === initialExpandedItemId) ?? null;
  return {
    match,
    nextLastAppliedId: match ? initialExpandedItemId : lastAppliedInitialId,
  };
}

/** Validate and normalize an item edit draft into update payload fields. */
export function validateItemUpdateDraft(draft: {
  name: string;
  note: string;
  directives?: string;
  includeDirectives?: boolean;
  isPermanent: boolean;
  isArtifact: boolean;
  loreId: string;
}):
  | { ok: false; error: string }
  | {
      ok: true;
      update: {
        new_name: string;
        note: string;
        directives?: string;
        flags: ItemFlag[];
        lore_id: string | null;
      };
    } {
  const newName = draft.name.trim();
  if (!newName) return { ok: false, error: "Item name cannot be empty." };
  const trimmedNote = draft.note.trim();
  if (trimmedNote.length > 300) {
    return { ok: false, error: "Mini-lore note cannot exceed 300 characters." };
  }
  const trimmedDirectives = (draft.directives ?? "").trim();
  if (draft.includeDirectives && trimmedDirectives.length > 300) {
    return { ok: false, error: "NPC Handling Directives cannot exceed 300 characters." };
  }
  if (draft.isArtifact && !draft.loreId) {
    return {
      ok: false,
      error: "Please select a World Artifact Lore entry when marking an item as an Artifact.",
    };
  }
  const flags: ItemFlag[] = [];
  if (draft.isPermanent) flags.push("permanent");
  if (draft.isArtifact) flags.push("artifact");
  return {
    ok: true,
    update: {
      new_name: newName,
      note: trimmedNote,
      ...(draft.includeDirectives ? { directives: trimmedDirectives } : {}),
      flags,
      lore_id: draft.isArtifact ? draft.loreId : null,
    },
  };
}
