import React from "react";
import { Users } from "lucide-react";
import type {
  CampaignStateBundle,
  EpisodicChunkRecord,
  MechanicsTopicId,
  TurnNodeRecord,
} from "../../types";
import { MechanicsHelpButton } from "../shared/MechanicsHelpButton";
import { resolveWitnessNames } from "./contextHealthHelpers";

export interface ContextHealthEpisodicTabProps {
  bundle: CampaignStateBundle | null;
  inspectedTurn: TurnNodeRecord | null;
  isHistoricalTurn: boolean;
  inspectedDepth: number;
  turnsCount: number;
  memoryConfig?: { working_memory_turns: number; episodic_chunk_size: number };
  scopedEpisodic: {
    chunks: EpisodicChunkRecord[];
    laterChunksCount: number;
  };
  witnessNameMap: ReadonlyMap<string, string>;
  onOpenHelp?: (topicId: MechanicsTopicId) => void;
}

export const ContextHealthEpisodicTab: React.FC<ContextHealthEpisodicTabProps> = ({
  bundle,
  inspectedTurn,
  isHistoricalTurn,
  inspectedDepth,
  turnsCount,
  memoryConfig,
  scopedEpisodic,
  witnessNameMap,
  onOpenHelp,
}) => {
  const episodicChunksCount = scopedEpisodic.chunks.length;

  return (
    <div
      role="tabpanel"
      aria-labelledby="context-health-tab-episodic-memory"
      className="context-health-tab-panel"
    >
      {!bundle && !inspectedTurn ? (
        <div className="ui-empty-state ui-empty-state--dashed">
          <p style={{ margin: 0, fontWeight: 600 }}>No campaign snapshot loaded.</p>
        </div>
      ) : (
        <>
          <div className="context-health-scene-head">
            <div className="internals-stats">
              {isHistoricalTurn ? (
                <>
                  Active as of Turn #{inspectedDepth} · {episodicChunksCount}{" "}
                  {episodicChunksCount === 1 ? "episodic chunk" : "episodic chunks"}
                  {scopedEpisodic.laterChunksCount > 0 &&
                    ` (${scopedEpisodic.laterChunksCount} later on branch)`}
                </>
              ) : (
                <>
                  Active timeline branch · {turnsCount}{" "}
                  {turnsCount === 1 ? "turn" : "turns"} · {episodicChunksCount}{" "}
                  {episodicChunksCount === 1 ? "episodic chunk" : "episodic chunks"}
                  {memoryConfig &&
                    ` · WM ${memoryConfig.working_memory_turns} / chunk ${memoryConfig.episodic_chunk_size}`}
                </>
              )}
            </div>
            {onOpenHelp && (
              <MechanicsHelpButton
                topicId="memory-3-tier"
                label="How the AI Remembers (3-Tier Memory)"
                onOpenHelp={onOpenHelp}
              />
            )}
          </div>

          {isHistoricalTurn && scopedEpisodic.laterChunksCount > 0 && (
            <div className="context-health-episodic-scope-note">
              Showing {episodicChunksCount} episodic{" "}
              {episodicChunksCount === 1 ? "chunk" : "chunks"} active as of Turn #
              {inspectedDepth} ({scopedEpisodic.laterChunksCount} later{" "}
              {scopedEpisodic.laterChunksCount === 1 ? "chunk exists" : "chunks exist"}{" "}
              on this branch).
            </div>
          )}

          {scopedEpisodic.chunks.length === 0 ? (
            <div className="ui-empty-state ui-empty-state--dashed">
              <p style={{ margin: 0, fontWeight: 600 }}>
                {isHistoricalTurn
                  ? `No episodic summaries existed yet as of Turn #${inspectedDepth}.`
                  : "No episodic summaries yet."}
              </p>
              <p
                style={{
                  margin: "6px 0 0",
                  color: "var(--text-muted)",
                  fontSize: "0.84rem",
                }}
              >
                {isHistoricalTurn && scopedEpisodic.laterChunksCount > 0
                  ? `${scopedEpisodic.laterChunksCount} episodic ${
                      scopedEpisodic.laterChunksCount === 1
                        ? "summary was"
                        : "summaries were"
                    } generated on later turns of this branch.`
                  : memoryConfig
                    ? `Once the active branch exceeds ${memoryConfig.working_memory_turns} turns, the oldest ${memoryConfig.episodic_chunk_size} turns are condensed into a Zone 2 episodic chunk here.`
                    : "Older turn slices are condensed automatically into Zone 2 episodic chunks once working memory fills."}
              </p>
            </div>
          ) : (
            <div className="context-health-episodic-list">
              {scopedEpisodic.chunks.map((chunk) => {
                const witnessNames = resolveWitnessNames(
                  chunk.witness_character_ids,
                  witnessNameMap
                );
                const keywords = (chunk.keywords ?? [])
                  .map((kw) => kw.trim())
                  .filter(Boolean);
                const hasSalience =
                  typeof chunk.salience_score === "number" &&
                  Number.isFinite(chunk.salience_score);
                const isHighSalience =
                  hasSalience && (chunk.salience_score ?? 0) >= 8;
                const hasMeta = witnessNames.length > 0 || keywords.length > 0;

                return (
                  <div key={chunk.id} className="context-health-episodic-card">
                    <div className="context-health-episodic-head">
                      <div className="context-health-episodic-title-group">
                        <span className="context-health-episodic-range">
                          Turns {chunk.start_turn_depth}–{chunk.end_turn_depth}
                        </span>
                        {chunk.title?.trim() && (
                          <strong className="context-health-episodic-title">
                            {chunk.title.trim()}
                          </strong>
                        )}
                      </div>
                      {hasSalience && (
                        <span
                          className={`context-health-episodic-salience${
                            isHighSalience ? " is-high" : ""
                          }`}
                        >
                          Salience {chunk.salience_score}/10
                        </span>
                      )}
                    </div>

                    <div className="context-health-episodic-body">
                      {chunk.summary_text}
                    </div>

                    {hasMeta && (
                      <div className="context-health-episodic-meta">
                        {witnessNames.length > 0 && (
                          <div className="context-health-episodic-witnesses">
                            <Users size={11} aria-hidden="true" />
                            <span>Witnesses:</span>
                            {witnessNames.map((name, idx) => (
                              <span
                                key={`${chunk.id}-w-${idx}`}
                                className="context-health-episodic-chip context-health-episodic-chip--witness"
                              >
                                {name}
                              </span>
                            ))}
                          </div>
                        )}
                        {keywords.length > 0 && (
                          <div className="context-health-episodic-keywords">
                            {keywords.map((kw, idx) => (
                              <span
                                key={`${chunk.id}-kw-${idx}`}
                                className="context-health-episodic-chip"
                              >
                                {kw}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
};
