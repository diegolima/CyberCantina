import type {
  PromptEditPermissions,
  PromptMetadata,
  PromptPresetCategory,
  PromptPresetRecord,
  PromptVariableDoc,
} from "../types";

export interface StructuralWarningSummary {
  missingTags: string[];
  missingVariables: string[];
}

const DEFAULT_EDIT_PERMISSIONS: PromptEditPermissions = {
  storytelling: true,
  cognition: false,
  wizard: false,
  can_manage_custom_presets: true,
};

function escapeRegExp(raw: string): string {
  return raw.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Check whether a prompt template references `{varName}` or `{{ varName }}`. */
export function templateHasVariable(template: string, varName: string): boolean {
  if (!template || !varName) return false;
  const escaped = escapeRegExp(varName);
  const re = new RegExp(`\\{\\{\\s*${escaped}\\s*\\}\\}|\\{${escaped}\\}`);
  return re.test(template);
}

/** Return only documented variables that are actually used by the factory default template. */
export function getExpectedPromptVariables(
  defaultTemplate: string,
  meta: PromptMetadata
): PromptVariableDoc[] {
  if (!defaultTemplate) return [];
  return meta.available_variables.filter((v) =>
    templateHasVariable(defaultTemplate, v.name)
  );
}

/** Detect missing required XML/schema tokens and expected template variables. */
export function findMissingStructuralTokens(
  template: string,
  defaultTemplate: string,
  meta: PromptMetadata
): StructuralWarningSummary {
  const missingTags = meta.required_tags.filter((tag) => !template.includes(tag));
  const expectedVars = getExpectedPromptVariables(defaultTemplate, meta);
  const missingVariables = expectedVars
    .filter((v) => !templateHasVariable(template, v.name))
    .map((v) => v.name);
  return { missingTags, missingVariables };
}

/** Check whether a preset category is editable under the caller's policy permissions. */
export function isCategoryEditable(
  category: string,
  permissions?: PromptEditPermissions | null
): boolean {
  const perms = permissions ?? DEFAULT_EDIT_PERMISSIONS;
  if (category === "storytelling") return perms.storytelling;
  if (category === "cognition") return perms.cognition;
  if (category === "wizard") return perms.wizard;
  return false;
}

/** Check whether a custom preset contains an override blocked at runtime by server policy. */
export function isPromptOverrideInactive(
  promptKey: string,
  preset?: PromptPresetRecord | null
): boolean {
  if (!preset || preset.is_builtin) return false;
  return (preset.inactive_keys ?? []).includes(promptKey);
}

/** Return true when a template differs from its factory default. */
export function isPromptModified(currentValue: string, defaultValue: string): boolean {
  return currentValue !== defaultValue;
}

/** Normalize preset category string into one of the three known preset role IDs. */
export function normalizePresetCategory(category: string): PromptPresetCategory {
  if (category === "cognition" || category === "wizard") {
    return category;
  }
  return "storytelling";
}
