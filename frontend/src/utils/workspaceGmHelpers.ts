import type {
  LLMProvider,
  WorkspaceGmActiveContext,
  WorkspaceGmAvailability,
  WorkspaceGmMentionCandidate,
  WorkspaceGmMentionCategory,
  WorkspaceGmMentionRef,
  WorkspaceGmStatusResponse,
} from "../types";

export const MAX_WORKSPACE_GM_PINNED_MENTIONS = 10;

export const WORKSPACE_GM_WIDTH_STORAGE_KEY = "cybercantina.layout.workspaceGmWidth";
export const WORKSPACE_GM_DEFAULT_WIDTH = 420;
export const WORKSPACE_GM_WIDE_SNAP_WIDTH = 620;
export const WORKSPACE_GM_MIN_WIDTH = 340;
export const WORKSPACE_GM_MAX_WIDTH = 760;
export const WORKSPACE_GM_MIN_MAIN_WIDTH = 520;
export const WORKSPACE_GM_RESIZE_STEP = 24;
const WORKSPACE_GM_DEFAULT_SNAP_TOLERANCE = 4;

/**
 * Computes the maximum desktop drawer width that leaves at least
 * `WORKSPACE_GM_MIN_MAIN_WIDTH` for the workspace / open modal.
 */
export function computeWorkspaceGmMaxWidth(viewportWidth: number): number {
  const safeViewport = Number.isFinite(viewportWidth)
    ? viewportWidth
    : WORKSPACE_GM_MAX_WIDTH + WORKSPACE_GM_MIN_MAIN_WIDTH;
  return Math.max(
    WORKSPACE_GM_MIN_WIDTH,
    Math.min(
      WORKSPACE_GM_MAX_WIDTH,
      Math.floor(safeViewport - WORKSPACE_GM_MIN_MAIN_WIDTH)
    )
  );
}

/**
 * Clamps a candidate drawer width to safe desktop bounds `[340, maxWidth]`.
 */
export function clampWorkspaceGmWidth(
  width: number,
  viewportWidth?: number
): number {
  const maxWidth = computeWorkspaceGmMaxWidth(
    viewportWidth ??
      (typeof window !== "undefined"
        ? window.innerWidth
        : WORKSPACE_GM_MAX_WIDTH + WORKSPACE_GM_MIN_MAIN_WIDTH)
  );
  const candidate = Number.isFinite(width) ? width : WORKSPACE_GM_DEFAULT_WIDTH;
  return Math.max(WORKSPACE_GM_MIN_WIDTH, Math.min(maxWidth, Math.round(candidate)));
}

/**
 * Computes the next width on double-clicking the resize border:
 * snaps to 620px (clamped) when already at default (~420px), otherwise resets to default.
 */
export function computeNextWorkspaceGmDoubleClickWidth(
  currentWidth: number,
  viewportWidth?: number
): number {
  const defaultClamped = clampWorkspaceGmWidth(
    WORKSPACE_GM_DEFAULT_WIDTH,
    viewportWidth
  );
  const currentClamped = clampWorkspaceGmWidth(currentWidth, viewportWidth);
  if (
    Math.abs(currentClamped - defaultClamped) <=
    WORKSPACE_GM_DEFAULT_SNAP_TOLERANCE
  ) {
    return clampWorkspaceGmWidth(WORKSPACE_GM_WIDE_SNAP_WIDTH, viewportWidth);
  }
  return defaultClamped;
}

/**
 * Reads the persisted Workspace Neuromancer width from localStorage, or null if unavailable/invalid.
 */
export function readStoredWorkspaceGmWidth(): number | null {
  try {
    if (typeof window === "undefined" || !window.localStorage) return null;
    const raw = window.localStorage.getItem(WORKSPACE_GM_WIDTH_STORAGE_KEY);
    if (raw === null) return null;
    const parsed = Number(raw);
    return Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed) : null;
  } catch {
    return null;
  }
}

/**
 * Persists the preferred Workspace Neuromancer drawer width to localStorage.
 */
export function writeStoredWorkspaceGmWidth(width: number): void {
  try {
    if (typeof window === "undefined" || !window.localStorage) return;
    if (!Number.isFinite(width)) return;
    window.localStorage.setItem(
      WORKSPACE_GM_WIDTH_STORAGE_KEY,
      String(Math.round(width))
    );
  } catch {
    // Storage may be unavailable (private mode / quota).
  }
}

export interface WorkspaceMentionCategorySpec {
  id: WorkspaceGmMentionCategory;
  label: string;
  description: string;
  prefix: string;
}

export const WORKSPACE_GM_MENTION_CATEGORIES: readonly WorkspaceMentionCategorySpec[] =
  Object.freeze([
    {
      id: "worlds",
      label: "Worlds",
      description: "Saved worlds, rules, locations & lore",
      prefix: "@worlds:",
    },
    {
      id: "characters",
      label: "Characters",
      description: "Saved characters, traits, voice & gear",
      prefix: "@characters:",
    },
    {
      id: "personas",
      label: "Personas",
      description: "Saved player personas & background lore",
      prefix: "@personas:",
    },
    {
      id: "notes",
      label: "Notes",
      description: "Personal notes & worldbuilding scratchpads",
      prefix: "@notes:",
    },
    {
      id: "settings",
      label: "Settings",
      description: "Permitted model, memory & server settings",
      prefix: "@settings:",
    },
    {
      id: "mechanics",
      label: "Mechanics",
      description: "CyberCantina rules, CARE, d20, travel & memory",
      prefix: "@mechanics:",
    },
  ]);

export interface RelayAvailabilityInput {
  wsState: string;
  allProviders: LLMProvider[];
  webgpuSupported: boolean | null;
  webgpuError: string | null;
  hasBrowserCredential: boolean;
  canConfigureProviders: boolean;
}

export function computeWorkspaceGmAvailability(
  backendStatus: WorkspaceGmStatusResponse | null,
  relay: RelayAvailabilityInput
): WorkspaceGmAvailability {
  const actionOnUnhealthy: "providers" | "guided_setup" | null =
    relay.canConfigureProviders ? "providers" : null;

  if (!backendStatus) {
    return {
      available: false,
      reasonCode: "unknown",
      reasonDetail: "Checking Neuromancer model availability…",
      actionKind: null,
    };
  }

  if (backendStatus.provider_transport === "browser_relay") {
    const provider = backendStatus.provider_id
      ? relay.allProviders.find((p) => p.id === backendStatus.provider_id)
      : undefined;

    if (provider && !provider.is_enabled) {
      return {
        available: false,
        reasonCode: "provider_disabled",
        reasonDetail: "The selected Neuromancer provider is currently disabled.",
        actionKind: actionOnUnhealthy,
      };
    }
    if (provider && !provider.usable) {
      return {
        available: false,
        reasonCode: "provider_unusable",
        reasonDetail: "The selected Neuromancer provider cannot be used.",
        actionKind: actionOnUnhealthy,
      };
    }
    if (
      backendStatus.provider_type === "webgpu" &&
      relay.webgpuSupported === false
    ) {
      return {
        available: false,
        reasonCode: "provider_unusable",
        reasonDetail:
          relay.webgpuError ||
          "WebGPU is not supported or unavailable in this browser.",
        actionKind: relay.canConfigureProviders ? "guided_setup" : null,
      };
    }
    if (
      provider?.credential_storage === "browser" &&
      provider.type !== "webgpu" &&
      provider.type !== "browser_ollama" &&
      !relay.hasBrowserCredential
    ) {
      return {
        available: false,
        reasonCode: "provider_auth_error",
        reasonDetail:
          "Browser-stored API credential is missing for this provider on this device.",
        actionKind: actionOnUnhealthy,
      };
    }
    if (relay.wsState !== "connected" && !backendStatus.relay_connected) {
      return {
        available: false,
        reasonCode: "relay_disconnected",
        reasonDetail:
          "Browser inference relay is still connecting or offline.",
        actionKind: actionOnUnhealthy,
      };
    }
  }

  if (!backendStatus.available) {
    const setupCodes = new Set(["no_model", "no_provider"]);
    return {
      available: false,
      reasonCode: backendStatus.reason_code,
      reasonDetail: backendStatus.detail,
      actionKind: relay.canConfigureProviders
        ? setupCodes.has(backendStatus.reason_code)
          ? "guided_setup"
          : "providers"
        : null,
    };
  }

  return {
    available: true,
    reasonCode: "ok",
    reasonDetail: backendStatus.detail || "Neuromancer is ready.",
    actionKind: null,
  };
}

export interface ShortcutTargetLike {
  tagName?: string;
  isContentEditable?: boolean;
  closest?: (selector: string) => unknown;
}

export interface ShortcutKeyEventLike {
  key: string;
  altKey: boolean;
  shiftKey: boolean;
  ctrlKey: boolean;
  metaKey: boolean;
  defaultPrevented?: boolean;
  target?: EventTarget | ShortcutTargetLike | null;
}

const EDITABLE_TAGS = new Set(["INPUT", "TEXTAREA", "SELECT"]);

export function shouldToggleWorkspaceGmShortcut(
  event: ShortcutKeyEventLike,
  hasBlockingDialog = false
): boolean {
  if (hasBlockingDialog || event.defaultPrevented) return false;
  if (!event.altKey || !event.shiftKey || event.ctrlKey || event.metaKey) {
    return false;
  }
  if ((event.key || "").toLowerCase() !== "n") {
    return false;
  }
  const target = event.target as ShortcutTargetLike | null | undefined;
  if (target) {
    const tag = (target.tagName || "").toUpperCase();
    if (EDITABLE_TAGS.has(tag) || target.isContentEditable) {
      return false;
    }
    if (
      typeof target.closest === "function" &&
      target.closest('[data-workspace-gm-shortcut-blocked="true"]')
    ) {
      return false;
    }
  }
  return true;
}

export interface DialogStackEntry {
  id: string;
  companion: boolean;
  allowCompanion?: boolean;
}

export function isTopDialogEntry(
  stack: readonly DialogStackEntry[],
  dialogId: string
): boolean {
  if (stack.length === 0) return false;
  return stack[stack.length - 1].id === dialogId;
}

export function shouldAllowCompanionTabPassthrough(
  stack: readonly DialogStackEntry[],
  activeInsideCompanionDrawer: boolean
): boolean {
  if (!activeInsideCompanionDrawer) return false;
  const top = stack[stack.length - 1];
  if (!top) return false;
  if (top.companion) return true;
  // Allow companion Tab flow alongside a single base modal or stacked sheet modals
  // marked allowCompanion, while still trapping Tab inside nested confirm dialogs.
  const hasCompanion = stack.some((entry) => entry.companion);
  if (!hasCompanion) return false;
  const nonCompanion = stack.filter((entry) => !entry.companion);
  return (
    nonCompanion.length <= 1 ||
    nonCompanion.every((entry) => entry.allowCompanion === true)
  );
}

export interface WorkspaceGmMentionTrigger {
  mode: "browse" | "category" | "search";
  category?: WorkspaceGmMentionCategory;
  query: string;
  tokenStart: number;
  tokenEnd: number;
}

const CATEGORY_PREFIX_RE =
  /^(worlds|characters|personas|notes|settings|mechanics):([\s\S]*)$/i;

function isWordBoundaryBeforeAt(ch: string | undefined): boolean {
  if (!ch) return true;
  return /[\s(["']/.test(ch);
}

function isCompletedPinnedTokenAt(
  text: string,
  atIdx: number,
  cursorPos: number,
  pinnedMentions: readonly WorkspaceGmMentionRef[]
): boolean {
  const afterAt = text.slice(atIdx + 1);
  for (const ref of pinnedMentions) {
    if (!ref.label) continue;
    if (afterAt.startsWith(ref.label)) {
      const tokenEnd = atIdx + 1 + ref.label.length;
      const nextCh = text[tokenEnd];
      const hasDelimiter = !nextCh || /[\s.,!?;:)\]"']/.test(nextCh);
      if (hasDelimiter && cursorPos > tokenEnd) {
        return true;
      }
    }
  }
  return false;
}

export function detectWorkspaceGmMentionTrigger(
  text: string,
  cursorPos: number,
  pinnedMentions: readonly WorkspaceGmMentionRef[] = []
): WorkspaceGmMentionTrigger | null {
  const clamped = Math.max(0, Math.min(cursorPos, text.length));
  const beforeCursor = text.slice(0, clamped);
  const lineStart = beforeCursor.lastIndexOf("\n") + 1;

  for (let i = clamped - 1; i >= lineStart; i--) {
    if (text[i] !== "@") continue;
    if (!isWordBoundaryBeforeAt(i > 0 ? text[i - 1] : undefined)) continue;
    if (isCompletedPinnedTokenAt(text, i, clamped, pinnedMentions)) return null;

    const rawQuery = text.slice(i + 1, clamped);
    if (rawQuery.includes("\n")) return null;

    let tokenEnd = clamped;
    while (tokenEnd < text.length && !/[\s\n]/.test(text[tokenEnd])) {
      tokenEnd++;
    }

    if (rawQuery.length === 0) {
      return { mode: "browse", query: "", tokenStart: i, tokenEnd };
    }

    const catMatch = CATEGORY_PREFIX_RE.exec(rawQuery);
    if (catMatch) {
      return {
        mode: "category",
        category: catMatch[1].toLowerCase() as WorkspaceGmMentionCategory,
        query: catMatch[2],
        tokenStart: i,
        tokenEnd,
      };
    }

    if (/\s/.test(rawQuery)) return null;

    return { mode: "search", query: rawQuery, tokenStart: i, tokenEnd };
  }
  return null;
}

export function insertWorkspaceGmMentionToken(
  text: string,
  trigger: WorkspaceGmMentionTrigger,
  candidate: WorkspaceGmMentionCandidate,
  existingMentions: readonly WorkspaceGmMentionRef[]
): {
  nextText: string;
  nextCursor: number;
  nextMentions: WorkspaceGmMentionRef[];
} {
  const token = `@${candidate.label} `;
  const before = text.slice(0, trigger.tokenStart);
  const after = text.slice(trigger.tokenEnd).replace(/^\s+/, "");
  const nextText = `${before}${token}${after}`;
  const nextCursor = before.length + token.length;

  const alreadyPinned = existingMentions.some(
    (m) => m.kind === candidate.kind && m.id === candidate.id
  );
  const nextMentions =
    alreadyPinned || existingMentions.length >= MAX_WORKSPACE_GM_PINNED_MENTIONS
      ? [...existingMentions]
      : [
          ...existingMentions,
          { kind: candidate.kind, id: candidate.id, label: candidate.label },
        ];

  return { nextText, nextCursor, nextMentions };
}

export function applyWorkspaceCategoryDrilldown(
  text: string,
  trigger: WorkspaceGmMentionTrigger,
  category: WorkspaceGmMentionCategory
): { nextText: string; nextCursor: number } {
  const prefix = `@${category}:`;
  const before = text.slice(0, trigger.tokenStart);
  const after = text.slice(trigger.tokenEnd);
  const nextText = `${before}${prefix}${after}`;
  return { nextText, nextCursor: before.length + prefix.length };
}

export function shouldPopWorkspaceCategoryToBrowse(
  trigger: WorkspaceGmMentionTrigger | null,
  key: string
): boolean {
  return (
    key === "Backspace" &&
    Boolean(trigger && trigger.mode === "category" && trigger.query === "")
  );
}

export function syncWorkspacePinnedMentionsWithText(
  nextText: string,
  currentMentions: readonly WorkspaceGmMentionRef[]
): WorkspaceGmMentionRef[] {
  if (currentMentions.length === 0) return [];
  return currentMentions.filter((m) => nextText.includes(`@${m.label}`));
}

export function removeWorkspacePinnedMentionFromDraft(
  text: string,
  mentions: readonly WorkspaceGmMentionRef[],
  target: WorkspaceGmMentionRef
): { nextText: string; nextMentions: WorkspaceGmMentionRef[] } {
  const nextMentions = mentions.filter(
    (m) => !(m.kind === target.kind && m.id === target.id)
  );
  const token = `@${target.label}`;
  const escaped = token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const nextText = text
    .replace(new RegExp(`${escaped}\\s*`, "g"), "")
    .replace(/^\s+/, "");
  return { nextText, nextMentions };
}

export function buildSettingsSectionActiveContext(
  sectionId: string,
  label: string
): WorkspaceGmActiveContext {
  return { kind: "settings_section", id: sectionId, label };
}
