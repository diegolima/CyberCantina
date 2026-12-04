import React from "react";
import ReactDOMServer from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { PromptDefaultsResponse, SystemPromptsAdminResponse } from "../../../types";
import { PromptPresetsManager } from "../../PromptPresetsManager";
import { AdminPromptPolicyBar } from "../AdminPromptPolicyBar";
import { AdminPromptsTab } from "../AdminPromptsTab";
import { AdminSystemPromptsPanel } from "../AdminSystemPromptsPanel";
import { PromptTemplateCard } from "../PromptTemplateCard";

describe("Prompt Governance UI SSR rendering", () => {
  it("renders inactive-by-server-policy badge and locked categories for non-admins", () => {
    const data: PromptDefaultsResponse = {
      active_preset_id: "preset_custom",
      edit_permissions: {
        storytelling: false,
        cognition: false,
        wizard: false,
        can_manage_custom_presets: false,
      },
      defaults: {
        actor_zone1_system: "Default actor <cognition></cognition>",
      },
      presets: [
        {
          id: "preset_custom",
          owner_id: "user_1",
          name: "My Custom",
          description: "",
          is_builtin: false,
          prompts: {
            actor_zone1_system: "Blocked custom override <cognition></cognition>",
          },
          overridden_keys: ["actor_zone1_system"],
          inactive_keys: ["actor_zone1_system"],
          created_at: "",
          updated_at: "",
        },
      ],
      metadata: [
        {
          key: "actor_zone1_system",
          scope: "preset",
          category: "storytelling",
          title: "Actor Zone 1",
          description: "Prefix",
          available_variables: [],
          required_tags: ["<cognition>", "</cognition>"],
        },
      ],
    };

    const html = ReactDOMServer.renderToStaticMarkup(
      React.createElement(PromptPresetsManager, {
        initialData: data,
        activePresetId: "preset_custom",
      })
    );

    expect(html).toContain("Inactive by server policy (using Default at runtime)");
    expect(html).toContain("Server policy currently restricts custom prompt editing");
    expect(html).toContain("Admin only");
  });

  it("hides AdminPromptPolicyBar in single-user mode and renders it in multi-user mode", () => {
    const baseSettings: any = {
      allow_user_prompt_storytelling: true,
      allow_user_prompt_cognition: false,
      allow_user_prompt_wizards: false,
    };

    const singleHtml = ReactDOMServer.renderToStaticMarkup(
      React.createElement(AdminPromptPolicyBar, {
        appSettingsForm: baseSettings,
        setAppSettingsForm: () => undefined,
        savingSettings: false,
        handleSaveSettings: () => undefined,
        singleUserMode: true,
      })
    );
    expect(singleHtml).toBe("");

    const multiHtml = ReactDOMServer.renderToStaticMarkup(
      React.createElement(AdminPromptPolicyBar, {
        appSettingsForm: baseSettings,
        setAppSettingsForm: () => undefined,
        savingSettings: false,
        handleSaveSettings: () => undefined,
        singleUserMode: false,
      })
    );
    expect(multiHtml).toContain("Standard User Prompt Editing Policy");
    expect(multiHtml).toContain("Storytelling");
    expect(multiHtml).toContain("Cognition");
    expect(multiHtml).toContain("Wizards");
  });

  it("renders AdminSystemPromptsPanel locked by default with Modified badge", () => {
    const sysData: SystemPromptsAdminResponse = {
      metadata: [
        {
          key: "clerk_post_turn_system",
          scope: "system",
          category: "simulation",
          title: "Global Post-Turn World Clerk",
          description: "World clerk",
          available_variables: [],
          required_tags: ["WorldPostTurnDelta"],
        },
      ],
      defaults: {
        clerk_post_turn_system: "Default WorldPostTurnDelta",
      },
      overrides: {
        clerk_post_turn_system: {
          prompt_key: "clerk_post_turn_system",
          template: "Custom WorldPostTurnDelta",
          updated_at: "2026-12-04T00:00:00Z",
          updated_by: "admin_1",
        },
      },
      effective: {
        clerk_post_turn_system: "Custom WorldPostTurnDelta",
      },
    };

    const html = ReactDOMServer.renderToStaticMarkup(
      React.createElement(AdminSystemPromptsPanel, { initialData: sysData })
    );
    expect(html).toContain("System Prompts (Server-Global)");
    expect(html).toContain("1 Modified");
    expect(html).toContain("Read-Only");
    expect(html).toContain("Unlock Editing");
    expect(html).toContain("Global Post-Turn World Clerk");
  });

  it("renders AdminPromptsTab sub-tabs and expanded PromptTemplateCard warnings/View Factory Default", () => {
    const tabHtml = ReactDOMServer.renderToStaticMarkup(
      React.createElement(AdminPromptsTab, {
        appSettingsForm: null,
        setAppSettingsForm: () => undefined,
        savingSettings: false,
        handleSaveSettings: () => undefined,
        singleUserMode: false,
      })
    );
    expect(tabHtml).toContain("Presets &amp; Permissions");
    expect(tabHtml).toContain("System Prompts (Advanced)");

    const cardHtml = ReactDOMServer.renderToStaticMarkup(
      React.createElement(PromptTemplateCard, {
        meta: {
          key: "clerk_memory_compaction_system",
          scope: "system",
          category: "spatial_and_memory",
          title: "Memory Compaction",
          description: "Compacts memories",
          available_variables: [{ name: "character_name", description: "NPC name" }],
          required_tags: ["SharedMemory"],
        },
        value: "Stripped prompt without tags or vars",
        defaultValue: "Default <SharedMemory> for {character_name}",
        isExpanded: true,
        onToggleExpand: () => undefined,
        readOnly: false,
        isModified: true,
        showViewDefaultToggle: true,
        warnings: {
          missingTags: ["SharedMemory"],
          missingVariables: ["character_name"],
        },
      })
    );
    expect(cardHtml).toContain("Missing required token");
    expect(cardHtml).toContain("Warning: Missing recommended token(s):");
    expect(cardHtml).toContain("Warning: Missing expected template placeholder(s):");
    expect(cardHtml).toContain("View Factory Default");
    expect(cardHtml).toContain("Modified");
  });
});
