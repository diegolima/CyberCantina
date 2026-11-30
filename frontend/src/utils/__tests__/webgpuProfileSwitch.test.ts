import { describe, expect, it } from "vitest";
import {
  buildWebGpuSystemSettingsSwitchPayload,
  buildWebGpuUserProfileSwitchPayload,
  computeWebGpuEditPermissions,
} from "../webgpuProfileSwitch";
import { DEFAULT_WEBGPU_MODEL } from "../../local/webgpuCatalog";
import { HIGH_UPGRADE_WEBGPU_MODEL, LOW_TIER_WEBGPU_MODEL } from "../../local/webgpuCapabilities";
import type { AppSettings, ModelProfile, ProfileModelSettingsResponse } from "../../types";

const ACTOR_WEBGPU: ModelProfile = {
  provider_id: "prov_wg",
  model: DEFAULT_WEBGPU_MODEL,
  temperature: 0.7,
  max_tokens: 1024,
  timeout_seconds: 60,
  context_size: 4096,
};

const SEPARATE_CLERK: ModelProfile = {
  provider_id: "prov_clerk",
  model: "qwen2.5:7b-instruct",
  temperature: 0.2,
  max_tokens: 1024,
  timeout_seconds: 60,
  context_size: 8192,
  run_on_cpu: true,
};

const BASE_APP_SETTINGS: AppSettings = {
  db_path: "./cybercantina.db",
  actor_profile: ACTOR_WEBGPU,
  clerk_profile: SEPARATE_CLERK,
  clerk_mirrors_actor: false,
  embedding_profile: {
    mode: "local_hash",
    model: "hash",
    dimensions: 384,
  },
  memory_config: {
    working_memory_turns: 8,
    episodic_chunk_size: 4,
    rag_top_k: 5,
  },
  allow_offline_fallback: false,
  allow_user_model_overrides: false,
  allow_user_providers: false,
  delegate_cognition_to_clerk: true,
  allow_self_registration: true,
};

function makeProfileSettings(
  overrides: Partial<ProfileModelSettingsResponse> = {}
): ProfileModelSettingsResponse {
  return {
    allow_user_model_overrides: false,
    allow_user_providers: false,
    has_override: false,
    effective_clerk_mirrors_actor: false,
    default_clerk_mirrors_actor: false,
    effective_actor_profile: ACTOR_WEBGPU,
    effective_clerk_profile: SEPARATE_CLERK,
    effective_working_memory_turns: 8,
    effective_delegate_cognition_to_clerk: true,
    default_actor_profile: ACTOR_WEBGPU,
    default_clerk_profile: SEPARATE_CLERK,
    default_working_memory_turns: 8,
    default_delegate_cognition_to_clerk: true,
    ...overrides,
  };
}

describe("computeWebGpuEditPermissions", () => {
  it("authorizes non-admin BYOP users when allow_user_providers=true even if allow_user_model_overrides=false", () => {
    const perms = computeWebGpuEditPermissions({
      role: "user",
      singleUserMode: false,
      profileModels: makeProfileSettings({
        allow_user_providers: true,
        allow_user_model_overrides: false,
      }),
      appSettings: BASE_APP_SETTINGS,
    });
    expect(perms.canEditUserProfile).toBe(true);
    expect(perms.canEditWebGpuModel).toBe(true);
    expect(perms.branch).toBe("user_profile");
  });

  it("denies non-admin users when both override and BYOP flags are false", () => {
    const perms = computeWebGpuEditPermissions({
      role: "user",
      singleUserMode: false,
      profileModels: makeProfileSettings(),
      appSettings: BASE_APP_SETTINGS,
    });
    expect(perms.canEditWebGpuModel).toBe(false);
    expect(perms.branch).toBe("none");
  });

  it("routes admin with both flags false or singleUserMode without user override to system_settings", () => {
    const adminLocked = computeWebGpuEditPermissions({
      role: "admin",
      singleUserMode: false,
      profileModels: makeProfileSettings(),
      appSettings: BASE_APP_SETTINGS,
    });
    expect(adminLocked.canEditWebGpuModel).toBe(true);
    expect(adminLocked.branch).toBe("system_settings");

    const singleUserAdmin = computeWebGpuEditPermissions({
      role: "admin",
      singleUserMode: true,
      profileModels: makeProfileSettings({
        allow_user_providers: true,
        allow_user_model_overrides: true,
        user_actor_profile: null,
      }),
      appSettings: BASE_APP_SETTINGS,
    });
    expect(singleUserAdmin.branch).toBe("system_settings");

    const singleUserWithOverride = computeWebGpuEditPermissions({
      role: "admin",
      singleUserMode: true,
      profileModels: makeProfileSettings({
        allow_user_providers: true,
        user_actor_profile: ACTOR_WEBGPU,
      }),
      appSettings: BASE_APP_SETTINGS,
    });
    expect(singleUserWithOverride.branch).toBe("user_profile");
  });
});

describe("WebGPU profile switch payload builders", () => {
  it("upgrades context to 8192 and preserves non-mirrored clerk_profile & clerk_mirrors_actor", () => {
    const profSettings = makeProfileSettings({
      allow_user_model_overrides: true,
      user_clerk_mirrors_actor: false,
    });
    const payload = buildWebGpuUserProfileSwitchPayload(
      profSettings,
      HIGH_UPGRADE_WEBGPU_MODEL,
      8192
    );
    expect(payload.actor_profile?.model).toBe(HIGH_UPGRADE_WEBGPU_MODEL);
    expect(payload.actor_profile?.context_size).toBe(8192);
    expect(payload.clerk_mirrors_actor).toBe(false);
    expect(payload.clerk_profile?.model).toBe(SEPARATE_CLERK.model);
    expect(payload.clerk_profile?.provider_id).toBe(SEPARATE_CLERK.provider_id);

    const mirroredSettings = makeProfileSettings({
      allow_user_model_overrides: true,
      user_clerk_mirrors_actor: true,
    });
    const mirroredPayload = buildWebGpuUserProfileSwitchPayload(
      mirroredSettings,
      LOW_TIER_WEBGPU_MODEL,
      4096
    );
    expect(mirroredPayload.actor_profile?.model).toBe(LOW_TIER_WEBGPU_MODEL);
    expect(mirroredPayload.actor_profile?.context_size).toBe(4096);
    expect(mirroredPayload.clerk_mirrors_actor).toBe(true);
  });

  it("clamps context size to 4096 when downgrading system settings to 1.7B/3B", () => {
    const upgraded = buildWebGpuSystemSettingsSwitchPayload(
      BASE_APP_SETTINGS,
      HIGH_UPGRADE_WEBGPU_MODEL,
      8192
    );
    expect(upgraded.actor_profile.model).toBe(HIGH_UPGRADE_WEBGPU_MODEL);
    expect(upgraded.actor_profile.context_size).toBe(8192);

    const downgraded = buildWebGpuSystemSettingsSwitchPayload(
      upgraded,
      LOW_TIER_WEBGPU_MODEL
    );
    expect(downgraded.actor_profile.model).toBe(LOW_TIER_WEBGPU_MODEL);
    expect(downgraded.actor_profile.context_size).toBe(4096);
    expect(downgraded.clerk_profile).toEqual(SEPARATE_CLERK);
  });
});
