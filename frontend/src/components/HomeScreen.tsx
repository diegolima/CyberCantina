import React, { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowUpCircle,
  Cpu,
  Download,
  FileArchive,
  Flame,
  FolderKanban,
  Globe,
  LogOut,
  Plus,
  Sparkles,
  StickyNote,
  Upload,
  User,
  UserCheck,
  UserCog,
  Users,
  X,
} from "lucide-react";
import { LOW_TIER_WEBGPU_MODEL } from "../local/webgpuCapabilities";
import { clampWebGpuContext, getWebGpuModelSpec } from "../local/webgpuCatalog";
import { useOptionalLocalRelay } from "../providers/LocalRelayContext";
import { useTheme } from "../providers/ThemeContext";
import { useOverlayBackHandler } from "../hooks/useOverlayBackHandler";
import {
  CampaignRecord,
  CharacterRecord,
  PersonaRecord,
  PublicAdminMessage,
  UserProfile,
  WorldRecord,
} from "../types";
import { AdminMessageBannerList } from "./shared/AdminMessageBannerList";
import { ThemeHeroIconGlyph } from "./shared/ThemeHeroIconGlyph";
import { ThemePaneBackdrop } from "./shared/ThemePaneBackdrop";
import {
  EntityCategory,
  getCategoryPrimaryImages,
} from "../utils/entityImages";
import { HomeEntityPickerModal } from "./HomeEntityPickerModal";
import { ExportBundleModal } from "./ExportBundleModal";
import { ImportPreviewModal } from "./ImportPreviewModal";

export interface HomeScreenProps {
  personas: PersonaRecord[];
  characters: CharacterRecord[];
  worlds: WorldRecord[];
  campaigns: CampaignRecord[];
  activePersona: PersonaRecord | null;
  currentUser: UserProfile | null;
  singleUserMode: boolean;
  homeMessages?: PublicAdminMessage[];
  routeNotice?: string | null;
  onDismissRouteNotice?: () => void;
  notesCount?: number;
  onSelectCampaign: (campaign: CampaignRecord) => void;
  onInspectCharacter: (character: CharacterRecord) => void;
  onInspectWorld: (world: WorldRecord) => void;
  onEditPersona: (persona: PersonaRecord) => void;
  onNewCampaign: () => void;
  onNewCharacter: () => void;
  onNewWorld: () => void;
  onNewPersona: () => void;
  onSetActivePersona: (persona: PersonaRecord) => void;
  onOpenProfile: () => void;
  onOpenAdmin: () => void;
  onOpenProviders?: () => void;
  onOpenGuidedSetup?: () => void;
  onOpenNotes: () => void;
  effectiveActorModel?: {
    providerId?: string | null;
    model?: string;
    contextSize?: number | null;
  } | null;
  allowUserProviders?: boolean;
  onLogout: () => void;
  onDeleteCampaign?: (campaign: CampaignRecord) => void;
  onExportCampaign?: (campaign: CampaignRecord) => void;
  onDeleteCharacter?: (character: CharacterRecord) => void;
  onDeleteWorld?: (world: WorldRecord) => void;
  onUpdateCharacter?: (character: CharacterRecord) => void;
  onUpdateWorld?: (world: WorldRecord) => void;
  onDeletePersona?: (persona: PersonaRecord) => void;
  onRefreshData?: () => void;
  canInstallApp?: boolean;
  onInstallApp?: () => void;
  onOpenCharacterWizardWithDraft?: (
    draft: any,
    autoWorld?: any,
    preassignedId?: string,
    mediaWarning?: string | null
  ) => void;
}

interface HomeCardProps {
  category: EntityCategory;
  title: string;
  singular: string;
  count: number;
  countLabel: string;
  watermarkIcon: React.ReactNode;
  accentColor: string;
  images: string[];
  imagePosition?: "top" | "center";
  updateCount?: number;
  onCardClick: () => void;
  onNewClick: () => void;
}

const HomeCard: React.FC<HomeCardProps> = ({
  title,
  singular,
  count,
  countLabel,
  watermarkIcon,
  accentColor,
  images,
  imagePosition = "center",
  updateCount = 0,
  onCardClick,
  onNewClick,
}) => {
  const [activeIdx, setActiveIdx] = useState(0);
  const [failedUrls, setFailedUrls] = useState<Record<string, boolean>>({});
  const visibleImages = useMemo(
    () => images.filter((u) => !failedUrls[u]),
    [images, failedUrls]
  );

  // Rotate images every 12 seconds when more than 1 image is present
  useEffect(() => {
    if (visibleImages.length <= 1) return;
    const interval = setInterval(() => {
      if (document.hidden) return;
      setActiveIdx((prev) => (prev + 1) % visibleImages.length);
    }, 12000);
    return () => clearInterval(interval);
  }, [visibleImages.length]);

  useEffect(() => {
    if (activeIdx >= visibleImages.length && visibleImages.length > 0) {
      setActiveIdx(0);
    }
  }, [activeIdx, visibleImages.length]);

  return (
    <div
      className="home-card"
      style={
        {
          "--card-accent-color": accentColor,
        } as React.CSSProperties
      }
    >
      {/* Background Carousel Images */}
      <div className="home-card-bg-container">
        {visibleImages.map((imgUrl, idx) => (
          <img
            key={imgUrl}
            src={imgUrl}
            alt=""
            loading="lazy"
            onError={() =>
              setFailedUrls((prev) => ({ ...prev, [imgUrl]: true }))
            }
            className={`home-card-bg-image align-${imagePosition} ${
              visibleImages.length === 1 || idx === activeIdx ? "active" : ""
            }`}
          />
        ))}
      </div>

      {/* Dark gradient scrim overlay */}
      <div className="home-card-scrim" />

      {/* Large Centered Watermark Icon - Fallback ONLY when no images are available */}
      {visibleImages.length === 0 && (
        <div className="home-card-watermark">{watermarkIcon}</div>
      )}

      {/* Upper Main Clickable Zone (Opens Selector Modal) */}
      <button
        type="button"
        className="home-card-main-zone"
        onClick={onCardClick}
        title={`Browse & select ${title.toLowerCase()}`}
      >
        {updateCount > 0 && (
          <span
            className="home-card-update-badge"
            title={`${updateCount} ${title.toLowerCase()} seed update available`}
          >
            <ArrowUpCircle size={12} />
            <span>
              {updateCount === 1
                ? "Update available"
                : `${updateCount} updates`}
            </span>
          </span>
        )}
        {/* Subtle Carousel Progress Dots in Top Right */}
        {visibleImages.length > 1 && (
          <div
            className="home-card-carousel-dots"
            title={`Cycling ${visibleImages.length} images (12s)`}
          >
            {visibleImages.map((_, dotIdx) => (
              <span
                key={dotIdx}
                className={`home-carousel-dot ${
                  dotIdx === activeIdx ? "active" : ""
                }`}
              />
            ))}
          </div>
        )}

        {/* Centralized Title and Glanceable Count */}
        <div className="home-card-center-block">
          <div className="home-card-title">{title}</div>
          <div className="home-card-count">
            {count} {countLabel}
          </div>
        </div>
      </button>

      {/* Full-width Bottom "+ New" Shelf */}
      <button
        type="button"
        className="home-card-new-shelf"
        onClick={onNewClick}
        title={`Create new ${singular}`}
      >
        <Plus size={14} className="home-card-new-shelf-icon" />
        <span>New {singular}</span>
      </button>
    </div>
  );
};

export const HomeScreen: React.FC<HomeScreenProps> = ({
  personas,
  characters,
  worlds,
  campaigns,
  activePersona,
  currentUser,
  singleUserMode,
  homeMessages = [],
  routeNotice = null,
  onDismissRouteNotice,
  notesCount,
  onSelectCampaign,
  onInspectCharacter,
  onInspectWorld,
  onEditPersona,
  onNewCampaign,
  onNewCharacter,
  onNewWorld,
  onNewPersona,
  onSetActivePersona,
  onOpenProfile,
  onOpenAdmin,
  onOpenProviders,
  onOpenGuidedSetup,
  onOpenNotes,
  effectiveActorModel,
  allowUserProviders = false,
  onLogout,
  onDeleteCampaign,
  onExportCampaign,
  onDeleteCharacter,
  onDeleteWorld,
  onUpdateCharacter,
  onUpdateWorld,
  onDeletePersona,
  onRefreshData,
  canInstallApp = false,
  onInstallApp,
  onOpenCharacterWizardWithDraft,
}) => {
  const relay = useOptionalLocalRelay();
  const { themes, effectiveTheme, refreshThemes } = useTheme();
  const heroLabels = effectiveTheme.config.labels;
  const [activePickerCategory, setActivePickerCategory] = useState<EntityCategory | null>(null);
  const [showExportModal, setShowExportModal] = useState(false);
  const [showImportModal, setShowImportModal] = useState(false);
  const [droppedFile, setDroppedFile] = useState<File | null>(null);
  const [isDraggingOver, setIsDraggingOver] = useState(false);
  const [preloadingWebGpu, setPreloadingWebGpu] = useState(false);
  const [switchingWebGpu, setSwitchingWebGpu] = useState(false);
  const [preloadError, setPreloadError] = useState<string | null>(null);

  useOverlayBackHandler({
    id: "home-entity-picker",
    isOpen: activePickerCategory !== null,
    onClose: () => setActivePickerCategory(null),
  });

  useOverlayBackHandler({
    id: "export-bundle-modal",
    isOpen: showExportModal,
    onClose: () => setShowExportModal(false),
  });

  useOverlayBackHandler({
    id: "import-preview-modal",
    isOpen: showImportModal,
    onClose: () => {
      setShowImportModal(false);
      setDroppedFile(null);
    },
  });

  const dismissKey = currentUser
    ? `cantina_webgpu_notice_dismissed_v1:${currentUser.id}`
    : "cantina_webgpu_notice_dismissed_v1";
  const [noticeDismissed, setNoticeDismissed] = useState<boolean>(() => {
    try {
      return localStorage.getItem(dismissKey) === "1";
    } catch {
      return false;
    }
  });

  useEffect(() => {
    try {
      setNoticeDismissed(localStorage.getItem(dismissKey) === "1");
    } catch {
      setNoticeDismissed(false);
    }
  }, [dismissKey]);

  const activeActorProvider = useMemo(
    () =>
      effectiveActorModel?.providerId
        ? relay?.allProviders.find((p) => p.id === effectiveActorModel.providerId)
        : undefined,
    [effectiveActorModel?.providerId, relay?.allProviders]
  );

  const showWebGpuNotice =
    activeActorProvider?.type === "webgpu" &&
    (!noticeDismissed || Boolean(relay?.webgpuAutoDowngradedFrom));
  const canConfigureProviders =
    currentUser?.role === "admin" || allowUserProviders;

  const activeWebGpuSpec =
    activeActorProvider?.type === "webgpu"
      ? getWebGpuModelSpec(effectiveActorModel?.model)
      : undefined;
  const activeWebGpuSizeGb = activeWebGpuSpec
    ? (activeWebGpuSpec.size_mb / 1024).toFixed(1)
    : "2.5";
  const activeWebGpuCtxLabel = activeWebGpuSpec
    ? `${Math.round(
        clampWebGpuContext(
          effectiveActorModel?.contextSize,
          effectiveActorModel?.model
        ).effectiveContext / 1024
      )}k`
    : "4k";

  const webgpuCaps = relay?.webgpuCapabilities;
  const isWebGpuUnsupported =
    relay?.webgpuSupported === false || webgpuCaps?.tier === "unsupported";
  const upgradeSpec = webgpuCaps?.recommendedUpgradeModel
    ? getWebGpuModelSpec(webgpuCaps.recommendedUpgradeModel)
    : undefined;
  const canOfferUpgrade = Boolean(
    !isWebGpuUnsupported &&
      webgpuCaps?.supported &&
      upgradeSpec &&
      relay?.canEditWebGpuModel &&
      activeWebGpuSpec &&
      activeWebGpuSpec.size_mb <= 2600
  );
  const lowSpec = getWebGpuModelSpec(LOW_TIER_WEBGPU_MODEL);
  const canOfferLowDowngrade = Boolean(
    !isWebGpuUnsupported &&
      webgpuCaps?.supported &&
      webgpuCaps.tier === "low" &&
      relay?.canEditWebGpuModel &&
      activeWebGpuSpec &&
      activeWebGpuSpec.size_mb > 2000
  );

  const dismissWebGpuNotice = () => {
    setNoticeDismissed(true);
    relay?.dismissAutoDowngradeNotice();
    try {
      localStorage.setItem(dismissKey, "1");
    } catch {
      // ignore storage errors
    }
  };

  // Extract primary images (at most 1 per entity) for each category
  const personaImages = useMemo(() => getCategoryPrimaryImages("personas", personas), [personas]);
  const characterImages = useMemo(() => getCategoryPrimaryImages("characters", characters), [characters]);
  const worldImages = useMemo(() => getCategoryPrimaryImages("worlds", worlds), [worlds]);
  const campaignImages = useMemo(() => getCategoryPrimaryImages("campaigns", campaigns), [campaigns]);
  const worldUpdateCount = useMemo(
    () =>
      worlds.filter(
        (w) => Boolean(w.seed_update?.update_available && !w.seed_update.is_dismissed)
      ).length,
    [worlds]
  );
  const characterUpdateCount = useMemo(
    () =>
      characters.filter(
        (c) => Boolean(c.seed_update?.update_available && !c.seed_update.is_dismissed)
      ).length,
    [characters]
  );

  const handleOpenPicker = (category: EntityCategory) => {
    setActivePickerCategory(category);
  };

  const handlePickerNewClick = (category: EntityCategory) => {
    switch (category) {
      case "personas":
        onNewPersona();
        break;
      case "characters":
        onNewCharacter();
        break;
      case "worlds":
        onNewWorld();
        break;
      case "campaigns":
        onNewCampaign();
        break;
    }
  };

  return (
    <main
      className="home-screen"
      onDragOver={(e) => {
        e.preventDefault();
        setIsDraggingOver(true);
      }}
      onDragLeave={(e) => {
        e.preventDefault();
        setIsDraggingOver(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setIsDraggingOver(false);
        const f = e.dataTransfer.files?.[0];
        if (f) {
          setDroppedFile(f);
          setShowImportModal(true);
        }
      }}
    >
      <ThemePaneBackdrop slot="home_bg" />
      {/* Top Hub Navigation Bar */}
      <header className="home-navbar">
        <div className="home-nav-brand" aria-label="CyberCantina">
          <Flame size={20} color="var(--accent-amber)" style={{ flexShrink: 0 }} />
          <span className="home-nav-brand-text">CYBERCANTINA</span>
        </div>

        <div className="home-nav-actions">
          {canInstallApp && onInstallApp && (
            <button
              type="button"
              className="home-nav-btn"
              onClick={onInstallApp}
              title="Install CyberCantina as a standalone app"
              aria-label="Install App"
            >
              <Download size={14} color="var(--accent-cyan)" />
              <span className="home-nav-btn-label">Install App</span>
            </button>
          )}

          {/* Notes button */}
          <button
            type="button"
            className="home-nav-btn"
            onClick={onOpenNotes}
            title="Open Notes Manager"
            aria-label={
              notesCount !== undefined && notesCount > 0
                ? `Open Notes Manager (${notesCount})`
                : "Open Notes Manager"
            }
          >
            <StickyNote size={14} color="var(--accent-amber)" />
            <span className="home-nav-btn-label">Notes</span>
            {notesCount !== undefined && notesCount > 0 && (
              <span className="home-nav-badge">{notesCount}</span>
            )}
          </button>

          {/* Admin area button (role-gated) */}
          {currentUser?.role === "admin" && (
            <button
              type="button"
              className="home-nav-btn"
              onClick={onOpenAdmin}
              title="Open Admin Area"
              aria-label="Open Admin Area"
            >
              <UserCog size={14} color="var(--accent-amber)" />
              <span className="home-nav-btn-label">Admin Area</span>
            </button>
          )}

          {/* User profile widget */}
          {currentUser && (
            <button
              type="button"
              className="home-nav-profile-chip"
              onClick={onOpenProfile}
              title="Open Profile, Password & Passkeys"
            >
              <User size={14} color="var(--accent-cyan)" style={{ flexShrink: 0 }} />
              <div className="home-nav-profile-meta">
                <span className="home-nav-profile-name">
                  {currentUser.display_name || currentUser.username}
                </span>
                <span
                  className={`ui-pill ui-pill--xs ui-pill--upper role-${currentUser.role} home-nav-profile-role`}
                >
                  {currentUser.role}
                </span>
              </div>
            </button>
          )}

          {/* Sign Out Button (if not singleUserMode) */}
          {currentUser && !singleUserMode && (
            <button
              type="button"
              className="home-nav-btn home-nav-btn--icon"
              onClick={onLogout}
              title="Sign out"
              aria-label="Sign out"
            >
              <LogOut size={13} />
            </button>
          )}
        </div>
      </header>

      <div className="home-body">
        <div className="home-container">
          {/* Hero Header */}
          <div className="home-header">
            <div className="home-title">
              <ThemeHeroIconGlyph icon={heroLabels.home_icon} size={32} />
              <span>{heroLabels.home_title}</span>
            </div>
            <div className="home-subtitle">
              {heroLabels.home_subtitle}
            </div>
          </div>

          {!singleUserMode && homeMessages.length > 0 && (
            <AdminMessageBannerList
              messages={homeMessages}
              surface="home"
              userId={currentUser?.id}
              className="home-admin-msg-stack"
            />
          )}

          {routeNotice && (
            <div className="home-route-notice" role="status">
              <div className="home-route-notice-main">
                <AlertTriangle size={16} color="var(--status-warning)" />
                <span>{routeNotice}</span>
              </div>
              {onDismissRouteNotice && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={onDismissRouteNotice}
                  aria-label="Dismiss notice"
                >
                  <X size={14} />
                </button>
              )}
            </div>
          )}

          {showWebGpuNotice && (
            <div
              className={`home-webgpu-notice ${
                isWebGpuUnsupported ? "is-unsupported" : ""
              }`}
              role="status"
            >
              <div className="home-webgpu-notice-icon">
                {isWebGpuUnsupported ? (
                  <AlertTriangle size={18} color="var(--accent-amber)" />
                ) : (
                  <Cpu size={18} color="var(--accent-violet)" />
                )}
              </div>
              <div className="home-webgpu-notice-body">
                <div className="home-webgpu-notice-title">
                  {isWebGpuUnsupported
                    ? "WebGPU is unavailable on this browser or GPU"
                    : "WebGPU is pre-configured out of the box"}
                </div>
                <div className="home-webgpu-notice-text">
                  {isWebGpuUnsupported ? (
                    <>
                      {webgpuCaps?.reason ||
                        relay?.webgpuError ||
                        "This browser cannot run WebGPU models."}{" "}
                      Add an <strong>Ollama (Browser Relay)</strong> or{" "}
                      <strong>OpenRouter</strong> provider to start generating turns.
                    </>
                  ) : (
                    <>
                      Ready to play with{" "}
                      <code>
                        {activeWebGpuSpec?.label ||
                          effectiveActorModel?.model ||
                          "Qwen2.5-3B-Instruct"}
                      </code>{" "}
                      running locally on your browser GPU (first turn downloads ~
                      {activeWebGpuSizeGb} GB into browser cache,{" "}
                      {activeWebGpuCtxLabel} context cap). For optimal speed, larger
                      models, and 12k+ context, we recommend adding a{" "}
                      <strong>Local Ollama</strong> or <strong>OpenRouter</strong>{" "}
                      provider.
                    </>
                  )}
                </div>
                {relay?.webgpuAutoDowngradedFrom &&
                  !isWebGpuUnsupported &&
                  effectiveActorModel?.model === LOW_TIER_WEBGPU_MODEL && (
                  <div className="home-webgpu-notice-subnote">
                    Automatically switched from{" "}
                    <code>{relay.webgpuAutoDowngradedFrom}</code> to{" "}
                    <strong>{lowSpec?.label ?? "SmolLM2 1.7B"}</strong> (~1.8 GB)
                    because this device appears memory-constrained. You can switch
                    models anytime in Profile &gt; Models.
                  </div>
                )}
                {!isWebGpuUnsupported && canOfferLowDowngrade && lowSpec && (
                  <div className="home-webgpu-notice-subnote">
                    {webgpuCaps?.tierReason ||
                      "This device appears memory-constrained; switching to SmolLM2 1.7B reduces OOM risk."}
                  </div>
                )}
                {preloadError && (
                  <div className="home-webgpu-notice-error">{preloadError}</div>
                )}
                <div className="home-webgpu-notice-actions">
                  {canConfigureProviders && onOpenGuidedSetup && (
                    <button
                      type="button"
                      className="btn btn-purple btn-sm"
                      onClick={onOpenGuidedSetup}
                    >
                      <Sparkles size={13} />
                      Guided Setup
                    </button>
                  )}
                  {canConfigureProviders && onOpenProviders && (
                    <button
                      type="button"
                      className="btn btn-amber btn-sm"
                      onClick={onOpenProviders}
                    >
                      {currentUser?.role === "admin"
                        ? "Configure Providers (Admin)"
                        : "Add Optimal Provider"}
                    </button>
                  )}
                  {canOfferUpgrade && upgradeSpec && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={switchingWebGpu || preloadingWebGpu || !!relay?.webgpuProgress}
                      onClick={async () => {
                        setSwitchingWebGpu(true);
                        setPreloadError(null);
                        try {
                          await relay?.switchWebGpuModel(upgradeSpec.name, {
                            targetContextSize:
                              webgpuCaps?.recommendedUpgradeContext ??
                              upgradeSpec.maxContextTokens,
                          });
                        } catch (err: any) {
                          setPreloadError(
                            err?.message || "Failed to switch WebGPU model."
                          );
                        } finally {
                          setSwitchingWebGpu(false);
                        }
                      }}
                    >
                      <Sparkles size={13} />
                      Try {upgradeSpec.label} (~
                      {(upgradeSpec.size_mb / 1024).toFixed(1)} GB,{" "}
                      {Math.round(
                        (webgpuCaps?.recommendedUpgradeContext ??
                          upgradeSpec.maxContextTokens) / 1024
                      )}
                      k ctx)
                    </button>
                  )}
                  {canOfferLowDowngrade && lowSpec && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={switchingWebGpu || preloadingWebGpu || !!relay?.webgpuProgress}
                      onClick={async () => {
                        setSwitchingWebGpu(true);
                        setPreloadError(null);
                        try {
                          await relay?.switchWebGpuModel(lowSpec.name, {
                            targetContextSize: lowSpec.maxContextTokens,
                          });
                        } catch (err: any) {
                          setPreloadError(
                            err?.message || "Failed to switch WebGPU model."
                          );
                        } finally {
                          setSwitchingWebGpu(false);
                        }
                      }}
                    >
                      Switch to {lowSpec.label} (~
                      {(lowSpec.size_mb / 1024).toFixed(1)} GB)
                    </button>
                  )}
                  {!isWebGpuUnsupported &&
                    effectiveActorModel?.model &&
                    relay?.webgpuLoadedModel !== effectiveActorModel.model && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={preloadingWebGpu || switchingWebGpu || !!relay?.webgpuProgress}
                        onClick={async () => {
                          setPreloadingWebGpu(true);
                          setPreloadError(null);
                          try {
                            await relay?.preloadWebGpu(
                              effectiveActorModel.model!,
                              effectiveActorModel.contextSize
                            );
                          } catch (err: any) {
                            setPreloadError(
                              err?.message || "Failed to preload WebGPU model."
                            );
                          } finally {
                            setPreloadingWebGpu(false);
                          }
                        }}
                      >
                        {preloadingWebGpu || relay?.webgpuProgress
                          ? `Loading (${Math.round(
                              (relay?.webgpuProgress?.progress ?? 0) * 100
                            )}%)…`
                          : "Preload Browser Model"}
                      </button>
                    )}
                </div>
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                style={{ padding: 4, alignSelf: "flex-start" }}
                onClick={dismissWebGpuNotice}
                aria-label="Dismiss WebGPU notice"
                title="Dismiss"
              >
                <X size={14} />
              </button>
            </div>
          )}

          {/* Centralized Cards Deck Area */}
          <div className="home-deck-area">
            <div className="home-grid">
              {/* 1. Worlds */}
              <HomeCard
                category="worlds"
                title="Worlds"
                singular="World"
                count={worlds.length}
                countLabel={worlds.length === 1 ? "world" : "worlds"}
                watermarkIcon={<Globe size={140} />}
                accentColor="var(--accent-cyan)"
                images={worldImages}
                imagePosition="center"
                updateCount={worldUpdateCount}
                onCardClick={() => handleOpenPicker("worlds")}
                onNewClick={onNewWorld}
              />

              {/* 2. Characters */}
              <HomeCard
                category="characters"
                title="Characters"
                singular="Character"
                count={characters.length}
                countLabel={characters.length === 1 ? "character" : "characters"}
                watermarkIcon={<Users size={140} />}
                accentColor="var(--accent-amber)"
                images={characterImages}
                imagePosition="top"
                updateCount={characterUpdateCount}
                onCardClick={() => handleOpenPicker("characters")}
                onNewClick={onNewCharacter}
              />

              {/* 3. Personas */}
              <HomeCard
                category="personas"
                title="Personas"
                singular="Persona"
                count={personas.length}
                countLabel={personas.length === 1 ? "persona" : "personas"}
                watermarkIcon={<UserCheck size={140} />}
                accentColor="var(--accent-emerald)"
                images={personaImages}
                imagePosition="top"
                onCardClick={() => handleOpenPicker("personas")}
                onNewClick={onNewPersona}
              />

              {/* 4. Campaigns */}
              <HomeCard
                category="campaigns"
                title="Campaigns"
                singular="Campaign"
                count={campaigns.length}
                countLabel={campaigns.length === 1 ? "campaign" : "campaigns"}
                watermarkIcon={<FolderKanban size={140} />}
                accentColor="var(--accent-violet)"
                images={campaignImages}
                imagePosition="center"
                onCardClick={() => handleOpenPicker("campaigns")}
                onNewClick={onNewCampaign}
              />
            </div>

            {/* Import & Export Action Row */}
            <div className="home-actions-row">
              <button
                type="button"
                className="btn home-action-btn"
                onClick={() => {
                  setDroppedFile(null);
                  setShowImportModal(true);
                }}
                title="Import CyberCantina packages (.zcc) or SillyTavern character cards"
              >
                <Download size={15} color="var(--accent-emerald)" />
                <span>Import</span>
              </button>

              <button
                type="button"
                className="btn home-action-btn"
                onClick={() => setShowExportModal(true)}
                title="Export bundle of characters, worlds, and personas as .zcc"
              >
                <Upload size={15} color="var(--accent-cyan)" />
                <span>Export</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Drag & Drop Full Window Overlay */}
      {isDraggingOver && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(10, 15, 29, 0.88)",
            backdropFilter: "blur(4px)",
            border: "3px dashed var(--accent-cyan)",
            zIndex: 9999,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 16,
            pointerEvents: "none",
          }}
        >
          <FileArchive size={64} color="var(--accent-cyan)" />
          <div style={{ fontSize: "1.25rem", fontWeight: 700, color: "var(--text-primary)" }}>
            Drop package (.zcc / .zip) or character card (.png / .json) to import
          </div>
        </div>
      )}

      {/* Export Bundle Modal */}
      {showExportModal && (
        <ExportBundleModal
          characters={characters}
          worlds={worlds}
          personas={personas}
          themes={themes}
          onClose={() => setShowExportModal(false)}
        />
      )}

      {/* Import Preview Modal */}
      {showImportModal && (
        <ImportPreviewModal
          initialFile={droppedFile}
          onClose={() => {
            setShowImportModal(false);
            setDroppedFile(null);
          }}
          onImportSuccess={() => {
            void refreshThemes();
            onRefreshData?.();
          }}
          onOpenCharacterWizardWithDraft={onOpenCharacterWizardWithDraft}
        />
      )}

      {/* Entity Picker Selection Modal */}
      {activePickerCategory && (
        <HomeEntityPickerModal
          category={activePickerCategory}
          personas={personas}
          characters={characters}
          worlds={worlds}
          campaigns={campaigns}
          activePersonaId={activePersona?.id}
          onClose={() => setActivePickerCategory(null)}
          onSelectCampaign={(c) => {
            setActivePickerCategory(null);
            onSelectCampaign(c);
          }}
          onSelectCharacter={(c) => {
            setActivePickerCategory(null);
            onInspectCharacter(c);
          }}
          onSelectWorld={(w) => {
            setActivePickerCategory(null);
            onInspectWorld(w);
          }}
          onSelectPersona={(p) => {
            setActivePickerCategory(null);
            onSetActivePersona(p);
            onEditPersona(p);
          }}
          onNewClick={(cat) => {
            setActivePickerCategory(null);
            handlePickerNewClick(cat);
          }}
          onExportCampaign={onExportCampaign}
          onDeleteCampaign={onDeleteCampaign}
          onDeleteCharacter={onDeleteCharacter}
          onDeleteWorld={onDeleteWorld}
          onUpdateCharacter={onUpdateCharacter}
          onUpdateWorld={onUpdateWorld}
          onDeletePersona={onDeletePersona}
        />
      )}
    </main>
  );
};
