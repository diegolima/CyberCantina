import { clampWebGpuContext, getWebGpuModelSpec } from "../local/webgpuCatalog";
import {
  AppSettings,
  ProfileModelSettingsResponse,
  UserModelSettingsPayload,
} from "../types";
import {
  buildUserModelSettingsPayload,
  extractDraftFromProfileSettings,
} from "./profilePreferences";

export interface WebGpuEditPermissions {
  canEditUserProfile: boolean;
  canEditSystemSettings: boolean;
  canEditWebGpuModel: boolean;
  branch: "user_profile" | "system_settings" | "none";
}

export function computeWebGpuEditPermissions(params: {
  role: string | null | undefined;
  singleUserMode: boolean;
  profileModels: ProfileModelSettingsResponse | null | undefined;
  appSettings: AppSettings | null | undefined;
}): WebGpuEditPermissions {
  const { role, singleUserMode, profileModels, appSettings } = params;
  const canEditUserProfile = Boolean(
    profileModels &&
      (profileModels.allow_user_model_overrides || profileModels.allow_user_providers)
  );
  const canEditSystemSettings = role === "admin" && Boolean(appSettings);
  const canEditWebGpuModel = canEditUserProfile || canEditSystemSettings;

  let branch: WebGpuEditPermissions["branch"] = "none";
  if (
    canEditUserProfile &&
    (!singleUserMode || Boolean(profileModels?.user_actor_profile))
  ) {
    branch = "user_profile";
  } else if (canEditSystemSettings) {
    branch = "system_settings";
  }

  return {
    canEditUserProfile,
    canEditSystemSettings,
    canEditWebGpuModel,
    branch,
  };
}

export function resolveWebGpuTargetContext(
  nextModel: string,
  currentContext: number | null | undefined,
  explicitTargetContext?: number
): number {
  const spec = getWebGpuModelSpec(nextModel);
  if (typeof explicitTargetContext === "number" && Number.isFinite(explicitTargetContext)) {
    return clampWebGpuContext(explicitTargetContext, nextModel).effectiveContext;
  }
  const baseline = currentContext ?? spec?.maxContextTokens ?? 4096;
  return clampWebGpuContext(baseline, nextModel).effectiveContext;
}

export function buildWebGpuUserProfileSwitchPayload(
  profileModels: ProfileModelSettingsResponse,
  nextModel: string,
  explicitTargetContext?: number
): UserModelSettingsPayload {
  const draft = extractDraftFromProfileSettings(profileModels);
  const nextContextSize = resolveWebGpuTargetContext(
    nextModel,
    draft.actorContextSize,
    explicitTargetContext
  );
  const nextDraft = {
    ...draft,
    actorModel: nextModel,
    actorContextSize: nextContextSize,
  };
  return buildUserModelSettingsPayload(nextDraft, profileModels);
}

export function buildWebGpuSystemSettingsSwitchPayload(
  appSettings: AppSettings,
  nextModel: string,
  explicitTargetContext?: number
): AppSettings {
  const nextContextSize = resolveWebGpuTargetContext(
    nextModel,
    appSettings.actor_profile.context_size,
    explicitTargetContext
  );
  return {
    ...appSettings,
    actor_profile: {
      ...appSettings.actor_profile,
      model: nextModel,
      context_size: nextContextSize,
    },
  };
}
