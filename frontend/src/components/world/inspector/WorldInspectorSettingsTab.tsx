import React from "react";
import type {
  CampaignWorldSettings,
  CodexReturnTarget,
  MechanicsTopicId,
  WorldGlobalRules,
} from "../../../types";
import type { WorldTab } from "../../../types/appShell";
import { MechanicsHelpButton } from "../../shared/MechanicsHelpButton";

export interface WorldInspectorSettingsTabProps {
  activeTab: WorldTab;
  isCampaignMode: boolean;
  isMutatingLocked: boolean;
  savingGmToggle: boolean;
  globalRules: WorldGlobalRules;
  campaignWorldSettings?: CampaignWorldSettings;
  campaignDescribeFirstVisit: boolean;
  campaignAutoSpawnOnSearchCrit: boolean;
  campaignAutoExtractPartyRoutines: boolean;
  campaignAutoExtractAppointments?: boolean;
  campaignRemoteCommsEnabled?: boolean;
  campaignRemoteCommsMedium?: string;
  campaignUnlockLore: boolean;
  onChangeCampaignDescribeFirstVisit: (val: boolean) => void;
  onChangeCampaignAutoSpawnOnSearchCrit: (val: boolean) => void;
  onChangeCampaignAutoExtractPartyRoutines: (val: boolean) => void;
  onChangeCampaignAutoExtractAppointments?: (val: boolean) => void;
  onChangeCampaignRemoteCommsEnabled?: (val: boolean) => void;
  onChangeCampaignRemoteCommsMedium?: (val: string) => void;
  onChangeGlobalRules: (rules: WorldGlobalRules) => void;
  onToggleUnlockLore: (val: boolean) => Promise<void>;
  onMarkDirty: () => void;
  onOpenInternalMechanicsHelp: (
    topicId: MechanicsTopicId,
    returnTarget: CodexReturnTarget
  ) => void;
}

export const WorldInspectorSettingsTab: React.FC<
  WorldInspectorSettingsTabProps
> = ({
  activeTab,
  isCampaignMode,
  isMutatingLocked,
  savingGmToggle,
  globalRules,
  campaignWorldSettings,
  campaignDescribeFirstVisit,
  campaignAutoSpawnOnSearchCrit,
  campaignAutoExtractPartyRoutines,
  campaignAutoExtractAppointments = false,
  campaignRemoteCommsEnabled = true,
  campaignRemoteCommsMedium = "",
  campaignUnlockLore,
  onChangeCampaignDescribeFirstVisit,
  onChangeCampaignAutoSpawnOnSearchCrit,
  onChangeCampaignAutoExtractPartyRoutines,
  onChangeCampaignAutoExtractAppointments,
  onChangeCampaignRemoteCommsEnabled,
  onChangeCampaignRemoteCommsMedium,
  onChangeGlobalRules,
  onToggleUnlockLore,
  onMarkDirty,
  onOpenInternalMechanicsHelp,
}) => (
  <div
    style={{
      display: activeTab === "settings" ? "flex" : "none",
      flexDirection: "column",
      gap: 14,
    }}
  >
    <div
      style={{
        fontSize: "0.76rem",
        color: "var(--text-secondary)",
        background: "var(--bg-card)",
        padding: "9px 12px",
        borderRadius: 6,
        border: "1px solid var(--border-subtle)",
        lineHeight: 1.45,
      }}
    >
      {isCampaignMode
        ? "These settings apply strictly to this running campaign starting from future arrivals. They never modify the base world or rewrite earlier turns."
        : "Default world settings inherited when launching new campaigns. Updating this toggle never alters already running campaigns."}
    </div>

    {isCampaignMode && (
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 12,
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 8,
          padding: "12px 14px",
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <span
            style={{
              fontWeight: 600,
              fontSize: "0.85rem",
              color: "var(--text-primary)",
            }}
          >
            Narrative Voice (Locked)
          </span>
          <span
            style={{
              fontSize: "0.76rem",
              color: "var(--text-secondary)",
              lineHeight: 1.45,
            }}
          >
            Selected when this campaign launched and kept fixed across all turns.
          </span>
        </div>
        <span className="badge" style={{ flexShrink: 0 }}>
          {campaignWorldSettings?.narrative_voice === "storyteller"
            ? "3rd-Person Storyteller"
            : "1st-Person In-Character"}
        </span>
      </div>
    )}

    <label
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 10,
        background: "var(--bg-card)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 8,
        padding: "12px 14px",
        cursor: isCampaignMode && isMutatingLocked ? "not-allowed" : "pointer",
        opacity: isCampaignMode && isMutatingLocked ? 0.65 : 1,
      }}
    >
      <input
        type="checkbox"
        style={{ marginTop: 3 }}
        disabled={isCampaignMode && isMutatingLocked}
        checked={
          isCampaignMode
            ? campaignDescribeFirstVisit
            : globalRules.describe_on_first_visit ?? true
        }
        onChange={(e) => {
          const nextVal = e.target.checked;
          if (isCampaignMode) {
            onChangeCampaignDescribeFirstVisit(nextVal);
          } else {
            onChangeGlobalRules({
              ...globalRules,
              describe_on_first_visit: nextVal,
            });
          }
          onMarkDirty();
        }}
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <span
          style={{
            fontWeight: 600,
            fontSize: "0.85rem",
            color: "var(--text-primary)",
          }}
        >
          Describe on First Visit
        </span>
        <span
          style={{
            fontSize: "0.76rem",
            color: "var(--text-secondary)",
            lineHeight: 1.45,
          }}
        >
          Automatically show collapsible atmospheric description cards from the world map when arriving at unvisited locations or containers—without extra LLM calls or context overhead.
        </span>
      </div>
    </label>

    <label
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 10,
        background: "var(--bg-card)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 8,
        padding: "12px 14px",
        cursor: isCampaignMode && isMutatingLocked ? "not-allowed" : "pointer",
        opacity: isCampaignMode && isMutatingLocked ? 0.6 : 1,
      }}
    >
      <input
        type="checkbox"
        style={{ marginTop: 3 }}
        disabled={isCampaignMode && isMutatingLocked}
        checked={
          isCampaignMode
            ? campaignAutoSpawnOnSearchCrit
            : Boolean(globalRules.auto_spawn_props_on_search_crit)
        }
        onChange={(e) => {
          const nextVal = e.target.checked;
          if (isCampaignMode) {
            onChangeCampaignAutoSpawnOnSearchCrit(nextVal);
          } else {
            onChangeGlobalRules({
              ...globalRules,
              auto_spawn_props_on_search_crit: nextVal,
            });
          }
          onMarkDirty();
        }}
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <span
          style={{
            fontWeight: 600,
            fontSize: "0.85rem",
            color: "var(--text-primary)",
          }}
        >
          Auto-spawn situational props on /search Critical Success
        </span>
        <span
          style={{
            fontSize: "0.76rem",
            color: "var(--text-secondary)",
            lineHeight: 1.45,
          }}
        >
          Off by default. On an unpinned Critical Success (d20 + bonus &gt;= 20 or natural 20) from /search in a room with 0 uncollected props, creates up to 1 bounded utility prop (clue, mundane tool, minor consumable, or improvised aid — never weapons, currencies, or master keys) once per room.
        </span>
      </div>
    </label>

    <label
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 10,
        background: "var(--bg-card)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 8,
        padding: "12px 14px",
        cursor: isCampaignMode && isMutatingLocked ? "not-allowed" : "pointer",
        opacity: isCampaignMode && isMutatingLocked ? 0.6 : 1,
      }}
    >
      <input
        type="checkbox"
        style={{ marginTop: 3 }}
        disabled={isCampaignMode && isMutatingLocked}
        checked={
          isCampaignMode
            ? campaignAutoExtractPartyRoutines
            : Boolean(globalRules.auto_extract_party_routines)
        }
        onChange={(e) => {
          const nextVal = e.target.checked;
          if (isCampaignMode) {
            onChangeCampaignAutoExtractPartyRoutines(nextVal);
          } else {
            onChangeGlobalRules({
              ...globalRules,
              auto_extract_party_routines: nextVal,
            });
          }
          onMarkDirty();
        }}
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <span
          style={{
            fontWeight: 600,
            fontSize: "0.85rem",
            color: "var(--text-primary)",
          }}
        >
          Auto-extract routines when NPC parties form
        </span>
        <span
          style={{
            fontSize: "0.76rem",
            color: "var(--text-secondary)",
            lineHeight: 1.45,
          }}
        >
          Off by default. When a new off-screen NPC party forms (or splits from the player party without an active plan), runs one Clerk extraction pass to infer a grounded daily routine or route from the turn context.
        </span>
      </div>
    </label>

    <label
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 10,
        background: "var(--bg-card)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 8,
        padding: "12px 14px",
        cursor: isCampaignMode && isMutatingLocked ? "not-allowed" : "pointer",
        opacity: isCampaignMode && isMutatingLocked ? 0.6 : 1,
      }}
    >
      <input
        type="checkbox"
        style={{ marginTop: 3 }}
        disabled={isCampaignMode && isMutatingLocked}
        checked={
          isCampaignMode
            ? campaignAutoExtractAppointments
            : Boolean(globalRules.auto_extract_appointments)
        }
        onChange={(e) => {
          const nextVal = e.target.checked;
          if (isCampaignMode) {
            onChangeCampaignAutoExtractAppointments?.(nextVal);
          } else {
            onChangeGlobalRules({
              ...globalRules,
              auto_extract_appointments: nextVal,
            });
          }
          onMarkDirty();
        }}
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <span
          style={{
            fontWeight: 600,
            fontSize: "0.85rem",
            color: "var(--text-primary)",
          }}
        >
          Auto-extract appointments from dialogue
        </span>
        <span
          style={{
            fontSize: "0.76rem",
            color: "var(--text-secondary)",
            lineHeight: 1.45,
          }}
        >
          Off by default. When enabled on a parseable world clock, inspects co-present dialogue that signals a scheduled commitment, reschedule, or cancellation and updates one-time appointments automatically.
        </span>
      </div>
    </label>

    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 10,
        background: "var(--bg-card)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 8,
        padding: "12px 14px",
        opacity: isCampaignMode && isMutatingLocked ? 0.6 : 1,
      }}
    >
      <label
        style={{
          display: "flex",
          alignItems: "flex-start",
          gap: 10,
          cursor: isCampaignMode && isMutatingLocked ? "not-allowed" : "pointer",
        }}
      >
        <input
          type="checkbox"
          style={{ marginTop: 3 }}
          disabled={isCampaignMode && isMutatingLocked}
          checked={
            isCampaignMode
              ? campaignRemoteCommsEnabled
              : (globalRules.remote_comms_enabled ?? true)
          }
          onChange={(e) => {
            const nextVal = e.target.checked;
            if (isCampaignMode) {
              onChangeCampaignRemoteCommsEnabled?.(nextVal);
            } else {
              onChangeGlobalRules({
                ...globalRules,
                remote_comms_enabled: nextVal,
              });
            }
            onMarkDirty();
          }}
        />
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <span
            style={{
              fontWeight: 600,
              fontSize: "0.85rem",
              color: "var(--text-primary)",
            }}
          >
            Remote Comms (@Character off-site calls)
          </span>
          <span
            style={{
              fontSize: "0.76rem",
              color: "var(--text-secondary)",
              lineHeight: 1.45,
            }}
          >
            Enabled by default. Allows contacting off-site or traveling characters via @Name: for isolated comms-channel cognition, prose replies, social rolls, memories, and scheduled calls without moving them into the room. Turn off for pre-radio/unwired worlds.
          </span>
        </div>
      </label>
      <div style={{ display: "flex", flexDirection: "column", gap: 4, paddingLeft: 24 }}>
        <label
          htmlFor="world-remote-comms-medium"
          style={{
            fontSize: "0.78rem",
            fontWeight: 600,
            color: "var(--text-secondary)",
          }}
        >
          Comms Medium Label (optional, max 60 chars)
        </label>
        <input
          id="world-remote-comms-medium"
          type="text"
          className="field-input"
          maxLength={60}
          disabled={
            (isCampaignMode && isMutatingLocked) ||
            !(isCampaignMode
              ? campaignRemoteCommsEnabled
              : (globalRules.remote_comms_enabled ?? true))
          }
          placeholder="e.g. encrypted commlink, brass speaking-tube, sending stone"
          value={
            isCampaignMode
              ? campaignRemoteCommsMedium
              : (globalRules.remote_comms_medium ?? "")
          }
          onChange={(e) => {
            const nextMedium = e.target.value.slice(0, 60);
            if (isCampaignMode) {
              onChangeCampaignRemoteCommsMedium?.(nextMedium);
            } else {
              onChangeGlobalRules({
                ...globalRules,
                remote_comms_medium: nextMedium,
              });
            }
            onMarkDirty();
          }}
        />
      </div>
    </div>

    <label
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 10,
        background: "var(--bg-card)",
        border:
          isCampaignMode && campaignUnlockLore
            ? "1px solid rgba(245, 158, 11, 0.5)"
            : "1px solid var(--border-subtle)",
        borderRadius: 8,
        padding: "12px 14px",
        cursor:
          !isCampaignMode || isMutatingLocked || savingGmToggle
            ? "not-allowed"
            : "pointer",
        opacity: !isCampaignMode || isMutatingLocked || savingGmToggle ? 0.6 : 1,
      }}
    >
      <input
        type="checkbox"
        style={{ marginTop: 3 }}
        disabled={!isCampaignMode || isMutatingLocked || savingGmToggle}
        checked={isCampaignMode ? campaignUnlockLore : false}
        onChange={(e) => void onToggleUnlockLore(e.target.checked)}
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 4, flex: 1 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 6,
          }}
        >
          <span
            style={{
              fontWeight: 600,
              fontSize: "0.85rem",
              color: "var(--text-primary)",
            }}
          >
            Unlock Lore &amp; Secrets (GM Mode)
          </span>
          <MechanicsHelpButton
            topicId="gm-mode"
            label="Unlock Lore & Secrets (GM Mode)"
            onOpenHelp={(topicId) =>
              onOpenInternalMechanicsHelp(topicId, {
                kind: "tab",
                tab: "settings",
                label: "World Settings",
              })
            }
          />
        </div>
        {isCampaignMode ? (
          <>
            <span
              style={{
                fontSize: "0.76rem",
                color: "var(--text-secondary)",
                lineHeight: 1.45,
              }}
            >
              Reveals all hidden location/container secrets in the Codex and Map Inspector (UI-only—AI characters still follow in-game discovery rules) and unlocks adding, editing, or deleting lore in the Codex, Locations, L1 Containers, visited location details, and Story Major Events.
            </span>
            <span
              style={{
                fontSize: "0.72rem",
                color: "var(--accent-amber)",
                lineHeight: 1.45,
              }}
            >
              Tip: Lore changes apply only to this campaign from the current turn onward and never alter the base world. If you branch or rewind to an earlier turn (e.g., branching from Turn 4 after editing at Turn 8), later lore edits will not appear on that branch.
            </span>
          </>
        ) : (
          <span
            style={{
              fontSize: "0.76rem",
              color: "var(--text-muted)",
              lineHeight: 1.45,
            }}
          >
            Campaign-only GM override. Disabled in World Edit mode because all world lore and secrets are already visible and editable here.
          </span>
        )}
      </div>
    </label>
  </div>
);
