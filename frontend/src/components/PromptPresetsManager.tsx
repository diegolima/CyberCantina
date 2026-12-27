import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Lock,
  Plus,
  Sparkles,
  Trash2,
} from "lucide-react";
import { api } from "../api";
import {
  PromptDefaultsResponse,
  PromptEditPermissions,
  PromptPresetRecord,
} from "../types";
import {
  findMissingStructuralTokens,
  isCategoryEditable,
  isPromptOverrideInactive,
} from "../utils/promptGovernance";
import {
  PROMPT_ROLES,
  PromptRoleId,
  getPromptsForRole,
  getRoleForPromptMeta,
} from "./prompts/promptRoleDefinitions";
import { PromptRoleDeck, RoleStats } from "./prompts/PromptRoleDeck";
import { PromptTemplateCard } from "./prompts/PromptTemplateCard";
import { InfoTooltip } from "./shared/InfoTooltip";

interface PromptPresetsManagerProps {
  activePresetId?: string | null;
  onActivePresetChanged?: (presetId: string | null) => Promise<void>;
  initialData?: PromptDefaultsResponse;
}

const DEFAULT_EDIT_PERMISSIONS: PromptEditPermissions = {
  storytelling: true,
  cognition: false,
  wizard: false,
  can_manage_custom_presets: true,
};

export const PromptPresetsManager: React.FC<PromptPresetsManagerProps> = ({
  activePresetId,
  onActivePresetChanged,
  initialData,
}) => {
  const [data, setData] = useState<PromptDefaultsResponse | null>(initialData ?? null);
  const [loading, setLoading] = useState(false);
  const [savingPreset, setSavingPreset] = useState(false);
  const [selectedId, setSelectedId] = useState<string>(
    initialData?.active_preset_id || initialData?.presets[0]?.id || "builtin-default"
  );
  const [currentActivePresetId, setCurrentActivePresetId] = useState<string | null>(
    activePresetId ?? null
  );
  const [selectedRoleId, setSelectedRoleId] = useState<PromptRoleId>("storytelling");
  const [expandedKeys, setExpandedKeys] = useState<Record<string, boolean>>({});
  const [editingPrompts, setEditingPrompts] = useState<Record<string, string>>({});
  const [savingKeys, setSavingKeys] = useState<Record<string, boolean>>({});
  const [savedNoticeKeys, setSavedNoticeKeys] = useState<Record<string, boolean>>({});
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newPresetName, setNewPresetName] = useState("");
  const [newPresetDesc, setNewPresetDesc] = useState("");
  const syncedPresetIdRef = useRef<string | null>(
    initialData
      ? initialData.active_preset_id || initialData.presets[0]?.id || "builtin-default"
      : null
  );

  const loadData = async (preferredSelectedId?: string) => {
    setLoading(true);
    try {
      const resp = await api.getPromptDefaults();
      setData(resp);

      const effectiveActive =
        activePresetId !== undefined ? activePresetId : (resp.active_preset_id ?? null);
      setCurrentActivePresetId(effectiveActive);

      const initialId =
        preferredSelectedId && resp.presets.some((p) => p.id === preferredSelectedId)
          ? preferredSelectedId
          : effectiveActive && resp.presets.some((p) => p.id === effectiveActive)
            ? effectiveActive
            : resp.presets[0]?.id || "builtin-default";
      setSelectedId(initialId);

      const sel = resp.presets.find((p) => p.id === initialId) || resp.presets[0];
      if (sel) {
        setEditingPrompts({ ...sel.prompts });
        syncedPresetIdRef.current = sel.id;
      }
    } catch (err: any) {
      setErrorMsg(err.message || "Failed to load prompt presets");
    } finally {
      setLoading(false);
    }
  };

  const loadDataRef = useRef(loadData);
  loadDataRef.current = loadData;

  useEffect(() => {
    void loadDataRef.current();
  }, []);

  useEffect(() => {
    if (activePresetId !== undefined) {
      setCurrentActivePresetId(activePresetId);
    }
  }, [activePresetId]);

  useEffect(() => {
    if (data) {
      const sel = data.presets.find((p) => p.id === selectedId);
      if (sel && syncedPresetIdRef.current !== sel.id) {
        setEditingPrompts({ ...sel.prompts });
        syncedPresetIdRef.current = sel.id;
      }
    }
  }, [selectedId, data]);

  const currentPreset: PromptPresetRecord | undefined = data?.presets.find(
    (p) => p.id === selectedId
  );
  const isBuiltin = currentPreset?.is_builtin ?? false;
  const effectiveActiveId = currentActivePresetId || "builtin-default";
  const isActive = effectiveActiveId === selectedId;
  const permissions = data?.edit_permissions ?? DEFAULT_EDIT_PERMISSIONS;
  const canManageCustom = permissions.can_manage_custom_presets;

  const toggleExpand = (key: string) => {
    setExpandedKeys((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handlePromptChange = (key: string, val: string) => {
    setEditingPrompts((prev) => ({ ...prev, [key]: val }));
  };

  const roleStats: Record<PromptRoleId, RoleStats> = useMemo(() => {
    const initial: Record<PromptRoleId, RoleStats> = {
      storytelling: { promptCount: 0, missingTokenCount: 0, unsavedCount: 0 },
      cognition: { promptCount: 0, missingTokenCount: 0, unsavedCount: 0 },
      wizard: { promptCount: 0, missingTokenCount: 0, unsavedCount: 0 },
    };

    if (!data) return initial;

    for (const meta of data.metadata) {
      if (meta.scope && meta.scope !== "preset") continue;
      const roleId = getRoleForPromptMeta(meta);
      const defaultVal = data.defaults[meta.key] ?? "";
      const isInactive = isPromptOverrideInactive(meta.key, currentPreset);
      const savedVal = isInactive
        ? defaultVal
        : (currentPreset?.prompts[meta.key] ?? defaultVal);
      const templateVal = isInactive
        ? defaultVal
        : (editingPrompts[meta.key] ?? savedVal);
      const warnings = findMissingStructuralTokens(templateVal, defaultVal, meta);
      const hasWarning =
        warnings.missingTags.length > 0 || warnings.missingVariables.length > 0;
      const categoryAllowed = isCategoryEditable(roleId, permissions);
      const isDirty = !isBuiltin && categoryAllowed && templateVal !== savedVal;

      initial[roleId].promptCount += 1;
      if (hasWarning) {
        initial[roleId].missingTokenCount += 1;
      }
      if (isDirty) {
        initial[roleId].unsavedCount += 1;
      }
    }

    return initial;
  }, [data, editingPrompts, currentPreset, isBuiltin, permissions]);

  const lockedRoles: Partial<Record<PromptRoleId, boolean>> = useMemo(
    () => ({
      storytelling: !permissions.storytelling,
      cognition: !permissions.cognition,
      wizard: !permissions.wizard,
    }),
    [permissions]
  );

  const activeRole = useMemo(
    () => PROMPT_ROLES.find((r) => r.id === selectedRoleId) || PROMPT_ROLES[0],
    [selectedRoleId]
  );

  const filteredPrompts = useMemo(() => {
    if (!data) return [];
    return getPromptsForRole(data.metadata, activeRole.id);
  }, [data, activeRole]);

  const handleSavePrompt = async (key: string) => {
    if (!currentPreset || currentPreset.is_builtin) return;
    const templateVal =
      editingPrompts[key] ?? currentPreset.prompts[key] ?? data?.defaults[key] ?? "";
    setSavingKeys((prev) => ({ ...prev, [key]: true }));
    setErrorMsg("");
    try {
      const updated = await api.updatePromptPreset(selectedId, {
        prompts: { [key]: templateVal },
      });
      setData((prev) =>
        prev
          ? {
              ...prev,
              presets: prev.presets.map((p) => (p.id === updated.id ? updated : p)),
            }
          : prev
      );
      setEditingPrompts((prev) => ({
        ...prev,
        [key]: updated.prompts[key] ?? data?.defaults[key] ?? "",
      }));
      setSavedNoticeKeys((prev) => ({ ...prev, [key]: true }));
      setTimeout(() => {
        setSavedNoticeKeys((prev) => ({ ...prev, [key]: false }));
      }, 2500);
    } catch (err: any) {
      setErrorMsg(err.message || `Failed to save prompt "${key}"`);
    } finally {
      setSavingKeys((prev) => ({ ...prev, [key]: false }));
    }
  };

  const handleDiscardPrompt = (key: string) => {
    const savedVal = currentPreset?.prompts[key] ?? data?.defaults[key] ?? "";
    setEditingPrompts((prev) => ({ ...prev, [key]: savedVal }));
  };

  const handleDeletePreset = async () => {
    if (!currentPreset || currentPreset.is_builtin) return;
    if (!confirm(`Delete custom prompt preset "${currentPreset.name}"?`)) {
      return;
    }
    setSavingPreset(true);
    setErrorMsg("");
    try {
      await api.deletePromptPreset(selectedId);
      await loadData("builtin-default");
      setStatusMsg("Preset deleted.");
      setTimeout(() => setStatusMsg(""), 3500);
    } catch (err: any) {
      setErrorMsg(err.message || "Failed to delete preset");
    } finally {
      setSavingPreset(false);
    }
  };

  const handleCreatePreset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newPresetName.trim() || !canManageCustom) return;
    setSavingPreset(true);
    setErrorMsg("");
    try {
      const created = await api.createPromptPreset({
        name: newPresetName.trim(),
        description: newPresetDesc.trim(),
        base_preset_id: selectedId,
      });
      setShowCreateModal(false);
      setNewPresetName("");
      setNewPresetDesc("");
      await loadData(created.id);
      setStatusMsg(`Preset "${created.name}" created.`);
      setTimeout(() => setStatusMsg(""), 3500);
    } catch (err: any) {
      setErrorMsg(err.message || "Failed to create preset");
    } finally {
      setSavingPreset(false);
    }
  };

  const handleSetActive = async () => {
    setSavingPreset(true);
    setErrorMsg("");
    const targetId = selectedId === "builtin-default" ? null : selectedId;
    try {
      if (onActivePresetChanged) {
        await onActivePresetChanged(targetId);
      } else {
        await api.setActivePromptPreset(targetId);
      }
      setCurrentActivePresetId(targetId);
      setStatusMsg(`Preset "${currentPreset?.name}" is now active.`);
      setTimeout(() => setStatusMsg(""), 3500);
    } catch (err: any) {
      setErrorMsg(err.message || "Failed to set active preset");
    } finally {
      setSavingPreset(false);
    }
  };

  if (loading && !data) {
    return (
      <div style={{ padding: "32px 0", textAlign: "center", color: "var(--text-secondary)" }}>
        Loading prompt presets and documentation...
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {statusMsg && (
        <div className="auth-alert auth-alert-success" style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Check size={16} />
          <span>{statusMsg}</span>
        </div>
      )}
      {errorMsg && (
        <div className="auth-alert auth-alert-error" style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <AlertTriangle size={16} />
          <span>{errorMsg}</span>
        </div>
      )}

      {!canManageCustom && (
        <div className="prompt-policy-notice">
          <Lock size={14} />
          <span>
            Server policy currently restricts custom prompt editing to administrators.
            You can still browse templates and switch between built-in presets.
          </span>
        </div>
      )}

      {/* Preset Toolbar */}
      <div className="prompt-preset-toolbar">
        <div className="prompt-preset-toolbar-top">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Sparkles size={18} style={{ color: "var(--accent-amber)" }} />
            <span style={{ fontWeight: 600, fontSize: "0.95rem" }}>Prompt Presets Store</span>
            <InfoTooltip
              placement="bottom"
              align="left"
              text="Built-in presets are read-only templates. Clone any preset to customize system prompts for storytelling, cognition, or creation wizards."
            />
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              type="button"
              className="btn btn-ghost"
              style={{ padding: "6px 12px", fontSize: "0.82rem", display: "flex", alignItems: "center", gap: 6 }}
              disabled={!canManageCustom || savingPreset}
              title={
                !canManageCustom
                  ? "Custom preset creation is restricted by server policy"
                  : undefined
              }
              onClick={() => {
                setNewPresetName(`Copy of ${currentPreset?.name || "Preset"}`);
                setNewPresetDesc(currentPreset?.description || "");
                setShowCreateModal(true);
              }}
            >
              <Plus size={14} />
              Clone / New Preset
            </button>
          </div>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr auto", gap: 10, alignItems: "center" }}>
          <div>
            <label style={{ display: "block", fontSize: "0.78rem", color: "var(--text-secondary)", marginBottom: 4 }}>
              Selected Preset:
            </label>
            <select
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              style={{
                width: "100%",
                background: "var(--bg-panel)",
                border: "1px solid var(--border-subtle)",
                borderRadius: 6,
                padding: "8px 12px",
                color: "var(--text-primary)",
                fontSize: "0.9rem",
              }}
            >
              {data?.presets.map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.name} {preset.is_builtin ? "(Built-in)" : "(Custom)"}
                  {effectiveActiveId === preset.id ? " ★ Active" : ""}
                </option>
              ))}
            </select>
          </div>

          <div style={{ display: "flex", alignItems: "flex-end", gap: 8, height: "100%" }}>
            <button
              type="button"
              className={`btn ${isActive ? "btn-secondary" : "btn-amber"}`}
              style={{ padding: "8px 14px", fontSize: "0.82rem", whiteSpace: "nowrap" }}
              onClick={handleSetActive}
              disabled={savingPreset || isActive}
            >
              {isActive ? "✓ Currently Active" : "Set as Active Preset"}
            </button>

            {!isBuiltin && (
              <button
                type="button"
                className="btn btn-ghost"
                style={{ padding: "8px 12px", fontSize: "0.82rem", color: "var(--accent-rose)" }}
                title="Delete preset"
                onClick={handleDeletePreset}
                disabled={savingPreset}
              >
                <Trash2 size={14} />
              </button>
            )}
          </div>
        </div>

        {currentPreset && (
          <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)", marginTop: 2 }}>
            <span style={{ fontWeight: 500, color: "var(--text-primary)" }}>{currentPreset.name}:</span>{" "}
            {currentPreset.description || "No description provided."}
            {isBuiltin && (
              <span className="prompt-builtin-badge">
                Read-Only Built-in (Clone to Edit)
              </span>
            )}
          </div>
        )}
      </div>

      {/* Role Deck (3 Categories) */}
      <PromptRoleDeck
        selectedRoleId={selectedRoleId}
        onSelectRole={setSelectedRoleId}
        stats={roleStats}
        lockedRoles={lockedRoles}
      />

      {/* Category Lock Notice */}
      {!isBuiltin && !isCategoryEditable(activeRole.id, permissions) && (
        <div className="prompt-policy-notice">
          <Lock size={14} />
          <span>
            Editing <strong>{activeRole.title}</strong> prompts is currently restricted to
            administrators. These templates are shown read-only.
          </span>
        </div>
      )}

      {/* Filtered Prompts Accordion List */}
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {filteredPrompts.map((meta) => {
          const defaultVal = data?.defaults[meta.key] ?? "";
          const isInactive = isPromptOverrideInactive(meta.key, currentPreset);
          const storedVal = currentPreset?.prompts[meta.key] ?? defaultVal;
          const savedVal = isInactive ? defaultVal : storedVal;
          const templateVal = isInactive
            ? defaultVal
            : (editingPrompts[meta.key] ?? savedVal);
          const categoryEditable = isCategoryEditable(meta.category, permissions);
          const readOnly = isBuiltin || !categoryEditable;
          const warnings = findMissingStructuralTokens(templateVal, defaultVal, meta);
          const isDirty = !readOnly && templateVal !== savedVal;

          return (
            <PromptTemplateCard
              key={meta.key}
              meta={meta}
              value={templateVal}
              defaultValue={defaultVal}
              isExpanded={!!expandedKeys[meta.key]}
              onToggleExpand={() => toggleExpand(meta.key)}
              readOnly={readOnly}
              isSaving={!!savingKeys[meta.key]}
              isDirty={isDirty}
              justSaved={!!savedNoticeKeys[meta.key]}
              isLockedByPolicy={!isBuiltin && !categoryEditable}
              isInactiveOverride={isInactive}
              storedInactiveValue={isInactive ? storedVal : undefined}
              warnings={warnings}
              onChange={(val) => handlePromptChange(meta.key, val)}
              onSave={() => handleSavePrompt(meta.key)}
              onDiscard={() => handleDiscardPrompt(meta.key)}
            />
          );
        })}
      </div>

      {/* Create / Clone Modal */}
      {showCreateModal && (
        <div className="modal-backdrop" style={{ zIndex: 9999 }}>
          <div className="modal-panel prompt-create-modal-card">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <h3 style={{ fontSize: "1.1rem", fontWeight: 700 }}>Clone / New Prompt Preset</h3>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => setShowCreateModal(false)}
                style={{ padding: 4 }}
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleCreatePreset} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div>
                <label style={{ display: "block", fontSize: "0.8rem", color: "var(--text-secondary)", marginBottom: 4 }}>
                  Preset Name:
                </label>
                <input
                  type="text"
                  required
                  value={newPresetName}
                  onChange={(e) => setNewPresetName(e.target.value)}
                  placeholder="e.g. Gritty Noir Dialogue"
                  style={{
                    width: "100%",
                    background: "var(--bg-card)",
                    border: "1px solid var(--border-subtle)",
                    borderRadius: 6,
                    padding: "8px 12px",
                    color: "var(--text-primary)",
                  }}
                />
              </div>

              <div>
                <label style={{ display: "block", fontSize: "0.8rem", color: "var(--text-secondary)", marginBottom: 4 }}>
                  Description:
                </label>
                <input
                  type="text"
                  value={newPresetDesc}
                  onChange={(e) => setNewPresetDesc(e.target.value)}
                  placeholder="Optional notes about what this preset is tuned for"
                  style={{
                    width: "100%",
                    background: "var(--bg-card)",
                    border: "1px solid var(--border-subtle)",
                    borderRadius: 6,
                    padding: "8px 12px",
                    color: "var(--text-primary)",
                  }}
                />
              </div>

              <div style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
                Initial templates will be cloned from <strong>{currentPreset?.name}</strong>.
              </div>

              <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 8 }}>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => setShowCreateModal(false)}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn btn-amber"
                  disabled={savingPreset || !newPresetName.trim()}
                >
                  Create Preset
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
