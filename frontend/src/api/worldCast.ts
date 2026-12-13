import type {
  CharacterRecord,
  CopyToLibraryRequest,
  WorldCastCreatePayload,
  WorldCastImportFromLibraryRequest,
} from "../types";
import { API_BASE, fetchJson } from "./client";

export const worldCastApi = {
  listWorldCast: (worldId: string) =>
    fetchJson<CharacterRecord[]>(`${API_BASE}/worlds/${worldId}/cast`),

  createWorldCastMember: (
    worldId: string,
    payload: WorldCastCreatePayload
  ) =>
    fetchJson<CharacterRecord>(`${API_BASE}/worlds/${worldId}/cast`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateWorldCastMember: (
    worldId: string,
    characterId: string,
    payload: WorldCastCreatePayload
  ) =>
    fetchJson<CharacterRecord>(
      `${API_BASE}/worlds/${worldId}/cast/${characterId}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    ),

  deleteWorldCastMember: (worldId: string, characterId: string) =>
    fetchJson<{
      character_id: string;
      pending_deletion: boolean;
      campaigns_using: number;
    }>(`${API_BASE}/worlds/${worldId}/cast/${characterId}`, {
      method: "DELETE",
    }),

  importLibraryCharacterToWorldCast: (
    worldId: string,
    payload: WorldCastImportFromLibraryRequest
  ) =>
    fetchJson<CharacterRecord>(
      `${API_BASE}/worlds/${worldId}/cast/import-from-library`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  copyCharacterToLibrary: (
    characterId: string,
    payload?: CopyToLibraryRequest
  ) =>
    fetchJson<CharacterRecord>(
      `${API_BASE}/characters/${characterId}/copy-to-library`,
      {
        method: "POST",
        body: payload ? JSON.stringify(payload) : undefined,
      }
    ),
};
