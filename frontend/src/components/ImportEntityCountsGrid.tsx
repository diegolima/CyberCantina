import React from "react";
import type { ImportInspectResponse } from "../types";

export interface ImportEntityCountsGridProps {
  inspectResult: ImportInspectResponse;
}

export const ImportEntityCountsGrid: React.FC<ImportEntityCountsGridProps> = ({
  inspectResult,
}) => {
  const bundledCastTotal = inspectResult.worlds.reduce(
    (sum, w) => sum + (w.bundled_cast_count ?? 0),
    0
  );

  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(3, 1fr)",
        gap: 8,
        textAlign: "center",
      }}
    >
      <div
        style={{
          padding: 10,
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 6,
        }}
      >
        <div
          style={{
            fontSize: "1.2rem",
            fontWeight: 700,
            color: "var(--accent-amber)",
          }}
        >
          {inspectResult.characters.length}
        </div>
        <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
          Characters
        </div>
      </div>
      <div
        style={{
          padding: 10,
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 6,
        }}
      >
        <div
          style={{
            fontSize: "1.2rem",
            fontWeight: 700,
            color: "var(--accent-cyan)",
          }}
        >
          {inspectResult.worlds.length}
        </div>
        <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
          Worlds
        </div>
        {bundledCastTotal > 0 && (
          <div
            style={{
              fontSize: "0.68rem",
              color: "var(--accent-amber)",
              marginTop: 2,
            }}
          >
            +{bundledCastTotal} bundled cast
          </div>
        )}
      </div>
      <div
        style={{
          padding: 10,
          background: "var(--bg-card)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 6,
        }}
      >
        <div
          style={{
            fontSize: "1.2rem",
            fontWeight: 700,
            color: "var(--accent-emerald)",
          }}
        >
          {inspectResult.personas.length}
        </div>
        <div style={{ fontSize: "0.75rem", color: "var(--text-muted)" }}>
          Personas
        </div>
      </div>
    </div>
  );
};
