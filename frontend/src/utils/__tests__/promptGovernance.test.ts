import { describe, expect, it } from "vitest";
import type { PromptMetadata, PromptPresetRecord } from "../../types";
import {
  findMissingStructuralTokens,
  getExpectedPromptVariables,
  isCategoryEditable,
  isPromptModified,
  isPromptOverrideInactive,
  templateHasVariable,
} from "../promptGovernance";

describe("promptGovernance", () => {
  const actorMeta: PromptMetadata = {
    key: "actor_zone1_system",
    scope: "preset",
    category: "storytelling",
    title: "Actor Zone 1",
    description: "",
    available_variables: [
      { name: "character_name", description: "Name" },
      { name: "physical_appearance", description: "Optional unused raw field" },
    ],
    required_tags: ["<cognition>", "</cognition>"],
  };

  it("matches {var} and {{ var }} placeholders without false positives", () => {
    expect(templateHasVariable("Hello {character_name}!", "character_name")).toBe(true);
    expect(templateHasVariable("Hello {{ character_name }}!", "character_name")).toBe(true);
    expect(templateHasVariable("Hello world!", "character_name")).toBe(false);
  });

  it("checks only expected variables present in the factory default template", () => {
    const defaultTpl = "Roleplay as {character_name}. <cognition>...</cognition>";
    const expected = getExpectedPromptVariables(defaultTpl, actorMeta);
    expect(expected.map((v) => v.name)).toEqual(["character_name"]);

    // Untouched default triggers zero warnings even though physical_appearance is unused
    expect(findMissingStructuralTokens(defaultTpl, defaultTpl, actorMeta)).toEqual({
      missingTags: [],
      missingVariables: [],
    });

    // Removing character_name or <cognition> triggers loud warnings
    expect(
      findMissingStructuralTokens("Roleplay as someone.", defaultTpl, actorMeta)
    ).toEqual({
      missingTags: ["<cognition>", "</cognition>"],
      missingVariables: ["character_name"],
    });
  });

  it("evaluates category permissions, inactive overrides, and modified status", () => {
    const perms = {
      storytelling: true,
      cognition: false,
      wizard: false,
      can_manage_custom_presets: true,
    };
    expect(isCategoryEditable("storytelling", perms)).toBe(true);
    expect(isCategoryEditable("cognition", perms)).toBe(false);
    expect(isCategoryEditable("wizard", perms)).toBe(false);
    expect(isCategoryEditable("simulation", perms)).toBe(false);

    const customPreset: PromptPresetRecord = {
      id: "preset_1",
      owner_id: "u1",
      name: "Custom",
      description: "",
      is_builtin: false,
      prompts: { character_cognition_system: "Custom" },
      overridden_keys: ["character_cognition_system"],
      inactive_keys: ["character_cognition_system"],
      created_at: "",
      updated_at: "",
    };
    expect(isPromptOverrideInactive("character_cognition_system", customPreset)).toBe(true);
    expect(
      isPromptOverrideInactive("character_cognition_system", {
        ...customPreset,
        is_builtin: true,
      })
    ).toBe(false);

    expect(isPromptModified("abc", "def")).toBe(true);
    expect(isPromptModified("abc", "abc")).toBe(false);
  });
});
