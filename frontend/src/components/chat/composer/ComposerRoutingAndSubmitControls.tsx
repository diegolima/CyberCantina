import React from "react";
import {
  ChevronDown,
  Dices,
  GitBranch,
  Loader2,
  RefreshCw,
  Send,
  Square,
  X,
} from "lucide-react";
import {
  ActiveSlashCommand,
  CampaignRoutingMode,
  DiceMode,
  MechanicsTopicId,
  ModelRoutingConfig,
  TurnNodeRecord,
} from "../../../types";
import { MechanicsHelpButton } from "../../shared/MechanicsHelpButton";
import {
  cycleNextDiceMode,
  formatRouteButtonLabel,
  isComposerSendDisabled,
  isDiceOverrideInvalid,
} from "./composerHelpers";

export interface ComposerRoutingAndSubmitControlsProps {
  showRouteControls: boolean;
  routeMenuOpen: boolean;
  setRouteMenuOpen: React.Dispatch<React.SetStateAction<boolean>>;
  isBusy: boolean;
  campaignRoutingMode: CampaignRoutingMode;
  pinnedRoutingRuleId?: string | null;
  nextTurnRouteOverride?: string | null;
  enabledRoutingRules: ModelRoutingConfig["rules"];
  onChangeCampaignRoutingMode?: (
    mode: CampaignRoutingMode,
    pinnedRuleId?: string | null
  ) => Promise<void> | void;
  onNextTurnRouteOverrideChange?: (ruleId: string | null) => void;
  diceMode: DiceMode;
  setDiceMode: React.Dispatch<React.SetStateAction<DiceMode>>;
  diceOverride: string;
  setDiceOverride: React.Dispatch<React.SetStateAction<string>>;
  hasActiveGates: boolean;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  editingTurn: TurnNodeRecord | null;
  handleCancelEdit: () => void;
  isStreaming: boolean;
  isPhase4Running: boolean;
  onStopTurn?: () => void;
  slashHardError: string | null;
  partySlashWarning: string | null;
  inputText: string;
  activeSlash: ActiveSlashCommand | null;
  totalStagedOptionsCount: number;
}

export const ComposerRoutingAndSubmitControls: React.FC<
  ComposerRoutingAndSubmitControlsProps
> = ({
  showRouteControls,
  routeMenuOpen,
  setRouteMenuOpen,
  isBusy,
  campaignRoutingMode,
  pinnedRoutingRuleId = null,
  nextTurnRouteOverride = null,
  enabledRoutingRules,
  onChangeCampaignRoutingMode,
  onNextTurnRouteOverrideChange,
  diceMode,
  setDiceMode,
  diceOverride,
  setDiceOverride,
  hasActiveGates,
  onOpenMechanicsHelp,
  editingTurn,
  handleCancelEdit,
  isStreaming,
  isPhase4Running,
  onStopTurn,
  slashHardError,
  partySlashWarning,
  inputText,
  activeSlash,
  totalStagedOptionsCount,
}) => {
  const overrideInvalid = isDiceOverrideInvalid(diceMode, diceOverride);
  const sendDisabled = isComposerSendDisabled({
    isBusy,
    slashHardError,
    partySlashWarning,
    inputText,
    activeSlash,
    totalStagedOptionsCount,
    diceMode,
    diceOverride,
  });

  return (
    <div className="composer-footer-right">
      {showRouteControls && (
        <div className="composer-popover-anchor">
          <button
            type="button"
            aria-haspopup="menu"
            aria-expanded={routeMenuOpen}
            aria-label="Situational Route"
            disabled={isBusy}
            className={`btn composer-action-btn composer-route-btn${
              campaignRoutingMode === "pinned" || nextTurnRouteOverride
                ? " composer-route-btn--active"
                : campaignRoutingMode === "off"
                  ? " composer-route-btn--off"
                  : ""
            }`}
            onClick={() => setRouteMenuOpen((prev) => !prev)}
            title="Control campaign model routing (Auto / Off / Pin / Next-turn override)"
          >
            <GitBranch size={12} aria-hidden="true" />
            <span className="composer-action-label">
              {formatRouteButtonLabel({
                nextTurnRouteOverride,
                campaignRoutingMode,
                pinnedRoutingRuleId,
                enabledRoutingRules,
              })}
            </span>
            <ChevronDown size={11} className="composer-action-caret" />
          </button>

          {routeMenuOpen && (
            <div
              className="composer-flyout-menu composer-route-menu"
              role="menu"
            >
              <div className="composer-flyout-header">
                <GitBranch size={11} />
                <span>Campaign Routing Mode</span>
              </div>
              <button
                type="button"
                role="menuitem"
                className={`composer-flyout-item${
                  campaignRoutingMode === "auto" ? " active" : ""
                }`}
                onClick={() => {
                  setRouteMenuOpen(false);
                  void onChangeCampaignRoutingMode?.("auto", null);
                }}
              >
                <div className="composer-flyout-item-text">
                  <strong>Auto</strong>
                  <span>Classify turns &amp; match situational rules</span>
                </div>
              </button>
              <button
                type="button"
                role="menuitem"
                className={`composer-flyout-item${
                  campaignRoutingMode === "off" ? " active" : ""
                }`}
                onClick={() => {
                  setRouteMenuOpen(false);
                  void onChangeCampaignRoutingMode?.("off", null);
                }}
              >
                <div className="composer-flyout-item-text">
                  <strong>Off</strong>
                  <span>Always use Primary Actor in this campaign</span>
                </div>
              </button>
              {enabledRoutingRules.map((rule) => (
                <button
                  key={`pin-${rule.id}`}
                  type="button"
                  role="menuitem"
                  className={`composer-flyout-item${
                    campaignRoutingMode === "pinned" &&
                    pinnedRoutingRuleId === rule.id
                      ? " active"
                      : ""
                  }`}
                  onClick={() => {
                    setRouteMenuOpen(false);
                    void onChangeCampaignRoutingMode?.("pinned", rule.id);
                  }}
                >
                  <div className="composer-flyout-item-text">
                    <strong>Pin: {rule.name}</strong>
                    <span>{rule.actor_profile.model}</span>
                  </div>
                </button>
              ))}

              <div className="composer-flyout-header">
                <span>One-Shot Next Turn Override</span>
              </div>
              {nextTurnRouteOverride && (
                <button
                  type="button"
                  role="menuitem"
                  className="composer-flyout-item"
                  onClick={() => {
                    setRouteMenuOpen(false);
                    onNextTurnRouteOverrideChange?.(null);
                  }}
                >
                  <div className="composer-flyout-item-text">
                    <strong>Clear Next-Turn Override</strong>
                    <span>Resume normal campaign mode</span>
                  </div>
                </button>
              )}
              <button
                type="button"
                role="menuitem"
                className={`composer-flyout-item${
                  nextTurnRouteOverride === "primary" ? " active" : ""
                }`}
                onClick={() => {
                  setRouteMenuOpen(false);
                  onNextTurnRouteOverrideChange?.("primary");
                }}
              >
                <div className="composer-flyout-item-text">
                  <strong>Next turn: Primary Model</strong>
                  <span>Force primary model once</span>
                </div>
              </button>
              {enabledRoutingRules.map((rule) => (
                <button
                  key={`once-${rule.id}`}
                  type="button"
                  role="menuitem"
                  className={`composer-flyout-item${
                    nextTurnRouteOverride === rule.id ? " active" : ""
                  }`}
                  onClick={() => {
                    setRouteMenuOpen(false);
                    onNextTurnRouteOverrideChange?.(rule.id);
                  }}
                >
                  <div className="composer-flyout-item-text">
                    <strong>Next turn: {rule.name}</strong>
                    <span>Force rule once ({rule.actor_profile.model})</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Dice Mode Toggle & Override Input */}
      <button
        type="button"
        className={`btn btn-dice-toggle btn-dice-toggle--${diceMode}`}
        onClick={() => {
          setDiceMode((prev) => {
            const { nextMode, clearOverride } = cycleNextDiceMode(
              prev,
              hasActiveGates
            );
            if (clearOverride) {
              setDiceOverride("");
            }
            return nextMode;
          });
        }}
        title={
          hasActiveGates
            ? "Dice Mode: Auto or Forced (Disabled locked while gate choices are active)"
            : "Dice Mode: Click to cycle between auto, forced, and disabled"
        }
      >
        <Dices size={13} />
        <span>{diceMode}</span>
      </button>
      <MechanicsHelpButton
        topicId="dice-modes"
        label="d20 Modes & Checks"
        onOpenHelp={onOpenMechanicsHelp}
      />

      {diceMode === "forced" && (
        <input
          type="number"
          min={1}
          max={20}
          placeholder="rnd"
          value={diceOverride}
          onChange={(e) => setDiceOverride(e.target.value)}
          className={`field-input composer-dice-override-input ${
            overrideInvalid ? "dice-input-invalid" : ""
          }`}
          title="Manual d20 roll (1-20), or blank for forced random"
        />
      )}

      {/* Cancel Edit Button (when editing) */}
      {editingTurn && (
        <button
          type="button"
          className="btn composer-cancel-btn"
          aria-label="Cancel editing"
          onClick={handleCancelEdit}
          title="Cancel editing and restore previous draft (Escape)"
        >
          <X size={13} />
          <span className="composer-action-label">Cancel</span>
        </button>
      )}

      {/* Stop (Phases 1-4), Finalizing (Phase 5), or Send / Save & Swipe Button */}
      {isStreaming && onStopTurn ? (
        <button
          key="composer-stop"
          type="button"
          className="btn composer-stop-btn"
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            onStopTurn();
          }}
          title="Stop generating turn"
        >
          <Square size={12} />
          <span>Stop</span>
        </button>
      ) : (
        <button
          key="composer-send"
          type="submit"
          className="btn btn-amber composer-send-btn"
          disabled={sendDisabled}
          title={
            isPhase4Running
              ? "Finalizing world & character updates…"
              : editingTurn
              ? "Save modifications and generate a new swipe branch (Enter)"
              : "Send turn (Enter)"
          }
        >
          {isPhase4Running ? (
            <>
              <Loader2 size={13} className="spin" />
              <span>Finalizing…</span>
            </>
          ) : editingTurn ? (
            <>
              <RefreshCw size={13} className={isBusy ? "spinning" : ""} />
              <span>
                Save<span className="composer-action-label"> &amp; Swipe</span>
              </span>
            </>
          ) : (
            <>
              <Send size={14} />
              <span>Send</span>
            </>
          )}
        </button>
      )}
    </div>
  );
};
