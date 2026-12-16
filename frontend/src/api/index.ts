import { adminMessagesApi } from "./adminMessages";
import { authApi } from "./auth";
import { campaignsApi } from "./campaigns";
import { chaptersApi } from "./chapters";
import { charactersApi } from "./characters";
import { gmApi } from "./gm";
import { importExportApi } from "./importExport";
import { notesApi } from "./notes";
import { personasApi } from "./personas";
import { promptsApi } from "./prompts";
import { providersApi } from "./providers";
import { settingsApi } from "./settings";
import { themesApi } from "./themes";
import { worldCastApi } from "./worldCast";
import { workspaceGmApi } from "./workspaceGm";
import { worldsApi } from "./worlds";

export {
  ApiError,
  getRelayTabId,
  getStoredSessionToken,
  setOnUnauthorizedHandler,
  setStoredSessionToken,
  triggerDownload,
} from "./client";
export {
  streamCampaignTurn,
  streamPovReplay,
  type Phase4ProgressEventPayload,
  type PovReplayStreamCallbacks,
  type TurnStreamCallbacks,
} from "./stream";

export const api = {
  ...adminMessagesApi,
  ...authApi,
  ...settingsApi,
  ...providersApi,
  ...promptsApi,
  ...notesApi,
  ...worldsApi,
  ...worldCastApi,
  ...charactersApi,
  ...importExportApi,
  ...personasApi,
  ...campaignsApi,
  ...chaptersApi,
  ...gmApi,
  ...workspaceGmApi,
  ...themesApi,
};
