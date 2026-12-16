import React from "react";
import { Lock } from "lucide-react";
import type { PersonaLoreEntry } from "../../../types";
import { isCharacterLoreEntryVisibleToViewer } from "../../../utils/actorIdentity";

export interface CodexCharacterLoreSectionProps {
  subjectId: string;
  loreEntries?: readonly PersonaLoreEntry[] | null;
  heading?: string;
  emptyMessage?: string;
  activePovActorId?: string | null;
  isCampaignMode: boolean;
  unlockLore: boolean;
  activePovDisclosures?: Readonly<Record<string, readonly string[]>> | null;
}

export const CodexCharacterLoreSection: React.FC<CodexCharacterLoreSectionProps> = ({
  subjectId,
  loreEntries,
  heading = "Backstory & Disclosed Lore",
  emptyMessage,
  activePovActorId = null,
  isCampaignMode,
  unlockLore,
  activePovDisclosures = null,
}) => {
  const entries = (loreEntries ?? []).filter((entry) =>
    !isCampaignMode
      ? true
      : isCharacterLoreEntryVisibleToViewer({
          entry,
          subjectId,
          activePovActorId,
          unlockLore,
          activePovDisclosures,
        })
  );

  if (entries.length === 0 && !emptyMessage) return null;

  return (
    <div className="codex-section-card">
      <div className="codex-section-label">
        {heading} ({entries.length})
      </div>
      {entries.length === 0 ? (
        <div className="codex-muted-note">{emptyMessage}</div>
      ) : (
        <div className="codex-local-lore-list">
          {entries.map((entry) => (
            <div key={entry.id || entry.title} className="codex-local-lore-item">
              <div className="codex-local-lore-head">
                <strong>{entry.title}</strong>
                <span
                  className={`badge ${
                    entry.is_secret ? "codex-badge--amber" : "codex-badge--emerald"
                  }`}
                >
                  {entry.is_secret ? (
                    <>
                      <Lock size={10} /> Secret
                    </>
                  ) : (
                    "Public"
                  )}
                </span>
              </div>
              <p className="codex-prose-text">{entry.content}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
