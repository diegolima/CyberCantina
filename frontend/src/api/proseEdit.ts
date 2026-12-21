import type {
  ProseReplaceApplyResponse,
  ProseReplacePreviewRequest,
  ProseReplacePreviewResponse,
  ProseReplaceTurnEditItem,
  ProseReplaceUndoItem,
  ProseReplaceUndoResponse,
  TurnProseEditResponse,
} from "../types";
import { API_BASE, fetchJson } from "./client";

export const proseEditApi = {
  updateTurnProse: (campaignId: string, turnId: string, rawProse: string) =>
    fetchJson<TurnProseEditResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/turns/${encodeURIComponent(turnId)}/prose`,
      {
        method: "PATCH",
        body: JSON.stringify({ raw_prose: rawProse }),
      }
    ),

  revertTurnProse: (campaignId: string, turnId: string) =>
    fetchJson<TurnProseEditResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/turns/${encodeURIComponent(turnId)}/prose/revert`,
      {
        method: "POST",
      }
    ),

  previewProseReplace: (
    campaignId: string,
    payload: ProseReplacePreviewRequest
  ) =>
    fetchJson<ProseReplacePreviewResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/prose-replace/preview`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  applyProseReplace: (
    campaignId: string,
    edits: ProseReplaceTurnEditItem[]
  ) =>
    fetchJson<ProseReplaceApplyResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/prose-replace/apply`,
      {
        method: "POST",
        body: JSON.stringify({ edits }),
      }
    ),

  undoProseReplace: (campaignId: string, items: ProseReplaceUndoItem[]) =>
    fetchJson<ProseReplaceUndoResponse>(
      `${API_BASE}/campaigns/${encodeURIComponent(campaignId)}/prose-replace/undo`,
      {
        method: "POST",
        body: JSON.stringify({ items }),
      }
    ),
};
