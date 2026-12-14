import { useCallback, useEffect, useRef, useState } from "react";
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

export interface StatusNoticeEntry {
  text: string;
  seq: number;
}

/** Resolve a React SetStateAction<string | null> against a sequenced notice entry so repeated confirm notices reset timers. */
export function applyStatusNoticeAction(
  prev: StatusNoticeEntry | null,
  action: React.SetStateAction<string | null>,
  nextSeq: number
): StatusNoticeEntry | null {
  const nextText = typeof action === "function" ? action(prev?.text ?? null) : action;
  return nextText === null ? null : { text: nextText, seq: nextSeq };
}

export interface UseTopologyStatusNoticeResult {
  statusNotice: string | null;
  setStatusNotice: React.Dispatch<React.SetStateAction<string | null>>;
}

/** Manage map canvas status notices, dirty-to-clean reminder clearing, and confirmation auto-dismiss. */
export function useTopologyStatusNotice(
  effectiveDirty: boolean
): UseTopologyStatusNoticeResult {
  const [notice, setNotice] = useState<StatusNoticeEntry | null>(null);
  const seqRef = useRef(0);
  const prevDirtyRef = useRef<boolean>(effectiveDirty);

  const setStatusNotice = useCallback<React.Dispatch<React.SetStateAction<string | null>>>(
    (action) => {
      setNotice((prev) => applyStatusNoticeAction(prev, action, ++seqRef.current));
    },
    []
  );

  useEffect(() => {
    const prevDirty = prevDirtyRef.current;
    prevDirtyRef.current = effectiveDirty;
    if (prevDirty && !effectiveDirty) {
      setStatusNotice((curr) =>
        resolveNoticeOnDirtyTransition(curr, prevDirty, effectiveDirty)
      );
    }
  }, [effectiveDirty, setStatusNotice]);

  useEffect(() => {
    if (!notice || classifyMapStatusNotice(notice.text) !== "confirm") {
      return;
    }
    const activeSeq = notice.seq;
    const timer = setTimeout(() => {
      setNotice((curr) => (curr?.seq === activeSeq ? null : curr));
    }, MAP_CONFIRM_NOTICE_AUTO_DISMISS_MS);
    return () => clearTimeout(timer);
  }, [notice]);

  return { statusNotice: notice?.text ?? null, setStatusNotice };
}
