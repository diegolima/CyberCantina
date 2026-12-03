import React, { useEffect, useRef } from "react";
import { User, Radio, Sparkles } from "lucide-react";
import { CharacterRecord } from "../types";
import {
  buildMentionPickerItems,
  type MentionPickerMode,
} from "../utils/mentions";

export interface CharacterMentionPickerProps {
  isOpen: boolean;
  filterText: string;
  characters: CharacterRecord[];
  presentCharacterIds: string[];
  selectedIndex: number;
  mode?: MentionPickerMode;
  onSelect: (character: CharacterRecord) => void;
  onSelectNarrator?: () => void;
  onClose: () => void;
  position?: { top: number; left: number };
}

export const CharacterMentionPicker: React.FC<CharacterMentionPickerProps> = ({
  isOpen,
  filterText,
  characters,
  presentCharacterIds,
  selectedIndex,
  mode = "whisper",
  onSelect,
  onSelectNarrator,
  onClose,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const items = buildMentionPickerItems(characters, filterText, mode);

  useEffect(() => {
    const handleOutsideClick = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        onClose();
      }
    };
    if (isOpen) {
      document.addEventListener("mousedown", handleOutsideClick);
    }
    return () => {
      document.removeEventListener("mousedown", handleOutsideClick);
    };
  }, [isOpen, onClose]);

  if (!isOpen || items.length === 0) {
    return null;
  }

  return (
    <div className="ui-popover mention-picker-popover" ref={containerRef}>
      <div className="mention-picker-header">
        <span className="mention-picker-title">
          {mode === "party_invite"
            ? "Invite to Party"
            : mode === "party_kick"
            ? "Remove from Party"
            : mode === "narrator_only"
            ? "Prose Guidance"
            : "Whisper or Steer Prose"}
        </span>
        <span className="mention-picker-shortcut">Tab or Enter to select</span>
      </div>
      <div className="mention-picker-list">
        {items.map((item, idx) => {
          const isSelected = idx === selectedIndex;
          if (item.kind === "narrator") {
            return (
              <div
                key="__narrator_guidance__"
                className={`mention-picker-item mention-picker-item--narrator ${
                  isSelected ? "selected" : ""
                }`}
                onMouseDown={(e) => {
                  e.preventDefault();
                  onSelectNarrator?.();
                }}
              >
                <div className="mention-picker-avatar mention-picker-avatar--narrator">
                  <Sparkles size={13} />
                </div>
                <div className="mention-picker-info">
                  <div className="mention-picker-name-row">
                    <span className="mention-picker-name">@narrator</span>
                    <span
                      className="mention-badge-ephemeral"
                      title="Steers Phase 4 prose only; never saved into future LLM context"
                    >
                      Prose Guidance · Ephemeral
                    </span>
                  </div>
                  <div className="mention-picker-tagline">
                    Steer prose style or continuity for this turn only (not saved to context)
                  </div>
                </div>
              </div>
            );
          }

          const char = item.character;
          const isPresent = presentCharacterIds.includes(char.id);
          return (
            <div
              key={char.id}
              className={`mention-picker-item ${isSelected ? "selected" : ""}`}
              onMouseDown={(e) => {
                e.preventDefault();
                onSelect(char);
              }}
            >
              <div className="mention-picker-avatar">
                <User size={13} />
              </div>
              <div className="mention-picker-info">
                <div className="mention-picker-name-row">
                  <span className="mention-picker-name">@{char.name}</span>
                  {isPresent ? (
                    <span className="mention-badge-present" title="Present in current location">
                      <span className="presence-dot emerald" />
                      In Location
                    </span>
                  ) : (
                    <span className="mention-badge-remote" title="Elsewhere in campaign (Comms/Off-site)">
                      <Radio size={10} />
                      Comms
                    </span>
                  )}
                </div>
                {char.tagline && (
                  <div className="mention-picker-tagline">{char.tagline}</div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
