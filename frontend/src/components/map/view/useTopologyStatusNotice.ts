import { useEffect, useRef, useState } from "react";
import type React from "react";

export const MAP_CONFIRM_NOTICE_AUTO_DISMISS_MS = 3500;

export type MapStatusNoticeTone = "reminder" | "confirm" | "error";

const REMINDER_PREFIXES = [
  "Applied auto-layout",
  "Moved into ",
  "Auto-synced ",
  "Reconciled ",
  "Added unlinked ",
  "Grouped ",
  "Linked ",
] as const;

/** Classify a topology canvas status notice into reminder, confirm, or sticky error. */
export function classifyMapStatusNotice(message: string): MapStatusNoticeTone {
  if (
    message === "Map saved." ||
    message === "Reverted last map action." ||
    message.startsWith("Selected link ")
  ) {
    return "confirm";
  }
  if (REMINDER_PREFIXES.some((prefix) => message.startsWith(prefix))) {
    return "reminder";
  }
  return "error";
}

/** Clear pre-save reminder notices when the map transitions dirty -> clean without dropping save confirmations. */
export function resolveNoticeOnDirtyTransition(
  currentNotice: string | null,
  prevDirty: boolean,
  nextDirty: boolean
): string | null {
  if (
    prevDirty &&
    !nextDirty &&
    currentNotice !== null &&
    classifyMapStatusNotice(currentNotice) === "reminder"
  ) {
    return null;
  }
  return currentNotice;
}

export interface UseTopologyStatusNoticeResult {
  statusNotice: string | null;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
}

/** Manage map canvas status notices, dirty-to-clean reminder clearing, and confirmation auto-dismiss. */
export function useTopologyStatusNotice(
  effectiveDirty: boolean
): UseTopologyStatusNoticeResult {
  const [statusNotice, setStatusNotice] = useState<string | null>(null);
  const prevDirtyRef = useRef<boolean>(effectiveDirty);

  useEffect(() => {
    const prevDirty = prevDirtyRef.current;
    prevDirtyRef.current = effectiveDirty;
    if (prevDirty && !effectiveDirty) {
      setStatusNotice((curr) =>
        resolveNoticeOnDirtyTransition(curr, prevDirty, effectiveDirty)
      );
    }
  }, [effectiveDirty]);

  useEffect(() => {
    if (!statusNotice || classifyMapStatusNotice(statusNotice) !== "confirm") {
      return;
    }
    const timer = setTimeout(() => {
      setStatusNotice((curr) => (curr === statusNotice ? null : curr));
    }, MAP_CONFIRM_NOTICE_AUTO_DISMISS_MS);
    return () => clearTimeout(timer);
  }, [statusNotice]);

  return { statusNotice, setStatusNotice };
}
