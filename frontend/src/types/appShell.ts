import type {
  ChapterLengthPreset,
  ChapterPovMode,
  ChapterRoutingMode,
} from "./chapter";
import type { CharacterRecord } from "./character";
import type { CodexReturnTarget, MechanicsTopicId } from "./mechanics";
import type { PersonaRecord } from "./persona";
import type { CampaignRecord } from "./turn";
import type { WorldRecord } from "./world";

export type WorldTab =
  | "base"
  | "media"
  | "map"
  | "cast"
  | "codex"
  | "settings"
  | "unsupported";

export type CodexCharacterSubtab =
  | "bio"
  | "appearance"
  | "personality"
  | "voice"
  | "memories"
  | "inventory"
  | "current"
  | "schedule"
  | "media";

export type CodexFocusRequest =
  | {
      kind?: "lore";
      loreId: string;
      returnTarget?: CodexReturnTarget | null;
      nonce: number;
    }
  | {
      kind: "location";
      locationId: string;
      loreId?: string;
      returnTarget?: CodexReturnTarget | null;
      nonce: number;
    }
  | {
      kind: "character";
      characterId: string;
      initialSubtab?: CodexCharacterSubtab;
      nonce: number;
    }
  | {
      kind: "persona";
      personaId: string;
      nonce: number;
    }
  | {
      kind: "mechanics";
      topicId: MechanicsTopicId;
      returnTarget?: CodexReturnTarget | null;
      nonce: number;
    };

export type StoryModalTab =
  | "chapters"
  | "major_events"
  | "timelines"
  | "bookmarks";

export interface PendingChapterStreamRequest {
  chapterId: string;
  povMode: ChapterPovMode;
  lengthPreset: ChapterLengthPreset;
  steeringNote: string;
  keepExistingTitle: boolean;
  overwriteUserEdits: boolean;
  routingMode?: ChapterRoutingMode;
  routingRuleId?: string | null;
}

export type ContextHealthTab =
  | "telemetry"
  | "scene_recall"
  | "episodic_memory"
  | "lore_index";

export type DeleteTarget =
  | { kind: "character"; character: CharacterRecord; campaignsUsing: CampaignRecord[] }
  | {
      kind: "world";
      world: WorldRecord;
      campaignsUsing: CampaignRecord[];
      siblingMediaCampaignsCount?: number;
      mediaCount?: number;
      bundledCastCount?: number;
    }
  | { kind: "persona"; persona: PersonaRecord; campaignsUsing: CampaignRecord[] }
  | { kind: "campaign"; campaign: CampaignRecord };

export type SeedUpdateTarget =
  | { kind: "world"; world: WorldRecord }
  | { kind: "character"; character: CharacterRecord };

export type AdminInitialTab =
  | "users"
  | "providers"
  | "models"
  | "prompts"
  | "server"
  | "communication";

export type ProfileInitialSubTab =
  | "behavior"
  | "prompts"
  | "models"
  | "providers";

export type CharacterMapFocusTarget =
  | { kind: "location"; id: string }
  | {
      kind: "transit";
      fromLocationId: string;
      toLocationId: string;
      edgeId?: string;
    };

export type MapExternalFocusIntent =
  | {
      kind: "location";
      id: string;
      highlightCharacterId?: string;
    }
  | { kind: "container"; id: string }
  | {
      kind: "transit";
      fromLocationId: string;
      toLocationId: string;
      edgeId?: string;
      highlightCharacterId?: string;
    };

export type MapExternalFocusRequest = MapExternalFocusIntent & {
  nonce: number;
};

export type ExternalMapFocusHighlight =
  | { kind: "location"; id: string; characterId?: string }
  | { kind: "transit"; pairKey: string; characterId?: string };

export interface ScrollTargetTurnRequest {
  turnId: string;
  nonce: number;
  highlight?: boolean;
}

export interface ContextHealthRequest {
  tab: ContextHealthTab;
  nonce: number;
}
