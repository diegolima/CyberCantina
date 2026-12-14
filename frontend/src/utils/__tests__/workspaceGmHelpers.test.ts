import { describe, expect, it } from "vitest";
import type { LLMProvider, WorkspaceGmStatusResponse } from "../../types";
import {
  clampWorkspaceGmWidth,
  computeNextWorkspaceGmDoubleClickWidth,
  computeWorkspaceGmAvailability,
  computeWorkspaceGmMaxWidth,
  detectWorkspaceGmMentionTrigger,
  insertWorkspaceGmMentionToken,
  isTopDialogEntry,
  readStoredWorkspaceGmWidth,
  shouldAllowCompanionTabPassthrough,
  shouldToggleWorkspaceGmShortcut,
  WORKSPACE_GM_DEFAULT_WIDTH,
  WORKSPACE_GM_MAX_WIDTH,
  WORKSPACE_GM_MIN_WIDTH,
  WORKSPACE_GM_WIDE_SNAP_WIDTH,
  WORKSPACE_GM_WIDTH_STORAGE_KEY,
  writeStoredWorkspaceGmWidth,
  type DialogStackEntry,
} from "../workspaceGmHelpers";

function makeStatus(
  overrides: Partial<WorkspaceGmStatusResponse> = {}
): WorkspaceGmStatusResponse {
  return {
    available: true,
    reason_code: "ok",
    detail: "Neuromancer is ready.",
    gm_model_role: "primary",
    gm_model_name: "qwen2.5:14b",
    gm_temperature: 0.5,
    gm_max_tokens: 1024,
    gm_tools_enabled: true,
    provider_id: "prov_1",
    provider_type: "ollama",
    provider_transport: "server",
    relay_connected: false,
    ...overrides,
  };
}

function makeProvider(overrides: Partial<LLMProvider> = {}): LLMProvider {
  return {
    id: "prov_1",
    name: "Test Provider",
    type: "ollama",
    scope: "user",
    owner_id: null,
    color: "cyan",
    is_enabled: true,
    base_url: null,
    has_bearer_token: false,
    credential_storage: "server",
    prompt_cache_ttl: "off",
    usable: true,
    unusable_reason: null,
    cached_models: [],
    last_probed_at: null,
    last_error_code: null,
    version: 1,
    created_at: "2026-12-09T00:00:00Z",
    updated_at: "2026-12-09T00:00:00Z",
    ...overrides,
  };
}

describe("computeWorkspaceGmAvailability", () => {
  it("gates missing browser credential and suppresses Providers CTA for standard users without BYOP", () => {
    const res = computeWorkspaceGmAvailability(
      makeStatus({
        provider_type: "openrouter",
        provider_transport: "browser_relay",
        relay_connected: true,
      }),
      {
        wsState: "connected",
        allProviders: [
          makeProvider({
            type: "openrouter",
            credential_storage: "browser",
          }),
        ],
        webgpuSupported: true,
        webgpuError: null,
        hasBrowserCredential: false,
        canConfigureProviders: false,
      }
    );
    expect(res.available).toBe(false);
    expect(res.reasonCode).toBe("provider_auth_error");
    expect(res.actionKind).toBeNull();
  });

  it("offers guided_setup action when no model/provider is configured and user can configure providers", () => {
    const res = computeWorkspaceGmAvailability(
      makeStatus({
        available: false,
        reason_code: "no_model",
        detail: "No model is configured.",
      }),
      {
        wsState: "idle",
        allProviders: [],
        webgpuSupported: null,
        webgpuError: null,
        hasBrowserCredential: false,
        canConfigureProviders: true,
      }
    );
    expect(res.available).toBe(false);
    expect(res.actionKind).toBe("guided_setup");
  });

  it("rejects WebGPU when browser reports unsupported", () => {
    const res = computeWorkspaceGmAvailability(
      makeStatus({
        provider_type: "webgpu",
        provider_transport: "browser_relay",
        relay_connected: true,
      }),
      {
        wsState: "connected",
        allProviders: [makeProvider({ type: "webgpu" })],
        webgpuSupported: false,
        webgpuError: "No WebGPU adapter",
        hasBrowserCredential: false,
        canConfigureProviders: true,
      }
    );
    expect(res.available).toBe(false);
    expect(res.reasonCode).toBe("provider_unusable");
    expect(res.reasonDetail).toContain("No WebGPU adapter");
  });
});

describe("shouldToggleWorkspaceGmShortcut", () => {
  it("matches Alt+Shift+N on non-editable targets and ignores inputs or blocked dialogs", () => {
    expect(
      shouldToggleWorkspaceGmShortcut({
        key: "N",
        altKey: true,
        shiftKey: true,
        ctrlKey: false,
        metaKey: false,
        target: { tagName: "DIV" },
      })
    ).toBe(true);

    expect(
      shouldToggleWorkspaceGmShortcut({
        key: "n",
        altKey: true,
        shiftKey: true,
        ctrlKey: false,
        metaKey: false,
        target: { tagName: "TEXTAREA" },
      })
    ).toBe(false);

    expect(
      shouldToggleWorkspaceGmShortcut({
        key: "N",
        altKey: true,
        shiftKey: true,
        ctrlKey: false,
        metaKey: false,
        target: { tagName: "DIV", isContentEditable: true },
      })
    ).toBe(false);

    expect(
      shouldToggleWorkspaceGmShortcut({
        key: "N",
        altKey: true,
        shiftKey: true,
        ctrlKey: false,
        metaKey: false,
        target: {
          tagName: "DIV",
          closest: () => ({}),
        },
      })
    ).toBe(false);

    expect(
      shouldToggleWorkspaceGmShortcut(
        {
          key: "n",
          altKey: true,
          shiftKey: true,
          ctrlKey: false,
          metaKey: false,
          target: { tagName: "BUTTON" },
        },
        true
      )
    ).toBe(false);
  });
});

describe("useModalDialog companion stack precedence", () => {
  it("allows companion Tab passthrough over a base modal and gives Escape precedence to topmost blocking dialog", () => {
    const stackWithDrawerTop: DialogStackEntry[] = [
      { id: "world_modal", companion: false },
      { id: "workspace_gm", companion: true },
    ];
    expect(isTopDialogEntry(stackWithDrawerTop, "workspace_gm")).toBe(true);
    expect(isTopDialogEntry(stackWithDrawerTop, "world_modal")).toBe(false);
    expect(
      shouldAllowCompanionTabPassthrough(stackWithDrawerTop, true)
    ).toBe(true);

    // Base modal focused while companion is also open still allows companion Tab passthrough
    const stackWithSingleBaseTop: DialogStackEntry[] = [
      { id: "workspace_gm", companion: true },
      { id: "world_modal", companion: false },
    ];
    expect(isTopDialogEntry(stackWithSingleBaseTop, "workspace_gm")).toBe(false);
    expect(isTopDialogEntry(stackWithSingleBaseTop, "world_modal")).toBe(true);
    expect(
      shouldAllowCompanionTabPassthrough(stackWithSingleBaseTop, true)
    ).toBe(true);

    // Higher-priority blocking confirmation opened after the drawer takes precedence
    const stackWithConfirmTop: DialogStackEntry[] = [
      { id: "world_modal", companion: false },
      { id: "workspace_gm", companion: true },
      { id: "delete_confirm", companion: false },
    ];
    expect(isTopDialogEntry(stackWithConfirmTop, "delete_confirm")).toBe(true);
    expect(isTopDialogEntry(stackWithConfirmTop, "workspace_gm")).toBe(false);
    expect(
      shouldAllowCompanionTabPassthrough(stackWithConfirmTop, true)
    ).toBe(false);

    // Stacked allowCompanion sheet modals (World Inspector + nested Full Sheet) still allow drawer Tab
    const stackWithTwoAllowCompanion: DialogStackEntry[] = [
      { id: "world_modal", companion: false, allowCompanion: true },
      { id: "workspace_gm", companion: true },
      { id: "full_sheet_modal", companion: false, allowCompanion: true },
    ];
    expect(
      shouldAllowCompanionTabPassthrough(stackWithTwoAllowCompanion, true)
    ).toBe(true);
    // Any non-allowCompanion confirmation above them still traps Tab
    expect(
      shouldAllowCompanionTabPassthrough(
        [...stackWithTwoAllowCompanion, { id: "confirm_del", companion: false }],
        true
      )
    ).toBe(false);
  });
});

describe("workspace @mention trigger & insertion", () => {
  it("detects @browse, @settings:, and @search modes and pins candidates", () => {
    expect(detectWorkspaceGmMentionTrigger("Check @", 7)?.mode).toBe("browse");
    const cat = detectWorkspaceGmMentionTrigger("Inspect @settings:chloro", 24);
    expect(cat?.mode).toBe("category");
    expect(cat?.category).toBe("settings");
    expect(cat?.query).toBe("chloro");

    const inserted = insertWorkspaceGmMentionToken(
      "Inspect @settings:chloro",
      cat!,
      {
        kind: "settings_section",
        id: "chloromancer_settings",
        label: "Chloromancer Housekeeping Schedule",
      },
      []
    );
    expect(inserted.nextText).toContain(
      "@Chloromancer Housekeeping Schedule "
    );
    expect(inserted.nextMentions).toEqual([
      {
        kind: "settings_section",
        id: "chloromancer_settings",
        label: "Chloromancer Housekeeping Schedule",
      },
    ]);
  });
});

describe("workspace drawer width clamping & persistence", () => {
  it("clamps drawer width to viewport-safe bounds and caps ultrawide monitors", () => {
    expect(computeWorkspaceGmMaxWidth(1920)).toBe(WORKSPACE_GM_MAX_WIDTH);
    expect(computeWorkspaceGmMaxWidth(1200)).toBe(680);
    expect(computeWorkspaceGmMaxWidth(700)).toBe(WORKSPACE_GM_MIN_WIDTH);

    expect(clampWorkspaceGmWidth(200, 1440)).toBe(WORKSPACE_GM_MIN_WIDTH);
    expect(clampWorkspaceGmWidth(9999, 1920)).toBe(WORKSPACE_GM_MAX_WIDTH);
    expect(clampWorkspaceGmWidth(Number.NaN, 1440)).toBe(WORKSPACE_GM_DEFAULT_WIDTH);
    expect(clampWorkspaceGmWidth(534.6, 1440)).toBe(535);
  });

  it("toggles between default and wide snap width on double-click", () => {
    expect(computeNextWorkspaceGmDoubleClickWidth(WORKSPACE_GM_DEFAULT_WIDTH, 1440)).toBe(
      WORKSPACE_GM_WIDE_SNAP_WIDTH
    );
    expect(computeNextWorkspaceGmDoubleClickWidth(WORKSPACE_GM_DEFAULT_WIDTH + 3, 1440)).toBe(
      WORKSPACE_GM_WIDE_SNAP_WIDTH
    );
    expect(computeNextWorkspaceGmDoubleClickWidth(580, 1440)).toBe(
      WORKSPACE_GM_DEFAULT_WIDTH
    );
    expect(computeNextWorkspaceGmDoubleClickWidth(WORKSPACE_GM_DEFAULT_WIDTH, 1100)).toBe(580);
  });

  it("reads and writes persisted width safely including invalid and throwing storage", () => {
    const g = globalThis as unknown as { window?: { localStorage?: Storage } };
    const origWindow = g.window;
    try {
      const store = new Map<string, string>();
      g.window = {
        localStorage: {
          get length() {
            return store.size;
          },
          clear: () => store.clear(),
          key: (idx: number) => Array.from(store.keys())[idx] ?? null,
          getItem: (k: string) => store.get(k) ?? null,
          setItem: (k: string, v: string) => {
            store.set(k, v);
          },
          removeItem: (k: string) => {
            store.delete(k);
          },
        },
      };

      expect(readStoredWorkspaceGmWidth()).toBeNull();
      writeStoredWorkspaceGmWidth(544.4);
      expect(store.get(WORKSPACE_GM_WIDTH_STORAGE_KEY)).toBe("544");
      expect(readStoredWorkspaceGmWidth()).toBe(544);

      store.set(WORKSPACE_GM_WIDTH_STORAGE_KEY, "not-a-number");
      expect(readStoredWorkspaceGmWidth()).toBeNull();

      g.window = {
        localStorage: {
          get length() {
            return 0;
          },
          clear: () => {},
          key: () => null,
          getItem: () => {
            throw new Error("storage disabled");
          },
          setItem: () => {
            throw new Error("quota exceeded");
          },
          removeItem: () => {},
        },
      };
      expect(readStoredWorkspaceGmWidth()).toBeNull();
      expect(() => writeStoredWorkspaceGmWidth(500)).not.toThrow();
    } finally {
      g.window = origWindow;
    }
  });
});
