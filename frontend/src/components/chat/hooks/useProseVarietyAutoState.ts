import { useCallback, useEffect, useMemo, useState } from "react";
import type {
  CampaignStateBundle,
  CampaignWorldSettingsPatch,
  ProseAutoSensitivity,
  ProseGuidanceEntry,
} from "../../../types";
import { buildAutoProseGuidanceEntries } from "../../../utils/proseGuidance";

export interface UseProseVarietyAutoStateParams {
  bundle: CampaignStateBundle;
  onPatchCampaignWorldSettings?: (
    patch: CampaignWorldSettingsPatch
  ) => Promise<void> | void;
}

export function useProseVarietyAutoState({
  bundle,
  onPatchCampaignWorldSettings,
}: UseProseVarietyAutoStateParams) {
  const [optimisticSnoozedIds, setOptimisticSnoozedIds] = useState<string[]>([]);
  const [diagnosticsRefreshNonce, setDiagnosticsRefreshNonce] = useState(0);
  const [isUpdatingSettings, setIsUpdatingSettings] = useState(false);

  const worldSettings = bundle.campaign.world_settings;
  const summary = bundle.prose_variety_summary ?? null;
  const autoModeEnabled = Boolean(
    summary?.auto_mode_enabled ?? worldSettings?.prose_auto_guidance_enabled
  );
  const autoSensitivity: ProseAutoSensitivity =
    summary?.auto_sensitivity ??
    worldSettings?.prose_auto_sensitivity ??
    "balanced";
  const activeLeafTurnId = bundle.campaign.active_leaf_turn_id ?? null;
  const activeLeafDepth = useMemo(() => {
    const branch = bundle.active_branch_turns;
    return branch.length > 0 ? branch[branch.length - 1].depth_index : 0;
  }, [bundle.active_branch_turns]);

  const serverSnoozeKey = JSON.stringify(
    worldSettings?.prose_auto_snoozes ?? []
  );

  // Clear optimistic snoozes whenever campaign, active leaf, or persisted snooze list updates
  useEffect(() => {
    setOptimisticSnoozedIds([]);
  }, [bundle.campaign.id, activeLeafTurnId, serverSnoozeKey]);

  const activeAutoHints = useMemo(
    () => summary?.active_auto_hints ?? [],
    [summary]
  );

  const optimisticSnoozedSet = useMemo(
    () => new Set(optimisticSnoozedIds),
    [optimisticSnoozedIds]
  );

  const autoEntries: ProseGuidanceEntry[] = useMemo(
    () =>
      autoModeEnabled
        ? buildAutoProseGuidanceEntries(activeAutoHints, optimisticSnoozedSet)
        : [],
    [autoModeEnabled, activeAutoHints, optimisticSnoozedSet]
  );

  const activeAutoHintIds = useMemo(
    () => new Set(autoEntries.map((e) => e.diagnosticHintId).filter((id): id is string => Boolean(id))),
    [autoEntries]
  );

  const patchSettings = useCallback(
    async (patch: CampaignWorldSettingsPatch) => {
      if (!onPatchCampaignWorldSettings) return;
      setIsUpdatingSettings(true);
      try {
        await onPatchCampaignWorldSettings(patch);
        setDiagnosticsRefreshNonce((n) => n + 1);
      } finally {
        setIsUpdatingSettings(false);
      }
    },
    [onPatchCampaignWorldSettings]
  );

  const toggleAutoMode = useCallback(
    async (enabled: boolean) => {
      await patchSettings({ prose_auto_guidance_enabled: enabled });
    },
    [patchSettings]
  );

  const setSensitivity = useCallback(
    async (sensitivity: ProseAutoSensitivity) => {
      await patchSettings({ prose_auto_sensitivity: sensitivity });
    },
    [patchSettings]
  );

  const snoozeAutoHint = useCallback(
    (hintId: string, label?: string) => {
      if (!hintId) return;
      setOptimisticSnoozedIds((prev) =>
        prev.includes(hintId) ? prev : [...prev, hintId]
      );
      void patchSettings({
        add_prose_auto_snooze: {
          hint_id: hintId,
          label: label || hintId,
          snoozed_at_depth: activeLeafDepth,
          snooze_turns: 10,
        },
      }).catch(() => {
        setOptimisticSnoozedIds((prev) => prev.filter((id) => id !== hintId));
      });
    },
    [activeLeafDepth, patchSettings]
  );

  const snoozeAutoHints = useCallback(
    (items: ReadonlyArray<{ hintId: string; label?: string }>) => {
      const unique = items.filter((item) => Boolean(item.hintId));
      if (unique.length === 0) return;
      const newIds = unique.map((item) => item.hintId);
      setOptimisticSnoozedIds((prev) => [
        ...prev,
        ...newIds.filter((id) => !prev.includes(id)),
      ]);
      const existing = worldSettings?.prose_auto_snoozes ?? [];
      const incomingIds = new Set(newIds);
      const merged = [
        ...existing.filter((s) => !incomingIds.has(s.hint_id)),
        ...unique.map((item) => ({
          hint_id: item.hintId,
          label: item.label || item.hintId,
          snoozed_at_depth: activeLeafDepth,
          snooze_turns: 10,
        })),
      ].slice(-30);
      void patchSettings({ prose_auto_snoozes: merged }).catch(() => {
        setOptimisticSnoozedIds((prev) =>
          prev.filter((id) => !incomingIds.has(id))
        );
      });
    },
    [activeLeafDepth, patchSettings, worldSettings?.prose_auto_snoozes]
  );

  const unmuteAutoHint = useCallback(
    async (hintId: string) => {
      await patchSettings({ remove_prose_auto_snooze_hint_id: hintId });
    },
    [patchSettings]
  );

  const bumpDiagnosticsRefreshNonce = useCallback(() => {
    setDiagnosticsRefreshNonce((n) => n + 1);
  }, []);

  return {
    summary,
    autoModeEnabled,
    autoSensitivity,
    autoEntries,
    activeAutoHints,
    activeAutoHintIds,
    isUpdatingSettings,
    diagnosticsRefreshNonce,
    bumpDiagnosticsRefreshNonce,
    toggleAutoMode,
    setSensitivity,
    snoozeAutoHint,
    snoozeAutoHints,
    unmuteAutoHint,
  };
}
