import type {
  CampaignChapterRecord,
  CampaignStateBundle,
  ChapterCreatePayload,
  ChapterCreateResponse,
  ChapterEstimatePayload,
  ChapterEstimateResponse,
  ChapterGeneratePayload,
  ChapterMarkdownExportResponse,
  ChapterMergeDirection,
  ChapterTurnsResponse,
  ChapterUpdatePayload,
  TurnRoutingDecision,
} from "../types";
import {
  API_BASE,
  fetchJson,
  parseApiErrorText,
  postSseJsonStream,
} from "./client";

export interface ChapterStreamCallbacks {
  onRouting?: (decision: TurnRoutingDecision) => void;
  onPhase?: (phase: {
    phase?: string;
    chunk_index?: number;
    chunk_total?: number;
    detail?: string;
  }) => void;
  onToken?: (delta: string) => void;
  onMetadata?: (meta: { title: string; summary: string }) => void;
  onDone?: (data: {
    chapter_id: string;
    bundle: CampaignStateBundle;
    chapter?: CampaignChapterRecord;
  }) => void;
  onError?: (detail: string) => void;
}

export const chaptersApi = {
  estimateCampaignChapter: (
    campaignId: string,
    payload: ChapterEstimatePayload,
    signal?: AbortSignal
  ) =>
    fetchJson<ChapterEstimateResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/estimate`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        signal,
      }
    ),

  createCampaignChapter: (
    campaignId: string,
    payload: ChapterCreatePayload
  ) =>
    fetchJson<ChapterCreateResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  streamCampaignChapterGeneration: async (
    campaignId: string,
    chapterId: string,
    payload: ChapterGeneratePayload,
    callbacks: ChapterStreamCallbacks,
    signal?: AbortSignal
  ): Promise<void> => {
    await postSseJsonStream(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/${encodeURIComponent(chapterId)}/generate/stream`,
      payload,
      (eventName, parsed) => {
        switch (eventName) {
          case "routing":
            callbacks.onRouting?.(parsed as TurnRoutingDecision);
            break;
          case "phase":
            callbacks.onPhase?.(parsed);
            break;
          case "token":
            if (typeof parsed?.text === "string") {
              callbacks.onToken?.(parsed.text);
            }
            break;
          case "metadata":
            callbacks.onMetadata?.({
              title: String(parsed?.title ?? ""),
              summary: String(parsed?.summary ?? ""),
            });
            break;
          case "done":
            callbacks.onDone?.(
              parsed as {
                chapter_id: string;
                bundle: CampaignStateBundle;
                chapter?: CampaignChapterRecord;
              }
            );
            break;
          case "error":
            callbacks.onError?.(
              typeof parsed?.detail === "string"
                ? parsed.detail
                : "Chapter generation failed."
            );
            break;
        }
      },
      signal,
      {
        terminalEvents: ["done", "error"],
        buildHttpError: (status, text) =>
          new Error(`Chapter stream failed (${status}): ${parseApiErrorText(status, text)}`),
      }
    );
  },

  updateCampaignChapter: (
    campaignId: string,
    chapterId: string,
    payload: ChapterUpdatePayload
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/${encodeURIComponent(chapterId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),

  updateCampaignChapterBoundary: (
    campaignId: string,
    chapterId: string,
    endTurnId: string
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/${encodeURIComponent(chapterId)}/boundary`,
      {
        method: "PATCH",
        body: JSON.stringify({ end_turn_id: endTurnId }),
      }
    ),

  splitCampaignChapter: (
    campaignId: string,
    chapterId: string,
    splitAfterTurnId: string
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/${encodeURIComponent(chapterId)}/split`,
      {
        method: "POST",
        body: JSON.stringify({ split_after_turn_id: splitAfterTurnId }),
      }
    ),

  mergeCampaignChapters: (
    campaignId: string,
    chapterId: string,
    mergeWith: ChapterMergeDirection
  ) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/${encodeURIComponent(chapterId)}/merge`,
      {
        method: "POST",
        body: JSON.stringify({ merge_with: mergeWith }),
      }
    ),

  deleteCampaignChapter: (campaignId: string, chapterId: string) =>
    fetchJson<CampaignStateBundle>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/${encodeURIComponent(chapterId)}`,
      {
        method: "DELETE",
      }
    ),

  getChapterTurns: (
    campaignId: string,
    chapterId: string,
    signal?: AbortSignal
  ) =>
    fetchJson<ChapterTurnsResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/${encodeURIComponent(chapterId)}/turns`,
      { signal }
    ),

  getCampaignChapter: (
    campaignId: string,
    chapterId: string,
    signal?: AbortSignal
  ) =>
    fetchJson<CampaignChapterRecord>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/${encodeURIComponent(chapterId)}`,
      { signal }
    ),

  exportCampaignChaptersMarkdown: (
    campaignId: string,
    signal?: AbortSignal
  ) =>
    fetchJson<ChapterMarkdownExportResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/chapters/export-markdown`,
      { signal }
    ),
};
