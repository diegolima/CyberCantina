import type {
  WorkspaceGmActiveContext,
  WorkspaceGmMentionCategory,
  WorkspaceGmMentionRef,
  WorkspaceGmMentionsResponse,
  WorkspaceGmMessagesResponse,
  WorkspaceGmProposal,
  WorkspaceGmProposalActionResponse,
  WorkspaceGmProposalApplyRequest,
  WorkspaceGmProposalApplyResponse,
  WorkspaceGmStatusResponse,
  WorkspaceGmStreamDoneEvent,
  WorkspaceGmStreamMetaEvent,
  WorkspaceGmStreamToolStatusEvent,
} from "../types";
import {
  API_BASE,
  buildAuthHeaders,
  fetchJson,
  notifyUnauthorized,
  parseApiError,
} from "./client";

export interface WorkspaceGmStreamCallbacks {
  onMeta?: (meta: WorkspaceGmStreamMetaEvent) => void;
  onToolStatus?: (status: WorkspaceGmStreamToolStatusEvent) => void;
  onNotice?: (detail: string) => void;
  onProposal?: (proposal: WorkspaceGmProposal) => void;
  onToken?: (delta: string) => void;
  onDone?: (data: WorkspaceGmStreamDoneEvent) => void;
  onError?: (detail: string) => void;
}

export const workspaceGmApi = {
  getWorkspaceGmStatus: (probe = false) =>
    fetchJson<WorkspaceGmStatusResponse>(
      `${API_BASE}/workspace/gm/status${probe ? "?probe=true" : ""}`
    ),

  getWorkspaceGmMessages: () =>
    fetchJson<WorkspaceGmMessagesResponse>(`${API_BASE}/workspace/gm/messages`),

  clearWorkspaceGmMessages: () =>
    fetchJson<{ cleared: boolean; deleted: number }>(
      `${API_BASE}/workspace/gm/messages`,
      { method: "DELETE" }
    ),

  searchWorkspaceGmMentions: (
    params?: {
      category?: WorkspaceGmMentionCategory;
      q?: string;
      limit?: number;
      active_world_id?: string;
    },
    signal?: AbortSignal
  ) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.q) qs.set("q", params.q);
    if (params?.limit !== undefined) qs.set("limit", String(params.limit));
    if (params?.active_world_id) qs.set("active_world_id", params.active_world_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return fetchJson<WorkspaceGmMentionsResponse>(
      `${API_BASE}/workspace/gm/mentions${suffix}`,
      { signal }
    );
  },

  streamWorkspaceGmChat: async (
    payload: {
      message: string;
      active_context?: WorkspaceGmActiveContext | null;
      mentions: WorkspaceGmMentionRef[];
    },
    callbacks: WorkspaceGmStreamCallbacks,
    signal?: AbortSignal
  ): Promise<void> => {
    const response = await fetch(`${API_BASE}/workspace/gm/chat`, {
      method: "POST",
      credentials: "include",
      headers: buildAuthHeaders(),
      body: JSON.stringify(payload),
      signal,
    });

    if (!response.ok || !response.body) {
      const text = await response.text();
      if (response.status === 401) {
        notifyUnauthorized();
      }
      throw parseApiError(response.status, text);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";

      for (const block of blocks) {
        if (!block.trim()) continue;
        let eventName = "message";
        let dataJson = "";
        for (const line of block.split("\n")) {
          if (line.startsWith("event:")) {
            eventName = line.slice("event:".length).trim();
          } else if (line.startsWith("data:")) {
            dataJson += line.slice("data:".length).trim();
          }
        }
        if (!dataJson) continue;
        const parsed = JSON.parse(dataJson) as Record<string, unknown>;

        switch (eventName) {
          case "meta":
            callbacks.onMeta?.(parsed as unknown as WorkspaceGmStreamMetaEvent);
            break;
          case "tool_status":
            callbacks.onToolStatus?.(
              parsed as unknown as WorkspaceGmStreamToolStatusEvent
            );
            break;
          case "notice":
            if (typeof parsed.detail === "string") {
              callbacks.onNotice?.(parsed.detail);
            }
            break;
          case "proposal":
            callbacks.onProposal?.(parsed as unknown as WorkspaceGmProposal);
            break;
          case "token":
            if (typeof parsed.text === "string") {
              callbacks.onToken?.(parsed.text);
            }
            break;
          case "done":
            callbacks.onDone?.(parsed as unknown as WorkspaceGmStreamDoneEvent);
            break;
          case "error":
            callbacks.onError?.(
              typeof parsed.detail === "string"
                ? parsed.detail
                : "Neuromancer encountered an error."
            );
            break;
          default:
            break;
        }
      }
    }
  },

  applyWorkspaceGmProposal: (
    messageId: string,
    proposalId: string,
    payload: WorkspaceGmProposalApplyRequest
  ) =>
    fetchJson<WorkspaceGmProposalApplyResponse>(
      `${API_BASE}/workspace/gm/proposals/${encodeURIComponent(messageId)}/${encodeURIComponent(proposalId)}/apply`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  dismissWorkspaceGmProposal: (messageId: string, proposalId: string) =>
    fetchJson<WorkspaceGmProposalActionResponse>(
      `${API_BASE}/workspace/gm/proposals/${encodeURIComponent(messageId)}/${encodeURIComponent(proposalId)}/dismiss`,
      { method: "POST" }
    ),
};
