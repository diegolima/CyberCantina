import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { HomeScreen } from "../HomeScreen";
import { ModelPicker } from "../models/ModelPicker";
import { ProviderEditor } from "../providers/ProviderEditor";
import { ProvidersContext, ProvidersStore } from "../providers/ProvidersContext";
import {
  LocalRelayContext,
  LocalRelayContextValue,
  LocalRelayToastStack,
} from "../../providers/LocalRelayContext";
import {
  HIGH_UPGRADE_WEBGPU_MODEL,
  LOW_TIER_WEBGPU_MODEL,
  classifyWebGpuCapabilities,
} from "../../local/webgpuCapabilities";
import { DEFAULT_WEBGPU_MODEL, getWebGpuModelInfos } from "../../local/webgpuCatalog";
import type { LLMProvider, UserProfile } from "../../types";

const GIB = 1024 * 1024 * 1024;

const ADMIN_USER: UserProfile = {
  id: "u_admin",
  username: "admin",
  display_name: "Admin",
  role: "admin",
  has_password: true,
  passkeys: [],
  created_at: "2026-11-30T00:00:00Z",
  updated_at: "2026-11-30T00:00:00Z",
};

const REGULAR_USER: UserProfile = {
  ...ADMIN_USER,
  id: "u_player",
  username: "player",
  display_name: "Player",
  role: "user",
};

const WEBGPU_PROVIDER: LLMProvider = {
  id: "prov_wg",
  name: "Browser WebGPU",
  type: "webgpu",
  scope: "system",
  owner_id: null,
  color: "purple",
  is_enabled: true,
  base_url: "webgpu://browser",
  has_bearer_token: false,
  credential_storage: "server",
  usable: true,
  unusable_reason: null,
  cached_models: getWebGpuModelInfos(),
  last_probed_at: "2026-11-30T00:00:00Z",
  last_error_code: null,
  version: 1,
  created_at: "2026-11-30T00:00:00Z",
  updated_at: "2026-11-30T00:00:00Z",
};

function makeCaps(tier: "high" | "low" | "unsupported") {
  if (tier === "unsupported") {
    return classifyWebGpuCapabilities({
      apiPresent: true,
      adapterFound: true,
      hasShaderF16: false,
      isFallbackAdapter: false,
      maxBufferSize: 2 * GIB,
      maxStorageBufferBindingSize: 1 * GIB,
      adapterInfo: { vendor: "intel", architecture: "gen-9", device: "", description: "" },
      deviceMemoryGb: 8,
      isMobile: false,
      storageQuotaBytes: 10 * GIB,
      storageUsageBytes: 0,
      storageAvailableBytes: 10 * GIB,
    });
  }
  if (tier === "low") {
    return classifyWebGpuCapabilities({
      apiPresent: true,
      adapterFound: true,
      hasShaderF16: true,
      isFallbackAdapter: false,
      maxBufferSize: 1 * GIB,
      maxStorageBufferBindingSize: 256 * 1024 * 1024,
      adapterInfo: { vendor: "qualcomm", architecture: "adreno", device: "", description: "" },
      deviceMemoryGb: 4,
      isMobile: true,
      storageQuotaBytes: 10 * GIB,
      storageUsageBytes: 0,
      storageAvailableBytes: 10 * GIB,
    });
  }
  return classifyWebGpuCapabilities({
    apiPresent: true,
    adapterFound: true,
    hasShaderF16: true,
    isFallbackAdapter: false,
    maxBufferSize: 4 * GIB,
    maxStorageBufferBindingSize: 2 * GIB,
    adapterInfo: { vendor: "nvidia", architecture: "ada-lovelace", device: "", description: "" },
    deviceMemoryGb: 8,
    isMobile: false,
    storageQuotaBytes: 30 * GIB,
    storageUsageBytes: 2 * GIB,
    storageAvailableBytes: 28 * GIB,
  });
}

function makeRelayValue(
  overrides: Partial<LocalRelayContextValue> = {}
): LocalRelayContextValue {
  const caps = overrides.webgpuCapabilities ?? makeCaps("high");
  return {
    currentUserId: ADMIN_USER.id,
    wsState: "connected",
    hasBrowserProviders: true,
    allProviders: [WEBGPU_PROVIDER],
    browserProviders: [WEBGPU_PROVIDER],
    activeJobs: 0,
    webgpuSupported: caps.supported,
    webgpuError: caps.reason ?? null,
    webgpuCapabilities: caps,
    cachedWebGpuModels: new Set([DEFAULT_WEBGPU_MODEL]),
    cachedWebGpuModelsLoaded: true,
    refreshWebGpuCacheStatus: vi.fn(async () => {}),
    webgpuLoadedModel: null,
    webgpuProgress: null,
    clampNotice: null,
    dismissClampNotice: vi.fn(),
    webgpuFailureRecovery: null,
    dismissFailureRecovery: vi.fn(),
    webgpuSpeedNudge: null,
    dismissSpeedNudge: vi.fn(),
    webgpuAutoDowngradedFrom: null,
    dismissAutoDowngradeNotice: vi.fn(),
    canEditWebGpuModel: true,
    switchWebGpuModel: vi.fn(async () => {}),
    preloadWebGpu: vi.fn(async () => {}),
    unloadWebGpu: vi.fn(async () => {}),
    refreshProviders: vi.fn(async () => {}),
    ensureConnected: vi.fn(),
    ...overrides,
  };
}

function makeProvidersStore(): ProvidersStore {
  return {
    providers: [WEBGPU_PROVIDER],
    status: {},
    loading: false,
    loadError: null,
    byId: (id) => (id === WEBGPU_PROVIDER.id ? WEBGPU_PROVIDER : undefined),
    refresh: vi.fn(async () => {}),
    probe: vi.fn(async () => {}),
    probeAll: vi.fn(async () => {}),
    create: vi.fn(async () => WEBGPU_PROVIDER),
    update: vi.fn(async () => WEBGPU_PROVIDER),
    remove: vi.fn(async () => {}),
  };
}

describe("WebGPU capability advisor UI", () => {
  it("renders LocalRelayToastStack recovery toast with fallback button and without button when fallbackModel is null", () => {
    const withFallback = renderToStaticMarkup(
      <LocalRelayToastStack
        webgpuProgress={null}
        clampNotice={null}
        onDismissClamp={vi.fn()}
        webgpuFailureRecovery={{
          model: HIGH_UPGRADE_WEBGPU_MODEL,
          kind: "oom_or_device_lost",
          message: "Out of memory",
          fallbackModel: DEFAULT_WEBGPU_MODEL,
        }}
        onDismissRecovery={vi.fn()}
        webgpuSpeedNudge={null}
        onDismissSpeedNudge={vi.fn()}
        canEditWebGpuModel={true}
        onSwitchWebGpuModel={vi.fn(async () => {})}
      />
    );
    expect(withFallback).toContain("WebGPU Out of Memory / Device Lost");
    expect(withFallback).toContain("Switch to Qwen 2.5 3B Instruct");

    const noFallbackOn17B = renderToStaticMarkup(
      <LocalRelayToastStack
        webgpuProgress={null}
        clampNotice={null}
        onDismissClamp={vi.fn()}
        webgpuFailureRecovery={{
          model: LOW_TIER_WEBGPU_MODEL,
          kind: "oom_or_device_lost",
          message: "Out of memory",
          fallbackModel: null,
        }}
        onDismissRecovery={vi.fn()}
        webgpuSpeedNudge={null}
        onDismissSpeedNudge={vi.fn()}
        canEditWebGpuModel={true}
        onSwitchWebGpuModel={vi.fn(async () => {})}
      />
    );
    expect(noFallbackOn17B).toContain("WebGPU Out of Memory / Device Lost");
    expect(noFallbackOn17B).not.toContain("Switch to ");
    expect(noFallbackOn17B).toContain("Local Ollama");
  });

  it("renders LocalRelayToastStack speed nudge toast for upgrade and downgrade", () => {
    const upgradeHtml = renderToStaticMarkup(
      <LocalRelayToastStack
        webgpuProgress={null}
        clampNotice={null}
        onDismissClamp={vi.fn()}
        webgpuFailureRecovery={null}
        onDismissRecovery={vi.fn()}
        webgpuSpeedNudge={{
          direction: "upgrade",
          currentModel: DEFAULT_WEBGPU_MODEL,
          targetModel: HIGH_UPGRADE_WEBGPU_MODEL,
          targetContextSize: 8192,
          medianTokensPerSec: 44.2,
          reason: "Averaging 44.2 tok/s on this GPU.",
        }}
        onDismissSpeedNudge={vi.fn()}
        canEditWebGpuModel={true}
        onSwitchWebGpuModel={vi.fn(async () => {})}
      />
    );
    expect(upgradeHtml).toContain("Faster WebGPU Upgrade Available");
    expect(upgradeHtml).toContain("Switch to Qwen 2.5 7B Instruct");

    const downgradeHtml = renderToStaticMarkup(
      <LocalRelayToastStack
        webgpuProgress={null}
        clampNotice={null}
        onDismissClamp={vi.fn()}
        webgpuFailureRecovery={null}
        onDismissRecovery={vi.fn()}
        webgpuSpeedNudge={{
          direction: "downgrade",
          currentModel: HIGH_UPGRADE_WEBGPU_MODEL,
          targetModel: DEFAULT_WEBGPU_MODEL,
          targetContextSize: 4096,
          medianTokensPerSec: 4.1,
          reason: "Decoding at 4.1 tok/s.",
        }}
        onDismissSpeedNudge={vi.fn()}
        canEditWebGpuModel={true}
        onSwitchWebGpuModel={vi.fn(async () => {})}
      />
    );
    expect(downgradeHtml).toContain("WebGPU Speed Tip");
    expect(downgradeHtml).toContain("Switch to Qwen 2.5 3B Instruct");
  });

  it("renders streamlined HomeScreen WebGPU notice: split button CTA, low-tier fallback, auto-downgrade, unsupported, and non-BYOP visibility", () => {
    const baseHomeProps = {
      personas: [],
      characters: [],
      worlds: [],
      campaigns: [],
      activePersona: null,
      currentUser: ADMIN_USER,
      singleUserMode: false,
      notesCount: 0,
      onSelectCampaign: vi.fn(),
      onInspectCharacter: vi.fn(),
      onInspectWorld: vi.fn(),
      onSetActivePersona: vi.fn(),
      onEditPersona: vi.fn(),
      onNewPersona: vi.fn(),
      onNewCharacter: vi.fn(),
      onNewWorld: vi.fn(),
      onNewCampaign: vi.fn(),
      onOpenNotes: vi.fn(),
      onOpenProfile: vi.fn(),
      onOpenAdmin: vi.fn(),
      onOpenProviders: vi.fn(),
      onOpenGuidedSetup: vi.fn(),
      onLogout: vi.fn(),
      effectiveActorModel: {
        providerId: WEBGPU_PROVIDER.id,
        model: DEFAULT_WEBGPU_MODEL,
        contextSize: 4096,
      },
    };

    const highHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("high"),
          webgpuLoadedModel: LOW_TIER_WEBGPU_MODEL,
        })}
      >
        <HomeScreen {...baseHomeProps} />
      </LocalRelayContext.Provider>
    );
    expect(highHtml).toContain("Ready to play in your browser (WebGPU)");
    expect(highHtml).toContain("Guided Setup");
    expect(highHtml).toContain("ui-split-btn__toggle");
    expect(highHtml).not.toContain("Try Qwen 2.5 7B Instruct");
    expect(highHtml).not.toContain("8k ctx");
    expect(highHtml).not.toContain("Preload Browser Model");
    expect(highHtml).not.toContain("Add Optimal Provider");
    expect(highHtml).not.toContain("Configure Providers (Admin)");

    const manualOnlyHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("high"),
        })}
      >
        <HomeScreen {...baseHomeProps} onOpenGuidedSetup={undefined} />
      </LocalRelayContext.Provider>
    );
    expect(manualOnlyHtml).toContain("Manual Setup");
    expect(manualOnlyHtml).not.toContain("ui-split-btn__toggle");

    const lowHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("low"),
        })}
      >
        <HomeScreen {...baseHomeProps} />
      </LocalRelayContext.Provider>
    );
    expect(lowHtml).toContain("Switch to SmolLM2 1.7B Instruct");

    const autoDowngradedHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("low"),
          webgpuAutoDowngradedFrom: DEFAULT_WEBGPU_MODEL,
        })}
      >
        <HomeScreen
          {...baseHomeProps}
          effectiveActorModel={{
            providerId: WEBGPU_PROVIDER.id,
            model: LOW_TIER_WEBGPU_MODEL,
            contextSize: 4096,
          }}
        />
      </LocalRelayContext.Provider>
    );
    expect(autoDowngradedHtml).toContain("Automatically switched from");
    expect(autoDowngradedHtml).toContain("SmolLM2 1.7B Instruct");

    const unsupportedHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("unsupported"),
        })}
      >
        <HomeScreen {...baseHomeProps} />
      </LocalRelayContext.Provider>
    );
    expect(unsupportedHtml).toContain("shader-f16");
    expect(unsupportedHtml).toContain("is-unsupported");
    // Ensure Ollama/OpenRouter guidance is not duplicated from capabilities.reason
    expect(unsupportedHtml.match(/OpenRouter/g)?.length).toBe(1);

    // Non-BYOP users (allowUserProviders: false)
    const nonByopSupportedHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("high"),
          canEditWebGpuModel: false,
        })}
      >
        <HomeScreen
          {...baseHomeProps}
          currentUser={REGULAR_USER}
          allowUserProviders={false}
        />
      </LocalRelayContext.Provider>
    );
    expect(nonByopSupportedHtml).not.toContain("home-webgpu-notice");

    const nonByopLowDowngradeHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("low"),
          canEditWebGpuModel: true,
        })}
      >
        <HomeScreen
          {...baseHomeProps}
          currentUser={REGULAR_USER}
          allowUserProviders={false}
        />
      </LocalRelayContext.Provider>
    );
    expect(nonByopLowDowngradeHtml).toContain("home-webgpu-notice");
    expect(nonByopLowDowngradeHtml).toContain("Switch to SmolLM2 1.7B Instruct");
    expect(nonByopLowDowngradeHtml).not.toContain("Guided Setup");
    expect(nonByopLowDowngradeHtml).not.toContain("we recommend adding");

    const nonByopUnsupportedHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("unsupported"),
          canEditWebGpuModel: false,
        })}
      >
        <HomeScreen
          {...baseHomeProps}
          currentUser={REGULAR_USER}
          allowUserProviders={false}
        />
      </LocalRelayContext.Provider>
    );
    expect(nonByopUnsupportedHtml).toContain("home-webgpu-notice");
    expect(nonByopUnsupportedHtml).toContain("Ask your server administrator");
    expect(nonByopUnsupportedHtml).not.toContain("Add an");
    expect(nonByopUnsupportedHtml).not.toContain("Guided Setup");
    expect(nonByopUnsupportedHtml).not.toContain("home-webgpu-notice-actions");

    const nonByopAutoDowngradedHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("low"),
          webgpuAutoDowngradedFrom: DEFAULT_WEBGPU_MODEL,
          canEditWebGpuModel: false,
        })}
      >
        <HomeScreen
          {...baseHomeProps}
          currentUser={REGULAR_USER}
          allowUserProviders={false}
          effectiveActorModel={{
            providerId: WEBGPU_PROVIDER.id,
            model: LOW_TIER_WEBGPU_MODEL,
            contextSize: 4096,
          }}
        />
      </LocalRelayContext.Provider>
    );
    expect(nonByopAutoDowngradedHtml).toContain("Automatically switched from");
    expect(nonByopAutoDowngradedHtml).not.toContain("we recommend adding");
    expect(nonByopAutoDowngradedHtml).not.toContain("home-webgpu-notice-actions");

    const nonByopStaleAutoDowngradeHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("high"),
          webgpuAutoDowngradedFrom: DEFAULT_WEBGPU_MODEL,
          canEditWebGpuModel: false,
        })}
      >
        <HomeScreen
          {...baseHomeProps}
          currentUser={REGULAR_USER}
          allowUserProviders={false}
          effectiveActorModel={{
            providerId: WEBGPU_PROVIDER.id,
            model: DEFAULT_WEBGPU_MODEL,
            contextSize: 4096,
          }}
        />
      </LocalRelayContext.Provider>
    );
    expect(nonByopStaleAutoDowngradeHtml).not.toContain("home-webgpu-notice");
  });

  it("renders ProviderEditor N/A diagnostics when adapterFound is false", () => {
    const noAdapterCaps = classifyWebGpuCapabilities({
      apiPresent: true,
      adapterFound: false,
      hasShaderF16: false,
      isFallbackAdapter: false,
      maxBufferSize: null,
      maxStorageBufferBindingSize: null,
      adapterInfo: { vendor: "", architecture: "", device: "", description: "" },
      deviceMemoryGb: 8,
      isMobile: false,
      storageQuotaBytes: 10 * GIB,
      storageUsageBytes: 0,
      storageAvailableBytes: 10 * GIB,
    });
    const html = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: noAdapterCaps,
        })}
      >
        <ProvidersContext.Provider value={makeProvidersStore()}>
          <ProviderEditor
            mode="edit"
            provider={WEBGPU_PROVIDER}
            onDone={vi.fn()}
          />
        </ProvidersContext.Provider>
      </LocalRelayContext.Provider>
    );
    expect(html).toContain("No compatible WebGPU adapter");
    expect(html).toContain(">N/A<");
    expect(html).not.toContain("Hidden by browser");
  });

  it("renders ModelPicker fit badges and risky warning banner", () => {
    const html = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("low"),
          cachedWebGpuModels: new Set([DEFAULT_WEBGPU_MODEL]),
        })}
      >
        <ProvidersContext.Provider value={makeProvidersStore()}>
          <ModelPicker
            role="actor"
            value={{ providerId: WEBGPU_PROVIDER.id, model: HIGH_UPGRADE_WEBGPU_MODEL }}
            onChange={vi.fn()}
            modelKind="chat"
          />
        </ProvidersContext.Provider>
      </LocalRelayContext.Provider>
    );
    expect(html).toContain("Recommended");
    expect(html).toContain("Cached");
    expect(html).toContain("High VRAM risk");
    expect(html).toContain("memory-constrained");
  });

  it("renders ProviderEditor hardware diagnostics grid from LocalRelayContext", () => {
    const html = renderToStaticMarkup(
      <LocalRelayContext.Provider
        value={makeRelayValue({
          webgpuCapabilities: makeCaps("high"),
        })}
      >
        <ProvidersContext.Provider value={makeProvidersStore()}>
          <ProviderEditor
            mode="edit"
            provider={WEBGPU_PROVIDER}
            onDone={vi.fn()}
          />
        </ProvidersContext.Provider>
      </LocalRelayContext.Provider>
    );
    expect(html).toContain("webgpu-diag-grid");
    expect(html).toContain("nvidia / ada-lovelace");
    expect(html).toContain("shader-f16");
    expect(html).toContain("Supported");
    expect(html).toContain("High-VRAM Candidate");
  });
});
