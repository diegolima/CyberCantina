import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppAuthenticatedWorkspace } from "./components/AppAuthenticatedWorkspace";
import { AuthScreen, InitialSetupScreen } from "./components/AuthModals";
import { PwaUpdateBanner } from "./components/shared/PwaUpdateBanner";
import { ServerUnreachableScreen } from "./components/shared/ServerUnreachableScreen";
import { countVisibleTimelines } from "./components/story/branchGraphLayout";
import { useAppAuthAndBootstrap } from "./hooks/useAppAuthAndBootstrap";
import { useCampaignLazyTurns } from "./hooks/useCampaignLazyTurns";
import { useCampaignShellModals } from "./hooks/useCampaignShellModals";
import { useCampaignTurnActions } from "./hooks/useCampaignTurnActions";
import { usePwaLifecycle } from "./hooks/usePwaLifecycle";
import { useResponsiveCampaignLayout } from "./hooks/useResponsiveCampaignLayout";
import { useVisualViewport } from "./hooks/useVisualViewport";
import { useWorkspaceCatalogAndNotes } from "./hooks/useWorkspaceCatalogAndNotes";
import { LocalRelayProvider } from "./providers/LocalRelayContext";
import {
  NavigationHistoryProvider,
  useNavigationHistory,
} from "./providers/NavigationHistoryContext";
import { ThemeProvider } from "./providers/ThemeContext";
import type {
  CampaignStateBundle,
  CharacterRecord,
  WorldRecord,
} from "./types";
import { computeCampaignActiveCharacterIds } from "./utils/appShellHelpers";
import { formatDocumentTitle } from "./utils/documentTitle";
import { getActiveBranchTreeNodes, getTurnTreeNodes } from "./utils/turnTree";

const AppShell: React.FC = () => {
  useVisualViewport();
  const nav = useNavigationHistory();
  const pwa = usePwaLifecycle();
  const campaignLoadSeqRef = useRef(0);

  const [bundle, setBundle] = useState<CampaignStateBundle | null>(null);
  const [campaignWorld, setCampaignWorld] = useState<WorldRecord | null>(null);
  const [campaignCharacter, setCampaignCharacter] =
    useState<CharacterRecord | null>(null);
  const [showNotesFlyout, setShowNotesFlyout] = useState(false);

  const handlePanelOpened = useCallback(() => {
    setShowNotesFlyout(false);
  }, []);

  const layout = useResponsiveCampaignLayout({
    hasCampaign: Boolean(bundle),
    hasTopPopoverOpen: showNotesFlyout,
    onPanelOpened: handlePanelOpened,
  });

  const lazyTurns = useCampaignLazyTurns({
    bundle,
    setBundle,
  });

  const turnActions = useCampaignTurnActions({
    bundle,
    setBundle,
    setCampaignWorld,
    onPatchLoadedTurn: lazyTurns.patchLoadedTurn,
  });

  const activeLeafTurn =
    (bundle?.campaign.active_leaf_turn_id
      ? bundle.active_branch_turns.find(
          (t) => t.id === bundle.campaign.active_leaf_turn_id
        )
      : undefined) ??
    (bundle && bundle.active_branch_turns.length > 0
      ? bundle.active_branch_turns[bundle.active_branch_turns.length - 1]
      : null);
  const isLeafPhase5Pending = Boolean(activeLeafTurn?.telemetry?.phase5_pending);
  const isCampaignMutatingLocked =
    turnActions.isStreaming ||
    turnActions.isPhase4Running ||
    isLeafPhase5Pending;

  const shellModals = useCampaignShellModals({
    bundle,
    campaignWorld,
    isStreaming: turnActions.isStreaming,
    setPendingLocationOverrideId: turnActions.setPendingLocationOverrideId,
    handleCheckoutTurn: turnActions.handleCheckoutTurn,
    showNotesFlyout,
    setShowNotesFlyout,
    layout,
    nav,
  });

  const catalog = useWorkspaceCatalogAndNotes({
    bundle,
    setBundle,
    campaignWorld,
    setCampaignWorld,
    campaignCharacter,
    setCampaignCharacter,
    campaignLoadSeqRef,
    resetCampaignUiState: shellModals.resetCampaignUiState,
    setIsAddCharacterModalOpen: shellModals.setIsAddCharacterModalOpen,
    isStreaming: turnActions.isStreaming,
    isCampaignMutatingLocked,
    setStreamError: turnActions.setStreamError,
    nav,
  });

  const auth = useAppAuthAndBootstrap({
    bundle,
    setBundle,
    setCampaignWorld,
    setCampaignCharacter,
    campaignLoadSeqRef,
    resetCampaignUiState: shellModals.resetCampaignUiState,
    nav,
    worlds: catalog.worlds,
    characters: catalog.characters,
    setCampaigns: catalog.setCampaigns,
    setWorlds: catalog.setWorlds,
    setCharacters: catalog.setCharacters,
    setPersonas: catalog.setPersonas,
    setActiveWorld: catalog.setActiveWorld,
    setActiveCharacter: catalog.setActiveCharacter,
    setActivePersona: catalog.setActivePersona,
    setNotes: catalog.setNotes,
  });

  const storyMetrics = useMemo(() => {
    if (!bundle) {
      return { timelineCount: 0, chapterCount: 0, storyAttention: false };
    }
    const lastTurn =
      bundle.active_branch_turns[bundle.active_branch_turns.length - 1];
    const storyAttention = Boolean(
      lastTurn?.post_turn?.major_event && !lastTurn.post_turn.major_event.deleted
    );
    const timelineCount = countVisibleTimelines(
      getTurnTreeNodes(bundle),
      getActiveBranchTreeNodes(bundle),
      bundle.campaign.active_leaf_turn_id
    );
    const chapterCount = bundle.chapters?.length ?? 0;
    return { timelineCount, chapterCount, storyAttention };
  }, [bundle]);

  const campaignActiveCharacterIds = useMemo(
    () =>
      computeCampaignActiveCharacterIds(
        bundle,
        catalog.characters,
        campaignCharacter
      ),
    [bundle, catalog.characters, campaignCharacter]
  );

  const campaignParticipants = useMemo(
    () =>
      catalog.characters.filter((ch) => campaignActiveCharacterIds.has(ch.id)),
    [catalog.characters, campaignActiveCharacterIds]
  );

  useEffect(() => {
    if (typeof document === "undefined") return;
    document.title = formatDocumentTitle({
      authChecking: auth.authChecking,
      serverUnreachable: auth.serverUnreachable !== null,
      setupRequired: auth.setupRequired,
      hasUser: Boolean(auth.currentUser),
      campaignTitle: bundle?.campaign.name ?? null,
    });
  }, [
    auth.authChecking,
    auth.serverUnreachable,
    auth.setupRequired,
    auth.currentUser,
    bundle?.campaign.name,
  ]);

  if (auth.authChecking) {
    return (
      <div className="auth-stage-backdrop">
        <div style={{ color: "var(--text-secondary)", fontSize: "0.9rem" }}>
          Initializing CyberCantina...
        </div>
      </div>
    );
  }

  if (auth.serverUnreachable !== null) {
    return (
      <>
        <ServerUnreachableScreen
          retrying={auth.retryingConnection}
          detail={auth.serverUnreachable}
          onRetry={() => {
            void auth.bootstrapSession();
          }}
        />
        <PwaUpdateBanner
          visible={pwa.needRefresh}
          isStreaming={false}
          isUpdating={pwa.isUpdating}
          onReload={pwa.applyUpdate}
          onDismiss={pwa.dismissUpdate}
        />
      </>
    );
  }

  if (auth.setupRequired) {
    return (
      <>
        <InitialSetupScreen onComplete={auth.handleAuthenticated} />
        <PwaUpdateBanner
          visible={pwa.needRefresh}
          isStreaming={false}
          isUpdating={pwa.isUpdating}
          onReload={pwa.applyUpdate}
          onDismiss={pwa.dismissUpdate}
        />
      </>
    );
  }

  if (!auth.currentUser) {
    return (
      <>
        <AuthScreen
          singleUserMode={auth.singleUserMode}
          allowSelfRegistration={auth.allowSelfRegistration}
          loginMessages={auth.loginMessages}
          onAuthenticated={auth.handleAuthenticated}
        />
        <PwaUpdateBanner
          visible={pwa.needRefresh}
          isStreaming={false}
          isUpdating={pwa.isUpdating}
          onReload={pwa.applyUpdate}
          onDismiss={pwa.dismissUpdate}
        />
      </>
    );
  }

  return (
    <ThemeProvider currentUser={auth.currentUser}>
      <LocalRelayProvider
        currentUser={auth.currentUser}
        effectiveActorModel={auth.effectiveActorModel}
        canEditWebGpuModel={auth.webgpuEditPermissions.canEditWebGpuModel}
        onSwitchWebGpuModel={auth.handleSwitchWebGpuModel}
      >
        <AppAuthenticatedWorkspace
          currentUser={auth.currentUser}
          bundle={bundle}
          setBundle={setBundle}
          campaignWorld={campaignWorld}
          setCampaignWorld={setCampaignWorld}
          campaignCharacter={campaignCharacter}
          setCampaignCharacter={setCampaignCharacter}
          campaignParticipants={campaignParticipants}
          activeLeafTurn={activeLeafTurn}
          isCampaignMutatingLocked={isCampaignMutatingLocked}
          catalog={catalog}
          auth={auth}
          layout={layout}
          shellModals={shellModals}
          turnActions={turnActions}
          lazyTurns={lazyTurns}
          nav={nav}
          pwa={pwa}
          storyMetrics={storyMetrics}
          showNotesFlyout={showNotesFlyout}
          setShowNotesFlyout={setShowNotesFlyout}
        />
      </LocalRelayProvider>
    </ThemeProvider>
  );
};

export const App: React.FC = () => (
  <NavigationHistoryProvider>
    <AppShell />
  </NavigationHistoryProvider>
);

export default App;
