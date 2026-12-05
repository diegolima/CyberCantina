import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import {
  AdminModelsTab,
  formatAdvancedSettingsSummary,
} from "../auth/AdminModelsTab";
import { ProviderCard } from "../providers/ProviderCard";
import { ProviderEditor } from "../providers/ProviderEditor";
import { ProvidersManager } from "../providers/ProvidersManager";
import {
  ProvidersContext,
  ProvidersStore,
} from "../providers/ProvidersContext";
import {
  describeProviderReference,
  getDefaultUrlForType,
  getProviderTypeGroups,
  pickSuggestedProviderColor,
} from "../providers/providerFormHelpers";
import type { AppSettings, LLMProvider } from "../../types";

const BASE_SETTINGS: AppSettings = {
  db_path: "./cybercantina.db",
  actor_profile: {
    provider_id: "prov_ollama",
    model: "llama3.1:8b",
    temperature: 0.7,
    max_tokens: 1024,
    timeout_seconds: 60,
  },
  clerk_profile: {
    provider_id: "prov_ollama",
    model: "llama3.1:8b",
    temperature: 0.3,
    max_tokens: 1024,
    timeout_seconds: 60,
  },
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
  allow_user_model_overrides: true,
  allow_user_providers: true,
  provider_credential_store: "prefer_server",
  allow_self_registration: true,
  agent_dispatch_mode: "sequential",
  chapter_max_tokens: 4096,
  chapter_context_size: null,
};

function makeProvider(overrides: Partial<LLMProvider> = {}): LLMProvider {
  return {
    id: "prov_sys_1",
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

function makeStore(providers: LLMProvider[], loading = false): ProvidersStore {
  return {
    providers,
    status: {},
    loading,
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

describe("Admin Providers & Models UX polish", () => {
  it("auto-suggests the first unused accent color and falls back to neutral", () => {
    expect(pickSuggestedProviderColor([])).toBe("cyan");
    expect(pickSuggestedProviderColor([{ color: "cyan" }])).toBe("purple");
    expect(
      pickSuggestedProviderColor([{ color: "cyan" }, { color: "purple" }])
    ).toBe("indigo");
    expect(
      pickSuggestedProviderColor([
        { color: "cyan" },
        { color: "purple" },
        { color: "indigo" },
      ])
    ).toBe("bronze");
    expect(
      pickSuggestedProviderColor([
        { color: "cyan" },
        { color: "purple" },
        { color: "indigo" },
        { color: "bronze" },
      ])
    ).toBe("neutral");
  });

  it("pre-fills localhost Ollama URL only for admin system scope", () => {
    expect(getDefaultUrlForType("ollama", "system")).toBe(
      "http://localhost:11434"
    );
    expect(getDefaultUrlForType("ollama", "user")).toBe("");
    expect(getDefaultUrlForType("browser_ollama", "user")).toBe(
      "http://localhost:11434"
    );
    expect(getDefaultUrlForType("webgpu", "system")).toBe("webgpu://browser");
  });

  it("categorizes provider types with scope-aware group labels", () => {
    const sysGroups = getProviderTypeGroups("system");
    expect(sysGroups.map((g) => g.label)).toEqual([
      "Server & Cloud",
      "Browser",
    ]);
    expect(sysGroups[0].items.map((i) => i.label)).toEqual([
      "Ollama",
      "OpenAI-Compatible",
      "OpenRouter",
      "NanoGPT",
      "AI Horde",
    ]);
    expect(sysGroups[1].items.map((i) => i.label)).toEqual([
      "WebGPU",
      "Ollama (Browser Relay)",
    ]);

    const userGroups = getProviderTypeGroups("user");
    expect(userGroups.map((g) => g.label)).toEqual([
      "Remote & Cloud",
      "Browser",
    ]);
  });

  it("formats live summary for collapsed Advanced Settings", () => {
    expect(formatAdvancedSettingsSummary(BASE_SETTINGS)).toBe(
      "Sequential dispatch · Offline fallback off · Chapter 4096 tok"
    );
    expect(
      formatAdvancedSettingsSummary({
        ...BASE_SETTINGS,
        agent_dispatch_mode: "parallel",
        allow_offline_fallback: true,
        chapter_max_tokens: 8192,
        chapter_context_size: 16384,
      })
    ).toBe(
      "Parallel dispatch · Offline fallback on · Chapter 8192 tok · 16k ctx"
    );
  });

  it("renders categorized ProviderEditor with pre-filled Admin Ollama URL, auto color, and no Enabled checkbox", () => {
    const adminCreate = renderToStaticMarkup(
      <ProvidersContext.Provider
        value={makeStore([makeProvider({ color: "cyan" })])}
      >
        <ProviderEditor mode="create" scope="system" onDone={vi.fn()} />
      </ProvidersContext.Provider>
    );
    expect(adminCreate).toContain("Server &amp; Cloud");
    expect(adminCreate).toContain("Browser");
    expect(adminCreate).toContain("OpenAI-Compatible");
    expect(adminCreate).toContain("Ollama (Browser Relay)");
    expect(adminCreate).toContain("WebGPU");
    expect(adminCreate).toContain('value="http://localhost:11434"');
    expect(adminCreate).not.toContain("Enabled (selectable for models)");
    // Purple is auto-selected when cyan is already used
    expect(adminCreate).toContain(
      'role="radio" aria-checked="true"'
    );
    expect(adminCreate).toMatch(
      /aria-checked="true"[^>]*><span class="provider-pill provider-pill--purple">Purple<\/span>/
    );

    // User BYOP scope does NOT pre-fill localhost for Ollama and labels group Remote & Cloud
    const userCreate = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([])}>
        <ProviderEditor mode="create" scope="user" onDone={vi.fn()} />
      </ProvidersContext.Provider>
    );
    expect(userCreate).toContain("Remote &amp; Cloud");
    expect(userCreate).not.toContain('value="http://localhost:11434"');

    // Edit mode also omits the duplicate Enabled checkbox
    const adminEdit = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([makeProvider()])}>
        <ProviderEditor
          mode="edit"
          provider={makeProvider()}
          onDone={vi.fn()}
        />
      </ProvidersContext.Provider>
    );
    expect(adminEdit).not.toContain("Enabled (selectable for models)");
  });

  it("updates ProvidersManager intro, empty states, and footer Check all/mine visibility", () => {
    const adminEmpty = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([])}>
        <ProvidersManager variant="admin" allowUserProviders={true} />
      </ProvidersContext.Provider>
    );
    expect(adminEmpty).not.toContain("Ollama on the host server");
    expect(adminEmpty).toContain(
      "No system providers are configured yet. Add one here, then assign it to roles in the Models tab."
    );
    expect(adminEmpty).not.toContain("Check all");

    const adminPopulated = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([makeProvider()])}>
        <ProvidersManager variant="admin" allowUserProviders={true} />
      </ProvidersContext.Provider>
    );
    expect(adminPopulated).toContain("Check all");
    expect(adminPopulated).toContain("btn-amber");

    const profileNoPersonal = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([makeProvider()])}>
        <ProvidersManager variant="profile" allowUserProviders={true} />
      </ProvidersContext.Provider>
    );
    expect(profileNoPersonal).toContain(
      "System providers are managed by the administrator and listed here with their last known status."
    );
    expect(profileNoPersonal).not.toContain("Check mine");
  });

  it("renders quick enable/disable switch only on editable non-deleteOnly ProviderCards", () => {
    const editableHtml = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([makeProvider()])}>
        <ProviderCard
          provider={makeProvider({ is_enabled: true })}
          expanded={false}
          canEdit={true}
          onToggle={vi.fn()}
          onProbe={vi.fn()}
        />
      </ProvidersContext.Provider>
    );
    expect(editableHtml).toContain('role="switch"');
    expect(editableHtml).toContain('aria-checked="true"');

    const readOnlyHtml = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([makeProvider()])}>
        <ProviderCard
          provider={makeProvider()}
          expanded={false}
          canEdit={false}
          onToggle={vi.fn()}
          onProbe={vi.fn()}
        />
      </ProvidersContext.Provider>
    );
    expect(readOnlyHtml).not.toContain('role="switch"');

    const deleteOnlyHtml = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([])}>
        <ProviderCard
          provider={makeProvider({
            scope: "user",
            owner_id: "u1",
            usable: false,
            unusable_reason: "byop_disabled",
          })}
          expanded={false}
          canEdit={true}
          onToggle={vi.fn()}
          onProbe={vi.fn()}
        />
      </ProvidersContext.Provider>
    );
    expect(deleteOnlyHtml).not.toContain('role="switch"');
  });

  it("reorders AdminModelsTab sections, collapses Advanced Settings, and keeps critical warnings inline", () => {
    const html = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([makeProvider()])}>
        <AdminModelsTab
          appSettingsForm={{
            ...BASE_SETTINGS,
            provider_credential_store: "browser_only",
          }}
          setAppSettingsForm={vi.fn()}
          savingSettings={false}
          modelsDeckInvalid={0}
          setModelsDeckInvalid={vi.fn()}
          staleEmbeddings={0}
          reindexing={false}
          handleReindex={vi.fn()}
          handleSaveSettings={vi.fn()}
          onOpenProvidersTab={vi.fn()}
        />
      </ProvidersContext.Provider>
    );

    expect(html).not.toContain("Servers, URLs and tokens are managed in the");
    expect(html).not.toContain("Open Providers");

    const idxDeck = html.indexOf("Primary Actor");
    const idxRouting = html.indexOf("Situational Model Routing");
    const idxPolicies = html.indexOf("User policies");
    const idxAdvanced = html.indexOf("Advanced Settings");

    expect(idxDeck).toBeGreaterThan(-1);
    expect(idxRouting).toBeGreaterThan(idxDeck);
    expect(idxPolicies).toBeGreaterThan(idxRouting);
    expect(idxAdvanced).toBeGreaterThan(idxPolicies);

    // Collapsed by default with live summary and hidden subsections
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain(
      "Sequential dispatch · Offline fallback off · Chapter 4096 tok"
    );
    expect(html).not.toContain("Chapter Max Output Tokens");
    expect(html).not.toContain("LLM Resilience &amp; Fallback");

    // Critical Browser Only purge warning stays visible inline
    expect(html).toContain(
      "Saving Browser Only will prompt to permanently purge any stored personal provider credentials from the database."
    );
  });

  it("shows zero-provider notice with Open Providers CTA in AdminModelsTab when empty", () => {
    const html = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([], false)}>
        <AdminModelsTab
          appSettingsForm={BASE_SETTINGS}
          setAppSettingsForm={vi.fn()}
          savingSettings={false}
          modelsDeckInvalid={0}
          setModelsDeckInvalid={vi.fn()}
          staleEmbeddings={0}
          reindexing={false}
          handleReindex={vi.fn()}
          handleSaveSettings={vi.fn()}
          onOpenProvidersTab={vi.fn()}
        />
      </ProvidersContext.Provider>
    );
    expect(html).toContain("No providers exist yet.");
    expect(html).toContain("Open Providers");
  });

  it("disables User policies card in AdminModelsTab when singleUserMode is true", () => {
    const html = renderToStaticMarkup(
      <ProvidersContext.Provider value={makeStore([makeProvider()])}>
        <AdminModelsTab
          appSettingsForm={BASE_SETTINGS}
          setAppSettingsForm={vi.fn()}
          savingSettings={false}
          modelsDeckInvalid={0}
          setModelsDeckInvalid={vi.fn()}
          staleEmbeddings={0}
          reindexing={false}
          handleReindex={vi.fn()}
          handleSaveSettings={vi.fn()}
          singleUserMode={true}
        />
      </ProvidersContext.Provider>
    );
    expect(html).toContain("admin-policies-card--disabled");
    expect(html).toContain("User policies only apply in multi-user mode.");
  });

  it("formats chapter_actor provider references and includes chapter_actor_profile in Advanced Settings summary", () => {
    expect(
      describeProviderReference({
        kind: "system_role",
        role: "chapter_actor",
        user_count: 0,
      })
    ).toBe("Chapter Novelization");
    const summary = formatAdvancedSettingsSummary({
      ...BASE_SETTINGS,
      chapter_max_tokens: 8192,
      chapter_context_size: 32768,
      chapter_actor_profile: {
        provider_id: "prov_ollama",
        model: "qwen3:32b-novelist",
        temperature: 0.7,
        max_tokens: 4096,
        timeout_seconds: 60,
      },
    });
    expect(summary).toContain("Chapter 8192 tok · 32k ctx · qwen3:32b-novelist");
  });
});
