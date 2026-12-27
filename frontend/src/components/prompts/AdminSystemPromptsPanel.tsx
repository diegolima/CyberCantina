import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Lock,
  RotateCcw,
  ShieldAlert,
  Unlock,
} from "lucide-react";
import { api } from "../../api";
import { useOverlayBackHandler } from "../../hooks/useOverlayBackHandler";
import type { PromptMetadata, SystemPromptsAdminResponse } from "../../types";
import {
  findMissingStructuralTokens,
  isPromptModified,
  type StructuralWarningSummary,
} from "../../utils/promptGovernance";
import { PromptTemplateCard } from "./PromptTemplateCard";

export interface AdminSystemPromptsPanelProps {
  initialData?: SystemPromptsAdminResponse | null;
  onOverlayOpenChange?: (isOpen: boolean) => void;
  onDirtyChange?: (hasDirtyDrafts: boolean) => void;
}

const SYSTEM_GROUP_ORDER: Array<{
  id: string;
  title: string;
  subtitle: string;
}> = [
  {
    id: "simulation",
    title: "Simulation & Routing Clerks",
    subtitle: "Schema-coupled turn pre/post clerks, character state deltas, arbitration, and model routing.",
  },
  {
    id: "spatial_and_memory",
    title: "Spatial, Props & Memory Engine",
    subtitle: "Location improvisation, memory compaction, critical search props, and routine extraction.",
  },
  {
    id: "fallback",
    title: "Metadata & Legacy Fallbacks",
    subtitle: "Chapter metadata clerk and the legacy monolithic character wizard override.",
  },
];

export const AdminSystemPromptsPanel: React.FC<AdminSystemPromptsPanelProps> = ({
  initialData = null,
  onOverlayOpenChange,
  onDirtyChange,
}) => {
  const [data, setData] = useState<SystemPromptsAdminResponse | null>(initialData);
  const [loading, setLoading] = useState(false);
  const [unlocked, setUnlocked] = useState(false);
  const [showUnlockModal, setShowUnlockModal] = useState(false);
  const [showResetAllModal, setShowResetAllModal] = useState(false);
  const [pendingWarningSave, setPendingWarningSave] = useState<{
    key: string;
    title: string;
    warnings: StructuralWarningSummary;
  } | null>(null);
  const [expandedKeys, setExpandedKeys] = useState<Record<string, boolean>>({});
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [savingKeys, setSavingKeys] = useState<Record<string, boolean>>({});
  const [savedKeys, setSavedKeys] = useState<Record<string, boolean>>({});
  const [resettingAll, setResettingAll] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const pendingWarningSaving = pendingWarningSave
    ? Boolean(savingKeys[pendingWarningSave.key])
    : false;

  const anyModalOpen = Boolean(
    showUnlockModal || showResetAllModal || pendingWarningSave
  );

  useEffect(() => {
    onOverlayOpenChange?.(anyModalOpen);
    return () => {
      onOverlayOpenChange?.(false);
    };
  }, [anyModalOpen, onOverlayOpenChange]);

  useOverlayBackHandler({
    id: "admin-system-prompts-unlock",
    isOpen: showUnlockModal,
    priority: 15,
    onClose: () => setShowUnlockModal(false),
  });

  useOverlayBackHandler({
    id: "admin-system-prompts-reset-all",
    isOpen: showResetAllModal,
    priority: 15,
    onClose: () => {
      if (!resettingAll) setShowResetAllModal(false);
    },
  });

  useOverlayBackHandler({
    id: "admin-system-prompts-warning-save",
    isOpen: Boolean(pendingWarningSave),
    priority: 15,
    onClose: () => {
      if (!pendingWarningSaving) setPendingWarningSave(null);
    },
  });

  const applyFullServerState = (resp: SystemPromptsAdminResponse) => {
    setData(resp);
    setDrafts({ ...resp.effective });
  };

  const applySingleKeyServerState = (
    resp: SystemPromptsAdminResponse,
    key: string
  ) => {
    setData(resp);
    setDrafts((prev) => ({
      ...prev,
      [key]: resp.effective[key] ?? resp.defaults[key] ?? "",
    }));
  };

  const loadSystemPrompts = async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      const resp = await api.getAdminSystemPrompts();
      applyFullServerState(resp);
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to load system prompts.");
    } finally {
      setLoading(false);
    }
  };

  const initLoadRef = useRef({ initialData, loadSystemPrompts });
  initLoadRef.current = { initialData, loadSystemPrompts };

  useEffect(() => {
    const { initialData: init, loadSystemPrompts: load } = initLoadRef.current;
    if (!init) {
      void load();
    } else {
      setDrafts({ ...init.effective });
    }
  }, []);

  const modifiedCount = useMemo(
    () => Object.keys(data?.overrides ?? {}).length,
    [data]
  );

  const hasDirtyDrafts = useMemo(() => {
    if (!data) return false;
    return data.metadata.some((meta) => {
      const saved = data.effective[meta.key] ?? data.defaults[meta.key] ?? "";
      const current = drafts[meta.key] ?? saved;
      return current !== saved;
    });
  }, [data, drafts]);

  useEffect(() => {
    onDirtyChange?.(unlocked && hasDirtyDrafts);
    return () => {
      onDirtyChange?.(false);
    };
  }, [unlocked, hasDirtyDrafts, onDirtyChange]);

  const groupedMeta = useMemo(() => {
    const groups = new Map<string, PromptMetadata[]>();
    for (const g of SYSTEM_GROUP_ORDER) {
      groups.set(g.id, []);
    }
    for (const meta of data?.metadata ?? []) {
      const list = groups.get(meta.category) ?? groups.get("simulation")!;
      list.push(meta);
    }
    return groups;
  }, [data]);

  const executeSave = async (key: string) => {
    if (!data) return;
    const nextVal = drafts[key] ?? data.effective[key] ?? data.defaults[key] ?? "";
    setSavingKeys((prev) => ({ ...prev, [key]: true }));
    setErrorMsg("");
    setStatusMsg("");
    try {
      const resp = await api.updateAdminSystemPrompt(key, nextVal);
      applySingleKeyServerState(resp, key);
      setPendingWarningSave(null);
      setSavedKeys((prev) => ({ ...prev, [key]: true }));
      setTimeout(() => {
        setSavedKeys((prev) => ({ ...prev, [key]: false }));
      }, 2500);
    } catch (err: any) {
      setErrorMsg(err?.message || `Failed to save system prompt "${key}".`);
    } finally {
      setSavingKeys((prev) => ({ ...prev, [key]: false }));
    }
  };

  const handleAttemptSave = (meta: PromptMetadata) => {
    if (!data || !unlocked) return;
    const defaultVal = data.defaults[meta.key] ?? "";
    const nextVal = drafts[meta.key] ?? data.effective[meta.key] ?? defaultVal;
    const warnings = findMissingStructuralTokens(nextVal, defaultVal, meta);
    if (warnings.missingTags.length > 0 || warnings.missingVariables.length > 0) {
      setPendingWarningSave({
        key: meta.key,
        title: meta.title,
        warnings,
      });
      return;
    }
    void executeSave(meta.key);
  };

  const handleResetSingle = async (key: string) => {
    if (!unlocked) return;
    setSavingKeys((prev) => ({ ...prev, [key]: true }));
    setErrorMsg("");
    setStatusMsg("");
    try {
      const resp = await api.resetAdminSystemPrompt(key);
      applySingleKeyServerState(resp, key);
      setStatusMsg(`Reset "${key}" to Factory Default.`);
    } catch (err: any) {
      setErrorMsg(err?.message || `Failed to reset "${key}".`);
    } finally {
      setSavingKeys((prev) => ({ ...prev, [key]: false }));
    }
  };

  const handleResetAll = async () => {
    if (!unlocked) return;
    setResettingAll(true);
    setErrorMsg("");
    setStatusMsg("");
    try {
      const resp = await api.resetAllAdminSystemPrompts();
      applyFullServerState(resp);
      setShowResetAllModal(false);
      setStatusMsg("All system prompts restored to Factory Defaults.");
    } catch (err: any) {
      setErrorMsg(err?.message || "Failed to reset all system prompts.");
    } finally {
      setResettingAll(false);
    }
  };

  const handleLock = () => {
    if (hasDirtyDrafts && !confirm("Lock editing and discard unsaved system prompt drafts?")) {
      return;
    }
    if (data) {
      setDrafts({ ...data.effective });
    }
    setUnlocked(false);
  };

  if (loading && !data) {
    return (
      <div style={{ padding: "32px 0", textAlign: "center", color: "var(--text-secondary)" }}>
        Loading server-global system prompts...
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {statusMsg && (
        <div className="auth-alert auth-alert-success">
          <Check size={15} />
          <span>{statusMsg}</span>
        </div>
      )}
      {errorMsg && (
        <div className="auth-alert auth-alert-error">
          <AlertTriangle size={15} />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Header & Ephemeral Unlock Bar */}
      <div className="system-prompts-header-card">
        <div className="system-prompts-header-main">
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <ShieldAlert size={18} color={unlocked ? "var(--accent-rose)" : "var(--accent-amber)"} />
            <span style={{ fontWeight: 700, fontSize: "0.95rem" }}>
              System Prompts (Server-Global)
            </span>
            <span className={`ui-pill ui-pill--xs ui-pill--square ${modifiedCount > 0 ? "ui-pill--cyan" : ""}`}>
              {modifiedCount} Modified
            </span>
            <span className={`ui-pill ui-pill--xs ui-pill--square ${unlocked ? "ui-pill--rose" : ""}`}>
              {unlocked ? <Unlock size={11} /> : <Lock size={11} />}
              {unlocked ? "Unlocked for this session" : "Read-Only"}
            </span>
          </div>
          <p className="system-prompts-header-desc">
            Server-wide simulation, routing, spatial, and memory prompts shared across all campaigns.
            Unmodified prompts automatically receive updates with future CyberCantina releases.
          </p>
        </div>

        <div className="system-prompts-header-actions">
          {unlocked && modifiedCount > 0 && (
            <button
              type="button"
              className="btn btn-ghost btn-xs"
              style={{ color: "var(--accent-rose)" }}
              onClick={() => setShowResetAllModal(true)}
            >
              <RotateCcw size={13} />
              <span>Reset All to Defaults</span>
            </button>
          )}
          {unlocked ? (
            <button type="button" className="btn btn-secondary btn-xs" onClick={handleLock}>
              <Lock size={13} />
              <span>Lock Editing</span>
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-amber btn-xs"
              onClick={() => setShowUnlockModal(true)}
            >
              <Unlock size={13} />
              <span>Unlock Editing</span>
            </button>
          )}
        </div>
      </div>

      {/* Grouped System Prompt Cards */}
      {SYSTEM_GROUP_ORDER.map((group) => {
        const items = groupedMeta.get(group.id) ?? [];
        if (items.length === 0) return null;
        return (
          <div key={group.id} className="system-prompts-group">
            <div className="system-prompts-group-header">
              <div className="system-prompts-group-title">{group.title}</div>
              <div className="system-prompts-group-subtitle">{group.subtitle}</div>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {items.map((meta) => {
                const defaultVal = data?.defaults[meta.key] ?? "";
                const savedVal = data?.effective[meta.key] ?? defaultVal;
                const currentVal = drafts[meta.key] ?? savedVal;
                const isModified =
                  Boolean(data?.overrides?.[meta.key]) ||
                  isPromptModified(savedVal, defaultVal);
                const warnings = findMissingStructuralTokens(
                  currentVal,
                  defaultVal,
                  meta
                );

                return (
                  <PromptTemplateCard
                    key={meta.key}
                    meta={meta}
                    value={currentVal}
                    defaultValue={defaultVal}
                    isExpanded={!!expandedKeys[meta.key]}
                    onToggleExpand={() =>
                      setExpandedKeys((prev) => ({
                        ...prev,
                        [meta.key]: !prev[meta.key],
                      }))
                    }
                    readOnly={!unlocked}
                    isSaving={!!savingKeys[meta.key]}
                    isDirty={unlocked && currentVal !== savedVal}
                    justSaved={!!savedKeys[meta.key]}
                    isModified={isModified}
                    warnings={warnings}
                    showViewDefaultToggle
                    onChange={(val) =>
                      setDrafts((prev) => ({ ...prev, [meta.key]: val }))
                    }
                    onSave={() => handleAttemptSave(meta)}
                    onDiscard={() =>
                      setDrafts((prev) => ({ ...prev, [meta.key]: savedVal }))
                    }
                    onResetToDefault={() => void handleResetSingle(meta.key)}
                  />
                );
              })}
            </div>
          </div>
        );
      })}

      {/* Ephemeral Unlock Confirmation Modal */}
      {showUnlockModal && (
        <div className="modal-backdrop" style={{ zIndex: 9999 }}>
          <div className="modal-panel prompt-confirm-modal-card">
            <div className="prompt-confirm-modal-title">
              <ShieldAlert size={18} color="var(--accent-rose)" />
              <span>Unlock Server-Global System Prompts?</span>
            </div>
            <p className="prompt-confirm-modal-body">
              These templates govern JSON schemas, CARE affective updates, inventory arbitration,
              model routing, memory compaction, and spatial routine extraction for{" "}
              <strong>all users on this server</strong>. Removing schema markers or instructions
              can break turn execution or state updates.
            </p>
            <p className="prompt-confirm-modal-note">
              Editing automatically re-locks when you switch tabs or close the Admin Panel.
            </p>
            <div className="prompt-confirm-modal-actions">
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setShowUnlockModal(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-amber"
                onClick={() => {
                  setUnlocked(true);
                  setShowUnlockModal(false);
                }}
              >
                Unlock for This Session
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Reset All Confirmation Modal */}
      {showResetAllModal && (
        <div className="modal-backdrop" style={{ zIndex: 9999 }}>
          <div className="modal-panel prompt-confirm-modal-card">
            <div className="prompt-confirm-modal-title">
              <RotateCcw size={18} color="var(--accent-rose)" />
              <span>Reset All System Prompts to Defaults?</span>
            </div>
            <p className="prompt-confirm-modal-body">
              This will permanently remove all {modifiedCount} custom server-global system prompt
              override(s) and restore every engine prompt to its Factory Default.
            </p>
            <div className="prompt-confirm-modal-actions">
              <button
                type="button"
                className="btn btn-ghost"
                disabled={resettingAll}
                onClick={() => setShowResetAllModal(false)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={resettingAll}
                onClick={() => void handleResetAll()}
              >
                {resettingAll ? "Resetting..." : "Reset All to Defaults"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Structural Warning Save Confirmation Modal */}
      {pendingWarningSave && (
        <div className="modal-backdrop" style={{ zIndex: 9999 }}>
          <div className="modal-panel prompt-confirm-modal-card">
            <div className="prompt-confirm-modal-title">
              <AlertTriangle size={18} color="var(--accent-amber)" />
              <span>Save With Missing Structural Tokens?</span>
            </div>
            <p className="prompt-confirm-modal-body">
              <strong>{pendingWarningSave.title}</strong> is missing recommended tokens or
              placeholders that the parser or context builder expects:
            </p>
            <ul className="prompt-confirm-warning-list">
              {pendingWarningSave.warnings.missingTags.length > 0 && (
                <li>
                  Required tags:{" "}
                  <code>{pendingWarningSave.warnings.missingTags.join(", ")}</code>
                </li>
              )}
              {pendingWarningSave.warnings.missingVariables.length > 0 && (
                <li>
                  Expected placeholders:{" "}
                  <code>
                    {pendingWarningSave.warnings.missingVariables
                      .map((v) => `{${v}}`)
                      .join(", ")}
                  </code>
                </li>
              )}
            </ul>
            <div className="prompt-confirm-modal-actions">
              <button
                type="button"
                className="btn btn-ghost"
                disabled={pendingWarningSaving}
                onClick={() => setPendingWarningSave(null)}
              >
                Back to Editor
              </button>
              <button
                type="button"
                className="btn btn-amber"
                disabled={pendingWarningSaving}
                onClick={() => void executeSave(pendingWarningSave.key)}
              >
                {pendingWarningSaving ? "Saving..." : "Save Override Anyway"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
