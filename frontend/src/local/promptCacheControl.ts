import type { PromptCacheTtl } from "../types";
import type { RelayLlmMessage } from "./types";

const MAX_CACHE_BREAKPOINTS = 4;

export function applyPromptCacheControl(
  messages: RelayLlmMessage[],
  cacheBreakpoints: readonly number[] | undefined,
  ttl: PromptCacheTtl | undefined
): RelayLlmMessage[] {
  if ((ttl !== "5m" && ttl !== "1h") || !cacheBreakpoints || cacheBreakpoints.length === 0) {
    return messages;
  }
  const marker: Record<string, string> =
    ttl === "1h" ? { type: "ephemeral", ttl: "1h" } : { type: "ephemeral" };
  const sortedUnique = Array.from(new Set(cacheBreakpoints))
    .filter((idx) => Number.isInteger(idx) && idx >= 0 && idx < messages.length)
    .sort((a, b) => a - b)
    .slice(0, MAX_CACHE_BREAKPOINTS);
  if (sortedUnique.length === 0) return messages;

  const targetSet = new Set(sortedUnique);
  return messages.map((msg, idx) => {
    if (!targetSet.has(idx)) return msg;
    if (typeof msg.content !== "string" || !msg.content.trim()) return msg;
    return {
      ...msg,
      content: [
        {
          type: "text",
          text: msg.content,
          cache_control: { ...marker },
        },
      ],
    } as unknown as RelayLlmMessage;
  });
}

export function hasPromptCacheControl(messages: unknown): boolean {
  if (!Array.isArray(messages)) return false;
  return messages.some(
    (m) =>
      m &&
      typeof m === "object" &&
      Array.isArray((m as { content?: unknown }).content) &&
      (m as { content: unknown[] }).content.some(
        (part) => part && typeof part === "object" && "cache_control" in part
      )
  );
}

export function stripPromptCacheControl(messages: unknown): Record<string, unknown>[] {
  if (!Array.isArray(messages)) return [];
  return messages.map((msg) => {
    if (!msg || typeof msg !== "object") return msg as Record<string, unknown>;
    const rec = msg as Record<string, unknown>;
    const content = rec.content;
    if (
      Array.isArray(content) &&
      content.some((part) => part && typeof part === "object" && "cache_control" in part)
    ) {
      if (
        content.length === 1 &&
        content[0] &&
        typeof content[0] === "object" &&
        (content[0] as { type?: unknown }).type === "text" &&
        typeof (content[0] as { text?: unknown }).text === "string"
      ) {
        return { ...rec, content: (content[0] as { text: string }).text };
      }
      return {
        ...rec,
        content: content.map((part) => {
          if (part && typeof part === "object") {
            const { cache_control: _dropped, ...rest } = part as Record<string, unknown>;
            return rest;
          }
          return part;
        }),
      };
    }
    return rec;
  });
}
