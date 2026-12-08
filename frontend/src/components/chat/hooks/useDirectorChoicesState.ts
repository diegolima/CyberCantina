import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../../api";
import {
  DEFAULT_GATE_DC,
  MAX_CHOICE_LABEL_LENGTH,
  MAX_CHOICE_OPTIONS,
  type CharacterChoiceOption,
  type CharacterChoiceSet,
  type CharacterRecord,
  type ChoicePreviewResponse,
  type ComposerTrayId,
  type DiceMode,
} from "../../../types";

export interface UseDirectorChoicesStateParams {
  initialCharId: string;
  presentCharacters: CharacterRecord[];
  activeTray: ComposerTrayId;
  setActiveTray: React.Dispatch<React.SetStateAction<ComposerTrayId>>;
  diceMode: DiceMode;
  setDiceMode: React.Dispatch<React.SetStateAction<DiceMode>>;
  diceOverride: string;
}

export function useDirectorChoicesState({
  initialCharId,
  presentCharacters,
  activeTray,
  setActiveTray,
  diceMode,
  setDiceMode,
  diceOverride,
}: UseDirectorChoicesStateParams) {
  const [stagedChoices, setStagedChoices] = useState<
    Record<string, CharacterChoiceSet>
  >({});
  const stagedChoicesRef = useRef(stagedChoices);
  stagedChoicesRef.current = stagedChoices;
  const [activeChoiceCharId, setActiveChoiceCharId] =
    useState<string>(initialCharId);
  const [choicePreview, setChoicePreview] =
    useState<ChoicePreviewResponse | null>(null);
  const [, setIsPreviewLoading] = useState(false);

  useEffect(() => {
    if (presentCharacters.length === 0) {
      if (activeChoiceCharId !== "") {
        setActiveChoiceCharId("");
      }
      if (activeTray === "choices") {
        setActiveTray("none");
      }
      return;
    }
    if (!presentCharacters.some((c) => c.id === activeChoiceCharId)) {
      setActiveChoiceCharId(presentCharacters[0].id);
    }
  }, [presentCharacters, activeChoiceCharId, activeTray, setActiveTray]);

  const activeCharRecord = useMemo(() => {
    return (
      presentCharacters.find((c) => c.id === activeChoiceCharId) ||
      presentCharacters[0]
    );
  }, [presentCharacters, activeChoiceCharId]);

  const hasActiveGates = useMemo(() => {
    return Object.values(stagedChoices).some((cs) =>
      cs.options.some((opt) => opt.gate && opt.gate !== "any")
    );
  }, [stagedChoices]);

  const totalStagedOptionsCount = useMemo(() => {
    return Object.values(stagedChoices).reduce(
      (acc, cs) => acc + (cs.options ? cs.options.length : 0),
      0
    );
  }, [stagedChoices]);

  // Decision D2: When gate choices are staged, promote disabled dice mode to auto
  useEffect(() => {
    if (hasActiveGates && diceMode === "disabled") {
      setDiceMode("auto");
    }
  }, [hasActiveGates, diceMode, setDiceMode]);

  // Decision D4: Preview choice odds from backend (structured gate signature avoids churn)
  const activeCharChoiceSet = stagedChoices[activeChoiceCharId];
  const activeCharChoiceSetRef = useRef(activeCharChoiceSet);
  activeCharChoiceSetRef.current = activeCharChoiceSet;
  const activeCharGateSignature = useMemo(() => {
    if (!activeCharChoiceSet || !activeCharChoiceSet.options) return "";
    return activeCharChoiceSet.options.map((o) => `${o.id}:${o.gate}`).join("|");
  }, [activeCharChoiceSet]);
  const activeCharGateDc = activeCharChoiceSet?.gate_difficulty_class;

  useEffect(() => {
    const latestChoiceSet = activeCharChoiceSetRef.current;
    if (
      !activeCharGateSignature ||
      !latestChoiceSet ||
      latestChoiceSet.options.length === 0
    ) {
      setChoicePreview(null);
      return;
    }

    const controller = new AbortController();
    setIsPreviewLoading(true);

    const parsedOverride =
      diceMode === "forced" && diceOverride.trim() !== ""
        ? parseInt(diceOverride.trim(), 10)
        : null;

    api
      .previewChoices(
        {
          choice_set: {
            character_id:
              latestChoiceSet.character_id || activeChoiceCharId,
            options: latestChoiceSet.options.map((o) => ({
              id: o.id,
              label: o.label || "",
              gate: o.gate || "any",
            })),
            gate_difficulty_class:
              activeCharGateDc ?? DEFAULT_GATE_DC,
          },
          dice_mode: diceMode,
          manual_dice_override:
            parsedOverride !== null && !isNaN(parsedOverride)
              ? parsedOverride
              : null,
        },
        controller.signal
      )
      .then((res) => {
        setChoicePreview(res);
        setIsPreviewLoading(false);
      })
      .catch((err) => {
        if (err.name !== "AbortError") {
          setIsPreviewLoading(false);
        }
      });

    return () => controller.abort();
  }, [
    activeChoiceCharId,
    activeCharGateSignature,
    activeCharGateDc,
    diceMode,
    diceOverride,
  ]);

  const handleAddOption = (charId: string) => {
    setStagedChoices((prev) => {
      const existing = prev[charId] || {
        character_id: charId,
        options: [],
        gate_difficulty_class: DEFAULT_GATE_DC,
      };
      if (existing.options.length >= MAX_CHOICE_OPTIONS) {
        return prev;
      }
      const newOpt: CharacterChoiceOption = {
        id: `opt_${Date.now()}_${existing.options.length + 1}`,
        label: "",
        gate: "any",
      };
      return {
        ...prev,
        [charId]: {
          ...existing,
          options: [...existing.options, newOpt],
        },
      };
    });
  };

  const handleUpdateOption = (
    charId: string,
    optId: string,
    updates: Partial<CharacterChoiceOption>
  ) => {
    setStagedChoices((prev) => {
      const existing = prev[charId];
      if (!existing) return prev;
      return {
        ...prev,
        [charId]: {
          ...existing,
          options: existing.options.map((opt) =>
            opt.id === optId
              ? {
                  ...opt,
                  ...updates,
                  ...(updates.label !== undefined
                    ? {
                        label: updates.label.slice(0, MAX_CHOICE_LABEL_LENGTH),
                      }
                    : {}),
                }
              : opt
          ),
        },
      };
    });
  };

  const handleRemoveOption = (charId: string, optId: string) => {
    setStagedChoices((prev) => {
      const existing = prev[charId];
      if (!existing) return prev;
      const remaining = existing.options.filter((opt) => opt.id !== optId);
      if (remaining.length === 0) {
        const copy = { ...prev };
        delete copy[charId];
        return copy;
      }
      return {
        ...prev,
        [charId]: {
          ...existing,
          options: remaining,
        },
      };
    });
  };

  const handleSetDC = (charId: string, dc: number) => {
    setStagedChoices((prev) => {
      const existing = prev[charId] || {
        character_id: charId,
        options: [],
        gate_difficulty_class: dc,
      };
      return {
        ...prev,
        [charId]: {
          ...existing,
          gate_difficulty_class: dc,
        },
      };
    });
  };

  const handleClearCharChoices = (charId: string) => {
    setStagedChoices((prev) => {
      const copy = { ...prev };
      delete copy[charId];
      return copy;
    });
  };

  const handleClearAllChoices = () => {
    setStagedChoices({});
  };

  return {
    stagedChoices,
    setStagedChoices,
    stagedChoicesRef,
    activeChoiceCharId,
    setActiveChoiceCharId,
    choicePreview,
    activeCharRecord,
    hasActiveGates,
    totalStagedOptionsCount,
    handleAddOption,
    handleUpdateOption,
    handleRemoveOption,
    handleSetDC,
    handleClearCharChoices,
    handleClearAllChoices,
  };
}
