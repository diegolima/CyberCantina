import React, { useState } from "react";
import { ShieldAlert, Sparkles } from "lucide-react";
import { api } from "../../api";
import type { AppSettings } from "../../types";
import { PromptPresetsManager } from "../PromptPresetsManager";
import { AdminPromptPolicyBar } from "./AdminPromptPolicyBar";
import { AdminSystemPromptsPanel } from "./AdminSystemPromptsPanel";

export type AdminPromptsSubTab = "presets" | "system";

export interface AdminPromptsTabProps {
  appSettingsForm: AppSettings | null;
  setAppSettingsForm: React.Dispatch<React.SetStateAction<AppSettings | null>>;
  savingSettings: boolean;
  handleSaveSettings: (e: React.FormEvent) => Promise<void> | void;
  singleUserMode: boolean;
  onOverlayOpenChange?: (isOpen: boolean) => void;
}

export const AdminPromptsTab: React.FC<AdminPromptsTabProps> = ({
  appSettingsForm,
  setAppSettingsForm,
  savingSettings,
  handleSaveSettings,
  singleUserMode,
  onOverlayOpenChange,
}) => {
  const [subTab, setSubTab] = useState<AdminPromptsSubTab>("presets");
  const [hasUnsavedSystemDrafts, setHasUnsavedSystemDrafts] = useState(false);

  const handleSwitchSubTab = (next: AdminPromptsSubTab) => {
    if (next === subTab) return;
    if (
      subTab === "system" &&
      hasUnsavedSystemDrafts &&
      !confirm("Switch tabs? Unsaved system prompt edits will be discarded and editing will re-lock.")
    ) {
      return;
    }
    setHasUnsavedSystemDrafts(false);
    setSubTab(next);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="admin-prompts-subtabs" role="tablist" aria-label="Prompt Management Sections">
        <button
          type="button"
          role="tab"
          aria-selected={subTab === "presets"}
          className={`btn btn-ghost btn-xs admin-prompts-subtab-btn ${subTab === "presets" ? "is-active" : ""}`}
          onClick={() => handleSwitchSubTab("presets")}
        >
          <Sparkles size={13} />
          <span>Presets &amp; Permissions</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={subTab === "system"}
          className={`btn btn-ghost btn-xs admin-prompts-subtab-btn ${subTab === "system" ? "is-active" : ""}`}
          onClick={() => handleSwitchSubTab("system")}
        >
          <ShieldAlert size={13} />
          <span>System Prompts (Advanced)</span>
        </button>
      </div>

      {subTab === "presets" ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <AdminPromptPolicyBar
            appSettingsForm={appSettingsForm}
            setAppSettingsForm={setAppSettingsForm}
            savingSettings={savingSettings}
            handleSaveSettings={handleSaveSettings}
            singleUserMode={singleUserMode}
          />
          <PromptPresetsManager
            onActivePresetChanged={async (presetId) => {
              await api.setActivePromptPreset(presetId);
            }}
          />
        </div>
      ) : (
        <AdminSystemPromptsPanel
          onOverlayOpenChange={onOverlayOpenChange}
          onDirtyChange={setHasUnsavedSystemDrafts}
        />
      )}
    </div>
  );
};
