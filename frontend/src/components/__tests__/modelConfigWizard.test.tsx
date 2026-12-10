import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  isSecureContextForRelay,
  probeBrowserOllama,
} from "../../local/ollamaDriver";
import type { WebGpuCapabilities } from "../../local/types";
import type { AppSettings, LLMProvider, ProfileModelSettingsResponse } from "../../types";
import {
  LocalRelayContext,
  type LocalRelayContextValue,
} from "../../providers/LocalRelayContext";
import { AdminModelsTab } from "../auth/AdminModelsTab";
import { HomeScreen } from "../HomeScreen";
import { OllamaEnvGuide, detectClientOs, sanitizeEnvValue } from "../providers/OllamaEnvGuide";
import {
  ProvidersContext,
  type ProvidersStore,
} from "../providers/ProvidersContext";
import { ProvidersManager } from "../providers/ProvidersManager";
import { ModelConfigWizardModal } from "../providers/wizard/ModelConfigWizardModal";
import { resolveCuratedSuggestions } from "../providers/wizard/curatedModelSuggestions";
import { WizardConnectStep } from "../providers/wizard/WizardConnectStep";
import { WizardHostingStep } from "../providers/wizard/WizardHostingStep";
import { WizardModelsStep } from "../providers/wizard/WizardModelsStep";
import { WizardReviewStep } from "../providers/wizard/WizardReviewStep";
import {
  BUDGET_PRESETS,
  LOCAL_DAEMON_PRESETS,
  areMemoryBudgetsCustomized,
  buildAdminSettingsPatch,
  buildDockerProbeCandidates,
  buildProfilePayloadPatch,
  buildSnapshotFromExistingProvider,
  computeRecommendedDispatchMode,
  detectMatchingExistingProvider,
  evaluateExistingProviderHealth,
  findHealthyOllamaProviders,
  findMatchingExistingCloudProviders,
  findMatchingExistingLocalProviders,
  getWizardSteps,
  pickUniqueProviderName,
} from "../providers/wizard/wizardPresets";

const BASE_SETTINGS: AppSettings = {
  db_path: "./cybercantina.db",
  actor_profile: {
    provider_id: "prov_wg",
    model: "Qwen2.5-3B-Instruct-q4f16_1-MLC",
    temperature: 0.75,
    max_tokens: 1024,
    timeout_seconds: 60,
    context_size: 4096,
  },
  clerk_profile: {
    provider_id: "prov_wg",
    model: "Qwen2.5-3B-Instruct-q4f16_1-MLC",
    temperature: 0.2,
    max_tokens: 768,
    timeout_seconds: 60,
    context_size: 4096,
  },
  embedding_profile: {
    mode: "fastembed",
    model: "BAAI/bge-small-en-v1.5",
    dimensions: 384,
  },
  memory_config: {
    working_memory_turns: 12,
    episodic_chunk_size: 6,
    rag_top_k: 5,
    recall_budget_prose_tokens: 450,
  },
  allow_offline_fallback: false,
  allow_user_model_overrides: true,
  allow_user_providers: true,
  provider_credential_store: "prefer_server",
  clerk_mirrors_actor: true,
  agent_dispatch_mode: "sequential",
  model_routing: {
    enabled: false,
    classifier_profile: null,
    fallback_rule_id: null,
    rules: [],
  },
};

function makeProvider(overrides: Partial<LLMProvider> = {}): LLMProvider {
  return {
    id: "prov_1",
    name: "Ollama",
    type: "ollama",
    scope: "system",
    owner_id: null,
    color: "cyan",
    is_enabled: true,
    base_url: "http://localhost:11434",
    has_bearer_token: false,
    credential_storage: "server",
    usable: true,
    unusable_reason: null,
    cached_models: [],
    last_probed_at: null,
    last_error_code: null,
    version: 1,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

function makeStore(
  providers: LLMProvider[],
  status: ProvidersStore["status"] = {}
): ProvidersStore {
  return {
    providers,
    status,
    loading: false,
    loadError: null,
    byId: (id) => providers.find((p) => p.id === id),
    refresh: vi.fn(async () => {}),
    probe: vi.fn(async () => {}),
    probeAll: vi.fn(async () => {}),
    create: vi.fn(async () => makeProvider()),
    update: vi.fn(async () => makeProvider()),
    remove: vi.fn(async () => {}),
  };
}

const WEBGPU_READY_CAPS: WebGpuCapabilities = {
  supported: true,
  adapterFound: true,
  hasShaderF16: true,
  isFallbackAdapter: false,
  maxBufferSize: 2 * 1024 * 1024 * 1024,
  maxStorageBufferBindingSize: 1024 * 1024 * 1024,
  adapterInfo: { vendor: "nvidia", architecture: "ada", device: "", description: "" },
  deviceMemoryGb: 16,
  isMobile: false,
  storageQuotaBytes: 20 * 1024 * 1024 * 1024,
  storageUsageBytes: 0,
  storageAvailableBytes: 20 * 1024 * 1024 * 1024,
  tier: "high_candidate",
  recommendedDefaultModel: "Qwen2.5-3B-Instruct-q4f16_1-MLC",
  recommendedUpgradeModel: "Qwen2.5-7B-Instruct-q4f16_1-MLC",
  recommendedUpgradeContext: 8192,
  tierReason: "Strong GPU",
};

const WEBGPU_UNSUPPORTED_CAPS: WebGpuCapabilities = {
  ...WEBGPU_READY_CAPS,
  supported: false,
  adapterFound: false,
  tier: "unsupported",
  recommendedDefaultModel: null,
  recommendedUpgradeModel: null,
  recommendedUpgradeContext: null,
  reason: "No compatible WebGPU adapter found.",
  tierReason: "No compatible WebGPU adapter found.",
};

describe("Model Configuration Wizard helpers & components", () => {
  const originalFetch = globalThis.fetch;
  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it("exposes capability-flagged local daemon presets (Ollama relay supported, others false)", () => {
    const ollama = LOCAL_DAEMON_PRESETS.find((d) => d.id === "ollama");
    const lmstudio = LOCAL_DAEMON_PRESETS.find((d) => d.id === "lmstudio");
    const kobold = LOCAL_DAEMON_PRESETS.find((d) => d.id === "koboldcpp");
    expect(ollama?.supportsBrowserRelay).toBe(true);
    expect(lmstudio?.supportsBrowserRelay).toBe(false);
    expect(kobold?.supportsBrowserRelay).toBe(false);
  });

  it("detects client OS accurately and defaults to windows when undetermined", () => {
    expect(detectClientOs(undefined)).toBe("windows");
    expect(detectClientOs({ platform: "" })).toBe("windows");
    expect(detectClientOs({ userAgentData: { platform: "macOS" } })).toBe("macos");
    expect(detectClientOs({ platform: "Linux x86_64" })).toBe("linux");
    expect(detectClientOs({ platform: "Win32" })).toBe("windows");
  });

  it("checks secure context helper cleanly in SSR and non-secure windows", () => {
    expect(isSecureContextForRelay(undefined)).toBe(true);
    expect(isSecureContextForRelay({ isSecureContext: true })).toBe(true);
    expect(isSecureContextForRelay({ isSecureContext: false })).toBe(false);
  });

  it("disambiguates CORS block vs unreachable Ollama via secondary no-cors probe", async () => {
    // 1. CORS fail + no-cors opaque resolve -> corsConfirmed: true
    globalThis.fetch = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce({ type: "opaque" } as Response);

    const corsOutcome = await probeBrowserOllama("http://localhost:11434");
    expect(corsOutcome.reachable).toBe(false);
    expect(corsOutcome.needsCorsOrLnaSetup).toBe(true);
    expect(corsOutcome.corsConfirmed).toBe(true);

    // 2. CORS fail + no-cors reject -> corsConfirmed: false
    globalThis.fetch = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new TypeError("Connection refused"));

    const unreachableOutcome = await probeBrowserOllama("http://localhost:11434");
    expect(unreachableOutcome.reachable).toBe(false);
    expect(unreachableOutcome.needsCorsOrLnaSetup).toBe(true);
    expect(unreachableOutcome.corsConfirmed).toBe(false);
  });

  it("builds dynamic wizard steps including dual Local -> Cloud and local skip", () => {
    expect(
      getWizardSteps({
        zeroInstall: true,
        localSelected: false,
        localSkipped: false,
        cloudSelected: false,
      }).map((s) => s.id)
    ).toEqual(["hosting", "models", "review"]);

    expect(
      getWizardSteps({
        zeroInstall: false,
        localSelected: true,
        localSkipped: false,
        cloudSelected: true,
      }).map((s) => s.id)
    ).toEqual(["hosting", "connect_local", "connect_cloud", "models", "review"]);

    expect(
      getWizardSteps({
        zeroInstall: false,
        localSelected: true,
        localSkipped: true,
        cloudSelected: true,
      }).map((s) => s.id)
    ).toEqual(["hosting", "connect_cloud", "models", "review"]);
  });

  it("generates host.docker.internal fallback only for loopback URLs", () => {
    expect(buildDockerProbeCandidates("http://localhost:11434")).toEqual([
      "http://localhost:11434",
      "http://host.docker.internal:11434",
    ]);
    expect(buildDockerProbeCandidates("http://127.0.0.1:1234/v1")).toEqual([
      "http://127.0.0.1:1234/v1",
      "http://host.docker.internal:1234/v1",
    ]);
    expect(buildDockerProbeCandidates("http://192.168.1.50:11434")).toEqual([
      "http://192.168.1.50:11434",
    ]);
  });

  it("detects matching existing providers and healthy Ollama instances automatically", () => {
    const sysOllama = makeProvider({
      id: "prov_sys_ollama",
      scope: "system",
      type: "ollama",
      base_url: "http://host.docker.internal:11434",
    });
    const userRelay = makeProvider({
      id: "prov_user_relay",
      scope: "user",
      type: "browser_ollama",
      base_url: "http://localhost:11434",
    });

    expect(
      detectMatchingExistingProvider(
        [sysOllama],
        "system",
        "ollama",
        "http://localhost:11434"
      )?.id
    ).toBe("prov_sys_ollama");
    expect(
      detectMatchingExistingProvider(
        [sysOllama],
        "user",
        "ollama",
        "http://localhost:11434"
      )
    ).toBeNull();

    const healthy = findHealthyOllamaProviders(
      [sysOllama, userRelay],
      {
        prov_sys_ollama: {
          state: "connected",
          forVersion: 1,
          result: {
            provider_id: "prov_sys_ollama",
            reachable: true,
            protocol: "ollama_native",
            models: [],
            chat_models: ["qwen3:8b"],
            embedding_models: [],
            error_code: null,
            error: null,
            config_version: 1,
            probed_at: "2026-12-01T00:00:00Z",
            from_cache: false,
          },
        },
        prov_user_relay: {
          state: "unreachable",
          forVersion: 1,
          result: {
            provider_id: "prov_user_relay",
            reachable: false,
            protocol: null,
            models: [],
            chat_models: [],
            embedding_models: [],
            error_code: "connect_refused",
            error: "Offline",
            config_version: 1,
            probed_at: "2026-12-01T00:00:00Z",
            from_cache: false,
          },
        },
      },
      "system"
    );
    expect(healthy.map((p) => p.id)).toEqual(["prov_sys_ollama"]);
  });

  it("resolves curated suggestions strictly from live probed chat models and sorts AI Horde by workers", () => {
    const orActor = resolveCuratedSuggestions({
      providerType: "openrouter",
      chatModels: [
        "anthropic/claude-3.7-sonnet",
        "deepseek/deepseek-chat",
        "meta-llama/llama-3.3-70b-instruct:free",
        "unrelated/model",
      ],
      role: "actor",
    });
    expect(orActor.map((s) => s.modelId)).toEqual([
      "anthropic/claude-3.7-sonnet",
      "deepseek/deepseek-chat",
      "meta-llama/llama-3.3-70b-instruct:free",
    ]);

    // Never returns models absent from live catalog
    const missingCatalog = resolveCuratedSuggestions({
      providerType: "openrouter",
      chatModels: ["custom/only-this-model"],
      role: "actor",
    });
    expect(missingCatalog).toEqual([]);

    const horde = resolveCuratedSuggestions({
      providerType: "aihorde",
      chatModels: ["low-worker", "high-worker"],
      modelsInfo: [
        { name: "low-worker", size_mb: 0, parameter_size: "", quantization_level: "", family: "", is_embedding: false, workers: 1 },
        { name: "high-worker", size_mb: 0, parameter_size: "", quantization_level: "", family: "", is_embedding: false, workers: 14 },
      ],
      role: "actor",
    });
    expect(horde[0].modelId).toBe("high-worker");
    expect(horde[0].rationale).toContain("14 active volunteer workers");
  });

  it("computes parallel vs sequential dispatch and builds Admin/Profile patches safely", () => {
    expect(
      computeRecommendedDispatchMode({
        actorProviderType: "openrouter",
        actorIsLocal: false,
        clerkProviderType: "openrouter",
        clerkIsLocal: false,
        clerkMirrorsActor: false,
      })
    ).toBe("parallel");

    // Hybrid Cloud Storyteller + Local Ollama Assistant MUST remain sequential
    expect(
      computeRecommendedDispatchMode({
        actorProviderType: "openrouter",
        actorIsLocal: false,
        clerkProviderType: "ollama",
        clerkIsLocal: true,
        clerkMirrorsActor: false,
      })
    ).toBe("sequential");

    expect(
      areMemoryBudgetsCustomized({
        workingMemoryTurns: 12,
        episodicChunkSize: 6,
        recallBudgetProseTokens: 450,
        actorMaxTokens: 1024,
      })
    ).toBe(false);
    expect(
      areMemoryBudgetsCustomized({
        workingMemoryTurns: 24,
        episodicChunkSize: 6,
        recallBudgetProseTokens: 450,
        actorMaxTokens: 1024,
      })
    ).toBe(true);

    const adminWithRouting = {
      ...BASE_SETTINGS,
      model_routing: { enabled: true, classifier_profile: null, fallback_rule_id: null, rules: [] },
    };
    const nextAdmin = buildAdminSettingsPatch(adminWithRouting, {
      actorProviderId: "prov_or",
      actorProviderType: "openrouter",
      actorModel: "anthropic/claude-3.7-sonnet",
      actorContextSize: null,
      clerkProviderId: "prov_or",
      clerkProviderType: "openrouter",
      clerkModel: "google/gemini-2.5-flash",
      clerkContextSize: null,
      clerkMirrorsActor: false,
      clerkRunOnCpu: false,
      dispatchMode: "parallel",
      budgetProfile: "cloud",
      applyBudgets: true,
      pauseRouting: false,
    });
    expect(nextAdmin.agent_dispatch_mode).toBe("parallel");
    expect(nextAdmin.memory_config.working_memory_turns).toBe(BUDGET_PRESETS.cloud.workingMemoryTurns);
    expect(nextAdmin.model_routing?.enabled).toBe(true); // unchecked by default

    const profileRes: ProfileModelSettingsResponse = {
      allow_user_model_overrides: true,
      allow_user_providers: true,
      has_override: false,
      effective_actor_profile: BASE_SETTINGS.actor_profile,
      effective_clerk_profile: BASE_SETTINGS.clerk_profile,
      effective_working_memory_turns: 12,
      default_actor_profile: BASE_SETTINGS.actor_profile,
      default_clerk_profile: BASE_SETTINGS.clerk_profile,
      default_working_memory_turns: 12,
    };
    const profilePatch = buildProfilePayloadPatch(profileRes, {
      actorProviderId: "prov_or",
      actorProviderType: "openrouter",
      actorModel: "deepseek/deepseek-chat",
      actorContextSize: null,
      clerkProviderId: "prov_ollama",
      clerkProviderType: "browser_ollama",
      clerkModel: "qwen3:8b",
      clerkContextSize: 8192,
      clerkMirrorsActor: false,
      clerkRunOnCpu: false,
      dispatchMode: "sequential",
      budgetProfile: "local",
      applyBudgets: false,
      pauseRouting: false,
    });
    expect(profilePatch.actor_profile?.model).toBe("deepseek/deepseek-chat");
    expect(profilePatch.clerk_profile?.model).toBe("qwen3:8b");
    expect(profilePatch.working_memory_turns).toBeNull();

    const cloudBudgetPatch = buildProfilePayloadPatch(profileRes, {
      actorProviderId: "prov_or",
      actorProviderType: "openrouter",
      actorModel: "deepseek/deepseek-chat",
      actorContextSize: null,
      clerkProviderId: "prov_or",
      clerkProviderType: "openrouter",
      clerkModel: "google/gemini-2.5-flash",
      clerkContextSize: null,
      clerkMirrorsActor: false,
      clerkRunOnCpu: false,
      dispatchMode: "parallel",
      budgetProfile: "cloud",
      applyBudgets: true,
      pauseRouting: false,
    });
    expect(cloudBudgetPatch.working_memory_turns).toBe(
      BUDGET_PRESETS.cloud.workingMemoryTurns
    );
  });

  it("renders OS-tabbed OllamaEnvGuide defaulting to Windows for both CORS and OLLAMA_MAX_LOADED_MODELS", () => {
    const corsHtml = renderToStaticMarkup(
      <OllamaEnvGuide
        title="Ollama CORS Setup"
        envVars={[{ name: "OLLAMA_ORIGINS", value: "https://cantina.example" }]}
      />
    );
    expect(corsHtml).toContain("Windows");
    expect(corsHtml).toContain("macOS");
    expect(corsHtml).toContain("Linux");
    expect(corsHtml).toContain("setx OLLAMA_ORIGINS");
    expect(corsHtml).toContain("Quit &amp; reopen Ollama from the Windows system tray");

    const maxModelsHtml = renderToStaticMarkup(
      <OllamaEnvGuide
        title="Keep both models loaded"
        envVars={[
          { name: "OLLAMA_MAX_LOADED_MODELS", value: "2" },
          { name: "OLLAMA_ORIGINS", value: "https://cantina.example" },
        ]}
      />
    );
    expect(maxModelsHtml).toContain("OLLAMA_MAX_LOADED_MODELS");
    expect(maxModelsHtml).toContain("OLLAMA_ORIGINS");
  });

  it("renders Help me choose and Guided Setup entry points appropriately across Admin, Profile BYOP, and HomeScreen", () => {
    const emptyStore = makeStore([]);

    const adminProvHtml = renderToStaticMarkup(
      <ProvidersContext.Provider value={emptyStore}>
        <ProvidersManager variant="admin" allowUserProviders={true} />
      </ProvidersContext.Provider>
    );
    expect(adminProvHtml).toContain("Help me choose");

    const byopEnabledHtml = renderToStaticMarkup(
      <ProvidersContext.Provider value={emptyStore}>
        <ProvidersManager variant="profile" allowUserProviders={true} />
      </ProvidersContext.Provider>
    );
    expect(byopEnabledHtml).toContain("Help me choose");

    const byopDisabledHtml = renderToStaticMarkup(
      <ProvidersContext.Provider value={emptyStore}>
        <ProvidersManager variant="profile" allowUserProviders={false} />
      </ProvidersContext.Provider>
    );
    expect(byopDisabledHtml).not.toContain("Help me choose");

    const adminModelsEmptyHtml = renderToStaticMarkup(
      <ProvidersContext.Provider value={emptyStore}>
        <AdminModelsTab
          appSettingsForm={BASE_SETTINGS}
          setAppSettingsForm={vi.fn()}
          savingSettings={false}
          modelsDeckInvalid={0}
          setModelsDeckInvalid={vi.fn()}
          staleEmbeddings={0}
          reindexing={false}
          handleReindex={vi.fn(async () => {})}
          handleSaveSettings={vi.fn(async () => {})}
          onOpenProvidersTab={vi.fn()}
          onOpenWizard={vi.fn()}
        />
      </ProvidersContext.Provider>
    );
    expect(adminModelsEmptyHtml).toContain("Help me choose");
    expect(adminModelsEmptyHtml).toContain("Open Providers");

    const wgProvider = makeProvider({
      id: "prov_wg",
      name: "WebGPU",
      type: "webgpu",
      base_url: "webgpu://browser",
    });
    const relayValue: LocalRelayContextValue = {
      currentUserId: "u1",
      wsState: "connected",
      hasBrowserProviders: true,
      allProviders: [wgProvider],
      browserProviders: [wgProvider],
      activeJobs: 0,
      webgpuSupported: true,
      webgpuError: null,
      webgpuCapabilities: WEBGPU_READY_CAPS,
      cachedWebGpuModels: new Set(),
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
    };

    const homeHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider value={relayValue}>
        <HomeScreen
          personas={[]}
          characters={[]}
          worlds={[]}
          campaigns={[]}
          activePersona={null}
          currentUser={{
            id: "u1",
            username: "admin",
            display_name: "Admin",
            role: "admin",
            has_password: false,
            passkeys: [],
            created_at: "",
            updated_at: "",
          }}
          singleUserMode={true}
          onSelectCampaign={vi.fn()}
          onInspectCharacter={vi.fn()}
          onInspectWorld={vi.fn()}
          onEditPersona={vi.fn()}
          onNewCampaign={vi.fn()}
          onNewCharacter={vi.fn()}
          onNewWorld={vi.fn()}
          onNewPersona={vi.fn()}
          onSetActivePersona={vi.fn()}
          onOpenProfile={vi.fn()}
          onOpenAdmin={vi.fn()}
          onOpenProviders={vi.fn()}
          onOpenGuidedSetup={vi.fn()}
          onOpenNotes={vi.fn()}
          effectiveActorModel={{ providerId: "prov_wg", model: "Qwen2.5-3B-Instruct-q4f16_1-MLC" }}
          onLogout={vi.fn()}
        />
      </LocalRelayContext.Provider>
    );
    expect(homeHtml).toContain("Guided Setup");
    expect(homeHtml).toContain("ui-split-btn__main");
    expect(homeHtml).toContain("ui-split-btn__toggle");

    const wizardStep1Html = renderToStaticMarkup(
      <LocalRelayContext.Provider value={relayValue}>
        <ProvidersContext.Provider value={makeStore([])}>
          <ModelConfigWizardModal
            scope="system"
            initialStep="hosting"
            onClose={vi.fn()}
          />
        </ProvidersContext.Provider>
      </LocalRelayContext.Provider>
    );
    expect(wizardStep1Html).toContain("Configure manually");

    const wizardStep2Html = renderToStaticMarkup(
      <LocalRelayContext.Provider value={relayValue}>
        <ProvidersContext.Provider value={makeStore([])}>
          <ModelConfigWizardModal
            scope="system"
            initialStep="connect_local"
            onClose={vi.fn()}
          />
        </ProvidersContext.Provider>
      </LocalRelayContext.Provider>
    );
    expect(wizardStep2Html).not.toContain("Configure manually");
  });

  it("renders wizard steps for Hosting, Connect, Models (save costs + pull + OLLAMA_MAX_LOADED_MODELS), Review, and Done", () => {
    const hostingUnsupportedHtml = renderToStaticMarkup(
      <WizardHostingStep
        scope="system"
        zeroInstall={true}
        localSelected={false}
        cloudSelected={false}
        probingWebGpu={false}
        webgpuCapabilities={WEBGPU_UNSUPPORTED_CAPS}
        onSelectZeroInstall={vi.fn()}
        onToggleLocal={vi.fn()}
        onToggleCloud={vi.fn()}
        onFallbackAiHorde={vi.fn()}
        onFallbackCloud={vi.fn()}
      />
    );
    expect(hostingUnsupportedHtml).toContain("I don&#x27;t have anything set up");
    expect(hostingUnsupportedHtml).not.toContain("Zero install");
    expect(hostingUnsupportedHtml).toContain("AI Horde (Free)");
    expect(hostingUnsupportedHtml).toContain("Cloud AI Service");

    const connectByopLmStudioHtml = renderToStaticMarkup(
      <WizardConnectStep
        mode="local"
        scope="user"
        daemonId="lmstudio"
        placement="browser"
        url="http://localhost:1234/v1"
        matchingExisting={null}
        reuseExisting={true}
        testing={false}
        probeResult={null}
        onSelectDaemon={vi.fn()}
        onChangePlacement={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(connectByopLmStudioHtml).toContain("Browser Relay currently supports Ollama only");
    expect(connectByopLmStudioHtml).not.toContain("Test CORS");

    const healthyOllama = makeProvider({ id: "prov_h_ollama", name: "Local Ollama", type: "ollama" });
    const modelsHybridHtml = renderToStaticMarkup(
      <WizardModelsStep
        scope="system"
        singleUserMode={false}
        zeroInstall={false}
        webgpuCapabilities={null}
        localSnapshot={null}
        cloudSnapshot={{
          providerId: null,
          providerName: "OpenRouter",
          providerType: "openrouter",
          presetId: "openrouter",
          baseUrl: "https://openrouter.ai/api/v1",
          chatModels: ["anthropic/claude-3.7-sonnet", "google/gemini-2.5-flash"],
          modelsInfo: [],
          protocol: "openai_compat",
          reusedExisting: false,
          isLocal: false,
        }}
        healthyOllamaProviders={[healthyOllama]}
        selectedHealthyOllamaId="prov_h_ollama"
        healthyOllamaModels={["qwen3:8b"]}
        healthyOllamaModelsInfo={[]}
        actorModel="anthropic/claude-3.7-sonnet"
        clerkModel="qwen3:8b"
        assistantMode="hybrid_local"
        clerkRunOnCpu={false}
        recheckingLocal={false}
        onChangeActorModel={vi.fn()}
        onChangeClerkModel={vi.fn()}
        onChangeAssistantMode={vi.fn()}
        onSelectHealthyOllamaId={vi.fn()}
        onChangeClerkRunOnCpu={vi.fn()}
        onRecheckLocalModels={vi.fn()}
        onAddLocalAssistant={vi.fn()}
      />
    );
    expect(modelsHybridHtml).toContain("Healthy Ollama detected");
    expect(modelsHybridHtml).toContain("Local Ollama (save costs)");
    expect(modelsHybridHtml).not.toContain("$0 background tokens");
    // OpenRouter + Claude Actor surfaces inline Prompt Cache (Claude) defaulting to off
    expect(modelsHybridHtml).toContain("Prompt Cache (Claude)");
    expect(modelsHybridHtml).toContain("Off — No write surcharge (Default)");

    // Non-Claude model on OpenRouter hides the Claude prompt-cache selector
    const modelsNonClaudeCloudHtml = renderToStaticMarkup(
      <WizardModelsStep
        scope="system"
        singleUserMode={false}
        zeroInstall={false}
        webgpuCapabilities={null}
        localSnapshot={null}
        cloudSnapshot={{
          providerId: null,
          providerName: "OpenRouter",
          providerType: "openrouter",
          presetId: "openrouter",
          baseUrl: "https://openrouter.ai/api/v1",
          chatModels: ["deepseek/deepseek-chat", "google/gemini-2.5-flash"],
          modelsInfo: [],
          protocol: "openai_compat",
          reusedExisting: false,
          isLocal: false,
        }}
        healthyOllamaProviders={[]}
        selectedHealthyOllamaId={null}
        healthyOllamaModels={[]}
        healthyOllamaModelsInfo={[]}
        actorModel="deepseek/deepseek-chat"
        clerkModel="google/gemini-2.5-flash"
        assistantMode="same_provider"
        clerkRunOnCpu={false}
        recheckingLocal={false}
        onChangeActorModel={vi.fn()}
        onChangeClerkModel={vi.fn()}
        onChangeAssistantMode={vi.fn()}
        onSelectHealthyOllamaId={vi.fn()}
        onChangeClerkRunOnCpu={vi.fn()}
        onRecheckLocalModels={vi.fn()}
        onAddLocalAssistant={vi.fn()}
      />
    );
    expect(modelsNonClaudeCloudHtml).not.toContain("Prompt Cache (Claude)");

    const modelsSplitOllamaHtml = renderToStaticMarkup(
      <WizardModelsStep
        scope="system"
        singleUserMode={true}
        zeroInstall={false}
        webgpuCapabilities={null}
        localSnapshot={{
          providerId: "prov_ollama",
          providerName: "Ollama",
          providerType: "ollama",
          presetId: "ollama",
          baseUrl: "http://localhost:11434",
          chatModels: ["mistral-nemo:12b", "qwen3:8b"],
          modelsInfo: [],
          protocol: "ollama_native",
          reusedExisting: true,
          isLocal: true,
        }}
        cloudSnapshot={null}
        healthyOllamaProviders={[]}
        selectedHealthyOllamaId={null}
        healthyOllamaModels={[]}
        healthyOllamaModelsInfo={[]}
        actorModel="mistral-nemo:12b"
        clerkModel="qwen3:8b"
        assistantMode="same_provider"
        clerkRunOnCpu={false}
        recheckingLocal={false}
        onChangeActorModel={vi.fn()}
        onChangeClerkModel={vi.fn()}
        onChangeAssistantMode={vi.fn()}
        onSelectHealthyOllamaId={vi.fn()}
        onChangeClerkRunOnCpu={vi.fn()}
        onRecheckLocalModels={vi.fn()}
        onAddLocalAssistant={vi.fn()}
      />
    );
    expect(modelsSplitOllamaHtml).toContain("OLLAMA_MAX_LOADED_MODELS");
    expect(modelsSplitOllamaHtml).toContain(
      'role="tooltip"'
    );
    expect(modelsSplitOllamaHtml).toContain(
      "Writes scenes, narration, and character dialogue."
    );
    expect(modelsSplitOllamaHtml).toContain(
      "Handles private character thoughts, intent checks, and memory updates on every turn."
    );
    expect(modelsSplitOllamaHtml).toContain(
      "Recommended on 1 GPU. Simpler setup and lower VRAM usage."
    );
    expect(modelsSplitOllamaHtml).not.toContain("zero VRAM weight swapping");

    const reviewRoutingHtml = renderToStaticMarkup(
      <WizardReviewStep
        mode="review"
        scope="system"
        actorProviderLabel="OpenRouter"
        actorModel="anthropic/claude-3.7-sonnet"
        actorContextCapLabel={null}
        actorPromptCacheTtl="5m"
        clerkMirrorsActor={false}
        clerkProviderLabel="Local Ollama"
        clerkModel="qwen3:8b"
        clerkRunOnCpu={false}
        dispatchMode="sequential"
        hybridDispatchForcedSequential={true}
        budgetPreset={BUDGET_PRESETS.local}
        budgetsCustomized={true}
        applyBudgets={false}
        routingEnabled={true}
        pauseRouting={false}
        onChangeApplyBudgets={vi.fn()}
        onChangePauseRouting={vi.fn()}
        isWebGpu={false}
        webgpuAlreadyLoaded={false}
        webgpuProgress={null}
        preloadingWebGpu={false}
        preloadError={null}
        onPreloadWebGpu={vi.fn()}
        onDone={vi.fn()}
        onFineTuneInModels={vi.fn()}
      />
    );
    expect(reviewRoutingHtml).toContain("Situational Model Routing is currently enabled");
    expect(reviewRoutingHtml).toContain("unchecked by default because your current budgets were customized");
    expect(reviewRoutingHtml).toContain("Claude cache: 5m");

    const doneWebGpuHtml = renderToStaticMarkup(
      <WizardReviewStep
        mode="done"
        scope="system"
        actorProviderLabel="WebGPU"
        actorModel="Qwen2.5-3B-Instruct-q4f16_1-MLC"
        actorContextCapLabel="4k ctx cap"
        clerkMirrorsActor={true}
        clerkProviderLabel="WebGPU"
        clerkModel="Qwen2.5-3B-Instruct-q4f16_1-MLC"
        clerkRunOnCpu={false}
        dispatchMode="sequential"
        hybridDispatchForcedSequential={false}
        budgetPreset={BUDGET_PRESETS.webgpu}
        budgetsCustomized={false}
        applyBudgets={true}
        routingEnabled={false}
        pauseRouting={false}
        onChangeApplyBudgets={vi.fn()}
        onChangePauseRouting={vi.fn()}
        isWebGpu={true}
        webgpuAlreadyLoaded={false}
        webgpuProgress={null}
        preloadingWebGpu={false}
        preloadError={null}
        onPreloadWebGpu={vi.fn()}
        onDone={vi.fn()}
        onFineTuneInModels={vi.fn()}
      />
    );
    expect(doneWebGpuHtml).toContain("You&#x27;re all set!");
    expect(doneWebGpuHtml).toContain("Pre-download model now");
    expect(doneWebGpuHtml).toContain("Fine-tune in Models");
  });
});

describe("wizard adversarial audit regressions", () => {
  it("generates unique provider names scoped per workspace (including disabled providers)", () => {
    const providers = [
      makeProvider({ id: "p1", name: "OpenRouter", scope: "system", is_enabled: true }),
      makeProvider({ id: "p2", name: "openrouter 2", scope: "system", is_enabled: false }),
      makeProvider({ id: "p3", name: "AI Horde", scope: "user", is_enabled: true }),
    ];
    expect(pickUniqueProviderName("OpenRouter", providers, "system")).toBe("OpenRouter 3");
    expect(pickUniqueProviderName("OpenRouter", providers, "user")).toBe("OpenRouter");
    expect(pickUniqueProviderName("AI Horde", providers, "user")).toBe("AI Horde 2");
    expect(pickUniqueProviderName("   ", providers, "system")).toBe("Provider");
  });

  it("does not match openrouter or nanogpt providers across different base URL hosts", () => {
    const proxyOpenRouter = makeProvider({
      id: "p_or_proxy",
      type: "openrouter",
      scope: "user",
      base_url: "https://proxy.example.com/api/v1",
    });
    expect(
      detectMatchingExistingProvider(
        [proxyOpenRouter],
        "user",
        "openrouter",
        "https://openrouter.ai/api/v1"
      )
    ).toBeNull();
    expect(
      detectMatchingExistingProvider(
        [proxyOpenRouter],
        "user",
        "openrouter",
        "https://proxy.example.com/api/v1"
      )?.id
    ).toBe("p_or_proxy");
  });

  it("retains healthy cached Ollama providers while probing, but excludes unreachable ones", () => {
    const cachedHealthy = makeProvider({
      id: "prov_cached_ok",
      type: "ollama",
      scope: "system",
      last_probed_at: "2026-12-01T10:00:00Z",
      last_error_code: null,
      cached_models: [
        { name: "qwen3:8b", size_mb: 5000, parameter_size: "8B", quantization_level: "Q4", family: "qwen", is_embedding: false },
      ],
    });
    expect(
      findHealthyOllamaProviders(
        [cachedHealthy],
        { prov_cached_ok: { state: "probing", forVersion: 1 } },
        "system"
      )
    ).toHaveLength(1);
    expect(
      findHealthyOllamaProviders(
        [cachedHealthy],
        { prov_cached_ok: { state: "unreachable", forVersion: 1 } },
        "system"
      )
    ).toHaveLength(0);
  });

  it("disables local Test Connection in Admin Browser Relay for non-Ollama daemons and shows NanoGPT key caveat", () => {
    const blockedRelayHtml = renderToStaticMarkup(
      <WizardConnectStep
        mode="local"
        scope="system"
        daemonId="lmstudio"
        placement="browser"
        url="http://localhost:1234/v1"
        matchingExisting={null}
        reuseExisting={true}
        testing={false}
        probeResult={null}
        onSelectDaemon={vi.fn()}
        onChangePlacement={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(blockedRelayHtml).toContain("Browser Relay currently supports Ollama only");
    expect(blockedRelayHtml).toMatch(/<input[^>]*id="wizard-local-url"[^>]*disabled=""/);
    expect(blockedRelayHtml).toMatch(/disabled=""[^>]*>.*Test Connection/);

    const nanoGptHtml = renderToStaticMarkup(
      <WizardConnectStep
        mode="cloud"
        scope="user"
        credentialStoreMode="browser_only"
        presetId="nanogpt"
        url="https://nano-gpt.com/api/v1"
        token=""
        storeInBrowser={true}
        hasSavedBrowserVaultKey={false}
        matchingExisting={makeProvider({
          id: "prov_ng",
          type: "nanogpt",
          scope: "user",
          credential_storage: "browser",
          has_bearer_token: false,
        })}
        reuseExisting={true}
        testing={false}
        probeResult={{
          reachable: true,
          protocol: "openai_compat",
          chatModels: ["deepseek-chat"],
          modelsInfo: [],
          errorCode: null,
          error: null,
        }}
        onSelectPreset={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeToken={vi.fn()}
        onChangeStoreInBrowser={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(nanoGptHtml).toContain("Reachability &amp; catalog verified; API key is checked on first turn.");
    expect(nanoGptHtml).not.toContain("saved (leave blank to keep)");
  });

  it("sanitizes shell-breaking characters from OllamaEnvGuide env values", () => {
    expect(sanitizeEnvValue('http://localhost:5173" && rm -rf / ; `id`')).toBe(
      "http://localhost:5173 && rm -rf / ; id"
    );
    const guideHtml = renderToStaticMarkup(
      <OllamaEnvGuide
        title="CORS Setup"
        envVars={[{ name: "OLLAMA_ORIGINS", value: 'https://app.example"$(whoami)' }]}
      />
    );
    expect(guideHtml).not.toContain("$(whoami)");
    expect(guideHtml).toContain("https://app.example(whoami)");
  });
});

describe("wizard connect copy & smart reuse/create UX", () => {
  const relayValue: LocalRelayContextValue = {
    currentUserId: "user_1",
    wsState: "connected",
    hasBrowserProviders: false,
    allProviders: [],
    browserProviders: [],
    activeJobs: 0,
    webgpuSupported: false,
    webgpuError: null,
    webgpuCapabilities: null,
    cachedWebGpuModels: new Set(),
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
  };

  it("renders updated Ollama pill and Browser Relay placement copy in WizardConnectStep", () => {
    const html = renderToStaticMarkup(
      <WizardConnectStep
        mode="local"
        scope="system"
        daemonId="ollama"
        placement="server"
        url="http://localhost:11434"
        matchingExisting={null}
        reuseExisting={true}
        testing={false}
        probeResult={null}
        onSelectDaemon={vi.fn()}
        onChangePlacement={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(html).not.toContain("Ollama · Relay");
    expect(html).toContain(">Ollama</button>");
    expect(html).toContain("How should CyberCantina connect to Ollama?");
    expect(html).toContain("Browser Relay");
    expect(html).not.toContain("This browsing device (remote server)");
    expect(html).toContain(
      "Relays requests through your browser to a server on this device while this tab is open."
    );
  });

  it("matches existing local and cloud providers by scope/type/port, sorts healthy first, and preserves base_url", () => {
    const unhealthyLanOllama = makeProvider({
      id: "prov_lan_bad",
      name: "LAN Ollama",
      type: "ollama",
      scope: "system",
      base_url: "http://192.168.1.50:11434",
      last_error_code: "connect_refused",
      updated_at: "2026-12-02T00:00:00Z",
    });
    const healthyDockerOllama = makeProvider({
      id: "prov_docker_ok",
      name: "Docker Ollama",
      type: "ollama",
      scope: "system",
      base_url: "http://host.docker.internal:11434",
      last_probed_at: "2026-12-02T01:00:00Z",
      cached_models: [
        { name: "qwen3:8b", size_mb: 5000, parameter_size: "8B", quantization_level: "Q4", family: "qwen", is_embedding: false },
      ],
      updated_at: "2026-12-01T00:00:00Z",
    });
    const lmStudio = makeProvider({
      id: "prov_lm",
      name: "LM Studio",
      type: "openai_compat",
      scope: "system",
      base_url: "http://192.168.1.20:1234/v1",
    });
    const openaiCloud = makeProvider({
      id: "prov_openai",
      name: "OpenAI",
      type: "openai_compat",
      scope: "system",
      base_url: "https://api.openai.com/v1",
      last_probed_at: "2026-12-02T01:00:00Z",
    });
    const customCloud = makeProvider({
      id: "prov_together",
      name: "Together",
      type: "openai_compat",
      scope: "system",
      base_url: "https://api.together.xyz/v1",
    });

    const status: ProvidersStore["status"] = {
      prov_docker_ok: {
        state: "connected",
        forVersion: 1,
        result: {
          provider_id: "prov_docker_ok",
          reachable: true,
          protocol: "ollama_native",
          models: [],
          chat_models: [],
          embedding_models: [],
          error_code: null,
          error: null,
          config_version: 1,
          probed_at: "2026-12-02T01:00:00Z",
          from_cache: false,
        },
      },
      prov_lan_bad: {
        state: "unreachable",
        forVersion: 1,
        result: {
          provider_id: "prov_lan_bad",
          reachable: false,
          protocol: null,
          models: [],
          chat_models: [],
          embedding_models: [],
          error_code: "connect_refused",
          error: "Connection refused",
          config_version: 1,
          probed_at: "2026-12-02T01:00:00Z",
          from_cache: false,
        },
      },
    };

    const ollamaMatches = findMatchingExistingLocalProviders(
      [unhealthyLanOllama, healthyDockerOllama, lmStudio, openaiCloud],
      status,
      "system",
      "ollama",
      "ollama"
    );
    expect(ollamaMatches.map((p) => p.id)).toEqual(["prov_docker_ok", "prov_lan_bad"]);

    const lmMatches = findMatchingExistingLocalProviders(
      [lmStudio, openaiCloud, customCloud],
      status,
      "system",
      "lmstudio",
      "openai_compat"
    );
    expect(lmMatches.map((p) => p.id)).toEqual(["prov_lm"]);

    const customMatches = findMatchingExistingCloudProviders(
      [lmStudio, openaiCloud, customCloud],
      status,
      "system",
      "custom"
    );
    expect(customMatches.map((p) => p.id)).toEqual(["prov_together"]);

    const openaiMatches = findMatchingExistingCloudProviders(
      [lmStudio, openaiCloud, customCloud],
      status,
      "system",
      "openai"
    );
    expect(openaiMatches.map((p) => p.id)).toEqual(["prov_openai"]);

    // Health classification including 0-chat-model healthy Ollama & !usable
    const dockerHealth = evaluateExistingProviderHealth(healthyDockerOllama, status);
    expect(dockerHealth.state).toBe("healthy");
    const lanHealth = evaluateExistingProviderHealth(unhealthyLanOllama, status);
    expect(lanHealth.state).toBe("unhealthy");
    expect(lanHealth.errorCode).toBe("connect_refused");
    const probingHealth = evaluateExistingProviderHealth(healthyDockerOllama, {
      prov_docker_ok: { state: "probing", forVersion: 1 },
    });
    expect(probingHealth.state).toBe("probing");
    const unknownHealth = evaluateExistingProviderHealth(customCloud, {});
    expect(unknownHealth.state).toBe("unknown");
    const blockedHealth = evaluateExistingProviderHealth(
      makeProvider({ id: "prov_unusable", usable: false, unusable_reason: "byop_disabled" }),
      {}
    );
    expect(blockedHealth.state).toBe("unhealthy");
    expect(blockedHealth.errorCode).toBe("blocked_by_policy");

    const snap = buildSnapshotFromExistingProvider(unhealthyLanOllama, dockerHealth, {
      presetId: "ollama",
      isLocal: true,
    });
    expect(snap.baseUrl).toBe("http://192.168.1.50:11434");
    expect(snap.reusedExisting).toBe(true);
  });

  it("hides URL inputs on healthy Reuse and enables Continue, gates unhealthy Reuse with Re-check, and enables Continue when Create new URL is filled", () => {
    const healthyOllama = makeProvider({
      id: "prov_ollama_ok",
      name: "Home Ollama",
      type: "ollama",
      scope: "system",
      base_url: "http://192.168.1.50:11434",
      last_probed_at: "2026-12-02T01:00:00Z",
      cached_models: [
        { name: "qwen3:8b", size_mb: 5000, parameter_size: "8B", quantization_level: "Q4", family: "qwen", is_embedding: false },
      ],
    });
    const healthyStatus: ProvidersStore["status"] = {
      prov_ollama_ok: {
        state: "connected",
        forVersion: 1,
        result: {
          provider_id: "prov_ollama_ok",
          reachable: true,
          protocol: "ollama_native",
          models: [],
          chat_models: ["qwen3:8b"],
          embedding_models: [],
          error_code: null,
          error: null,
          config_version: 1,
          probed_at: "2026-12-02T01:00:00Z",
          from_cache: false,
        },
      },
    };

    const healthyModalHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider value={relayValue}>
        <ProvidersContext.Provider value={makeStore([healthyOllama], healthyStatus)}>
          <ModelConfigWizardModal
            scope="system"
            initialStep="connect_local"
            onClose={vi.fn()}
          />
        </ProvidersContext.Provider>
      </LocalRelayContext.Provider>
    );
    expect(healthyModalHtml).toContain("Home Ollama");
    expect(healthyModalHtml).toContain("http://192.168.1.50:11434");
    expect(healthyModalHtml).toContain("Connected — 1 chat model(s) ready.");
    expect(healthyModalHtml).not.toContain('id="wizard-local-url"');
    expect(healthyModalHtml).not.toContain("Test Connection");
    expect(healthyModalHtml).not.toMatch(/disabled=""[^>]*><span>Continue →/);

    const unhealthyOllama = makeProvider({
      id: "prov_ollama_bad",
      name: "Offline Ollama",
      type: "ollama",
      scope: "system",
      base_url: "http://localhost:11434",
      last_error_code: "connect_refused",
    });
    const unhealthyStatus: ProvidersStore["status"] = {
      prov_ollama_bad: {
        state: "unreachable",
        forVersion: 1,
        result: {
          provider_id: "prov_ollama_bad",
          reachable: false,
          protocol: null,
          models: [],
          chat_models: [],
          embedding_models: [],
          error_code: "connect_refused",
          error: "Connection refused",
          config_version: 1,
          probed_at: "2026-12-02T01:00:00Z",
          from_cache: false,
        },
      },
    };

    const unhealthyModalHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider value={relayValue}>
        <ProvidersContext.Provider value={makeStore([unhealthyOllama], unhealthyStatus)}>
          <ModelConfigWizardModal
            scope="system"
            initialStep="connect_local"
            onClose={vi.fn()}
          />
        </ProvidersContext.Provider>
      </LocalRelayContext.Provider>
    );
    expect(unhealthyModalHtml).toContain("Offline Ollama is currently unreachable");
    expect(unhealthyModalHtml).toContain("Re-check Connection");
    expect(unhealthyModalHtml).not.toContain('id="wizard-local-url"');
    expect(unhealthyModalHtml).toMatch(/disabled=""[^>]*><span>Continue →/);

    // Fresh setup (no existing provider, default URL pre-filled) enables Continue immediately
    const freshModalHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider value={relayValue}>
        <ProvidersContext.Provider value={makeStore([])}>
          <ModelConfigWizardModal
            scope="system"
            initialStep="connect_local"
            onClose={vi.fn()}
          />
        </ProvidersContext.Provider>
      </LocalRelayContext.Provider>
    );
    expect(freshModalHtml).toContain('id="wizard-local-url"');
    expect(freshModalHtml).toContain("Test Connection");
    expect(freshModalHtml).not.toMatch(/disabled=""[^>]*><span>Continue →/);

    // Multiple matching providers render a compact selector inside the Reuse banner
    const multiStepHtml = renderToStaticMarkup(
      <WizardConnectStep
        mode="local"
        scope="system"
        daemonId="ollama"
        placement="server"
        url="http://localhost:11434"
        matchingExisting={healthyOllama}
        matchingProviders={[healthyOllama, unhealthyOllama]}
        existingHealth={{
          state: "healthy",
          chatModels: ["qwen3:8b"],
          modelsInfo: [],
          protocol: "ollama_native",
          errorCode: null,
          error: null,
        }}
        reuseExisting={true}
        testing={false}
        probeResult={null}
        onSelectDaemon={vi.fn()}
        onChangePlacement={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onSelectExistingProvider={vi.fn()}
        onRecheckExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(multiStepHtml).toContain('aria-label="Select existing provider"');

    // Create new mode reveals URL + Test Connection while keeping the Reuse/Create banner pinned
    const createNewHtml = renderToStaticMarkup(
      <WizardConnectStep
        mode="local"
        scope="system"
        daemonId="ollama"
        placement="server"
        url=""
        matchingExisting={healthyOllama}
        matchingProviders={[healthyOllama]}
        reuseExisting={false}
        testing={false}
        probeResult={null}
        onSelectDaemon={vi.fn()}
        onChangePlacement={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(createNewHtml).toContain("Reuse existing");
    expect(createNewHtml).toContain("Create new");
    expect(createNewHtml).toContain('id="wizard-local-url"');
    expect(createNewHtml).toContain("Test Connection");

    // Admin Browser Relay + non-Ollama hides Reuse banner even if matchingExisting passed
    const blockedWithMatchHtml = renderToStaticMarkup(
      <WizardConnectStep
        mode="local"
        scope="system"
        daemonId="lmstudio"
        placement="browser"
        url="http://localhost:1234/v1"
        matchingExisting={makeProvider({ id: "prov_lm", type: "openai_compat", name: "LM Studio" })}
        reuseExisting={true}
        testing={false}
        probeResult={null}
        onSelectDaemon={vi.fn()}
        onChangePlacement={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(blockedWithMatchHtml).not.toContain("Existing provider found:");
    expect(blockedWithMatchHtml).toMatch(/<input[^>]*id="wizard-local-url"[^>]*disabled=""/);
  });

  it("supports Cloud Reuse hiding fields when healthy and inline Replace API Key recovery on auth failure", () => {
    const healthyOr = makeProvider({
      id: "prov_or_ok",
      name: "OpenRouter Main",
      type: "openrouter",
      scope: "system",
      base_url: "https://openrouter.ai/api/v1",
      has_bearer_token: true,
      last_probed_at: "2026-12-02T01:00:00Z",
    });
    const healthyOrStatus: ProvidersStore["status"] = {
      prov_or_ok: {
        state: "connected",
        forVersion: 1,
        result: {
          provider_id: "prov_or_ok",
          reachable: true,
          protocol: "openai_compat",
          models: [],
          chat_models: ["anthropic/claude-3.7-sonnet"],
          embedding_models: [],
          error_code: null,
          error: null,
          config_version: 1,
          probed_at: "2026-12-02T01:00:00Z",
          from_cache: false,
        },
      },
    };

    const healthyCloudModalHtml = renderToStaticMarkup(
      <LocalRelayContext.Provider value={relayValue}>
        <ProvidersContext.Provider value={makeStore([healthyOr], healthyOrStatus)}>
          <ModelConfigWizardModal
            scope="system"
            initialStep="connect_cloud"
            onClose={vi.fn()}
          />
        </ProvidersContext.Provider>
      </LocalRelayContext.Provider>
    );
    expect(healthyCloudModalHtml).toContain("OpenRouter Main");
    expect(healthyCloudModalHtml).toContain("Connected — 1 chat model(s) ready.");
    expect(healthyCloudModalHtml).not.toContain('id="wizard-cloud-url"');
    expect(healthyCloudModalHtml).not.toContain('id="wizard-cloud-key"');
    expect(healthyCloudModalHtml).not.toMatch(/disabled=""[^>]*><span>Continue →/);

    const authFailOr = makeProvider({
      id: "prov_or_bad",
      name: "OpenRouter Key Expired",
      type: "openrouter",
      scope: "user",
      base_url: "https://openrouter.ai/api/v1",
      credential_storage: "browser",
      last_error_code: "browser_credential_missing",
    });
    const authRecoveryHtml = renderToStaticMarkup(
      <WizardConnectStep
        mode="cloud"
        scope="user"
        credentialStoreMode="prefer_browser"
        presetId="openrouter"
        url="https://openrouter.ai/api/v1"
        token=""
        storeInBrowser={true}
        matchingExisting={authFailOr}
        existingHealth={{
          state: "unhealthy",
          chatModels: [],
          modelsInfo: [],
          protocol: null,
          errorCode: "browser_credential_missing",
          error: "Browser API key missing.",
        }}
        reuseExisting={true}
        testing={false}
        probeResult={null}
        onSelectPreset={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeToken={vi.fn()}
        onChangeStoreInBrowser={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onRecheckExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(authRecoveryHtml).toContain("OpenRouter Key Expired is currently unreachable");
    expect(authRecoveryHtml).toContain("Re-check Connection");
    expect(authRecoveryHtml).toContain("Replace API Key");
    expect(authRecoveryHtml).toContain('id="wizard-cloud-key"');
    expect(authRecoveryHtml).toContain("Test Connection");
    expect(authRecoveryHtml).not.toContain('id="wizard-cloud-url"');
  });

  it("keeps Local vllm/custom and Cloud custom mutually exclusive across LAN vs public HTTPS endpoints", () => {
    const lanVllm = makeProvider({
      id: "prov_lan_vllm",
      name: "LAN Custom",
      type: "openai_compat",
      scope: "system",
      base_url: "http://192.168.1.50:5000/v1",
    });
    const local8000 = makeProvider({
      id: "prov_local_8000",
      name: "Local vLLM",
      type: "openai_compat",
      scope: "system",
      base_url: "http://localhost:8000/v1",
    });
    const publicTogether = makeProvider({
      id: "prov_public_together",
      name: "Together Cloud",
      type: "openai_compat",
      scope: "system",
      base_url: "https://api.together.xyz/v1",
    });

    const localVllmMatches = findMatchingExistingLocalProviders(
      [lanVllm, local8000, publicTogether],
      {},
      "system",
      "vllm",
      "openai_compat"
    );
    expect(localVllmMatches.map((p) => p.id).sort()).toEqual(["prov_lan_vllm", "prov_local_8000"]);

    const cloudCustomMatches = findMatchingExistingCloudProviders(
      [lanVllm, local8000, publicTogether],
      {},
      "system",
      "custom"
    );
    expect(cloudCustomMatches.map((p) => p.id)).toEqual(["prov_public_together"]);
  });

  it("keeps Replace API Key visible under Cloud Reuse when allowAuthRecovery is true during transient timeout", () => {
    const authFailOr = makeProvider({
      id: "prov_or_auth",
      name: "OpenRouter",
      type: "openrouter",
      scope: "system",
      base_url: "https://openrouter.ai/api/v1",
      last_error_code: "unauthorized",
    });
    const html = renderToStaticMarkup(
      <WizardConnectStep
        mode="cloud"
        scope="system"
        credentialStoreMode="server_only"
        presetId="openrouter"
        url="https://openrouter.ai/api/v1"
        token="sk-retry"
        storeInBrowser={false}
        matchingExisting={authFailOr}
        existingHealth={{
          state: "unhealthy",
          chatModels: [],
          modelsInfo: [],
          protocol: null,
          errorCode: "timeout",
          error: "Request timed out.",
        }}
        allowAuthRecovery={true}
        reuseExisting={true}
        testing={false}
        probeResult={null}
        onSelectPreset={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeToken={vi.fn()}
        onChangeStoreInBrowser={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onRecheckExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(html).toContain("Replace API Key");
    expect(html).toContain('id="wizard-cloud-key"');
    expect(html).toContain("Request timed out.");
  });

  it("reflects newly pulled Ollama models from store.status immediately without stale snapshot shadowing", () => {
    const emptyOllama = makeProvider({
      id: "prov_ollama_pull",
      name: "Ollama",
      type: "ollama",
      scope: "system",
      base_url: "http://localhost:11434",
      last_probed_at: "2026-12-02T00:00:00Z",
      cached_models: [],
    });

    const initialHealth = evaluateExistingProviderHealth(emptyOllama, {});
    expect(initialHealth.state).toBe("healthy");
    expect(initialHealth.chatModels).toEqual([]);

    const updatedStatus: ProvidersStore["status"] = {
      prov_ollama_pull: {
        state: "connected",
        forVersion: 1,
        result: {
          provider_id: "prov_ollama_pull",
          reachable: true,
          protocol: "ollama_native",
          models: [
            { name: "qwen3:8b", size_mb: 5000, parameter_size: "8B", quantization_level: "Q4", family: "qwen", is_embedding: false },
          ],
          chat_models: ["qwen3:8b"],
          embedding_models: [],
          error_code: null,
          error: null,
          config_version: 1,
          probed_at: "2026-12-02T01:00:00Z",
          from_cache: false,
        },
      },
    };
    const refreshedHealth = evaluateExistingProviderHealth(emptyOllama, updatedStatus);
    expect(refreshedHealth.state).toBe("healthy");
    expect(refreshedHealth.chatModels).toEqual(["qwen3:8b"]);
    const refreshedSnap = buildSnapshotFromExistingProvider(emptyOllama, refreshedHealth, {
      presetId: "ollama",
      isLocal: true,
    });
    expect(refreshedSnap.chatModels).toEqual(["qwen3:8b"]);

    const stepHtml = renderToStaticMarkup(
      <WizardConnectStep
        mode="local"
        scope="system"
        daemonId="ollama"
        placement="server"
        url="http://localhost:11434"
        matchingExisting={emptyOllama}
        existingHealth={refreshedHealth}
        reuseExisting={true}
        testing={false}
        probeResult={null}
        onSelectDaemon={vi.fn()}
        onChangePlacement={vi.fn()}
        onChangeUrl={vi.fn()}
        onChangeReuseExisting={vi.fn()}
        onRecheckExisting={vi.fn()}
        onTestConnection={vi.fn()}
      />
    );
    expect(stepHtml).toContain("Connected — 1 chat model(s) ready.");
  });
});
