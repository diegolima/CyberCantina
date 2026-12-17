import type { BaselinePsyche, GalleryImage, ItemFlag } from "./character";
import type { MovementLinkOverride } from "./party";
import type { PhysicalStance } from "./physical";

export type DisclosureDetectionMode = "llm_intent" | "token_matching" | "hybrid";

export interface PersonaAutonomousProfile {
  baseline_psyche: BaselinePsyche;
  core_persona: string;
  communication_style: string[];
  personality_traits?: string[];
  moral_code?: string[];
  quirks_flaws?: string[];
}

export function hasMinimumAutonomousProfile(
  profile: PersonaAutonomousProfile | null | undefined
): boolean {
  if (!profile || !profile.baseline_psyche) return false;
  if (!(profile.core_persona || "").trim()) return false;
  return (profile.communication_style ?? []).some((s) => Boolean(s.trim()));
}

export interface DraftAutonomousProfilePayload {
  persona_id?: string | null;
  name?: string;
  tagline?: string;
  species?: string;
  pronouns?: string;
  persona_bio?: string;
  tags?: string[];
  lore_entries?: PersonaLoreEntry[];
  world_id?: string | null;
  existing_profile?: PersonaAutonomousProfile | null;
  director_note?: string | null;
}

export interface DraftAutonomousProfileResponse {
  profile: PersonaAutonomousProfile;
}

export interface PersonaItemInstance {
  id: string;
  name: string;
  note: string;
  directives?: string;
  flags: ItemFlag[];
  lore_id?: string | null;
  is_secret: boolean;
  trigger_keywords: string[];
  unlocks_links?: MovementLinkOverride[];
}

export interface PersonaItemActionPayload {
  item?: string;
  item_id?: string | null;
  action: "equip" | "unequip" | "remove" | "add" | "update";
  target?: "equipped" | "inventory";
  new_name?: string;
  note?: string;
  directives?: string | null;
  flags?: ItemFlag[];
  lore_id?: string | null;
  is_secret?: boolean;
  trigger_keywords?: string[];
  unlocks_links?: MovementLinkOverride[];
}

export interface PersonaLoreEntry {
  id: string;
  title: string;
  content: string;
  is_secret: boolean;
  trigger_keywords: string[];
}

export interface PersonaKnowledgeProvenance {
  unlocked_at_turn_id: string;
  learned_from: string;
  display_label?: string | null;
}

export interface PersonaRecord {
  id: string;
  owner_id: string;
  name: string;
  tagline?: string;
  species?: string;
  age?: string | null;
  age_is_secret: boolean;
  sex?: string;
  pronouns?: string;
  persona_bio?: string;
  tags?: string[];
  build_and_height?: string;
  distinctive_features?: string[];
  physical_appearance?: string;
  equipped: PersonaItemInstance[];
  inventory: PersonaItemInstance[];
  lore_entries: PersonaLoreEntry[];
  portrait_url?: string | null;
  gallery?: GalleryImage[];
  autonomous_profile?: PersonaAutonomousProfile | null;
  unsupported_fields?: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface PersonaCreatePayload {
  name: string;
  tagline?: string;
  species?: string;
  age?: string | null;
  age_is_secret?: boolean;
  sex?: string;
  pronouns?: string;
  persona_bio?: string;
  tags?: string[];
  build_and_height?: string;
  distinctive_features?: string[];
  physical_appearance?: string;
  equipped?: PersonaItemInstance[];
  inventory?: PersonaItemInstance[];
  lore_entries?: PersonaLoreEntry[];
  portrait_url?: string | null;
  gallery?: GalleryImage[];
  autonomous_profile?: PersonaAutonomousProfile | null;
  unsupported_fields?: Record<string, unknown>;
}

export interface PersonaUpdatePayload {
  name?: string;
  tagline?: string;
  species?: string;
  age?: string | null;
  age_is_secret?: boolean;
  sex?: string;
  pronouns?: string;
  persona_bio?: string;
  tags?: string[];
  build_and_height?: string;
  distinctive_features?: string[];
  physical_appearance?: string;
  equipped?: PersonaItemInstance[];
  inventory?: PersonaItemInstance[];
  lore_entries?: PersonaLoreEntry[];
  autonomous_profile?: PersonaAutonomousProfile | null;
  unsupported_fields?: Record<string, unknown>;
}

export interface PersonaTurnStateSnapshot {
  turn_id: string;
  equipped: PersonaItemInstance[];
  inventory: PersonaItemInstance[];
  physical_stance?: PhysicalStance;
  physical_context?: string;
  player_bypass_blocked_links?: MovementLinkOverride[];
}

// ---------------------------------------------------------------------------
// Import / Export (.zcc) Types
// ---------------------------------------------------------------------------
