import { describe, expect, it } from "vitest";
import type { PromptMetadata } from "../../../types";
import {
  PROMPT_ROLES,
  PromptRoleId,
  getPromptsForRole,
  getRoleForPromptMeta,
} from "../promptRoleDefinitions";

describe("promptRoleDefinitions", () => {
  const SAMPLE_METADATA: PromptMetadata[] = [
    {
      key: "actor_zone1_system",
      scope: "preset",
      category: "storytelling",
      title: "Actor Zone 1",
      description: "",
      available_variables: [],
      required_tags: [],
    },
    {
      key: "chapter_novelizer_system",
      scope: "preset",
      category: "storytelling",
      title: "Chapter Novelizer",
      description: "",
      available_variables: [],
      required_tags: [],
    },
    {
      key: "character_cognition_system",
      scope: "preset",
      category: "cognition",
      title: "Character Cognition",
      description: "",
      available_variables: [],
      required_tags: [],
    },
    {
      key: "wizard_character_pass1_system",
      scope: "preset",
      category: "wizard",
      title: "Character Wizard Pass 1",
      description: "",
      available_variables: [],
      required_tags: [],
    },
    {
      key: "clerk_post_turn_system",
      scope: "system",
      category: "simulation",
      title: "Global Post-Turn World Clerk",
      description: "",
      available_variables: [],
      required_tags: ["WorldPostTurnDelta"],
    },
  ];

  it("contains the 3 preset functional roles (excluding system prompts)", () => {
    const roleIds: PromptRoleId[] = PROMPT_ROLES.map((r) => r.id);
    expect(roleIds).toEqual(["storytelling", "cognition", "wizard"]);
  });

  it("derives role prompts dynamically from backend metadata and excludes system-scoped prompts", () => {
    expect(getPromptsForRole(SAMPLE_METADATA, "storytelling").map((m) => m.key)).toEqual([
      "actor_zone1_system",
      "chapter_novelizer_system",
    ]);
    expect(getPromptsForRole(SAMPLE_METADATA, "cognition").map((m) => m.key)).toEqual([
      "character_cognition_system",
    ]);
    expect(getPromptsForRole(SAMPLE_METADATA, "wizard").map((m) => m.key)).toEqual([
      "wizard_character_pass1_system",
    ]);
  });

  it("resolves preset role from metadata category with storytelling fallback", () => {
    expect(getRoleForPromptMeta(SAMPLE_METADATA[0])).toBe("storytelling");
    expect(getRoleForPromptMeta(SAMPLE_METADATA[2])).toBe("cognition");
    expect(getRoleForPromptMeta(SAMPLE_METADATA[3])).toBe("wizard");
  });
});
