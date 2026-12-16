import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../../api";
import type {
  AutonomyStance,
  CampaignStateBundle,
  PersonaAutonomousProfile,
  PovCandidatesResponse,
  PovHandoverDraft,
  PovReplayMode,
} from "../../../types";
import { usePovReplayState } from "./usePovReplayState";

export interface UseViewpointSwitchStateOptions {
  campaignId: string;
  activeLeafTurnId?: string | null;
  bundle?: CampaignStateBundle | null;
  onCampaignBundleChange?: (bundle: CampaignStateBundle) => void;
}

export function useViewpointSwitchState({
  campaignId,
  activeLeafTurnId = null,
  bundle = null,
  onCampaignBundleChange,
}: UseViewpointSwitchStateOptions) {
  const replay = usePovReplayState({
    campaignId,
    bundle,
    onCampaignBundleChange,
  });
  const [isOpen, setIsOpen] = useState(false);
  const [isClosing, setIsClosing] = useState(false);

  const [candidatesData, setCandidatesData] =
    useState<PovCandidatesResponse | null>(null);
  const [isLoadingCandidates, setIsLoadingCandidates] = useState(false);
  const [candidatesError, setCandidatesError] = useState<string | null>(null);
  const [selectedTargetActorId, setSelectedTargetActorId] =
    useState<string>("");

  // Target-independent synthesis cache per `(turnId, outgoingActorId)`
  const synthesisMemoryRef = useRef<
    Map<string, { draft: PovHandoverDraft; cached: boolean }>
  >(new Map());
  const [handoverDraft, setHandoverDraft] = useState<PovHandoverDraft | null>(
    null
  );
  const [handoverCached, setHandoverCached] = useState(false);
  const [isSynthesizing, setIsSynthesizing] = useState(false);
  const [synthesisError, setSynthesisError] = useState<string | null>(null);

  const [handoverNote, setHandoverNote] = useState("");
  const [isRefiningHandover, setIsRefiningHandover] = useState(false);
  const [refineError, setRefineError] = useState<string | null>(null);

  const [replayMode, setReplayMode] = useState<PovReplayMode>("replay");

  const [inlineProfile, setInlineProfile] =
    useState<PersonaAutonomousProfile | null>(null);
  const [inlineProfileNote, setInlineProfileNote] = useState("");
  const [saveToMaster, setSaveToMaster] = useState(false);
  const [isDraftingProfile, setIsDraftingProfile] = useState(false);
  const [isSavingProfile, setIsSavingProfile] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);

  const [isSwitching, setIsSwitching] = useState(false);
  const [switchError, setSwitchError] = useState<string | null>(null);

  const closeTimerRef = useRef<number | null>(null);
  const campaignIdRef = useRef(campaignId);
  campaignIdRef.current = campaignId;

  useEffect(() => {
    synthesisMemoryRef.current.clear();
    setCandidatesData(null);
    setHandoverDraft(null);
    setSelectedTargetActorId("");
    setInlineProfile(null);
    setSwitchError(null);
    setIsOpen(false);
    setIsClosing(false);
  }, [campaignId]);

  useEffect(
    () => () => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
    },
    []
  );

  const runHandoverSynthesis = useCallback(
    async (
      targetCampaignId: string,
      turnId: string | null | undefined,
      outgoingId: string | null | undefined,
      forceRefresh = false
    ) => {
      const cacheKey = `${turnId ?? "leaf"}:${outgoingId ?? "actor"}`;
      if (!forceRefresh) {
        const memHit = synthesisMemoryRef.current.get(cacheKey);
        if (memHit) {
          setHandoverDraft(memHit.draft);
          setHandoverCached(true);
          setSynthesisError(null);
          return;
        }
      }
      setIsSynthesizing(true);
      setSynthesisError(null);
      try {
        const res = await api.synthesizePovHandover(targetCampaignId, {
          force_refresh: forceRefresh,
          turn_id: turnId ?? null,
        });
        if (campaignIdRef.current !== targetCampaignId) return;
        synthesisMemoryRef.current.set(cacheKey, {
          draft: res.draft,
          cached: res.cached,
        });
        setHandoverDraft(res.draft);
        setHandoverCached(res.cached);
      } catch (err: unknown) {
        if (campaignIdRef.current !== targetCampaignId) return;
        setSynthesisError(
          err instanceof Error
            ? err.message
            : "Failed to synthesize handover state."
        );
      } finally {
        if (campaignIdRef.current === targetCampaignId) {
          setIsSynthesizing(false);
        }
      }
    },
    []
  );

  const loadCandidates = useCallback(async () => {
    const cid = campaignIdRef.current;
    if (!cid) return;
    setIsLoadingCandidates(true);
    setCandidatesError(null);
    try {
      const data = await api.getPovCandidates(cid);
      if (campaignIdRef.current !== cid) return;
      setCandidatesData(data);
      setReplayMode(data.pov_replay_mode ?? "replay");
      setInlineProfile(data.outgoing_persona_profile ?? null);

      const nonCurrent = data.candidates.filter((c) => !c.is_current_pov);
      setSelectedTargetActorId((prev) =>
        prev && nonCurrent.some((c) => c.actor_id === prev)
          ? prev
          : nonCurrent[0]?.actor_id ?? ""
      );

      const profileReady =
        !data.outgoing_is_persona || data.outgoing_persona_has_minimum_profile;
      if (profileReady) {
        void runHandoverSynthesis(
          cid,
          data.active_leaf_turn_id ?? activeLeafTurnId,
          data.outgoing_actor_id
        );
      } else {
        setHandoverDraft(null);
      }
    } catch (err: unknown) {
      if (campaignIdRef.current !== cid) return;
      setCandidatesError(
        err instanceof Error ? err.message : "Failed to load POV candidates."
      );
    } finally {
      if (campaignIdRef.current === cid) {
        setIsLoadingCandidates(false);
      }
    }
  }, [activeLeafTurnId, runHandoverSynthesis]);

  const open = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
    setIsClosing(false);
    setIsOpen(true);
    setSwitchError(null);
    void loadCandidates();
  }, [loadCandidates]);

  const close = useCallback(() => {
    if (!isOpen || isClosing) return;
    setIsClosing(true);
    if (typeof window === "undefined") {
      setIsOpen(false);
      setIsClosing(false);
      return;
    }
    closeTimerRef.current = window.setTimeout(() => {
      setIsOpen(false);
      setIsClosing(false);
      closeTimerRef.current = null;
    }, 180);
  }, [isOpen, isClosing]);

  const toggle = useCallback(() => {
    if (isOpen && !isClosing) {
      close();
    } else {
      open();
    }
  }, [isOpen, isClosing, open, close]);

  const handleRefineHandover = useCallback(async () => {
    const note = handoverNote.trim();
    if (!handoverDraft || !note || isRefiningHandover) return;
    setIsRefiningHandover(true);
    setRefineError(null);
    try {
      const res = await api.refinePovHandover(campaignIdRef.current, {
        draft: handoverDraft,
        director_note: note,
      });
      setHandoverDraft(res.draft);
      setHandoverNote("");
      const cacheKey = `${candidatesData?.active_leaf_turn_id ?? activeLeafTurnId ?? "leaf"}:${candidatesData?.outgoing_actor_id ?? "actor"}`;
      synthesisMemoryRef.current.set(cacheKey, {
        draft: res.draft,
        cached: false,
      });
    } catch (err: unknown) {
      setRefineError(
        err instanceof Error ? err.message : "Failed to refine handover."
      );
    } finally {
      setIsRefiningHandover(false);
    }
  }, [handoverDraft, handoverNote, isRefiningHandover, candidatesData, activeLeafTurnId]);

  const handleDraftInlineProfile = useCallback(
    async (explicitNote?: string) => {
      if (isDraftingProfile) return;
      const note = (explicitNote ?? inlineProfileNote).trim();
      setIsDraftingProfile(true);
      setProfileError(null);
      try {
        const res = await api.draftCampaignPersonaAutonomousProfile(
          campaignIdRef.current,
          {
            director_note: note || null,
            existing_profile: inlineProfile,
          }
        );
        setInlineProfile(res.profile);
        if (note) setInlineProfileNote("");
      } catch (err: unknown) {
        setProfileError(
          err instanceof Error ? err.message : "Failed to draft persona profile."
        );
      } finally {
        setIsDraftingProfile(false);
      }
    },
    [isDraftingProfile, inlineProfileNote, inlineProfile]
  );

  const handleSaveInlineProfile = useCallback(async () => {
    if (!inlineProfile || isSavingProfile) return;
    setIsSavingProfile(true);
    setProfileError(null);
    try {
      const updatedBundle = await api.saveCampaignPersonaAutonomousProfile(
        campaignIdRef.current,
        {
          autonomous_profile: inlineProfile,
          save_to_master: saveToMaster,
        }
      );
      onCampaignBundleChange?.(updatedBundle);
      await loadCandidates();
    } catch (err: unknown) {
      setProfileError(
        err instanceof Error ? err.message : "Failed to save autonomous profile."
      );
    } finally {
      setIsSavingProfile(false);
    }
  }, [inlineProfile, isSavingProfile, saveToMaster, onCampaignBundleChange, loadCandidates]);

  const handleToggleAutonomyStance = useCallback((stance: AutonomyStance) => {
    setHandoverDraft((prev) =>
      prev ? { ...prev, autonomy_stance: stance } : prev
    );
  }, []);

  const { startReplay } = replay;

  const handleConfirmSwitch = useCallback(
    async (skipHandover = false) => {
      if (!selectedTargetActorId || isSwitching) return;
      setIsSwitching(true);
      setSwitchError(null);
      try {
        const updatedBundle = await api.switchCampaignPov(
          campaignIdRef.current,
          {
            target_actor_id: selectedTargetActorId,
            handover_draft: skipHandover ? null : handoverDraft,
            autonomy_stance: handoverDraft?.autonomy_stance ?? "autonomous",
            skip_handover: skipHandover,
            replay_mode: replayMode,
          }
        );
        onCampaignBundleChange?.(updatedBundle);
        setIsOpen(false);
        setIsClosing(false);
        if (replayMode === "replay") {
          void startReplay({
            scope: "recent_window",
            recentLimit: 20,
            bundleOverride: updatedBundle,
          });
        }
      } catch (err: unknown) {
        setSwitchError(
          err instanceof Error ? err.message : "Failed to switch viewpoint."
        );
      } finally {
        setIsSwitching(false);
      }
    },
    [selectedTargetActorId, isSwitching, handoverDraft, replayMode, onCampaignBundleChange, startReplay]
  );

  return {
    isOpen,
    isClosing,
    open,
    close,
    toggle,
    candidatesData,
    isLoadingCandidates,
    candidatesError,
    reloadCandidates: loadCandidates,
    selectedTargetActorId,
    setSelectedTargetActorId,
    handoverDraft,
    setHandoverDraft,
    handoverCached,
    isSynthesizing,
    synthesisError,
    refreshSynthesis: () =>
      runHandoverSynthesis(
        campaignIdRef.current,
        candidatesData?.active_leaf_turn_id ?? activeLeafTurnId,
        candidatesData?.outgoing_actor_id,
        true
      ),
    handoverNote,
    setHandoverNote,
    isRefiningHandover,
    refineError,
    handleRefineHandover,
    replayMode,
    setReplayMode,
    inlineProfile,
    setInlineProfile,
    inlineProfileNote,
    setInlineProfileNote,
    saveToMaster,
    setSaveToMaster,
    isDraftingProfile,
    isSavingProfile,
    profileError,
    handleDraftInlineProfile,
    handleSaveInlineProfile,
    handleToggleAutonomyStance,
    isSwitching,
    switchError,
    handleConfirmSwitch,
    replay,
  };
}
