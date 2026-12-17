import type { SeedUpdateInfo } from "./seed";
import type {
  AffectiveCareState,
  AgencyLevel,
  CopingLevel,
  FeelingTone,
  IntensityLevel,
  TemperamentArchetype,
  TemperamentConfig,
  ThreatLevel,
  VoiceAnchor,
  WorldviewProfile,
} from "./affective";
import type { ChoiceComplianceOutcome } from "./mechanics";
import type {
  CharacterDefaultRoutineSpec,
  MovementLinkOverride,
  MovementPlan,
  PartyInviteDecision,
  TravelIntent,
} from "./party";
import type { PersonaKnowledgeProvenance, PersonaLoreEntry } from "./persona";
import type { AutonomyStance } from "./pov";
import type { PhysicalStance } from "./physical";
import type { WorldWizardDraft } from "./world";

export interface CharacterObjective {
  summary: string;
  deadline_cue?: string | null;
  set_at_turn_depth?: number | null;
}

export interface CharacterObjectiveOverridePayload {
  summary?: string | null;
  deadline_cue?: string | null;
  clear?: boolean;
}

export interface BaselinePsyche {
  mood_label: string;
  valence: number;
  arousal: number;
  core_drive: string;
  core_fear: string;
  default_want: string;
  default_plan: string;
  default_objective?: CharacterObjective | null;
  initial_worldview?: WorldviewProfile;
  temperament?: TemperamentConfig;
}

export type MemoryOrigin =
  | "backstory"
  | "clerk_ephemeral"
  | "clerk_promoted"
  | "compacted";

export type MemorySignificance =
  | "trauma"
  | "bonding"
  | "betrayal"
  | "revelation"
  | "vow"
  | "commitment"
  | "consolidated";

export interface MemoryShard {
  id?: string | null;
  title: string;
  content: string;
  keywords: string[];
  emotional_weight: number;
  origin?: MemoryOrigin;
  significance?: MemorySignificance | null;
  anchor_turn_id?: string | null;
  created_at_depth?: number | null;
  superseded_at_turn_id?: string | null;
}

export interface CharacterWizardSeed {
  name: string;
  archetype: string;
  role_in_story: string;
  personality_keywords: string[];
  rough_notes: string;
  world_id?: string | null;
}

export type BasicEmotion =
  | "default"
  | "happy"
  | "sad"
  | "afraid"
  | "angry"
  | "disgusted"
  | "surprised"
  | "contempt";

export interface GalleryImage {
  id: string;
  url: string;
  caption?: string;
  created_at: string;
  is_public?: boolean;
  video_asset_id?: string | null;
  video_url?: string | null;
  video_mime_type?: string | null;
  video_byte_size?: number | null;
}

export interface GalleryMediaImpactResponse {
  asset_id: string;
  campaigns_using: number;
  is_public: boolean;
  has_linked_video: boolean;
  video_byte_size: number;
}

export type ItemFlag = "permanent" | "artifact";

export interface ItemInstance {
  id: string;
  name: string;
  note: string;
  directives?: string;
  flags: ItemFlag[];
  lore_id?: string | null;
  unlocks_links?: MovementLinkOverride[];
  is_secret?: boolean;
  trigger_keywords?: string[];
}

export type InventoryItemInput = string | ItemInstance;

export interface ItemEquipActionPayload {
  item: string;
  item_id?: string | null;
  action: "equip" | "unequip" | "remove" | "add" | "update";
  target?: "equipped" | "inventory";
  character_id?: string;
  new_name?: string | null;
  note?: string | null;
  directives?: string | null;
  flags?: ItemFlag[] | null;
  lore_id?: string | null;
  unlocks_links?: MovementLinkOverride[] | null;
  is_secret?: boolean | null;
  trigger_keywords?: string[] | null;
}

function normalizeTriggerKeywords(raw?: readonly string[] | null): string[] {
  if (!Array.isArray(raw)) return [];
  const out: string[] = [];
  const seen = new Set<string>();
  for (const kw of raw) {
    const clean = String(kw ?? "").trim().toLowerCase();
    if (clean && !seen.has(clean)) {
      seen.add(clean);
      out.push(clean);
    }
  }
  return out;
}

export function normalizeItemInstance(
  raw: InventoryItemInput,
  fallbackIndex = 0,
  defaultIsSecret?: boolean
): ItemInstance {
  if (typeof raw === "string") {
    const trimmed = raw.trim();
    return {
      id: `legacy_${fallbackIndex}_${trimmed.toLowerCase().replace(/[^a-z0-9]+/g, "_")}`,
      name: trimmed,
      note: "",
      flags: [],
      lore_id: null,
      ...(defaultIsSecret !== undefined
        ? { is_secret: defaultIsSecret, trigger_keywords: [] }
        : {}),
    };
  }
  const cleanFlags = Array.from(
    new Set(
      (raw.flags ?? []).filter(
        (f): f is ItemFlag => f === "permanent" || f === "artifact"
      )
    )
  );
  const resolvedSecret =
    raw.is_secret !== undefined ? Boolean(raw.is_secret) : defaultIsSecret;
  return {
    id: raw.id || `item_${fallbackIndex}_${(raw.name || "").toLowerCase().replace(/[^a-z0-9]+/g, "_")}`,
    name: (raw.name ?? "").trim(),
    note: raw.note ?? "",
    ...(raw.directives !== undefined ? { directives: raw.directives } : {}),
    flags: cleanFlags,
    lore_id: raw.lore_id ?? null,
    ...(raw.unlocks_links ? { unlocks_links: raw.unlocks_links } : {}),
    ...(resolvedSecret !== undefined ? { is_secret: resolvedSecret } : {}),
    ...(raw.trigger_keywords !== undefined
      ? { trigger_keywords: normalizeTriggerKeywords(raw.trigger_keywords) }
      : {}),
  };
}

export function normalizeItemList(
  raw?: readonly InventoryItemInput[] | null,
  defaultIsSecret?: boolean
): ItemInstance[] {
  if (!raw || raw.length === 0) return [];
  return raw
    .map((entry, idx) => normalizeItemInstance(entry, idx, defaultIsSecret))
    .filter((it) => it.name.length > 0);
}

export function splitLegacyWornItems(
  equipped?: readonly InventoryItemInput[] | null,
  inventory?: readonly InventoryItemInput[] | null
): { equippedList: ItemInstance[]; inventoryList: ItemInstance[] } {
  let equippedList = normalizeItemList(equipped);
  let inventoryList = normalizeItemList(inventory);
  if (
    equippedList.length === 0 &&
    inventoryList.some((it) => /^\[(?:worn|equipped)\]/i.test(it.name))
  ) {
    equippedList = inventoryList
      .filter((it) => /^\[(?:worn|equipped)\]/i.test(it.name))
      .map((it) => ({
        ...it,
        name: it.name.replace(/^\[(?:worn|equipped)\]\s*/i, "").trim(),
      }))
      .filter((it) => it.name.length > 0);
    inventoryList = inventoryList.filter(
      (it) => !/^\[(?:worn|equipped)\]/i.test(it.name)
    );
  }
  return { equippedList, inventoryList };
}

export function hasItemFlag(item: ItemInstance, flag: ItemFlag): boolean {
  return item.flags.includes(flag);
}

export interface MoodPreset {
  id: string;
  label: string;
  valence: number;
  arousal: number;
}

export const BASELINE_MOOD_PRESETS: MoodPreset[] = [
  { id: "calm_composed", label: "Calm & Composed", valence: 0.2, arousal: 0.2 },
  { id: "wary_guarded", label: "Wary & Guarded", valence: -0.2, arousal: 0.4 },
  { id: "melancholy_subdued", label: "Melancholy & Subdued", valence: -0.5, arousal: 0.2 },
  { id: "hostile_tense", label: "Hostile & Tense", valence: -0.7, arousal: 0.8 },
  { id: "uneasy_on_edge", label: "Uneasy & On-Edge", valence: -0.4, arousal: 0.6 },
  { id: "warm_receptive", label: "Warm & Receptive", valence: 0.6, arousal: 0.3 },
  { id: "elated_triumphant", label: "Elated & Triumphant", valence: 0.8, arousal: 0.7 },
];

export type CharacterScope = "library" | "world_bundled" | "campaign_persona";

export interface CharacterWizardDraft {
  name: string;
  character_scope?: CharacterScope;
  address_aliases?: string[];
  default_starting_location_id?: string | null;
  default_routine?: CharacterDefaultRoutineSpec | null;
  tagline: string;
  character_bio?: string;
  physical_appearance?: string;
  species?: string;
  sex?: string;
  pronouns?: string;
  age?: string;
  age_is_secret?: boolean;
  build_and_height?: string;
  distinctive_features?: string[];
  posture?: string;
  mannerisms?: string[];
  modifications?: string[];
  visual_aesthetic?: string;
  personality_traits?: string[];
  core_persona: string;
  moral_code?: string[];
  quirks_flaws?: string[];
  communication_style?: string[];
  initial_message: string;
  equipped?: InventoryItemInput[];
  inventory: InventoryItemInput[];
  voice_anchors: VoiceAnchor[];
  baseline_psyche: BaselinePsyche;
  memory_shards: MemoryShard[];
  lore_entries?: PersonaLoreEntry[];
  tags?: string[];
  creator?: string;
  creator_notes?: string;
  portraits?: Record<string, string>;
  gallery?: GalleryImage[];
  unsupported_fields?: Record<string, unknown>;
}

export interface SillyTavernImportResponse {
  draft: CharacterWizardDraft;
  preassigned_character_id: string;
  auto_generated_world?: WorldWizardDraft | null;
  media_warning?: string | null;
}

export interface CharacterRecord extends Omit<CharacterWizardDraft, "equipped" | "inventory"> {
  id: string;
  world_id?: string | null;
  character_scope?: CharacterScope;
  origin_campaign_id?: string | null;
  address_aliases?: string[];
  pending_deletion?: boolean;
  version: number;
  equipped?: ItemInstance[];
  inventory: ItemInstance[];
  tags: string[];
  creator: string;
  creator_notes: string;
  portraits: Record<string, string>;
  gallery: GalleryImage[];
  created_at: string;
  seed_update?: SeedUpdateInfo | null;
}

export interface WorldCastCreatePayload {
  name: string;
  tagline: string;
  address_aliases?: string[];
  core_persona: string;
  default_starting_location_id?: string | null;
  default_routine?: CharacterDefaultRoutineSpec | null;
  voice_anchors?: VoiceAnchor[];
  temperament_archetype?: TemperamentArchetype | null;
  baseline_psyche?: BaselinePsyche | null;
  age_is_secret?: boolean;
  lore_entries?: PersonaLoreEntry[];
  tags?: string[];
  creator_notes?: string;
}

export interface WorldCastImportFromLibraryRequest {
  source_character_id: string;
}

export interface CopyToLibraryRequest {
  name?: string | null;
  clear_world_link?: boolean;
}

export interface CharacterVersionSummary {
  id: string;
  character_id: string;
  version: number;
  created_at: string;
}

export type DoorDecision =
  | "admit_once"
  | "unlock_door"
  | "step_out"
  | "talk_through_door"
  | "ignore_silent";

export interface CognitionBlock {
  recall: string;
  feeling: string;
  feeling_tone?: FeelingTone | null;
  feeling_intensity?: IntensityLevel | null;
  feeling_agency?: AgencyLevel | null;
  scene_threat?: ThreatLevel | null;
  scene_coping?: CopingLevel | null;
  valence: number;
  arousal: number;
  want: string;
  plan: string;
  skipped?: boolean;
  selected_choice?: string | null;
  choice_compliance?: ChoiceComplianceOutcome | null;
  choice_compliance_note?: string | null;
  travel_intent?: TravelIntent;
  party_invite_decision?: PartyInviteDecision | null;
  door_decision?: DoorDecision | null;
}

export type CharacterJoinEntryMode = "arrived" | "present_for_stay";

export interface CharacterJoinMetadata {
  joined_at_turn_id: string;
  joined_at_depth: number;
  join_location_id: string;
  entry_mode: CharacterJoinEntryMode;
  witness_from_turn_id?: string | null;
  witness_from_depth?: number | null;
  arrival_cue_pending?: boolean;
}

export type ActorDisclosureProvenance = PersonaKnowledgeProvenance;

export interface CharacterDiscoveredState {
  visited_location_ids: string[];
  visited_container_ids: string[];
  revealed_lore_ids: string[];
  revealed_edge_ids: string[];
  revealed_prop_ids: string[];
  met_character_ids: string[];
}

export interface CharacterStateSnapshot {
  turn_id: string;
  character_id: string;
  current_location_id: string;
  mood_label: string;
  valence: number;
  arousal: number;
  active_want: string;
  active_plan: string;
  arc_objective?: CharacterObjective | null;
  movement_plan?: MovementPlan | null;
  join_meta?: CharacterJoinMetadata | null;
  relationship_notes: Record<string, string>;
  equipped?: ItemInstance[];
  inventory: ItemInstance[];
  unlocked_persona_keys?: string[];
  persona_knowledge_provenance?: Record<string, PersonaKnowledgeProvenance>;
  bypass_blocked_links?: MovementLinkOverride[];
  discovered_state?: CharacterDiscoveredState;
  actor_disclosures?: Record<string, string[]>;
  actor_disclosure_provenance?: Record<string, ActorDisclosureProvenance>;
  care_state?: AffectiveCareState | null;
  physical_stance?: PhysicalStance;
  physical_context?: string;
  autonomy_stance?: AutonomyStance;
  handover_seeded_at_turn_id?: string | null;
  paused_transit_from_location_id?: string | null;
}
