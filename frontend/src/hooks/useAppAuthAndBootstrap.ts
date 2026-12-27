import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  setOnUnauthorizedHandler,
  setStoredSessionToken,
} from "../api";
import type {
  AdminInitialTab,
  AppRoute,
  AppSettings,
  AuthSessionResponse,
  CampaignRecord,
  CampaignStateBundle,
  CharacterRecord,
  PersonaRecord,
  ProfileInitialSubTab,
  ProfileModelSettingsResponse,
  PublicAdminMessage,
  UserNote,
  UserProfile,
  WorldRecord,
} from "../types";
import type { useNavigationHistory } from "../providers/NavigationHistoryContext";
import {
  computeEffectiveActorModel,
  DEFAULT_PERSONA_STORAGE_KEY,
  resolveLiveAssetFallback,
} from "../utils/appShellHelpers";
import type { ProfileInitialTab } from "../utils/profilePreferences";
import {
  formatServerUnreachableDetail,
  isServerUnreachableError,
} from "../utils/serverReachability";
import {
  applyThemeToDocument,
  BUILTIN_SCIFI_FALLBACK,
  clearCachedTheme,
} from "../utils/themeRuntime";
import {
  buildWebGpuSystemSettingsSwitchPayload,
  buildWebGpuUserProfileSwitchPayload,
  computeWebGpuEditPermissions,
} from "../utils/webgpuProfileSwitch";

export interface UseAppAuthAndBootstrapParams {
  bundle: CampaignStateBundle | null;
  setBundle: React.Dispatch<React.SetStateAction<CampaignStateBundle | null>>;
  setCampaignWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  setCampaignCharacter: React.Dispatch<
    React.SetStateAction<CharacterRecord | null>
  >;
  campaignLoadSeqRef: React.MutableRefObject<number>;
  resetCampaignUiState: () => void;
  nav: ReturnType<typeof useNavigationHistory>;
  worlds: WorldRecord[];
  characters: CharacterRecord[];
  setCampaigns: React.Dispatch<React.SetStateAction<CampaignRecord[]>>;
  setWorlds: React.Dispatch<React.SetStateAction<WorldRecord[]>>;
  setCharacters: React.Dispatch<React.SetStateAction<CharacterRecord[]>>;
  setPersonas: React.Dispatch<React.SetStateAction<PersonaRecord[]>>;
  setActiveWorld: React.Dispatch<React.SetStateAction<WorldRecord | null>>;
  setActiveCharacter: React.Dispatch<
    React.SetStateAction<CharacterRecord | null>
  >;
  setActivePersona: React.Dispatch<React.SetStateAction<PersonaRecord | null>>;
  setNotes: React.Dispatch<React.SetStateAction<UserNote[]>>;
}

export function useAppAuthAndBootstrap({
  bundle,
  setBundle,
  setCampaignWorld,
  setCampaignCharacter,
  campaignLoadSeqRef,
  resetCampaignUiState,
  nav,
  worlds,
  characters,
  setCampaigns,
  setWorlds,
  setCharacters,
  setPersonas,
  setActiveWorld,
  setActiveCharacter,
  setActivePersona,
  setNotes,
}: UseAppAuthAndBootstrapParams) {
  const [authChecking, setAuthChecking] = useState(true);
  const [serverUnreachable, setServerUnreachable] = useState<string | null>(
    null
  );
  const [retryingConnection, setRetryingConnection] = useState(false);
  const [workspaceLoaded, setWorkspaceLoaded] = useState(false);
  const [routeNotice, setRouteNotice] = useState<string | null>(null);
  const [setupRequired, setSetupRequired] = useState(false);
  const [singleUserMode, setSingleUserMode] = useState(false);
  const [allowSelfRegistration, setAllowSelfRegistration] = useState(true);
  const [inactiveUserPurgeDays, setInactiveUserPurgeDays] = useState<
    number | null
  >(null);
  const [loginMessages, setLoginMessages] = useState<PublicAdminMessage[]>([]);
  const [homeMessages, setHomeMessages] = useState<PublicAdminMessage[]>([]);
  const [currentUser, setCurrentUser] = useState<UserProfile | null>(null);

  const [showProfileModal, setShowProfileModal] = useState(false);
  const [showAdminModal, setShowAdminModal] = useState(false);
  const [profileInitialTab, setProfileInitialTab] =
    useState<ProfileInitialTab>("preferences");
  const [profileInitialSubTab, setProfileInitialSubTab] = useState<
    ProfileInitialSubTab | undefined
  >(undefined);
  const [adminInitialTab, setAdminInitialTab] =
    useState<AdminInitialTab>("users");
  const [profileInitialOpenWizard, setProfileInitialOpenWizard] =
    useState(false);
  const [adminInitialOpenWizard, setAdminInitialOpenWizard] = useState(false);
  const [profileModels, setProfileModels] =
    useState<ProfileModelSettingsResponse | null>(null);
  const [appSettings, setAppSettings] = useState<AppSettings | null>(null);
  const inFlightCampaignIdRef = useRef<string | null>(null);
  const currentUserIdRef = useRef<string | null>(null);
  currentUserIdRef.current = currentUser?.id ?? null;

  const clearWorkspaceState = useCallback(() => {
    clearCachedTheme(currentUserIdRef.current ?? undefined);
    applyThemeToDocument(BUILTIN_SCIFI_FALLBACK);
    inFlightCampaignIdRef.current = null;
    setBundle(null);
    setCampaignWorld(null);
    setCampaignCharacter(null);
    setCampaigns([]);
    setWorlds([]);
    setCharacters([]);
    setPersonas([]);
    setActiveWorld(null);
    setActiveCharacter(null);
    setActivePersona(null);
    setNotes([]);
    setProfileModels(null);
    setAppSettings(null);
    setHomeMessages([]);
    setRouteNotice(null);
  }, [
    setActiveCharacter,
    setActivePersona,
    setActiveWorld,
    setBundle,
    setCampaignCharacter,
    setCampaignWorld,
    setCampaigns,
    setCharacters,
    setNotes,
    setPersonas,
    setWorlds,
  ]);

  const handleOpenModelSettings = () => {
    if (currentUser?.role === "admin") {
      setAdminInitialTab("models");
      setShowAdminModal(true);
    } else {
      setProfileInitialTab("models");
      setShowProfileModal(true);
    }
  };

  const loadCampaignBundle = useCallback(
    async (
      campaignId: string,
      catalogWorlds?: WorldRecord[],
      catalogCharacters?: CharacterRecord[]
    ) => {
      const seq = ++campaignLoadSeqRef.current;
      inFlightCampaignIdRef.current = campaignId;
      try {
        resetCampaignUiState();
        const stateBundle = await api.getCampaignState(campaignId);
        if (seq !== campaignLoadSeqRef.current) return;
        const [w, c] = await Promise.all([
          api.getWorld(stateBundle.campaign.world_id),
          stateBundle.campaign.character_id
            ? api.getCharacter(stateBundle.campaign.character_id)
            : Promise.resolve(null),
        ]);
        if (seq !== campaignLoadSeqRef.current) return;
        setBundle(stateBundle);
        setCampaignWorld(w);
        setCampaignCharacter(c);
        const liveWorlds = (catalogWorlds ?? worlds).filter(
          (item) => !item.pending_deletion
        );
        const liveChars = (catalogCharacters ?? characters).filter(
          (item) => !item.pending_deletion
        );
        setActiveWorld(resolveLiveAssetFallback(w, liveWorlds));
        setActiveCharacter(c ? resolveLiveAssetFallback(c, liveChars) : null);
      } finally {
        if (seq === campaignLoadSeqRef.current) {
          inFlightCampaignIdRef.current = null;
        }
      }
    },
    [
      campaignLoadSeqRef,
      characters,
      resetCampaignUiState,
      setActiveCharacter,
      setActiveWorld,
      setBundle,
      setCampaignCharacter,
      setCampaignWorld,
      worlds,
    ]
  );

  const openCampaignById = useCallback(
    async (
      campaignId: string,
      catalogWorlds?: WorldRecord[],
      catalogCharacters?: CharacterRecord[]
    ) => {
      try {
        await loadCampaignBundle(campaignId, catalogWorlds, catalogCharacters);
        setRouteNotice(null);
      } catch {
        setBundle(null);
        setCampaignWorld(null);
        setCampaignCharacter(null);
        setRouteNotice(
          "That campaign could not be found or is no longer available."
        );
        nav.replaceRoute({ kind: "home" });
      }
    },
    [loadCampaignBundle, nav, setBundle, setCampaignCharacter, setCampaignWorld]
  );

  const launchCreatedCampaign = useCallback(
    (
      newBundle: CampaignStateBundle,
      targetWorld: WorldRecord,
      targetChar: CharacterRecord,
      targetPersona?: PersonaRecord | null
    ) => {
      campaignLoadSeqRef.current += 1;
      resetCampaignUiState();
      setBundle(newBundle);
      setCampaignWorld(targetWorld);
      setCampaignCharacter(targetChar);
      setActiveWorld(targetWorld);
      setActiveCharacter(targetChar);
      if (targetPersona) {
        setActivePersona(targetPersona);
      }
      setRouteNotice(null);
      nav.navigateTo({
        kind: "campaign",
        campaignId: newBundle.campaign.id,
      });
    },
    [
      campaignLoadSeqRef,
      nav,
      resetCampaignUiState,
      setActiveCharacter,
      setActivePersona,
      setActiveWorld,
      setBundle,
      setCampaignCharacter,
      setCampaignWorld,
    ]
  );

  const handleCloseCampaign = () => {
    campaignLoadSeqRef.current += 1;
    resetCampaignUiState();
    setBundle(null);
    setCampaignWorld(null);
    setCampaignCharacter(null);
    nav.navigateTo({ kind: "home" });
  };

  const refreshHomeMessages = async () => {
    try {
      const msgs = await api.getHomeMessages();
      setHomeMessages(msgs);
    } catch {
      setHomeMessages([]);
    }
  };

  const loadWorkspaceData = async (targetRoute?: AppRoute) => {
    const [camps, wList, cList, cfg, userNotes, personaList, profModels, homeMsgs] =
      await Promise.all([
        api.listCampaigns(),
        api.listWorlds(),
        api.listCharacters(),
        api.getSettings(),
        api.listNotes().catch(() => [] as UserNote[]),
        api.listPersonas().catch(() => [] as PersonaRecord[]),
        api.getProfileModels().catch(() => null),
        api.getHomeMessages().catch(() => [] as PublicAdminMessage[]),
      ]);
    setHomeMessages(homeMsgs);
    setCampaigns(camps);
    setWorlds(wList);
    setCharacters(cList);
    setAppSettings(cfg);
    setProfileModels(profModels);
    setNotes(userNotes);
    setPersonas(personaList);
    let storedPersonaId: string | null = null;
    try {
      storedPersonaId = localStorage.getItem(DEFAULT_PERSONA_STORAGE_KEY);
    } catch {
      storedPersonaId = null;
    }
    const matchedDefault = storedPersonaId
      ? personaList.find((p) => p.id === storedPersonaId)
      : null;
    setActivePersona(matchedDefault || personaList[0] || null);
    setActiveWorld(wList[0] ?? null);
    setActiveCharacter(cList[0] ?? null);

    const routeToLoad = targetRoute ?? nav.getCurrentRoute();
    if (routeToLoad.kind === "campaign") {
      await openCampaignById(routeToLoad.campaignId, wList, cList);
    } else {
      setBundle(null);
      setCampaignWorld(null);
      setCampaignCharacter(null);
    }
    setWorkspaceLoaded(true);
  };

  const refreshAuthStatus = async () => {
    const status = await api.getAuthStatus();
    setSetupRequired(status.setup_required);
    setSingleUserMode(status.single_user_mode);
    setAllowSelfRegistration(status.allow_self_registration ?? true);
    setInactiveUserPurgeDays(status.inactive_user_purge_days ?? null);
    setLoginMessages(status.login_messages ?? []);
    if (status.single_user_mode) {
      setHomeMessages([]);
    }
    setCurrentUser(status.user ?? null);
    return status;
  };

  const runBootstrapRef = useRef<() => Promise<void>>(async () => {});
  runBootstrapRef.current = async () => {
    setRetryingConnection(true);
    try {
      const status = await refreshAuthStatus();
      setServerUnreachable(null);
      if (status.authenticated && status.user) {
        await loadWorkspaceData();
      }
    } catch (err) {
      if (isServerUnreachableError(err)) {
        setServerUnreachable(
          formatServerUnreachableDetail(err) ??
            "Unable to connect to the server."
        );
      } else {
        setServerUnreachable(null);
      }
    } finally {
      setAuthChecking(false);
      setRetryingConnection(false);
    }
  };

  const bootstrapSession = useCallback(() => runBootstrapRef.current(), []);

  useEffect(() => {
    setOnUnauthorizedHandler(() => {
      campaignLoadSeqRef.current += 1;
      setWorkspaceLoaded(false);
      setCurrentUser(null);
      setShowProfileModal(false);
      setShowAdminModal(false);
      clearWorkspaceState();
    });
    void bootstrapSession();
    return () => {
      setOnUnauthorizedHandler(null);
    };
  }, [
    bootstrapSession,
    campaignLoadSeqRef,
    clearWorkspaceState,
  ]);

  const loadedCampaignId = bundle?.campaign.id ?? null;

  // Synchronize browser Back/Forward route transitions with loaded campaign state.
  useEffect(() => {
    if (!workspaceLoaded || !currentUser || authChecking || setupRequired) {
      return;
    }
    if (nav.route.kind === "home") {
      campaignLoadSeqRef.current += 1;
      inFlightCampaignIdRef.current = null;
      if (loadedCampaignId !== null) {
        resetCampaignUiState();
        setBundle(null);
        setCampaignWorld(null);
        setCampaignCharacter(null);
      }
      return;
    }
    if (
      loadedCampaignId !== nav.route.campaignId &&
      inFlightCampaignIdRef.current !== nav.route.campaignId
    ) {
      void openCampaignById(nav.route.campaignId);
    }
  }, [
    authChecking,
    campaignLoadSeqRef,
    currentUser,
    loadedCampaignId,
    nav.route,
    openCampaignById,
    resetCampaignUiState,
    setBundle,
    setCampaignCharacter,
    setCampaignWorld,
    setupRequired,
    workspaceLoaded,
  ]);

  const handleAuthenticated = async (session: AuthSessionResponse) => {
    setSetupRequired(false);
    setSingleUserMode(session.single_user_mode);
    setCurrentUser(session.user);
    await loadWorkspaceData(nav.getCurrentRoute());
  };

  const handleLogout = async () => {
    campaignLoadSeqRef.current += 1;
    setWorkspaceLoaded(false);
    clearCachedTheme(currentUser?.id);
    applyThemeToDocument(BUILTIN_SCIFI_FALLBACK);
    await api.logout();
    const status = await refreshAuthStatus();
    if (!status.authenticated) {
      setCurrentUser(null);
      clearWorkspaceState();
      nav.replaceRoute({ kind: "home" });
    }
  };

  const handleAccountDeleted = async () => {
    campaignLoadSeqRef.current += 1;
    setWorkspaceLoaded(false);
    setShowProfileModal(false);
    setShowAdminModal(false);
    setStoredSessionToken(null);
    setCurrentUser(null);
    clearWorkspaceState();
    nav.replaceRoute({ kind: "home" });
    try {
      await api.logout();
    } catch {
      // ignore errors
    }
    const status = await api.getAuthStatus();
    setSetupRequired(status.setup_required);
    setSingleUserMode(status.single_user_mode);
    setCurrentUser(null);
  };

  const effectiveActorModel = useMemo(
    () => computeEffectiveActorModel(profileModels, appSettings),
    [profileModels, appSettings]
  );

  const webgpuEditPermissions = useMemo(
    () =>
      computeWebGpuEditPermissions({
        role: currentUser?.role,
        singleUserMode,
        profileModels,
        appSettings,
      }),
    [currentUser?.role, singleUserMode, profileModels, appSettings]
  );

  const handleSwitchWebGpuModel = useCallback(
    async (nextModel: string, opts?: { targetContextSize?: number }) => {
      const perms = computeWebGpuEditPermissions({
        role: currentUser?.role,
        singleUserMode,
        profileModels,
        appSettings,
      });
      if (perms.branch === "user_profile" && profileModels) {
        const payload = buildWebGpuUserProfileSwitchPayload(
          profileModels,
          nextModel,
          opts?.targetContextSize
        );
        const updated = await api.updateProfileModels(payload);
        setProfileModels(updated);
        return;
      }
      if (perms.branch === "system_settings" && appSettings) {
        const nextSettings = buildWebGpuSystemSettingsSwitchPayload(
          appSettings,
          nextModel,
          opts?.targetContextSize
        );
        const res = await api.updateSettings(nextSettings);
        setAppSettings(res);
        const refreshed = await api.getProfileModels().catch(() => null);
        if (refreshed) {
          setProfileModels(refreshed);
        }
        return;
      }
      throw new Error(
        "You do not have permission to change the active WebGPU model."
      );
    },
    [appSettings, currentUser?.role, profileModels, singleUserMode]
  );

  return {
    authChecking,
    serverUnreachable,
    retryingConnection,
    routeNotice,
    setRouteNotice,
    setupRequired,
    singleUserMode,
    allowSelfRegistration,
    inactiveUserPurgeDays,
    loginMessages,
    homeMessages,
    currentUser,
    setCurrentUser,
    showProfileModal,
    setShowProfileModal,
    showAdminModal,
    setShowAdminModal,
    profileInitialTab,
    setProfileInitialTab,
    profileInitialSubTab,
    setProfileInitialSubTab,
    adminInitialTab,
    setAdminInitialTab,
    profileInitialOpenWizard,
    setProfileInitialOpenWizard,
    adminInitialOpenWizard,
    setAdminInitialOpenWizard,
    profileModels,
    setProfileModels,
    appSettings,
    setAppSettings,
    handleOpenModelSettings,
    handleCloseCampaign,
    launchCreatedCampaign,
    refreshHomeMessages,
    loadWorkspaceData,
    refreshAuthStatus,
    bootstrapSession,
    handleAuthenticated,
    handleLogout,
    handleAccountDeleted,
    effectiveActorModel,
    webgpuEditPermissions,
    handleSwitchWebGpuModel,
  };
}
