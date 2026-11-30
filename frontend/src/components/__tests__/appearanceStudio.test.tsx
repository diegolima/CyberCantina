import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type {
  AppSettings,
  ImportInspectResponse,
  ProfileModelSettingsResponse,
  ThemeRecord,
  UserProfile,
} from "../../types";
import { BUILTIN_SCIFI_FALLBACK } from "../../utils/themeRuntime";
import { ThemeContext } from "../../providers/ThemeContext";
import { ProvidersProvider } from "../providers/ProvidersContext";
import { ExportBundleModal } from "../ExportBundleModal";
import { HomeScreen } from "../HomeScreen";
import { ImportPreviewModal } from "../ImportPreviewModal";
import { ProfileAppearanceTab } from "../auth/ProfileAppearanceTab";
import { ProfileModal } from "../auth/ProfileModal";
import { ThemeSchematicPreview } from "../auth/ThemeSchematicPreview";

const PLAYER_USER: UserProfile = {
  id: "user_theme_1",
  username: "player_theme",
  display_name: "Player Theme",
  role: "user",
  has_password: true,
  passkeys: [],
  created_at: "2026-10-01T00:00:00Z",
  updated_at: "2026-10-01T00:00:00Z",
  active_theme_id: "builtin_scifi",
  media_bytes_used: 1024,
  media_quota_bytes: 5 * 1024 * 1024,
};

const LOCKED_MODEL_SETTINGS: ProfileModelSettingsResponse = {
  allow_user_model_overrides: false,
  allow_user_providers: false,
  provider_credential_store: "prefer_server",
  warnings: [],
  effective_clerk_mirrors_actor: false,
  user_clerk_mirrors_actor: null,
  default_clerk_mirrors_actor: false,
  has_override: false,
  effective_actor_profile: {
    provider_id: null,
    model: "actor-default",
    temperature: 0.75,
    max_tokens: 1024,
    keep_alive_minutes: 30,
    context_size: 12288,
    timeout_seconds: 60,
  },
  effective_clerk_profile: {
    provider_id: null,
    model: "clerk-default",
    temperature: 0.2,
    max_tokens: 768,
    keep_alive_minutes: 30,
    context_size: 8192,
    run_on_cpu: false,
    timeout_seconds: 60,
  },
  effective_working_memory_turns: 12,
  effective_delegate_cognition_to_clerk: false,
  effective_max_scene_flags: 10,
  effective_agent_dispatch_mode: "sequential",
  effective_persona_disclosure_mode: "llm_intent",
  effective_min_working_memory_turns: 4,
  effective_lod_summary_chunks: 6,
  effective_lod_importance_bonus: 2,
  effective_zone2_budget_share_pct: 45,
  effective_recall_budget_prose_tokens: 450,
  effective_recall_budget_cognition_tokens: 450,
  user_working_memory_turns: null,
  user_delegate_cognition_to_clerk: null,
  active_prompt_preset_id: null,
  default_actor_profile: {
    provider_id: null,
    model: "actor-default",
    temperature: 0.75,
    max_tokens: 1024,
    keep_alive_minutes: 30,
    context_size: 12288,
    timeout_seconds: 60,
  },
  default_clerk_profile: {
    provider_id: null,
    model: "clerk-default",
    temperature: 0.2,
    max_tokens: 768,
    keep_alive_minutes: 30,
    context_size: 8192,
    run_on_cpu: false,
    timeout_seconds: 60,
  },
  default_working_memory_turns: 12,
  default_delegate_cognition_to_clerk: false,
  default_max_scene_flags: 10,
  default_agent_dispatch_mode: "sequential",
  default_persona_disclosure_mode: "llm_intent",
  default_min_working_memory_turns: 4,
  default_lod_summary_chunks: 6,
  default_lod_importance_bonus: 2,
  default_zone2_budget_share_pct: 45,
  default_recall_budget_prose_tokens: 450,
  default_recall_budget_cognition_tokens: 450,
};

const CUSTOM_THEME: ThemeRecord = {
  ...BUILTIN_SCIFI_FALLBACK,
  id: "thm_custom123",
  name: "Candlelit Tavern",
  is_builtin: false,
  config: {
    ...BUILTIN_SCIFI_FALLBACK.config,
    labels: {
      home_title: "Chronicle Hall",
      home_subtitle: "Gather your worlds and personas.",
      home_icon: "book_open",
    },
  },
};

const NO_UPLOAD_SETTINGS: AppSettings = {
  db_path: "test.db",
  actor_profile: LOCKED_MODEL_SETTINGS.default_actor_profile,
  clerk_profile: LOCKED_MODEL_SETTINGS.default_clerk_profile,
  embedding_profile: {
    mode: "local_hash",
    model: "hash",
    dimensions: 384,
  },
  memory_config: {
    working_memory_turns: 12,
    episodic_chunk_size: 4,
    rag_top_k: 4,
  },
  allow_offline_fallback: true,
  delegate_cognition_to_clerk: false,
  allow_image_uploads: false,
  allow_video_uploads: false,
  allow_user_model_overrides: false,
};

describe("Appearance Studio & UI Theme Surfaces", () => {
  it("renders unlocked Appearance tab on ProfileModal even when Preferences are locked", () => {
    const html = renderToStaticMarkup(
      <ProfileModal
        user={PLAYER_USER}
        singleUserMode={false}
        appSettings={NO_UPLOAD_SETTINGS}
        initialTab="appearance"
        initialModelSettings={LOCKED_MODEL_SETTINGS}
        onClose={vi.fn()}
        onUserUpdated={vi.fn()}
        onAccountReset={vi.fn()}
        onAccountDeleted={vi.fn()}
      />
    );
    expect(html).toContain("Preferences");
    expect(html).toContain("Locked");
    expect(html).toContain("Appearance");
    expect(html).toContain("Theme Library");
    expect(html).toContain("Duplicate &amp; Customize");
  });

  it("renders ThemeSchematicPreview in both Home and Campaign modes", () => {
    const homeHtml = renderToStaticMarkup(
      <ThemeSchematicPreview
        config={CUSTOM_THEME.config}
        view="home"
        onViewChange={vi.fn()}
        selectedTarget={{ kind: "labels" }}
        onSelectTarget={vi.fn()}
      />
    );
    expect(homeHtml).toContain("Chronicle Hall");
    expect(homeHtml).toContain("Gather your worlds and personas.");

    const campHtml = renderToStaticMarkup(
      <ThemeSchematicPreview
        config={CUSTOM_THEME.config}
        view="campaign"
        onViewChange={vi.fn()}
        selectedTarget={{ kind: "background", slot: "campaign_chat_bg" }}
        onSelectTarget={vi.fn()}
      />
    );
    expect(campHtml).toContain("Turn Bubble");
    expect(campHtml).toContain("Inspector");
  });

  it("renders ProfileAppearanceTab with immediate media wording when uploads disabled", () => {
    const html = renderToStaticMarkup(
      <ProvidersProvider probeSystem={false}>
        <ProfileAppearanceTab
          user={PLAYER_USER}
          appSettings={NO_UPLOAD_SETTINGS}
          setStatusMsg={vi.fn()}
          setErrorMsg={vi.fn()}
          onOpenImportModal={vi.fn()}
        />
      </ProvidersProvider>
    );
    expect(html).toContain("Import .zcc");
    expect(html).toContain("New Theme");
  });

  it("renders HomeScreen with theme backdrop layer and default Control Deck label", () => {
    const html = renderToStaticMarkup(
      <HomeScreen
        personas={[]}
        characters={[]}
        worlds={[]}
        campaigns={[]}
        activePersona={null}
        currentUser={PLAYER_USER}
        singleUserMode={false}
        notesCount={0}
        onSelectCampaign={vi.fn()}
        onInspectCharacter={vi.fn()}
        onInspectWorld={vi.fn()}
        onSetActivePersona={vi.fn()}
        onEditPersona={vi.fn()}
        onNewPersona={vi.fn()}
        onNewCharacter={vi.fn()}
        onNewWorld={vi.fn()}
        onNewCampaign={vi.fn()}
        onOpenNotes={vi.fn()}
        onOpenProfile={vi.fn()}
        onOpenAdmin={vi.fn()}
        onLogout={vi.fn()}
      />
    );
    expect(html).toContain("theme-pane-backdrop");
    expect(html).toContain("Control Deck");
  });

  it("renders ProfileAppearanceTab custom theme editor and HomeScreen custom hero labels via ThemeContext", () => {
    const customCtx = {
      themes: [BUILTIN_SCIFI_FALLBACK, CUSTOM_THEME],
      activeThemeId: CUSTOM_THEME.id,
      activeTheme: CUSTOM_THEME,
      previewingTheme: null,
      effectiveTheme: CUSTOM_THEME,
      loading: false,
      refreshThemes: vi.fn(),
      activateTheme: vi.fn(),
      setThemesAndActive: vi.fn(),
      setPreviewTheme: vi.fn(),
      invalidateThemeCache: vi.fn(),
    };
    const appearanceHtml = renderToStaticMarkup(
      <ThemeContext.Provider value={customCtx}>
        <ProvidersProvider probeSystem={false}>
          <ProfileAppearanceTab
            user={PLAYER_USER}
            appSettings={NO_UPLOAD_SETTINGS}
            setStatusMsg={vi.fn()}
            setErrorMsg={vi.fn()}
            onOpenImportModal={vi.fn()}
          />
        </ProvidersProvider>
      </ThemeContext.Provider>
    );
    expect(appearanceHtml).toContain("Candlelit Tavern");
    expect(appearanceHtml).toContain("Save &amp; Apply");
    expect(appearanceHtml).toContain("Live Preview");

    const customHomeHtml = renderToStaticMarkup(
      <ThemeContext.Provider value={customCtx}>
        <HomeScreen
          personas={[]}
          characters={[]}
          worlds={[]}
          campaigns={[]}
          activePersona={null}
          currentUser={PLAYER_USER}
          singleUserMode={false}
          notesCount={0}
          onSelectCampaign={vi.fn()}
          onInspectCharacter={vi.fn()}
          onInspectWorld={vi.fn()}
          onSetActivePersona={vi.fn()}
          onEditPersona={vi.fn()}
          onNewPersona={vi.fn()}
          onNewCharacter={vi.fn()}
          onNewWorld={vi.fn()}
          onNewCampaign={vi.fn()}
          onOpenNotes={vi.fn()}
          onOpenProfile={vi.fn()}
          onOpenAdmin={vi.fn()}
          onLogout={vi.fn()}
        />
      </ThemeContext.Provider>
    );
    expect(customHomeHtml).toContain("Chronicle Hall");
    expect(customHomeHtml).toContain("Gather your worlds and personas.");
    expect(customHomeHtml).toContain("lucide-book-open");
  });

  it("renders theme swatches and fallback notice in ImportPreviewModal", () => {
    const inspect: ImportInspectResponse = {
      is_native: true,
      format_type: "zcc",
      staged_token: "tok_123",
      characters: [],
      worlds: [],
      personas: [],
      themes: [
        {
          id: "thm_1",
          name: "Sakura Night",
          description: "Anime style",
          swatches: ["#10101e", "#18172b", "#22203a", "#818cf8", "#f472b6"],
          images_count: 1,
          images_bytes: 2048,
          will_strip_images_reason: "uploads_disabled",
        },
      ],
      conflicts: [],
    };
    const html = renderToStaticMarkup(
      <ImportPreviewModal
        initialInspectResult={inspect}
        onClose={vi.fn()}
        onImportSuccess={vi.fn()}
      />
    );
    expect(html).toContain("UI Themes (1)");
    expect(html).toContain("Sakura Night");
    expect(html).toContain("import-theme-swatches");
    expect(html).toContain("Image uploads are disabled on this server");
    expect(html).toContain("Activate this theme after import");
  });

  it("renders UI Themes selection in ExportBundleModal", () => {
    const html = renderToStaticMarkup(
      <ExportBundleModal
        characters={[]}
        worlds={[]}
        personas={[]}
        themes={[BUILTIN_SCIFI_FALLBACK, CUSTOM_THEME]}
        onClose={vi.fn()}
      />
    );
    expect(html).toContain("UI Themes (0/2)");
    expect(html).toContain("Candlelit Tavern");
  });

  it("renders schematic preview slot backgrounds as clipped <img> layers rather than inline CSS url()", () => {
    const imgConfig = {
      ...BUILTIN_SCIFI_FALLBACK.config,
      backgrounds: {
        ...BUILTIN_SCIFI_FALLBACK.config.backgrounds,
        home_bg: {
          ...BUILTIN_SCIFI_FALLBACK.config.backgrounds.home_bg,
          image_asset_id: "tbg_abc",
          image_url: "/api/media/assets/tbg_abc",
          blur_px: 4,
        },
        campaign_chat_bg: {
          ...BUILTIN_SCIFI_FALLBACK.config.backgrounds.campaign_chat_bg,
          image_asset_id: "tbg_xyz",
          image_url: "/api/media/assets/tbg_xyz",
        },
      },
    };
    const homeHtml = renderToStaticMarkup(
      <ThemeSchematicPreview
        config={imgConfig}
        view="home"
        onViewChange={vi.fn()}
        selectedTarget={null}
        onSelectTarget={vi.fn()}
      />
    );
    expect(homeHtml).toContain('class="theme-schematic-bg-img"');
    expect(homeHtml).toContain('src="/api/media/assets/tbg_abc"');
    expect(homeHtml).not.toContain("background-image:url(");

    const campHtml = renderToStaticMarkup(
      <ThemeSchematicPreview
        config={imgConfig}
        view="campaign"
        onViewChange={vi.fn()}
        selectedTarget={null}
        onSelectTarget={vi.fn()}
      />
    );
    expect(campHtml).toContain('src="/api/media/assets/tbg_xyz"');
    expect(campHtml).not.toContain("background-image:url(");
  });
});
