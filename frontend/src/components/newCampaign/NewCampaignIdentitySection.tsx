import React from "react";
import { Lock, Plus, User, UserCheck, Users } from "lucide-react";
import type { CharacterRecord, PersonaRecord } from "../../types";
import { getEntityPrimaryImage } from "../../utils/entityImages";
import type { ProtagonistStartMode } from "./newCampaignInitializers";

export interface NewCampaignIdentitySectionProps {
  protagonistMode: ProtagonistStartMode;
  onChangeProtagonistMode: (mode: ProtagonistStartMode) => void;
  selectedPersonaId: string;
  personas: PersonaRecord[];
  selectedPersona: PersonaRecord | null;
  onChangePersonaId: (personaId: string) => void;
  onOpenNewPersona?: () => void;
  eligibleCastCharacters: CharacterRecord[];
  initialPovCharacterId: string;
  selectedInitialPovCharacter: CharacterRecord | null;
  onChangeInitialPovCharacterId: (charId: string) => void;
  isLoadingWorldCast?: boolean;
}

export const NewCampaignIdentitySection: React.FC<
  NewCampaignIdentitySectionProps
> = ({
  protagonistMode,
  onChangeProtagonistMode,
  selectedPersonaId,
  personas,
  selectedPersona,
  onChangePersonaId,
  onOpenNewPersona,
  eligibleCastCharacters,
  initialPovCharacterId,
  selectedInitialPovCharacter,
  onChangeInitialPovCharacterId,
  isLoadingWorldCast = false,
}) => {
  const charPortrait = selectedInitialPovCharacter
    ? getEntityPrimaryImage("characters", selectedInitialPovCharacter)
    : null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <label
          style={{
            fontSize: "0.82rem",
            fontWeight: 600,
            display: "flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          <UserCheck size={14} color="var(--accent-emerald)" />
          Starting Protagonist
        </label>
        {protagonistMode === "persona" && onOpenNewPersona && (
          <button
            type="button"
            className="btn"
            onClick={onOpenNewPersona}
            style={{
              fontSize: "0.72rem",
              padding: "2px 8px",
              display: "flex",
              alignItems: "center",
              gap: 4,
            }}
          >
            <Plus size={12} />
            New Persona
          </button>
        )}
      </div>

      <div
        role="radiogroup"
        aria-label="Starting protagonist mode"
        style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}
      >
        <button
          type="button"
          role="radio"
          aria-checked={protagonistMode === "persona"}
          className="btn"
          onClick={() => onChangeProtagonistMode("persona")}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: 6,
            padding: "7px 10px",
            fontSize: "0.78rem",
            borderColor:
              protagonistMode === "persona"
                ? "var(--accent-emerald)"
                : "var(--border-subtle)",
            background:
              protagonistMode === "persona"
                ? "rgba(16, 185, 129, 0.12)"
                : "rgba(255, 255, 255, 0.02)",
            color:
              protagonistMode === "persona"
                ? "var(--accent-emerald)"
                : "var(--text-secondary)",
          }}
        >
          <UserCheck size={13} />
          <span>Play with a Persona</span>
        </button>
        <button
          type="button"
          role="radio"
          aria-checked={protagonistMode === "character"}
          className="btn"
          onClick={() => onChangeProtagonistMode("character")}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: 6,
            padding: "7px 10px",
            fontSize: "0.78rem",
            borderColor:
              protagonistMode === "character"
                ? "var(--accent-amber)"
                : "var(--border-subtle)",
            background:
              protagonistMode === "character"
                ? "rgba(245, 158, 11, 0.12)"
                : "rgba(255, 255, 255, 0.02)",
            color:
              protagonistMode === "character"
                ? "var(--accent-amber)"
                : "var(--text-secondary)",
          }}
        >
          <Users size={13} />
          <span>Start directly as a Cast Character</span>
        </button>
      </div>

      {protagonistMode === "persona" ? (
        <>
          <select
            className="field-select"
            aria-label="Player Persona"
            value={selectedPersonaId}
            onChange={(e) => onChangePersonaId(e.target.value)}
          >
            <option value="">None (Standard Anonymous Protagonist)</option>
            {personas.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} {p.age ? `(Age ${p.age})` : ""} —{" "}
                {p.inventory?.length ?? 0} items, {p.lore_entries?.length ?? 0}{" "}
                lore
              </option>
            ))}
          </select>

          {selectedPersona ? (
            <div
              style={{
                background: "rgba(16, 185, 129, 0.05)",
                border: "1px solid rgba(16, 185, 129, 0.2)",
                borderRadius: 6,
                padding: "10px 12px",
                fontSize: "0.78rem",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    minWidth: 0,
                  }}
                >
                  {selectedPersona.portrait_url && (
                    <img
                      src={selectedPersona.portrait_url}
                      alt={selectedPersona.name}
                      loading="lazy"
                      decoding="async"
                      width={28}
                      height={28}
                      style={{
                        width: 28,
                        height: 28,
                        borderRadius: "50%",
                        objectFit: "cover",
                        border: "1px solid rgba(16, 185, 129, 0.4)",
                        flexShrink: 0,
                      }}
                    />
                  )}
                  <strong style={{ color: "var(--accent-emerald)" }}>
                    {selectedPersona.name}
                  </strong>
                </div>
                <span
                  style={{ fontSize: "0.7rem", color: "var(--text-secondary)" }}
                >
                  Frozen snapshot for this campaign
                </span>
              </div>
              <div style={{ color: "var(--text-secondary)", lineHeight: 1.4 }}>
                {selectedPersona.tagline ||
                  selectedPersona.persona_bio ||
                  selectedPersona.build_and_height ||
                  (selectedPersona.distinctive_features?.length
                    ? selectedPersona.distinctive_features.join(", ")
                    : "") ||
                  selectedPersona.physical_appearance ||
                  "No persona description specified."}
              </div>
              <div
                style={{
                  display: "flex",
                  gap: 12,
                  marginTop: 2,
                  color: "var(--text-muted)",
                  fontSize: "0.72rem",
                }}
              >
                <span>Equipped: {selectedPersona.equipped?.length ?? 0}</span>
                <span style={{ display: "flex", alignItems: "center", gap: 3 }}>
                  <Lock size={10} /> Inventory:{" "}
                  {selectedPersona.inventory?.length ?? 0}
                </span>
              </div>
            </div>
          ) : (
            <div
              style={{
                background: "rgba(255, 255, 255, 0.02)",
                border: "1px dashed var(--border-subtle)",
                borderRadius: 6,
                padding: "8px 12px",
                fontSize: "0.75rem",
                color: "var(--text-muted)",
              }}
            >
              No persona selected. Running with the default anonymous protagonist
              view.
            </div>
          )}
        </>
      ) : (
        <>
          <select
            className="field-select"
            aria-label="Starting Cast Character"
            value={initialPovCharacterId}
            onChange={(e) => onChangeInitialPovCharacterId(e.target.value)}
            disabled={eligibleCastCharacters.length === 0}
          >
            {eligibleCastCharacters.length === 0 ? (
              <option value="">
                {isLoadingWorldCast
                  ? "Loading cast characters..."
                  : "No cast characters available"}
              </option>
            ) : (
              eligibleCastCharacters.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} (
                  {c.character_scope === "world_bundled"
                    ? "World Cast"
                    : "Library"}
                  )
                </option>
              ))
            )}
          </select>

          {selectedInitialPovCharacter ? (
            <div
              style={{
                background: "rgba(245, 158, 11, 0.06)",
                border: "1px solid rgba(245, 158, 11, 0.25)",
                borderRadius: 6,
                padding: "10px 12px",
                fontSize: "0.78rem",
                display: "flex",
                flexDirection: "column",
                gap: 6,
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    minWidth: 0,
                  }}
                >
                  {charPortrait ? (
                    <img
                      src={charPortrait}
                      alt={selectedInitialPovCharacter.name}
                      loading="lazy"
                      decoding="async"
                      width={28}
                      height={28}
                      style={{
                        width: 28,
                        height: 28,
                        borderRadius: "50%",
                        objectFit: "cover",
                        border: "1px solid rgba(245, 158, 11, 0.45)",
                        flexShrink: 0,
                      }}
                    />
                  ) : (
                    <User size={16} color="var(--accent-amber)" />
                  )}
                  <strong style={{ color: "var(--accent-amber)" }}>
                    {selectedInitialPovCharacter.name}
                  </strong>
                </div>
                <span
                  style={{ fontSize: "0.7rem", color: "var(--text-secondary)" }}
                >
                  Direct Cast Character Start (No Persona)
                </span>
              </div>
              <div style={{ color: "var(--text-secondary)", lineHeight: 1.4 }}>
                {selectedInitialPovCharacter.tagline ||
                  selectedInitialPovCharacter.character_bio ||
                  selectedInitialPovCharacter.core_persona ||
                  "No character description specified."}
              </div>
              <div
                style={{
                  display: "flex",
                  gap: 12,
                  marginTop: 2,
                  color: "var(--text-muted)",
                  fontSize: "0.72rem",
                }}
              >
                <span>
                  Equipped: {selectedInitialPovCharacter.equipped?.length ?? 0}
                </span>
                <span>
                  Inventory:{" "}
                  {selectedInitialPovCharacter.inventory?.length ?? 0}
                </span>
              </div>
            </div>
          ) : (
            <div
              style={{
                background: "rgba(244, 63, 94, 0.08)",
                border: "1px dashed var(--accent-rose)",
                borderRadius: 6,
                padding: "8px 12px",
                fontSize: "0.75rem",
                color: "var(--accent-rose)",
              }}
            >
              Create or import at least one character to start directly as a
              cast member.
            </div>
          )}
        </>
      )}
    </div>
  );
};
