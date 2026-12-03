import React from "react";
import { Clock, Edit3, GitBranch, Send, Sparkles, X } from "lucide-react";
import {
  ActiveSlashCommand,
  CharacterChoiceOption,
  CharacterChoiceSet,
  CharacterRecord,
  ChoicePreviewResponse,
  ComposerTrayId,
  DiceMode,
  MechanicsTopicId,
  NarrativeMode,
  TurnNodeRecord,
  TurnRoutingDecision,
} from "../../../types";
import type { SlashCommandAvailabilityContext } from "../../../utils/slashCommands";
import { DirectorChoicesDrawer } from "../DirectorChoicesDrawer";
import { SlashHelpTray } from "../SlashHelpTray";
import { formatStickyRouteStatusText } from "../routingHelpers";
import { PASS_TIME_DURATION_PRESETS } from "./composerHelpers";

export interface ComposerDrawersProps {
  isGmActive: boolean;
  editingTurn: TurnNodeRecord | null;
  activeTray: ComposerTrayId;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  customDirectiveText: string;
  setCustomDirectiveText: React.Dispatch<React.SetStateAction<string>>;
  isBusy: boolean;
  handleInvokeNarrator: (
    mode: NarrativeMode,
    customText?: string,
    elapsedMinutes?: number
  ) => void;
  handleSendCustomDirective: () => void;
  presentCharacters: CharacterRecord[];
  stagedChoices: Record<string, CharacterChoiceSet>;
  activeChoiceCharId: string;
  setActiveChoiceCharId: React.Dispatch<React.SetStateAction<string>>;
  activeCharRecord: CharacterRecord | undefined;
  totalStagedOptionsCount: number;
  diceMode: DiceMode;
  choicePreview: ChoicePreviewResponse | null;
  handleClearAllChoices: () => void;
  handleClearCharChoices: (charId: string) => void;
  handleSetDC: (charId: string, dc: number) => void;
  handleAddOption: (charId: string) => void;
  handleUpdateOption: (
    charId: string,
    optId: string,
    patch: Partial<CharacterChoiceOption>
  ) => void;
  handleRemoveOption: (charId: string, optId: string) => void;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
  effectiveSlashAvailability: SlashCommandAvailabilityContext;
  onInsertSlashFromHelp?: (cmd: ActiveSlashCommand) => void;
  activeStickyRouting?: TurnRoutingDecision | null;
  releaseStickyPending?: boolean;
  onReleaseStickyRoute?: () => void;
  onUndoReleaseStickyRoute?: () => void;
}

export const ComposerDrawers: React.FC<ComposerDrawersProps> = ({
  isGmActive,
  editingTurn,
  activeTray,
  setActiveTray,
  customDirectiveText,
  setCustomDirectiveText,
  isBusy,
  handleInvokeNarrator,
  handleSendCustomDirective,
  presentCharacters,
  stagedChoices,
  activeChoiceCharId,
  setActiveChoiceCharId,
  activeCharRecord,
  totalStagedOptionsCount,
  diceMode,
  choicePreview,
  handleClearAllChoices,
  handleClearCharChoices,
  handleSetDC,
  handleAddOption,
  handleUpdateOption,
  handleRemoveOption,
  onOpenMechanicsHelp,
  effectiveSlashAvailability,
  onInsertSlashFromHelp,
  activeStickyRouting = null,
  releaseStickyPending = false,
  onReleaseStickyRoute,
  onUndoReleaseStickyRoute,
}) => {
  if (isGmActive) {
    return null;
  }

  return (
    <>
      {/* Active Edit Mode Banner */}
      {editingTurn && (
        <div className="composer-editing-banner">
          <Edit3 size={13} color="var(--accent-amber)" />
          <span>
            Editing <strong>Last Turn</strong> — changes will generate a new swipe branch
          </span>
        </div>
      )}

      {/* Quick Duration Picker Bar */}
      {activeTray === "pass_time" && (
        <div className="narrator-duration-picker">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
            <span
              style={{
                fontSize: "0.74rem",
                color: "var(--accent-amber)",
                fontWeight: 600,
                display: "flex",
                alignItems: "center",
                gap: 5,
              }}
            >
              <Clock size={13} />
              How much in-game time should elapse without player actions?
            </span>
            <button
              type="button"
              className="btn"
              style={{ padding: "1px 6px", border: "none" }}
              onClick={() => setActiveTray("none")}
            >
              <X size={12} />
            </button>
          </div>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            {PASS_TIME_DURATION_PRESETS.map((preset) => (
              <button
                key={preset.label}
                type="button"
                className="btn btn-duration"
                onClick={() =>
                  handleInvokeNarrator(
                    "advance",
                    preset.customText,
                    preset.elapsedMinutes
                  )
                }
              >
                {preset.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Custom Director Directive Drawer */}
      {activeTray === "custom_directive" && (
        <div className="narrator-directive-box">
          <div className="narrator-directive-header">
            <Sparkles size={13} color="var(--accent-amber)" />
            <span>Direct the Neutral Narrator</span>
            <span style={{ fontSize: "0.72rem", color: "var(--text-muted)", marginLeft: "auto" }}>
              Objective, sensory, or atmospheric focus
            </span>
            <button
              type="button"
              className="btn"
              style={{ padding: "2px 6px", border: "none" }}
              onClick={() => setActiveTray("none")}
            >
              <X size={12} />
            </button>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <input
              type="text"
              className="field-input"
              autoFocus
              placeholder="What should the narrator focus on? (e.g. 'A sudden tremor shakes the catwalk', 'Describe the rain starting outside')..."
              value={customDirectiveText}
              onChange={(e) => setCustomDirectiveText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && customDirectiveText.trim() && !isBusy) {
                  e.preventDefault();
                  handleSendCustomDirective();
                } else if (e.key === "Escape") {
                  setActiveTray("none");
                }
              }}
            />
            <button
              type="button"
              className="btn btn-amber"
              style={{
                padding: "3px 14px",
                whiteSpace: "nowrap",
                display: "flex",
                alignItems: "center",
                gap: 5,
              }}
              disabled={isBusy || !customDirectiveText.trim()}
              onClick={handleSendCustomDirective}
            >
              <Send size={12} />
              Invoke
            </button>
          </div>
        </div>
      )}

      {/* Director Guided Choices Drawer */}
      {activeTray === "choices" && (
        <DirectorChoicesDrawer
          presentCharacters={presentCharacters}
          stagedChoices={stagedChoices}
          activeChoiceCharId={activeChoiceCharId}
          setActiveChoiceCharId={setActiveChoiceCharId}
          activeCharRecord={activeCharRecord}
          totalStagedOptionsCount={totalStagedOptionsCount}
          diceMode={diceMode}
          choicePreview={choicePreview}
          onClearAll={handleClearAllChoices}
          onClearChar={handleClearCharChoices}
          onSetDC={handleSetDC}
          onAddOption={handleAddOption}
          onUpdateOption={handleUpdateOption}
          onRemoveOption={handleRemoveOption}
          onClose={() => setActiveTray("none")}
          onOpenMechanicsHelp={onOpenMechanicsHelp}
        />
      )}

      {/* Slash Commands /help Reference Tray */}
      {activeTray === "slash_help" && (
        <SlashHelpTray
          availabilityContext={effectiveSlashAvailability}
          onInsertCommand={(cmd) => onInsertSlashFromHelp?.(cmd)}
          onClose={() => setActiveTray("none")}
        />
      )}

      {/* Active Sticky Route Banner */}
      {!editingTurn && (activeStickyRouting || releaseStickyPending) && (
        <div className="composer-sticky-route-bar" role="status">
          <div className="composer-sticky-route-info">
            <GitBranch size={13} aria-hidden="true" />
            <span>
              {releaseStickyPending
                ? "Next turn will return to Primary model"
                : activeStickyRouting
                  ? formatStickyRouteStatusText(activeStickyRouting)
                  : ""}
            </span>
          </div>
          {releaseStickyPending ? (
            <button
              type="button"
              className="btn composer-sticky-route-btn"
              onClick={() => onUndoReleaseStickyRoute?.()}
            >
              Keep Route
            </button>
          ) : (
            <button
              type="button"
              className="btn composer-sticky-route-btn"
              onClick={() => onReleaseStickyRoute?.()}
            >
              Return to Primary
            </button>
          )}
        </div>
      )}
    </>
  );
};
