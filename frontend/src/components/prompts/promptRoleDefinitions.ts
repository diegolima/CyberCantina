import { BookOpen, Brain, LucideIcon, Sparkles } from "lucide-react";
import type { PromptMetadata, PromptPresetCategory } from "../../types";

export type PromptRoleId = PromptPresetCategory;

export interface PromptRoleMeta {
  id: PromptRoleId;
  title: string;
  subtitle: string;
  description: string;
  accent: string;
  icon: LucideIcon;
}

export const PROMPT_ROLES: PromptRoleMeta[] = [
  {
    id: "storytelling",
    title: "Storytelling",
    subtitle: "Narrative, Dialogue & Prose",
    description:
      "Actor Zone 1, Storyteller, Narrator, GM Talk, Chapter Novelizer, and pure-prose summaries.",
    accent: "var(--accent-amber)",
    icon: BookOpen,
  },
  {
    id: "cognition",
    title: "Cognition",
    subtitle: "Subconscious & Interiority",
    description:
      "Private character thoughts (recall, feeling, want, plan) before narrative prose is written.",
    accent: "var(--accent-purple, #a855f7)",
    icon: Brain,
  },
  {
    id: "wizard",
    title: "Wizards",
    subtitle: "World & Character Generators",
    description:
      "Offline generative tools for building worlds, topologies, 3-pass character sheets, and card imports.",
    accent: "var(--accent-emerald)",
    icon: Sparkles,
  },
];

/** Filter authoritative backend prompt metadata by preset role category. */
export function getPromptsForRole(
  metadata: PromptMetadata[],
  roleId: PromptRoleId
): PromptMetadata[] {
  return metadata.filter(
    (meta) => meta.scope === "preset" && meta.category === roleId
  );
}

/** Resolve the preset role ID for a metadata entry (defaults to storytelling). */
export function getRoleForPromptMeta(meta: PromptMetadata): PromptRoleId {
  if (meta.category === "cognition" || meta.category === "wizard") {
    return meta.category;
  }
  return "storytelling";
}
