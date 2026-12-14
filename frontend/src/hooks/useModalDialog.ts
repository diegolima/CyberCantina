import { useEffect, useId, useRef } from "react";
import {
  type DialogStackEntry,
  isTopDialogEntry,
  shouldAllowCompanionTabPassthrough,
} from "../utils/workspaceGmHelpers";

const openDialogStack: DialogStackEntry[] = [];

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "textarea:not([disabled])",
  'input:not([disabled]):not([type="hidden"])',
  "select:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  const nodes = Array.from(
    container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
  );
  return nodes.filter((el) => {
    if (el.hasAttribute("disabled") || el.getAttribute("aria-hidden") === "true") {
      return false;
    }
    if (el === document.activeElement) return true;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") {
      return false;
    }
    return el.getClientRects().length > 0;
  });
}

export interface UseModalDialogOptions {
  isOpen?: boolean;
  onClose?: () => void;
  disableEscape?: boolean;
  companion?: boolean;
  allowCompanion?: boolean;
  dialogRef: React.RefObject<HTMLElement | null>;
}

/**
 * Stack-aware, SSR-safe dialog accessibility hook:
 * - Maintains a module-level stack so nested dialogs never fight over focus or Escape.
 * - Traps Tab / Shift+Tab within the topmost dialog (allowing companion drawer passthrough when topmost).
 * - Routes Escape to `onClose` for the topmost dialog (unless `disableEscape`).
 * - Restores focus to the triggering element on close.
 */
export function useModalDialog({
  isOpen = true,
  onClose,
  disableEscape = false,
  companion = false,
  allowCompanion = false,
  dialogRef,
}: UseModalDialogOptions): void {
  const dialogId = useId();
  const onCloseRef = useRef(onClose);
  const disableEscapeRef = useRef(disableEscape);
  onCloseRef.current = onClose;
  disableEscapeRef.current = disableEscape;

  useEffect(() => {
    if (!isOpen || typeof document === "undefined") return;

    openDialogStack.push({ id: dialogId, companion, allowCompanion });
    const previousActive =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    const container = dialogRef.current;
    if (container && !container.contains(document.activeElement)) {
      const focusable = getFocusableElements(container);
      if (focusable.length > 0) {
        focusable[0].focus();
      } else {
        container.focus();
      }
    }

    const handleKeyDown = (e: KeyboardEvent) => {
      if (!isTopDialogEntry(openDialogStack, dialogId)) return;
      if (e.defaultPrevented) return;

      if (e.key === "Escape") {
        if (!disableEscapeRef.current && onCloseRef.current) {
          e.preventDefault();
          e.stopPropagation();
          onCloseRef.current();
        }
        return;
      }

      if (e.key !== "Tab") return;
      const active = document.activeElement;
      const inCompanionDrawer = Boolean(
        active instanceof HTMLElement &&
          active.closest('[data-workspace-gm-drawer="true"]')
      );
      if (
        shouldAllowCompanionTabPassthrough(openDialogStack, inCompanionDrawer)
      ) {
        // Companion drawer handles natural Tab flow when it sits above a base modal.
        if (companion) {
          const panel = dialogRef.current;
          if (!panel) return;
          const focusable = getFocusableElements(panel);
          if (focusable.length === 0) return;
          const first = focusable[0];
          const last = focusable[focusable.length - 1];
          if (e.shiftKey && (active === first || active === panel)) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && active === last) {
            e.preventDefault();
            first.focus();
          }
        }
        return;
      }

      const panel = dialogRef.current;
      if (!panel) return;
      if (companion && !panel.contains(active)) {
        // Non-blocking companion drawer never yanks Tab focus out of HomeScreen or side-by-side modals.
        return;
      }
      const focusable = getFocusableElements(panel);
      if (focusable.length === 0) {
        e.preventDefault();
        panel.focus();
        return;
      }

      const first = focusable[0];
      const last = focusable[focusable.length - 1];

      if (!panel.contains(active)) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
        return;
      }

      if (e.shiftKey) {
        if (active === first || active === panel) {
          e.preventDefault();
          last.focus();
        }
      } else if (active === last) {
        e.preventDefault();
        first.focus();
      }
    };

    // Listen in bubble phase so inner React controls (e.g. inline edit inputs,
    // search boxes, pickers) can handle and stopPropagation() on Escape first.
    document.addEventListener("keydown", handleKeyDown, false);
    return () => {
      document.removeEventListener("keydown", handleKeyDown, false);
      for (let idx = openDialogStack.length - 1; idx >= 0; idx -= 1) {
        if (openDialogStack[idx].id === dialogId) {
          openDialogStack.splice(idx, 1);
          break;
        }
      }
      if (previousActive && previousActive.isConnected) {
        previousActive.focus();
      }
    };
  }, [allowCompanion, companion, dialogId, dialogRef, isOpen]);
}
