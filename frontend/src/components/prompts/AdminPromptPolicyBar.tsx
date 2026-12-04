import React from "react";
import { Save, Shield } from "lucide-react";
import type { AppSettings } from "../../types";
import { InfoTooltip } from "../shared/InfoTooltip";

export interface AdminPromptPolicyBarProps {
  appSettingsForm: AppSettings | null;
  setAppSettingsForm: React.Dispatch<React.SetStateAction<AppSettings | null>>;
  savingSettings: boolean;
  handleSaveSettings: (e: React.FormEvent) => Promise<void> | void;
  singleUserMode: boolean;
}

export const AdminPromptPolicyBar: React.FC<AdminPromptPolicyBarProps> = ({
  appSettingsForm,
  setAppSettingsForm,
  savingSettings,
  handleSaveSettings,
  singleUserMode,
}) => {
  if (singleUserMode || !appSettingsForm) {
    return null;
  }

  const allowStorytelling = Boolean(appSettingsForm.allow_user_prompt_storytelling ?? true);
  const allowCognition = Boolean(appSettingsForm.allow_user_prompt_cognition ?? false);
  const allowWizards = Boolean(appSettingsForm.allow_user_prompt_wizards ?? false);

  return (
    <form
      onSubmit={handleSaveSettings}
      className="ui-section-card ui-section-card--compact prompt-policy-bar"
    >
      <div className="prompt-policy-bar-header">
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Shield size={15} color="var(--accent-cyan)" />
          <span style={{ fontWeight: 600, fontSize: "0.86rem" }}>
            Standard User Prompt Editing Policy
          </span>
          <InfoTooltip
            align="left"
            text="Controls which Prompt Preset categories non-admin users may edit or apply from custom presets. Built-in presets and administrator accounts always have full access."
          />
        </div>
        <button
          type="submit"
          className="btn btn-amber btn-xs"
          disabled={savingSettings}
        >
          <Save size={13} />
          <span>{savingSettings ? "Saving..." : "Save Policy"}</span>
        </button>
      </div>

      <div className="prompt-policy-toggles">
        <label className="prompt-policy-toggle-item">
          <input
            type="checkbox"
            checked={allowStorytelling}
            onChange={(e) =>
              setAppSettingsForm((prev) =>
                prev
                  ? { ...prev, allow_user_prompt_storytelling: e.target.checked }
                  : prev
              )
            }
          />
          <span>Storytelling</span>
        </label>

        <label className="prompt-policy-toggle-item">
          <input
            type="checkbox"
            checked={allowCognition}
            onChange={(e) =>
              setAppSettingsForm((prev) =>
                prev
                  ? { ...prev, allow_user_prompt_cognition: e.target.checked }
                  : prev
              )
            }
          />
          <span>Cognition</span>
        </label>

        <label className="prompt-policy-toggle-item">
          <input
            type="checkbox"
            checked={allowWizards}
            onChange={(e) =>
              setAppSettingsForm((prev) =>
                prev
                  ? { ...prev, allow_user_prompt_wizards: e.target.checked }
                  : prev
              )
            }
          />
          <span>Wizards</span>
        </label>
      </div>
    </form>
  );
};
