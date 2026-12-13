import React from "react";
import { ChevronDown, ChevronUp, Globe, Lock, Sparkles, User } from "lucide-react";
import type { CharacterRecord, LocationNode, NarrativeVoice } from "../../types";
import type { DraftStartingNpcParty } from "../newCampaignHelpers";

export interface NewCampaignReviewStepProps {
  startFocus: "world" | "character";
  startingLoc?: LocationNode;
  startLocId: string;
  hasWorldStartMsg: boolean;
  coLocatedCharacters: CharacterRecord[];
  focusedCharacter: CharacterRecord | null;
  effectiveNarrativeVoice: NarrativeVoice;
  recommendedNarrativeVoice: NarrativeVoice;
  showProsePreview: boolean;
  coLocatedParties: DraftStartingNpcParty[];
  offScreenCharacters: CharacterRecord[];
  charById: Map<string, CharacterRecord>;
  locById: Map<string, LocationNode>;
  effectiveLocations: Record<string, string>;
  selectedCharCount?: number;
  worldBundledCastCount?: number;
  includeWorldCast?: boolean;
  onSelectFocus: (focus: "world" | "character") => void;
  onSelectFocusCharId: (id: string) => void;
  onSelectNarrativeVoice: (voice: NarrativeVoice) => void;
  onToggleProsePreview: () => void;
}

export const NewCampaignReviewStep: React.FC<NewCampaignReviewStepProps> = ({
  startFocus,
  startingLoc,
  hasWorldStartMsg,
  coLocatedCharacters,
  focusedCharacter,
  effectiveNarrativeVoice,
  recommendedNarrativeVoice,
  showProsePreview,
  coLocatedParties,
  offScreenCharacters,
  charById,
  locById,
  effectiveLocations,
  selectedCharCount,
  worldBundledCastCount = 0,
  includeWorldCast = false,
  onSelectFocus,
  onSelectFocusCharId,
  onSelectNarrativeVoice,
  onToggleProsePreview,
}) => {
  const canUseFirstPerson =
    (selectedCharCount ?? (coLocatedCharacters.length + offScreenCharacters.length)) > 0;
  return (
  <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
    <div>
      <label
        style={{ fontSize: "0.82rem", fontWeight: 600, display: "block", marginBottom: 6 }}
      >
        Campaign Opening Hook
      </label>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
        <div
          onClick={() => onSelectFocus("world")}
          style={{
            border:
              startFocus === "world"
                ? "1px solid var(--accent-emerald)"
                : "1px solid var(--border-subtle)",
            background:
              startFocus === "world"
                ? "rgba(16, 185, 129, 0.08)"
                : "rgba(255, 255, 255, 0.02)",
            borderRadius: 8,
            padding: "12px",
            cursor: "pointer",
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
            }}
          >
            <span
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                fontWeight: 600,
                fontSize: "0.84rem",
                color:
                  startFocus === "world" ? "var(--accent-emerald)" : "var(--text-primary)",
              }}
            >
              <Globe size={15} />
              World Atmosphere
            </span>
            <input
              type="radio"
              name="startFocus"
              checked={startFocus === "world"}
              onChange={() => onSelectFocus("world")}
            />
          </div>
          <div style={{ fontSize: "0.74rem", color: "var(--text-secondary)", lineHeight: 1.4 }}>
            Opens with {startingLoc?.name ?? "the starting hub"}&apos;s atmosphere.
            {coLocatedCharacters.length > 0
              ? " The Clerk stages co-located characters in the room."
              : " Characters starting elsewhere begin off-screen."}
          </div>
          {!hasWorldStartMsg && (
            <span style={{ fontSize: "0.68rem", color: "var(--text-muted)", marginTop: 2 }}>
              Uses starting location description
            </span>
          )}
        </div>

        <div
          onClick={() => {
            if (coLocatedCharacters.length > 0) onSelectFocus("character");
          }}
          style={{
            border:
              startFocus === "character"
                ? "1px solid var(--accent-emerald)"
                : "1px solid var(--border-subtle)",
            background:
              startFocus === "character"
                ? "rgba(16, 185, 129, 0.08)"
                : "rgba(255, 255, 255, 0.02)",
            borderRadius: 8,
            padding: "12px",
            cursor: coLocatedCharacters.length > 0 ? "pointer" : "not-allowed",
            opacity: coLocatedCharacters.length > 0 ? 1 : 0.5,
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
            }}
          >
            <span
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                fontWeight: 600,
                fontSize: "0.84rem",
                color:
                  startFocus === "character"
                    ? "var(--accent-emerald)"
                    : "var(--text-primary)",
              }}
            >
              <User size={15} />
              Character Greeting
            </span>
            <input
              type="radio"
              name="startFocus"
              checked={startFocus === "character"}
              disabled={coLocatedCharacters.length === 0}
              onChange={() => {
                if (coLocatedCharacters.length > 0) onSelectFocus("character");
              }}
            />
          </div>
          <div style={{ fontSize: "0.74rem", color: "var(--text-secondary)", lineHeight: 1.4 }}>
            Opens with a co-located character&apos;s greeting monologue and in-character interaction.
          </div>
          {coLocatedCharacters.length === 0 && (
            <span
              style={{ fontSize: "0.68rem", color: "var(--accent-amber)", marginTop: 2 }}
            >
              Unavailable: No characters start at {startingLoc?.name ?? "the starting hub"}
            </span>
          )}
        </div>
      </div>
    </div>

    {startFocus === "character" && coLocatedCharacters.length > 0 && (
      <div>
        <label
          style={{ fontSize: "0.8rem", fontWeight: 600, display: "block", marginBottom: 4 }}
        >
          Focused Character for Opening
        </label>
        <select
          className="field-select"
          value={focusedCharacter?.id ?? ""}
          onChange={(e) => onSelectFocusCharId(e.target.value)}
        >
          {coLocatedCharacters.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </div>
    )}

    {includeWorldCast && worldBundledCastCount > 0 && (
      <div
        style={{
          fontSize: "0.75rem",
          color: "var(--accent-amber)",
          background: "rgba(245, 158, 11, 0.08)",
          border: "1px solid rgba(245, 158, 11, 0.3)",
          borderRadius: 6,
          padding: "8px 10px",
        }}
      >
        World Cast: {worldBundledCastCount} bundled character
        {worldBundledCastCount === 1 ? "" : "s"} (defaults hidden)
      </div>
    )}

    <div>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          marginBottom: 6,
        }}
      >
        <label style={{ fontSize: "0.82rem", fontWeight: 600 }}>Narrative Voice</label>
        <span
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 4,
            fontSize: "0.7rem",
            color: "var(--text-secondary)",
          }}
        >
          <Lock size={11} />
          Locked for this campaign once launched
        </span>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
        <div
          onClick={() => {
            if (canUseFirstPerson) onSelectNarrativeVoice("first_person");
          }}
          style={{
            border:
              effectiveNarrativeVoice === "first_person"
                ? "1px solid var(--accent-emerald)"
                : "1px solid var(--border-subtle)",
            background:
              effectiveNarrativeVoice === "first_person"
                ? "rgba(16, 185, 129, 0.08)"
                : "rgba(255, 255, 255, 0.02)",
            borderRadius: 8,
            padding: "11px 12px",
            cursor: canUseFirstPerson ? "pointer" : "not-allowed",
            opacity: canUseFirstPerson ? 1 : 0.5,
            display: "flex",
            flexDirection: "column",
            gap: 5,
          }}
        >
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
                fontSize: "0.82rem",
                color:
                  effectiveNarrativeVoice === "first_person"
                    ? "var(--accent-emerald)"
                    : "var(--text-primary)",
              }}
            >
              1st-Person In-Character
            </span>
            <input
              type="radio"
              name="narrativeVoice"
              checked={effectiveNarrativeVoice === "first_person"}
              disabled={!canUseFirstPerson}
              onChange={() => {
                if (canUseFirstPerson) onSelectNarrativeVoice("first_person");
              }}
            />
          </div>
          <div style={{ fontSize: "0.73rem", color: "var(--text-secondary)", lineHeight: 1.4 }}>
            Narrates as &ldquo;I&rdquo; from the character&apos;s perspective while addressing you as &ldquo;you&rdquo;.
          </div>
          {!canUseFirstPerson && (
            <span style={{ fontSize: "0.68rem", color: "var(--accent-amber)" }}>
              Requires a main library character lead
            </span>
          )}
          {canUseFirstPerson && recommendedNarrativeVoice === "first_person" && (
            <span
              style={{ fontSize: "0.68rem", color: "var(--accent-emerald)", fontWeight: 600 }}
            >
              Recommended for 1-character greeting starts
            </span>
          )}
        </div>

        <div
          onClick={() => onSelectNarrativeVoice("storyteller")}
          style={{
            border:
              effectiveNarrativeVoice === "storyteller"
                ? "1px solid var(--accent-emerald)"
                : "1px solid var(--border-subtle)",
            background:
              effectiveNarrativeVoice === "storyteller"
                ? "rgba(16, 185, 129, 0.08)"
                : "rgba(255, 255, 255, 0.02)",
            borderRadius: 8,
            padding: "11px 12px",
            cursor: "pointer",
            display: "flex",
            flexDirection: "column",
            gap: 5,
          }}
        >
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
                fontSize: "0.82rem",
                color:
                  effectiveNarrativeVoice === "storyteller"
                    ? "var(--accent-emerald)"
                    : "var(--text-primary)",
              }}
            >
              3rd-Person Storyteller
            </span>
            <input
              type="radio"
              name="narrativeVoice"
              checked={effectiveNarrativeVoice === "storyteller"}
              onChange={() => onSelectNarrativeVoice("storyteller")}
            />
          </div>
          <div style={{ fontSize: "0.73rem", color: "var(--text-secondary)", lineHeight: 1.4 }}>
            Portrays the NPC cast in 3rd person while addressing you as &ldquo;you&rdquo;.
          </div>
          {recommendedNarrativeVoice === "storyteller" && (
            <span
              style={{ fontSize: "0.68rem", color: "var(--accent-emerald)", fontWeight: 600 }}
            >
              Recommended for multi-character or world starts
            </span>
          )}
        </div>
      </div>
    </div>

    <div
      style={{
        border: "1px solid var(--border-subtle)",
        borderRadius: 6,
        overflow: "hidden",
        background: "rgba(0, 0, 0, 0.2)",
      }}
    >
      <button
        type="button"
        onClick={onToggleProsePreview}
        style={{
          width: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "8px 12px",
          background: "rgba(255, 255, 255, 0.03)",
          border: "none",
          cursor: "pointer",
          color: "var(--text-primary)",
          fontSize: "0.76rem",
          fontWeight: 600,
        }}
      >
        <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <Sparkles size={13} color="var(--accent-emerald)" />
          Opening Scene Preview (Turn 0)
        </span>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 4,
            color: "var(--text-secondary)",
          }}
        >
          <span style={{ fontSize: "0.7rem" }}>
            {showProsePreview ? "Hide preview" : "View preview"}
          </span>
          {showProsePreview ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </div>
      </button>

      {showProsePreview && (
        <div
          style={{
            padding: "10px 12px",
            fontSize: "0.76rem",
            lineHeight: 1.5,
            color: "var(--text-secondary)",
            maxHeight: "180px",
            overflowY: "auto",
            borderTop: "1px solid var(--border-subtle)",
          }}
        >
          {startFocus === "world" ? (
            <div>
              <div style={{ fontStyle: "italic", whiteSpace: "pre-wrap" }}>
                {startingLoc?.starting_message || startingLoc?.description}
              </div>
              {coLocatedCharacters.length > 0 ? (
                <div
                  style={{
                    marginTop: 10,
                    paddingTop: 8,
                    borderTop: "1px dashed rgba(255, 255, 255, 0.1)",
                    color: "var(--accent-emerald)",
                    fontSize: "0.72rem",
                  }}
                >
                  + Staged in {startingLoc?.name}:{" "}
                  {coLocatedCharacters.map((c) => c.name).join(", ")}
                  {coLocatedParties.length > 0 &&
                    ` (${coLocatedParties
                      .map(
                        (p) =>
                          p.name ||
                          p.member_ids
                            .map((mid) => charById.get(mid)?.name ?? mid)
                            .join(" & ")
                      )
                      .join("; ")})`}
                  .
                </div>
              ) : (
                <div
                  style={{
                    marginTop: 10,
                    paddingTop: 8,
                    borderTop: "1px dashed rgba(255, 255, 255, 0.1)",
                    color: "var(--text-muted)",
                    fontSize: "0.72rem",
                  }}
                >
                  {includeWorldCast && worldBundledCastCount > 0
                    ? `You begin at ${startingLoc?.name ?? "the starting hub"} (world cast active at defaults).`
                    : `You begin alone at ${startingLoc?.name ?? "the starting hub"}.`}
                </div>
              )}
            </div>
          ) : (
            <div style={{ fontStyle: "italic", whiteSpace: "pre-wrap" }}>
              {focusedCharacter?.initial_message?.trim() ||
                `*${focusedCharacter?.name} stands inside ${startingLoc?.name ?? "the room"}.*\n\n"You're late," ${focusedCharacter?.name} says quietly.`}
            </div>
          )}

          {offScreenCharacters.length > 0 && (
            <div
              style={{
                marginTop: 8,
                paddingTop: 6,
                borderTop: "1px dashed rgba(255, 255, 255, 0.08)",
                color: "var(--text-secondary)",
                fontSize: "0.71rem",
              }}
            >
              Starting elsewhere:{" "}
              {offScreenCharacters
                .map(
                  (c) =>
                    `${c.name} (${
                      locById.get(effectiveLocations[c.id])?.name ?? "Off-screen"
                    })`
                )
                .join(", ")}
              .
            </div>
          )}
        </div>
      )}
    </div>
  </div>
  );
};
