import React from "react";
import { TagChipsInput } from "../TagChipsInput";

const HEIGHT_SHORTCUTS = ["180 cm", "175 cm", "185 cm", "168 cm", "190 cm", "162 cm"];

export interface PersonaAppearanceTabProps {
  isActive: boolean;
  isReadOnly: boolean;
  buildAndHeight: string;
  setBuildAndHeight: (val: string) => void;
  distinctiveFeatures: string[];
  setDistinctiveFeatures: (val: string[]) => void;
}

export const PersonaAppearanceTab: React.FC<PersonaAppearanceTabProps> = ({
  isActive,
  isReadOnly,
  buildAndHeight,
  setBuildAndHeight,
  distinctiveFeatures,
  setDistinctiveFeatures,
}) => (
  <div
    style={{
      display: isActive ? "flex" : "none",
      flexDirection: "column",
      gap: 14,
    }}
  >
    <div className="field-group">
      <label>Height</label>
      <input
        type="text"
        className="field-input"
        placeholder="e.g. 180 cm"
        value={buildAndHeight}
        disabled={isReadOnly}
        onChange={(e) => setBuildAndHeight(e.target.value)}
      />
      {!isReadOnly && (
        <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
          {HEIGHT_SHORTCUTS.map((sc) => (
            <button
              key={sc}
              type="button"
              className="btn btn-sm"
              style={{ fontSize: "0.68rem", padding: "1px 6px" }}
              onClick={() => setBuildAndHeight(sc)}
            >
              {sc}
            </button>
          ))}
        </div>
      )}
    </div>

    <div className="field-group">
      <label>
        Distinctive Features (Build, Anatomy, Hair, Eyes, Scars, Cyberware — Optional)
      </label>
      <TagChipsInput
        value={distinctiveFeatures}
        onChange={setDistinctiveFeatures}
        disabled={isReadOnly}
        placeholder="Add physical trait (e.g. lean wiry build, neon blue iris, scarred eyebrow, cybernetic left arm)..."
      />
    </div>
  </div>
);
