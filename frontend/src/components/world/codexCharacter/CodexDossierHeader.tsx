import React, { useEffect, useState } from "react";
import { Check, CopyPlus, Lock, Trash2, User, UserCheck, Users } from "lucide-react";
import { api } from "../../../api";
import {
  getTemperamentPresetMeta,
  type CharacterMapFocusTarget,
  type CharacterRecord,
  type MapExternalFocusIntent,
  type PersonaRecord,
} from "../../../types";
import { getCharacterEmotionPortrait, getEntityPrimaryImage } from "../../../utils/entityImages";
import { isCharacterAgeVisibleToViewer } from "../../../utils/actorIdentity";
import { CharacterLocationPill } from "./CharacterLocationPill";

export interface CodexDossierHeaderProps {
  kind: "persona" | "character";
  persona?: PersonaRecord | null;
  character?: CharacterRecord | null;
  activeEmotion?: string;
  isPrimary?: boolean;
  isPresent?: boolean;
  isInTransit?: boolean;
  elsewhereLocationName?: string;
  mapFocusTarget?: CharacterMapFocusTarget | null;
  isCampaignMode?: boolean;
  unlockLore?: boolean;
  activePovActorId?: string | null;
  activePovDisclosures?: Readonly<Record<string, readonly string[]>> | null;
  onOpenOnMap?: (req: MapExternalFocusIntent) => void;
  partyRole?: "player_party" | "npc_leader" | "npc_party" | null;
  partyName?: string | null;
  canUndoRemove?: boolean;
  isMutatingLocked?: boolean;
  onRemoveLeafAddedCharacter?: (characterId: string) => Promise<void> | void;
}

export const CodexDossierHeader: React.FC<CodexDossierHeaderProps> = ({
  kind,
  persona,
  character,
  activeEmotion = "default",
  isPrimary = false,
  isPresent,
  isInTransit = false,
  elsewhereLocationName,
  mapFocusTarget = null,
  isCampaignMode = true,
  unlockLore = false,
  activePovActorId = null,
  activePovDisclosures = null,
  onOpenOnMap,
  partyRole = null,
  partyName = null,
  canUndoRemove = false,
  isMutatingLocked = false,
  onRemoveLeafAddedCharacter,
}) => {
  const [portraitBroken, setPortraitBroken] = useState(false);
  const [copyingToLib, setCopyingToLib] = useState(false);
  const [copiedToLib, setCopiedToLib] = useState(false);
  const [copyToLibError, setCopyToLibError] = useState<string | null>(null);

  const portraitUrl =
    kind === "character" && character
      ? getCharacterEmotionPortrait(character, activeEmotion)
      : kind === "persona" && persona
      ? getEntityPrimaryImage("personas", persona)
      : null;

  useEffect(() => {
    setPortraitBroken(false);
    setCopiedToLib(false);
    setCopyToLibError(null);
  }, [kind, character?.id, persona?.id, portraitUrl]);

  if (kind === "persona" && persona) {
    const hasDemographics = Boolean(
      persona.species?.trim() ||
        persona.sex?.trim() ||
        persona.pronouns?.trim() ||
        persona.age?.trim()
    );
    const tags = persona.tags ?? [];

    return (
      <div className="codex-detail-header codex-char-header">
        <div className="codex-char-header-main">
          {portraitUrl && !portraitBroken ? (
            <img
              src={portraitUrl}
              alt={persona.name}
              loading="lazy"
              decoding="async"
              className="codex-character-portrait"
              onError={() => setPortraitBroken(true)}
            />
          ) : (
            <div className="codex-character-portrait codex-character-portrait--fallback">
              <UserCheck size={22} color="var(--accent-emerald)" />
            </div>
          )}

          <div className="codex-char-header-copy">
            <div className="codex-detail-title-row">
              <h3 className="codex-detail-title">{persona.name}</h3>
            </div>
            {persona.tagline?.trim() && (
              <div className="codex-character-tagline">{persona.tagline}</div>
            )}

            {/* Line 1: Campaign / Role Status */}
            <div className="codex-badge-row">
              <span className="badge codex-badge--persona">Player Persona</span>
            </div>

            {/* Line 2: Demographics */}
            {hasDemographics && (
              <div className="codex-badge-row codex-badge-row--demographics">
                {persona.species?.trim() && (
                  <span className="badge codex-badge--muted">{persona.species}</span>
                )}
                {persona.sex?.trim() && (
                  <span className="badge codex-badge--muted">{persona.sex}</span>
                )}
                {persona.pronouns?.trim() && (
                  <span className="badge codex-badge--muted">{persona.pronouns}</span>
                )}
                {persona.age?.trim() && (
                  <span className="badge codex-badge--muted">
                    Age: {persona.age}
                    {persona.age_is_secret && (
                      <>
                        {" "}
                        <Lock size={10} />
                      </>
                    )}
                  </span>
                )}
              </div>
            )}

            {/* Line 3: Descriptive Tags */}
            {tags.length > 0 && (
              <div className="codex-chip-list codex-char-header-tags">
                {tags.map((tag) => (
                  <span key={tag} className="badge codex-tag-chip">
                    {tag}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  if (kind === "character" && character) {
    const temperamentMeta = getTemperamentPresetMeta(
      character.baseline_psyche.temperament?.archetype
    );
    const showAgeBadge = Boolean(
      character.age?.trim() &&
        (!isCampaignMode ||
          isCharacterAgeVisibleToViewer({
            character,
            activePovActorId,
            unlockLore,
            activePovDisclosures,
          }))
    );
    const hasDemographics = Boolean(
      character.species?.trim() ||
        character.sex?.trim() ||
        character.pronouns?.trim() ||
        showAgeBadge
    );
    const tags = character.tags ?? [];

    return (
      <div className="codex-detail-header codex-char-header">
        <div className="codex-char-header-main">
          {portraitUrl && !portraitBroken ? (
            <img
              src={portraitUrl}
              alt={character.name}
              loading="lazy"
              decoding="async"
              className="codex-character-portrait"
              onError={() => setPortraitBroken(true)}
            />
          ) : (
            <div className="codex-character-portrait codex-character-portrait--fallback">
              <User size={22} color="var(--accent-cyan)" />
            </div>
          )}

          <div className="codex-char-header-copy">
            <div className="codex-detail-title-row">
              <h3 className="codex-detail-title">{character.name}</h3>
              <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                {character.character_scope === "world_bundled" && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={copyingToLib || copiedToLib}
                    onClick={async () => {
                      setCopyingToLib(true);
                      setCopyToLibError(null);
                      try {
                        await api.copyCharacterToLibrary(character.id);
                        setCopiedToLib(true);
                      } catch (err) {
                        setCopyToLibError(
                          err instanceof Error ? err.message : String(err)
                        );
                      } finally {
                        setCopyingToLib(false);
                      }
                    }}
                    title="Copy this local character into your standalone Character Library"
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 5,
                      borderColor: copiedToLib ? "rgba(16, 185, 129, 0.45)" : undefined,
                      color: copiedToLib ? "var(--accent-emerald)" : "var(--accent-amber)",
                    }}
                  >
                    {copiedToLib ? <Check size={12} /> : <CopyPlus size={12} />}
                    <span>
                      {copyingToLib
                        ? "Copying..."
                        : copiedToLib
                          ? "Saved to Library"
                          : "Copy to Library"}
                    </span>
                  </button>
                )}
                {canUndoRemove && onRemoveLeafAddedCharacter && (
                  <button
                    type="button"
                    className="btn btn-sm codex-char-undo-btn"
                    disabled={isMutatingLocked}
                    onClick={() => void onRemoveLeafAddedCharacter(character.id)}
                    title="Undo adding this character on the active leaf turn"
                  >
                    <Trash2 size={12} /> Remove (added this turn)
                  </button>
                )}
              </div>
            </div>
            {copyToLibError && (
              <div style={{ fontSize: "0.72rem", color: "#fda4af", marginTop: 2 }}>
                {copyToLibError}
              </div>
            )}
            {character.tagline?.trim() && (
              <div className="codex-character-tagline">{character.tagline}</div>
            )}

            {/* Line 1: Campaign / Mechanical Status */}
            <div className="codex-badge-row">
              <span className="badge codex-badge--character">
                {isPrimary
                  ? "Primary Character"
                  : character.character_scope === "world_bundled"
                    ? "World Local"
                    : "Campaign Character"}
              </span>
              {typeof isPresent === "boolean" && (
                <CharacterLocationPill
                  characterId={character.id}
                  characterName={character.name}
                  isPresent={isPresent}
                  isInTransit={isInTransit}
                  elsewhereLocationName={elsewhereLocationName}
                  mapFocusTarget={mapFocusTarget}
                  variant="header"
                  isCampaignMode={isCampaignMode}
                  onOpenOnMap={onOpenOnMap}
                />
              )}
              {partyRole === "player_party" && (
                <span className="party-pill party-pill--player">
                  <Users size={10} />
                  {partyName || "In Party"}
                </span>
              )}
              {(partyRole === "npc_party" || partyRole === "npc_leader") && (
                <span className="party-pill party-pill--npc">
                  <Users size={10} />
                  {partyName || "NPC Party"}
                  {partyRole === "npc_leader" ? " · Leader" : ""}
                </span>
              )}
              <span className="badge codex-badge--muted" title={temperamentMeta.summary}>
                {temperamentMeta.label}
              </span>
            </div>

            {/* Line 2: Demographics */}
            {hasDemographics && (
              <div className="codex-badge-row codex-badge-row--demographics">
                {character.species?.trim() && (
                  <span className="badge codex-badge--muted">{character.species}</span>
                )}
                {character.sex?.trim() && (
                  <span className="badge codex-badge--muted">{character.sex}</span>
                )}
                {character.pronouns?.trim() && (
                  <span className="badge codex-badge--muted">{character.pronouns}</span>
                )}
                {showAgeBadge && (
                  <span className="badge codex-badge--muted">
                    Age: {character.age}
                    {character.age_is_secret && (
                      <>
                        {" "}
                        <Lock size={10} />
                      </>
                    )}
                  </span>
                )}
              </div>
            )}

            {/* Line 3: Descriptive Tags */}
            {tags.length > 0 && (
              <div className="codex-chip-list codex-char-header-tags">
                {tags.map((tag) => (
                  <span key={tag} className="badge codex-tag-chip">
                    {tag}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  return null;
};
