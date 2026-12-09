export interface GmFailedPrompt<M> {
  tempMessageId: string;
  text: string;
  mentions: M[];
}

const INTERRUPTED_PATTERNS = [
  "network error",
  "failed to fetch",
  "networkerror",
  "load failed",
  "network request failed",
  "connection was lost",
  "incomplete chunked",
  "incomplete_chunked",
  "http2_protocol_error",
];

function looksLikeHtmlError(raw: string): boolean {
  const trimmed = raw.trim();
  if (!trimmed) return false;
  if (trimmed.startsWith("<")) return true;
  return /<!doctype|<html/i.test(trimmed);
}

/** Format SSE / fetch stream failures into clear, actionable user-facing text. */
export function formatGmStreamError(
  err: unknown,
  assistantName = "Neuromancer"
): string {
  const rawMessage =
    err instanceof Error
      ? err.message
      : typeof err === "string"
        ? err
        : typeof err === "object" &&
            err !== null &&
            typeof (err as { message?: unknown }).message === "string"
          ? String((err as { message: string }).message)
          : "";

  const status =
    typeof err === "object" &&
    err !== null &&
    typeof (err as { status?: unknown }).status === "number"
      ? (err as { status: number }).status
      : null;

  if (status === 504 || status === 524) {
    return `The request to ${assistantName} timed out before the model finished responding (HTTP ${status}). For large multi-field edits, try requesting fewer changes at once.`;
  }
  if (status === 502 || status === 503) {
    return `${assistantName} could not be reached through the server or proxy (HTTP ${status}). Check your connection and try again.`;
  }
  if (status !== null && looksLikeHtmlError(rawMessage)) {
    return `${assistantName} returned an unexpected server error (HTTP ${status}). Please try again.`;
  }

  const lower = rawMessage.toLowerCase();
  if (
    err instanceof TypeError ||
    INTERRUPTED_PATTERNS.some((pattern) => lower.includes(pattern))
  ) {
    return `Connection to ${assistantName} was interrupted before the response completed. Large multi-field edits can take longer to generate — try again or split the request into fewer changes at a time.`;
  }

  if (looksLikeHtmlError(rawMessage)) {
    return `${assistantName} returned an unexpected server or proxy error. Please try again.`;
  }

  const trimmed = rawMessage.trim();
  return trimmed || `${assistantName} request failed.`;
}

/** Format campaign turn SSE / fetch failures into clear, actionable user-facing text. */
export function formatTurnStreamError(err: unknown): string {
  const rawMessage =
    err instanceof Error
      ? err.message
      : typeof err === "string"
        ? err
        : typeof err === "object" &&
            err !== null &&
            typeof (err as { message?: unknown }).message === "string"
          ? String((err as { message: string }).message)
          : "";

  const lower = rawMessage.toLowerCase();
  if (
    err instanceof TypeError ||
    INTERRUPTED_PATTERNS.some((pattern) => lower.includes(pattern))
  ) {
    return "Connection was interrupted before the turn finished streaming. The model may have taken too long to respond — please try again.";
  }

  if (looksLikeHtmlError(rawMessage)) {
    return "The server or proxy returned an unexpected error while streaming the turn. Please try again.";
  }

  const trimmed = rawMessage.trim();
  return trimmed || "Turn streaming failed.";
}
