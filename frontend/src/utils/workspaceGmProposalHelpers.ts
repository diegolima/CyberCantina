import type {
  WorkspaceGmChangeItem,
  WorkspaceGmProposal,
  WorkspaceGmProposalTargetKind,
} from "../types";

export const ALLOWLISTED_OBJECT_INLINE_SUBFIELDS = new Set<string>([
  "title",
  "content",
  "entity_tags",
  "event_timestamp",
  "category",
  "name",
  "note",
  "flags",
  "keywords",
  "is_secret",
  "trigger_keywords",
  "context",
  "snippet",
  "summary",
  "deadline_cue",
  "mood_label",
  "valence",
  "arousal",
  "archetype",
  "benevolence",
  "belonging",
  "agency",
  "emotional_weight",
]);

export interface OpenModalDirtyState {
  world: { isOpen: boolean; entityId: string | null; isDirty: boolean };
  character: { isOpen: boolean; entityId: string | null; isDirty: boolean };
  bundledCharacter?: {
    isOpen: boolean;
    entityId: string | null;
    worldId: string | null;
    surface?: "full_sheet" | "quick_edit" | null;
    isDirty: boolean;
  };
  persona: { isOpen: boolean; entityId: string | null; isDirty: boolean };
  notes: { isOpen: boolean; isDirty: boolean };
  profile?: { isOpen: boolean; isDirty: boolean };
  admin?: { isOpen: boolean; isDirty: boolean };
}

const REQUIRED_CREATE_CHAR_FIELDS = new Set<string>([
  "name",
  "tagline",
  "core_persona",
]);

export function isRequiredCreateChangeItem(
  proposal: WorkspaceGmProposal,
  change: WorkspaceGmChangeItem
): boolean {
  return (
    proposal.operation === "create" &&
    proposal.target_kind === "character" &&
    REQUIRED_CREATE_CHAR_FIELDS.has(change.field_path)
  );
}

export function getLockedRequiredChangeIds(
  proposal?: WorkspaceGmProposal
): string[] {
  if (!proposal) return [];
  return proposal.changes
    .filter((c) => isRequiredCreateChangeItem(proposal, c))
    .map((c) => c.change_id);
}

export function getDefaultSelectedChangeIds(
  proposal: WorkspaceGmProposal
): string[] {
  return proposal.changes.map((c) => c.change_id);
}

export function toggleChangeId(
  selectedIds: string[],
  changeId: string,
  proposal?: WorkspaceGmProposal
): string[] {
  const locked = getLockedRequiredChangeIds(proposal);
  if (locked.includes(changeId) && selectedIds.includes(changeId)) {
    return selectedIds;
  }
  if (selectedIds.includes(changeId)) {
    return selectedIds.filter((id) => id !== changeId);
  }
  return [...selectedIds, changeId];
}

export function selectAllChangeIds(proposal: WorkspaceGmProposal): string[] {
  return proposal.changes.map((c) => c.change_id);
}

export function clearSelectedChangeIds(
  proposal?: WorkspaceGmProposal
): string[] {
  return getLockedRequiredChangeIds(proposal);
}

export function getEffectiveChangeValue(
  change: WorkspaceGmChangeItem,
  editedMap: Record<string, unknown>
): unknown {
  return Object.prototype.hasOwnProperty.call(editedMap, change.change_id)
    ? editedMap[change.change_id]
    : change.after;
}

export function mergeObjectSubfieldEdit(
  baseValue: unknown,
  editedMap: Record<string, unknown>,
  changeId: string,
  subfield: string,
  nextSubValue: unknown
): Record<string, unknown> {
  const currentRaw = Object.prototype.hasOwnProperty.call(editedMap, changeId)
    ? editedMap[changeId]
    : baseValue;
  const current =
    currentRaw && typeof currentRaw === "object" && !Array.isArray(currentRaw)
      ? { ...(currentRaw as Record<string, unknown>) }
      : {};
  if (!ALLOWLISTED_OBJECT_INLINE_SUBFIELDS.has(subfield)) {
    return current;
  }
  current[subfield] = nextSubValue;
  return current;
}

export function buildEditedValuesPayload(
  selectedIds: string[],
  editedMap: Record<string, unknown>,
  changes: WorkspaceGmChangeItem[]
): Record<string, unknown> {
  const selectedSet = new Set(selectedIds);
  const byId = new Map(changes.map((c) => [c.change_id, c]));
  const out: Record<string, unknown> = {};
  for (const [cid, val] of Object.entries(editedMap)) {
    if (!selectedSet.has(cid)) continue;
    const chg = byId.get(cid);
    if (
      !chg ||
      !chg.editable_inline ||
      chg.value_kind === "boolean" ||
      chg.op === "remove_item"
    ) {
      continue;
    }
    if (chg.value_kind === "number") {
      if (val === null) {
        if (chg.nullable) {
          out[cid] = null;
        }
        continue;
      }
      if (typeof val === "number" && Number.isFinite(val)) {
        out[cid] = val;
      }
      continue;
    }
    if (chg.value_kind === "string") {
      if (val === null) {
        if (chg.nullable) {
          out[cid] = null;
        }
        continue;
      }
      if (typeof val === "string") {
        if (chg.nullable && val.trim() === "") {
          out[cid] = null;
          continue;
        }
        if (chg.allowed_values?.length) {
          if (chg.allowed_values.includes(val)) {
            out[cid] = val;
          }
          continue;
        }
        out[cid] = val;
      }
      continue;
    }
    if (
      chg.value_kind === "object" &&
      val &&
      typeof val === "object" &&
      !Array.isArray(val)
    ) {
      const sanitizedObj: Record<string, unknown> = {};
      for (const [subKey, subVal] of Object.entries(
        val as Record<string, unknown>
      )) {
        if (ALLOWLISTED_OBJECT_INLINE_SUBFIELDS.has(subKey)) {
          sanitizedObj[subKey] = subVal;
        }
      }
      out[cid] = sanitizedObj;
    } else {
      out[cid] = val;
    }
  }
  return out;
}

export function formatProposalTargetKindLabel(
  kind: WorkspaceGmProposalTargetKind
): string {
  switch (kind) {
    case "world":
      return "World";
    case "character":
      return "Character";
    case "persona":
      return "Persona";
    case "note":
      return "Note";
    case "settings_section":
      return "Settings";
  }
}

export function formatProposalValueSummary(val: unknown): string {
  if (val === null || val === undefined || val === "") {
    return "— (empty)";
  }
  if (typeof val === "boolean") {
    return val ? "Enabled (true)" : "Disabled (false)";
  }
  if (Array.isArray(val)) {
    if (val.length === 0) return "[] (none)";
    return val.map((v) => String(v)).join(", ");
  }
  if (typeof val === "number") {
    return Number.isFinite(val) ? String(val) : "— (empty)";
  }
  if (typeof val === "object") {
    const rec = val as Record<string, unknown>;
    if (typeof rec.model === "string" && rec.model) {
      return typeof rec.provider_id === "string" && rec.provider_id
        ? `${rec.provider_id} / ${rec.model}`
        : rec.model;
    }
    const titleOrName = rec.title ?? rec.name ?? rec.context ?? rec.mood_label;
    const body = rec.content ?? rec.snippet ?? rec.summary ?? rec.note;
    if (typeof titleOrName === "string" && typeof body === "string" && body) {
      return `${titleOrName}: ${body}`;
    }
    if (typeof titleOrName === "string" && titleOrName) {
      return titleOrName;
    }
    return JSON.stringify(rec);
  }
  return String(val);
}

export function checkOpenModalDirtyConflict(
  proposal: WorkspaceGmProposal,
  openModals: OpenModalDirtyState
): string | null {
  if (proposal.operation === "create") {
    if (proposal.target_kind === "note") {
      if (openModals.notes.isOpen && openModals.notes.isDirty) {
        return "You have an unsaved note draft open in Notes. Save or discard that draft before applying a note proposal.";
      }
    }
    return null;
  }
  if (proposal.target_kind === "world") {
    if (
      openModals.world.isOpen &&
      openModals.world.isDirty &&
      proposal.target_id &&
      openModals.world.entityId === proposal.target_id
    ) {
      return "You have unsaved edits open in World Inspector for this world. Save or discard those edits before applying this proposal.";
    }
    if (
      openModals.bundledCharacter?.isOpen &&
      openModals.bundledCharacter.isDirty &&
      proposal.target_id &&
      openModals.bundledCharacter.worldId === proposal.target_id
    ) {
      return "You have unsaved edits open for a supporting cast member inside this world. Save or discard those cast edits before applying a World proposal.";
    }
    return null;
  }

  if (proposal.target_kind === "character") {
    if (
      openModals.character.isOpen &&
      openModals.character.isDirty &&
      proposal.target_id &&
      openModals.character.entityId === proposal.target_id
    ) {
      return "You have unsaved edits (or version history) open in Character Inspector for this character. Save, cancel, or exit history view before applying this proposal.";
    }
    if (
      openModals.bundledCharacter?.isOpen &&
      openModals.bundledCharacter.isDirty &&
      proposal.target_id &&
      openModals.bundledCharacter.entityId === proposal.target_id
    ) {
      return "You have unsaved edits (or version history) open for this supporting cast member. Save, cancel, or exit history view before applying this proposal.";
    }
    return null;
  }

  if (proposal.target_kind === "persona") {
    if (
      openModals.persona.isOpen &&
      openModals.persona.isDirty &&
      proposal.target_id &&
      openModals.persona.entityId === proposal.target_id
    ) {
      return "You have unsaved edits open in Persona Editor for this persona. Save or cancel those edits before applying this proposal.";
    }
    return null;
  }

  if (proposal.target_kind === "note") {
    if (openModals.notes.isOpen && openModals.notes.isDirty) {
      return "You have an unsaved note draft open in Notes. Save or discard that draft before applying a note proposal.";
    }
    return null;
  }

  if (proposal.target_kind === "settings_section") {
    const sec = proposal.target_id ?? "";
    const isUserSection =
      sec === "profile_preferences" || sec === "user_model_settings";
    if (isUserSection) {
      if (openModals.profile?.isOpen && openModals.profile.isDirty) {
        return "You have unsaved model or behavior changes open in Profile Preferences. Let auto-save finish or fix validation errors before applying this proposal.";
      }
      return null;
    }
    if (openModals.admin?.isOpen && openModals.admin.isDirty) {
      return "You have unsaved edits open in the Admin Panel. Save or discard those edits before applying this proposal.";
    }
    return null;
  }

  return null;
}
