import React from "react";
import { UserCheck } from "lucide-react";
import type {
  CharacterRecord,
  CharacterStateSnapshot,
  MechanicsTopicId,
  PersonaKnowledgeProvenance,
  PersonaRecord,
  PersonaTurnStateSnapshot,
} from "../../../types";
import {
  isLegacyPlayerSentinel,
  resolveActorDisclosuresForSubject,
  resolveVisibleSecondaryDisclosures,
} from "../../../utils/actorIdentity";
import { MechanicsHelpButton } from "../../shared/MechanicsHelpButton";
import { resolvePersonaKnowledgeLabel } from "./personaKnowledgeHelpers";

export interface ActorDisclosuresCardProps {
  state: CharacterStateSnapshot;
  characterNameMap: Record<string, string>;
  personaSnapshot?: PersonaRecord | null;
  personaTurnState?: PersonaTurnStateSnapshot | null;
  activePovActorId?: string | null;
  personaCharacterId?: string | null;
  characterRecords?: Readonly<Record<string, CharacterRecord>>;
  characterStates?: Readonly<Record<string, CharacterStateSnapshot>>;
  unlockLore?: boolean;
  onOpenMechanicsHelp?: (topicId: MechanicsTopicId) => void;
}

function formatDisclosureSourceText(params: {
  prov?: PersonaKnowledgeProvenance;
  subjectActorId: string;
  subjectLabel: string;
  isPrimarySubject: boolean;
  personaCharacterId?: string | null;
  characterNameMap: Record<string, string>;
}): { title: string; badge: string } {
  const {
    prov,
    subjectActorId,
    subjectLabel,
    isPrimarySubject,
    personaCharacterId,
    characterNameMap,
  } = params;
  if (!prov) return { title: "Learned", badge: "Learned" };
  const lf = prov.learned_from;
  const isDirectFromSubject =
    lf === subjectActorId ||
    (isLegacyPlayerSentinel(lf) &&
      (isLegacyPlayerSentinel(subjectActorId) ||
        (Boolean(personaCharacterId) && subjectActorId === personaCharacterId)));
  if (isDirectFromSubject) {
    return {
      title: isPrimarySubject
        ? "Learned directly from you"
        : `Learned directly from ${subjectLabel}`,
      badge: "Direct",
    };
  }
  const sourceName = characterNameMap[lf] || lf;
  return {
    title: `Gossiped by ${sourceName}`,
    badge: "Gossip",
  };
}

export const ActorDisclosuresCard: React.FC<ActorDisclosuresCardProps> = ({
  state,
  characterNameMap,
  personaSnapshot = null,
  personaTurnState = null,
  activePovActorId = null,
  personaCharacterId = null,
  characterRecords,
  characterStates,
  unlockLore = false,
  onOpenMechanicsHelp,
}) => {
  const primarySubjectId = activePovActorId || personaCharacterId || "player";
  const isPrimaryPersona =
    !activePovActorId ||
    (Boolean(personaCharacterId) && activePovActorId === personaCharacterId);
  const primarySubjectRecord = characterRecords?.[primarySubjectId] ?? null;
  const primarySubjectState = characterStates?.[primarySubjectId] ?? null;
  const primarySubjectLabel = isPrimaryPersona
    ? personaSnapshot?.name || "Protagonist"
    : primarySubjectRecord?.name || characterNameMap[primarySubjectId] || "Protagonist";

  const primary = resolveActorDisclosuresForSubject({
    observerState: state,
    subjectActorId: primarySubjectId,
    personaCharacterId,
  });

  const activePovState = activePovActorId
    ? characterStates?.[activePovActorId] ?? null
    : personaCharacterId
    ? characterStates?.[personaCharacterId] ?? null
    : null;
  const secondaryGroups = resolveVisibleSecondaryDisclosures({
    observerState: state,
    primarySubjectId: primary.subjectActorId,
    personaCharacterId,
    activePovDisclosures: activePovState?.actor_disclosures ?? null,
    unlockLore,
  });

  return (
    <div className="codex-knowledge-card">
      <div
        className="sidebar-label"
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 8,
          gap: 8,
        }}
      >
        <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <UserCheck size={13} color="var(--accent-emerald)" />
          Knowledge of You ({primary.keys.length})
        </span>
        <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <span
            style={{
              fontSize: "0.7rem",
              color: "var(--accent-emerald)",
              textTransform: "none",
              letterSpacing: 0,
            }}
          >
            {primarySubjectLabel}
          </span>
          <MechanicsHelpButton
            topicId="directing-knowledge-gossip"
            label="Knowledge of You & Gossip"
            onOpenHelp={onOpenMechanicsHelp}
          />
        </span>
      </div>
      {primary.keys.length > 0 ? (
        <div className="codex-chip-list">
          {primary.keys.map((k) => {
            const prov = primary.provenanceByKey[k];
            const label = resolvePersonaKnowledgeLabel({
              key: k,
              personaSnapshot: isPrimaryPersona ? personaSnapshot : null,
              personaTurnState: isPrimaryPersona ? personaTurnState : null,
              subjectCharacter: primarySubjectRecord,
              subjectState: primarySubjectState,
              provenance: prov,
            });
            const src = formatDisclosureSourceText({
              prov,
              subjectActorId: primary.subjectActorId,
              subjectLabel: primarySubjectLabel,
              isPrimarySubject: true,
              personaCharacterId,
              characterNameMap,
            });
            return (
              <span
                key={k}
                className="badge codex-knowledge-badge"
                title={`${label} (${src.title})`}
              >
                <UserCheck size={10} />
                <span>{label}</span>
                <span style={{ fontSize: "0.66rem", opacity: 0.78 }}>
                  • {src.badge}
                </span>
              </span>
            );
          })}
        </div>
      ) : (
        <div className="codex-muted-note">
          No secrets revealed to this character yet
        </div>
      )}

      {secondaryGroups.length > 0 && (
        <div
          style={{
            marginTop: 10,
            paddingTop: 8,
            borderTop: "1px solid var(--border-subtle)",
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          <div className="codex-sub-label">Pairwise Cast Disclosures</div>
          {secondaryGroups.map((grp) => {
            const subjChar = characterRecords?.[grp.subjectActorId] ?? null;
            const subjState = characterStates?.[grp.subjectActorId] ?? null;
            const isPersonaSubj =
              Boolean(personaCharacterId) && grp.subjectActorId === personaCharacterId;
            const subjLabel = isPersonaSubj
              ? personaSnapshot?.name || subjChar?.name || "Persona"
              : subjChar?.name ||
                characterNameMap[grp.subjectActorId] ||
                grp.subjectActorId;
            return (
              <div
                key={grp.subjectActorId}
                style={{ display: "flex", flexDirection: "column", gap: 4 }}
              >
                <span
                  style={{
                    fontSize: "0.71rem",
                    color: "var(--text-secondary)",
                    fontWeight: 600,
                  }}
                >
                  About {subjLabel} ({grp.keys.length})
                </span>
                <div className="codex-chip-list">
                  {grp.keys.map((k) => {
                    const prov = grp.provenanceByKey[k];
                    const label = resolvePersonaKnowledgeLabel({
                      key: k,
                      personaSnapshot: isPersonaSubj ? personaSnapshot : null,
                      personaTurnState: isPersonaSubj ? personaTurnState : null,
                      subjectCharacter: subjChar,
                      subjectState: subjState,
                      provenance: prov,
                    });
                    const src = formatDisclosureSourceText({
                      prov,
                      subjectActorId: grp.subjectActorId,
                      subjectLabel: subjLabel,
                      isPrimarySubject: false,
                      personaCharacterId,
                      characterNameMap,
                    });
                    return (
                      <span
                        key={`${grp.subjectActorId}:${k}`}
                        className="badge codex-knowledge-badge"
                        title={`${label} (${src.title})`}
                      >
                        <UserCheck size={10} />
                        <span>{label}</span>
                        <span style={{ fontSize: "0.66rem", opacity: 0.78 }}>
                          • {src.badge}
                        </span>
                      </span>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
