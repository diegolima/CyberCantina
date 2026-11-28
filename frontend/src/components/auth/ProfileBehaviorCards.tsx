import React, { useCallback, useEffect, useId, useState } from "react";
import {
  BookOpen,
  Brain,
  Compass,
  Cpu,
  type LucideIcon,
  MessageSquare,
  RotateCcw,
  ScrollText,
} from "lucide-react";
import type { AgentDispatchMode, DisclosureDetectionMode } from "../../types";
import {
  BEHAVIOR_CARD_META,
  type BehaviorIconKey,
} from "../../utils/profilePreferences";
import { IntegerField } from "../models/IntegerField";

export interface ProfileBehaviorValues {
  workingMemoryTurns: number;
  minWorkingMemoryTurns: number;
  lodSummaryChunks: number;
  lodImportanceBonus: number;
  zone2BudgetSharePct: number;
  recallBudgetProseTokens: number;
  recallBudgetCognitionTokens: number;
  maxSceneFlags: number;
  agentDispatchMode: AgentDispatchMode;
  personaDisclosureMode: DisclosureDetectionMode;
  delegateCognitionToClerk: boolean;
  gmModelRole: "primary" | "clerk";
  gmTemperature: number;
  gmMaxTokens: number;
  gmToolsEnabled: boolean;
  chapterMaxTokens?: number;
  chapterContextSize?: number | null;
  chapterTemperature?: number;
}

export interface ProfileBehaviorCardsProps {
  values: ProfileBehaviorValues;
  defaults: ProfileBehaviorValues;
  isLocked: boolean;
  clerkMirrorsActor?: boolean;
  onChangeField: <K extends keyof ProfileBehaviorValues>(
    key: K,
    value: ProfileBehaviorValues[K],
    opts?: { immediate?: boolean }
  ) => void;
  onFieldBlurSettled?: () => void;
  onBehaviorInvalidChange?: (invalidCount: number) => void;
}

const CARD_ICONS: Record<BehaviorIconKey, LucideIcon> = {
  dialogue: MessageSquare,
  recaps: ScrollText,
  recall: Brain,
  engine: Cpu,
  gm: Compass,
  chapters: BookOpen,
};

interface FieldResetButtonProps {
  fieldLabel: string;
  defaultDisplay: string;
  visible: boolean;
  onReset: () => void;
}

const FieldResetButton: React.FC<FieldResetButtonProps> = ({
  fieldLabel,
  defaultDisplay,
  visible,
  onReset,
}) => {
  if (!visible) return null;
  return (
    <button
      type="button"
      className="model-reset-btn"
      onClick={onReset}
      title={`Reset to system default (${defaultDisplay})`}
      aria-label={`Reset ${fieldLabel} to default (${defaultDisplay})`}
    >
      <RotateCcw size={12} />
    </button>
  );
};

function formatDispatchModeLabel(mode: AgentDispatchMode): string {
  return mode === "parallel" ? "Parallel" : "Sequential";
}

function formatDisclosureModeLabel(mode: DisclosureDetectionMode): string {
  if (mode === "token_matching") return "Token Matching";
  if (mode === "hybrid") return "Hybrid";
  return "LLM Intent";
}

/** 4 static Zone & Engine cards for the Preferences -> Behavior sub-tab. */
export const ProfileBehaviorCards: React.FC<ProfileBehaviorCardsProps> = ({
  values,
  defaults,
  isLocked,
  clerkMirrorsActor = false,
  onChangeField,
  onFieldBlurSettled,
  onBehaviorInvalidChange,
}) => {
  const dispatchSelectId = useId();
  const disclosureSelectId = useId();
  const delegateCheckboxId = useId();
  const gmRoleSelectId = useId();
  const gmTempInputId = useId();
  const gmToolsCheckboxId = useId();
  const chapterTempInputId = useId();
  const chapterCtxInputId = useId();

  const chapterMaxTokensVal = values.chapterMaxTokens ?? defaults.chapterMaxTokens ?? 4096;
  const chapterMaxTokensDefault = defaults.chapterMaxTokens ?? 4096;
  const chapterCtxVal = values.chapterContextSize ?? null;
  const chapterCtxDefault = defaults.chapterContextSize ?? null;
  const chapterTempVal = values.chapterTemperature ?? defaults.chapterTemperature ?? 0.7;
  const chapterTempDefault = defaults.chapterTemperature ?? 0.7;

  const [gmTempDraft, setGmTempDraft] = useState(values.gmTemperature.toFixed(2).replace(/\.?0+$/, (m) => (m === ".00" ? ".0" : m)));
  const [gmTempFocused, setGmTempFocused] = useState(false);
  const [chapterTempDraft, setChapterTempDraft] = useState(
    chapterTempVal.toFixed(2).replace(/\.?0+$/, (m) => (m === ".00" ? ".0" : m))
  );
  const [chapterTempFocused, setChapterTempFocused] = useState(false);
  const [chapterCtxDraft, setChapterCtxDraft] = useState(
    chapterCtxVal !== null ? String(chapterCtxVal) : ""
  );
  const [chapterCtxFocused, setChapterCtxFocused] = useState(false);

  useEffect(() => {
    if (!gmTempFocused) {
      setGmTempDraft(String(values.gmTemperature));
    }
  }, [values.gmTemperature, gmTempFocused]);

  useEffect(() => {
    if (!chapterTempFocused) {
      setChapterTempDraft(String(chapterTempVal));
    }
  }, [chapterTempVal, chapterTempFocused]);

  useEffect(() => {
    if (!chapterCtxFocused) {
      setChapterCtxDraft(chapterCtxVal !== null ? String(chapterCtxVal) : "");
    }
  }, [chapterCtxVal, chapterCtxFocused]);

  const parsedGmTemp = (() => {
    const trimmed = gmTempDraft.trim();
    if (!trimmed) return null;
    const num = Number(trimmed);
    if (!Number.isFinite(num) || num < 0 || num > 2) return null;
    return Math.round(num * 100) / 100;
  })();
  const gmTempValid = parsedGmTemp !== null;

  const parsedChapterTemp = (() => {
    const trimmed = chapterTempDraft.trim();
    if (!trimmed) return null;
    const num = Number(trimmed);
    if (!Number.isFinite(num) || num < 0 || num > 2) return null;
    return Math.round(num * 100) / 100;
  })();
  const chapterTempValid = parsedChapterTemp !== null;

  const parsedChapterCtx = (() => {
    const trimmed = chapterCtxDraft.trim();
    if (!trimmed) return { valid: true, value: null as number | null };
    const num = Number(trimmed);
    if (!Number.isInteger(num) || num < 4096 || num > 131072) {
      return { valid: false, value: null as number | null };
    }
    return { valid: true, value: num };
  })();

  const [invalidMap, setInvalidMap] = useState<Record<string, boolean>>({});

  const setFieldValidity = useCallback((fieldKey: string, valid: boolean) => {
    setInvalidMap((prev) => {
      const wasInvalid = Boolean(prev[fieldKey]);
      const isInvalid = !valid;
      if (wasInvalid === isInvalid) return prev;
      return { ...prev, [fieldKey]: isInvalid };
    });
  }, []);

  useEffect(() => {
    setFieldValidity("gmTemperature", gmTempValid);
  }, [gmTempValid, setFieldValidity]);

  useEffect(() => {
    setFieldValidity("chapterTemperature", chapterTempValid);
  }, [chapterTempValid, setFieldValidity]);

  useEffect(() => {
    setFieldValidity("chapterContextSize", parsedChapterCtx.valid);
  }, [parsedChapterCtx.valid, setFieldValidity]);

  useEffect(() => {
    const count = Object.values(invalidMap).filter(Boolean).length;
    onBehaviorInvalidChange?.(count);
  }, [invalidMap, onBehaviorInvalidChange]);

  const cardMap = Object.fromEntries(
    BEHAVIOR_CARD_META.map((meta) => [meta.id, meta])
  ) as Record<BehaviorIconKey, (typeof BEHAVIOR_CARD_META)[number]>;

  const renderCardHeader = (id: BehaviorIconKey) => {
    const meta = cardMap[id];
    const Icon = CARD_ICONS[id];
    return (
      <div className="behavior-card-header">
        <div
          className="behavior-card-icon-box"
          style={{ "--card-accent-color": meta.accent } as React.CSSProperties}
        >
          <Icon size={16} />
        </div>
        <div className="behavior-card-title-block">
          <div className="behavior-card-title">{meta.title}</div>
          <div className="behavior-card-subtitle">{meta.subtitle}</div>
        </div>
      </div>
    );
  };

  return (
    <div className="behavior-cards-grid">
      {/* 1. Recent Dialogue (Working Memory · Zone 3) */}
      <section
        className="behavior-card"
        style={{ "--card-accent-color": cardMap.dialogue.accent } as React.CSSProperties}
      >
        {renderCardHeader("dialogue")}
        <div className="behavior-card-fields">
          <IntegerField
            label="Verbatim Turns (N)"
            value={values.workingMemoryTurns}
            min={4}
            max={64}
            disabled={isLocked}
            hint="Number of recent turns kept verbatim before older dialogue condenses into recaps."
            onCommit={(v) => onChangeField("workingMemoryTurns", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("workingMemoryTurns", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="Verbatim Turns (N)"
                defaultDisplay={String(defaults.workingMemoryTurns)}
                visible={!isLocked && values.workingMemoryTurns !== defaults.workingMemoryTurns}
                onReset={() =>
                  onChangeField("workingMemoryTurns", defaults.workingMemoryTurns, {
                    immediate: true,
                  })
                }
              />
            }
          />
          <IntegerField
            label="Min Protected Turns"
            value={values.minWorkingMemoryTurns}
            min={1}
            max={32}
            disabled={isLocked}
            hint="Floor of verbatim recent turns protected from overflow trimming before recaps degrade."
            onCommit={(v) => onChangeField("minWorkingMemoryTurns", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("minWorkingMemoryTurns", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="Min Protected Turns"
                defaultDisplay={String(defaults.minWorkingMemoryTurns)}
                visible={
                  !isLocked &&
                  values.minWorkingMemoryTurns !== defaults.minWorkingMemoryTurns
                }
                onReset={() =>
                  onChangeField("minWorkingMemoryTurns", defaults.minWorkingMemoryTurns, {
                    immediate: true,
                  })
                }
              />
            }
          />
        </div>
      </section>

      {/* 2. Story Recaps (Episodic Summaries · Zone 2) */}
      <section
        className="behavior-card"
        style={{ "--card-accent-color": cardMap.recaps.accent } as React.CSSProperties}
      >
        {renderCardHeader("recaps")}
        <div className="behavior-card-fields">
          <IntegerField
            label="Full Summary Chunks"
            value={values.lodSummaryChunks}
            min={1}
            max={32}
            disabled={isLocked}
            hint="Newest or pivotal recaps kept as full paragraphs before older ones shrink to 1-line synopses."
            onCommit={(v) => onChangeField("lodSummaryChunks", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("lodSummaryChunks", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="Full Summary Chunks"
                defaultDisplay={String(defaults.lodSummaryChunks)}
                visible={!isLocked && values.lodSummaryChunks !== defaults.lodSummaryChunks}
                onReset={() =>
                  onChangeField("lodSummaryChunks", defaults.lodSummaryChunks, {
                    immediate: true,
                  })
                }
              />
            }
          />
          <IntegerField
            label="High-Salience Bonus"
            value={values.lodImportanceBonus}
            min={0}
            max={10}
            disabled={isLocked}
            hint="Extra retention priority given to pivotal high-salience (≥8) story recaps."
            onCommit={(v) => onChangeField("lodImportanceBonus", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("lodImportanceBonus", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="High-Salience Bonus"
                defaultDisplay={String(defaults.lodImportanceBonus)}
                visible={!isLocked && values.lodImportanceBonus !== defaults.lodImportanceBonus}
                onReset={() =>
                  onChangeField("lodImportanceBonus", defaults.lodImportanceBonus, {
                    immediate: true,
                  })
                }
              />
            }
          />
          <IntegerField
            label="History Budget Share (%)"
            value={values.zone2BudgetSharePct}
            min={10}
            max={80}
            disabled={isLocked}
            hint="Maximum share of available history token budget allocated to story recaps."
            onCommit={(v) => onChangeField("zone2BudgetSharePct", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("zone2BudgetSharePct", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="History Budget Share (%)"
                defaultDisplay={`${defaults.zone2BudgetSharePct}%`}
                visible={!isLocked && values.zone2BudgetSharePct !== defaults.zone2BudgetSharePct}
                onReset={() =>
                  onChangeField("zone2BudgetSharePct", defaults.zone2BudgetSharePct, {
                    immediate: true,
                  })
                }
              />
            }
          />
        </div>
      </section>

      {/* 3. Long-Term Recall (Vector Memory & Lore) */}
      <section
        className="behavior-card"
        style={{ "--card-accent-color": cardMap.recall.accent } as React.CSSProperties}
      >
        {renderCardHeader("recall")}
        <div className="behavior-card-fields">
          <IntegerField
            label="Story Prose Recall Budget (tokens)"
            value={values.recallBudgetProseTokens}
            min={100}
            max={2000}
            disabled={isLocked}
            hint="Token budget for recalled memories and lorebook entries injected into Phase 4 prose (Zone 4)."
            onCommit={(v) => onChangeField("recallBudgetProseTokens", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("recallBudgetProseTokens", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="Story Prose Recall Budget (tokens)"
                defaultDisplay={String(defaults.recallBudgetProseTokens)}
                visible={
                  !isLocked &&
                  values.recallBudgetProseTokens !== defaults.recallBudgetProseTokens
                }
                onReset={() =>
                  onChangeField(
                    "recallBudgetProseTokens",
                    defaults.recallBudgetProseTokens,
                    { immediate: true }
                  )
                }
              />
            }
          />
          <IntegerField
            label="Character Cognition Recall Budget (tokens)"
            value={values.recallBudgetCognitionTokens}
            min={60}
            max={1000}
            disabled={isLocked}
            hint="Token budget for private memories recalled during Phase 3 character cognition."
            onCommit={(v) => onChangeField("recallBudgetCognitionTokens", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("recallBudgetCognitionTokens", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="Character Cognition Recall Budget (tokens)"
                defaultDisplay={String(defaults.recallBudgetCognitionTokens)}
                visible={
                  !isLocked &&
                  values.recallBudgetCognitionTokens !==
                    defaults.recallBudgetCognitionTokens
                }
                onReset={() =>
                  onChangeField(
                    "recallBudgetCognitionTokens",
                    defaults.recallBudgetCognitionTokens,
                    { immediate: true }
                  )
                }
              />
            }
          />
        </div>
      </section>

      {/* 4. Scene State & Turn Engine (Simulation & Pipeline · Zone 4) */}
      <section
        className="behavior-card"
        style={{ "--card-accent-color": cardMap.engine.accent } as React.CSSProperties}
      >
        {renderCardHeader("engine")}
        <div className="behavior-card-fields">
          <IntegerField
            label="Max Active Scene Flags"
            value={values.maxSceneFlags}
            min={1}
            max={50}
            disabled={isLocked}
            hint="Sliding FIFO cap on active scene condition flags tracked in world snapshots."
            onCommit={(v) => onChangeField("maxSceneFlags", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("maxSceneFlags", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="Max Active Scene Flags"
                defaultDisplay={String(defaults.maxSceneFlags)}
                visible={!isLocked && values.maxSceneFlags !== defaults.maxSceneFlags}
                onReset={() =>
                  onChangeField("maxSceneFlags", defaults.maxSceneFlags, {
                    immediate: true,
                  })
                }
              />
            }
          />

          <div className="form-group">
            <div className="behavior-field-label-row">
              <label className="form-label" htmlFor={dispatchSelectId}>
                Character Agent Dispatch Mode
              </label>
              <FieldResetButton
                fieldLabel="Character Agent Dispatch Mode"
                defaultDisplay={formatDispatchModeLabel(defaults.agentDispatchMode)}
                visible={!isLocked && values.agentDispatchMode !== defaults.agentDispatchMode}
                onReset={() =>
                  onChangeField("agentDispatchMode", defaults.agentDispatchMode, {
                    immediate: true,
                  })
                }
              />
            </div>
            <select
              id={dispatchSelectId}
              className="field-select"
              disabled={isLocked}
              value={values.agentDispatchMode}
              onChange={(e) =>
                onChangeField(
                  "agentDispatchMode",
                  e.target.value as AgentDispatchMode,
                  { immediate: true }
                )
              }
            >
              <option value="sequential">
                Sequential — One-at-a-Time (Single Local GPU / Ollama)
              </option>
              <option value="parallel">
                Parallel — Concurrent Dispatch (Cloud APIs / Multi-Slot vLLM)
              </option>
            </select>
            <div className="form-hint" style={{ fontSize: "0.7rem" }}>
              Sequential avoids local GPU contention; Parallel runs ensemble characters concurrently.
            </div>
          </div>

          <div className="form-group">
            <div className="behavior-field-label-row">
              <label className="form-label" htmlFor={disclosureSelectId}>
                Persona Disclosure Detection Strategy
              </label>
              <FieldResetButton
                fieldLabel="Persona Disclosure Detection Strategy"
                defaultDisplay={formatDisclosureModeLabel(
                  defaults.personaDisclosureMode
                )}
                visible={
                  !isLocked &&
                  values.personaDisclosureMode !== defaults.personaDisclosureMode
                }
                onReset={() =>
                  onChangeField(
                    "personaDisclosureMode",
                    defaults.personaDisclosureMode,
                    { immediate: true }
                  )
                }
              />
            </div>
            <select
              id={disclosureSelectId}
              className="field-select"
              disabled={isLocked}
              value={values.personaDisclosureMode}
              onChange={(e) =>
                onChangeField(
                  "personaDisclosureMode",
                  e.target.value as DisclosureDetectionMode,
                  { immediate: true }
                )
              }
            >
              <option value="llm_intent">
                LLM Intent (Semantic Phase 1 Analysis)
              </option>
              <option value="token_matching">
                Token Matching (Fast Deterministic Keywords)
              </option>
              <option value="hybrid">
                Hybrid (Token Matching + Semantic LLM)
              </option>
            </select>
            <div className="form-hint" style={{ fontSize: "0.7rem" }}>
              Controls how player persona secrets and revelations are detected each turn.
            </div>
          </div>

          <div className="form-group">
            <div className="behavior-field-label-row">
              <label
                className="behavior-toggle-label"
                htmlFor={delegateCheckboxId}
              >
                <input
                  id={delegateCheckboxId}
                  type="checkbox"
                  checked={values.delegateCognitionToClerk}
                  disabled={isLocked}
                  onChange={(e) =>
                    onChangeField("delegateCognitionToClerk", e.target.checked, {
                      immediate: true,
                    })
                  }
                />
                <span>Delegate Cognition to Clerk</span>
              </label>
              <FieldResetButton
                fieldLabel="Delegate Cognition to Clerk"
                defaultDisplay={defaults.delegateCognitionToClerk ? "On" : "Off"}
                visible={
                  !isLocked &&
                  values.delegateCognitionToClerk !==
                    defaults.delegateCognitionToClerk
                }
                onReset={() =>
                  onChangeField(
                    "delegateCognitionToClerk",
                    defaults.delegateCognitionToClerk,
                    { immediate: true }
                  )
                }
              />
            </div>
            <div className="form-hint" style={{ fontSize: "0.7rem" }}>
              Run Phase 3 character inner-thought cognition on the lighter Clerk model instead of the Actor model.
            </div>
          </div>
        </div>
      </section>

      {/* 5. GM Talk (Neuromancer · Out-of-Character Assistant) */}
      <section
        className="behavior-card"
        style={{ "--card-accent-color": cardMap.gm.accent } as React.CSSProperties}
      >
        {renderCardHeader("gm")}
        <div className="behavior-card-fields">
          <div className="form-group">
            <div className="behavior-field-label-row">
              <label className="form-label" htmlFor={gmRoleSelectId}>
                GM Model Role
              </label>
              <FieldResetButton
                fieldLabel="GM Model Role"
                defaultDisplay={defaults.gmModelRole === "clerk" ? "Clerk" : "Primary"}
                visible={!isLocked && values.gmModelRole !== defaults.gmModelRole}
                onReset={() =>
                  onChangeField("gmModelRole", defaults.gmModelRole, {
                    immediate: true,
                  })
                }
              />
            </div>
            <select
              id={gmRoleSelectId}
              className="field-select"
              disabled={isLocked}
              value={values.gmModelRole}
              onChange={(e) =>
                onChangeField(
                  "gmModelRole",
                  e.target.value as "primary" | "clerk",
                  { immediate: true }
                )
              }
            >
              <option value="primary">Primary (Actor Model)</option>
              <option value="clerk">Clerk (Auxiliary Model)</option>
            </select>
            <div className="form-hint" style={{ fontSize: "0.7rem" }}>
              {clerkMirrorsActor && values.gmModelRole === "clerk"
                ? "Clerk mirrors Actor is enabled in Models, so both roles share the Primary model."
                : "Select which configured model powers Neuromancer without changing loaded context size."}
            </div>
          </div>

          <div className="form-group">
            <div className="behavior-field-label-row">
              <label className="form-label" htmlFor={gmTempInputId}>
                GM Temperature
              </label>
              <FieldResetButton
                fieldLabel="GM Temperature"
                defaultDisplay={String(defaults.gmTemperature)}
                visible={!isLocked && values.gmTemperature !== defaults.gmTemperature}
                onReset={() => {
                  setGmTempDraft(String(defaults.gmTemperature));
                  onChangeField("gmTemperature", defaults.gmTemperature, {
                    immediate: true,
                  });
                }}
              />
            </div>
            <input
              id={gmTempInputId}
              type="text"
              inputMode="decimal"
              className={`form-input ${gmTempValid ? "" : "invalid"}`}
              style={gmTempValid ? undefined : { borderColor: "var(--accent-rose)" }}
              value={gmTempDraft}
              disabled={isLocked}
              aria-invalid={!gmTempValid}
              onFocus={() => setGmTempFocused(true)}
              onBlur={() => {
                setGmTempFocused(false);
                if (parsedGmTemp === null) {
                  setGmTempDraft(String(values.gmTemperature));
                } else {
                  setGmTempDraft(String(parsedGmTemp));
                  if (parsedGmTemp !== values.gmTemperature) {
                    onChangeField("gmTemperature", parsedGmTemp);
                  }
                }
                onFieldBlurSettled?.();
              }}
              onChange={(e) => {
                const raw = e.target.value;
                setGmTempDraft(raw);
                const t = raw.trim();
                if (t) {
                  const num = Number(t);
                  if (Number.isFinite(num) && num >= 0 && num <= 2) {
                    const rounded = Math.round(num * 100) / 100;
                    if (rounded !== values.gmTemperature) {
                      onChangeField("gmTemperature", rounded);
                    }
                  }
                }
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  (e.target as HTMLInputElement).blur();
                }
              }}
            />
            <div className="form-hint" style={{ fontSize: "0.7rem" }}>
              Sampling temperature (0.0–2.0, default 0.5) for grounded out-of-character answers.
            </div>
            {!gmTempValid && (
              <div className="nsf-error" role="alert">
                Enter a number between 0.0 and 2.0.
              </div>
            )}
          </div>

          <IntegerField
            label="GM Max Tokens"
            value={values.gmMaxTokens}
            min={128}
            max={4096}
            disabled={isLocked}
            hint="Maximum output tokens per Neuromancer response (128–4096, default 1024)."
            onCommit={(v) => onChangeField("gmMaxTokens", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("gmMaxTokens", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="GM Max Tokens"
                defaultDisplay={String(defaults.gmMaxTokens)}
                visible={!isLocked && values.gmMaxTokens !== defaults.gmMaxTokens}
                onReset={() =>
                  onChangeField("gmMaxTokens", defaults.gmMaxTokens, {
                    immediate: true,
                  })
                }
              />
            }
          />

          <div className="form-group">
            <div className="behavior-field-label-row">
              <label
                className="behavior-toggle-label"
                htmlFor={gmToolsCheckboxId}
              >
                <input
                  id={gmToolsCheckboxId}
                  type="checkbox"
                  checked={values.gmToolsEnabled}
                  disabled={isLocked}
                  onChange={(e) =>
                    onChangeField("gmToolsEnabled", e.target.checked, {
                      immediate: true,
                    })
                  }
                />
                <span>GM Agentic Tools</span>
              </label>
              <FieldResetButton
                fieldLabel="GM Agentic Tools"
                defaultDisplay={defaults.gmToolsEnabled ? "On" : "Off"}
                visible={
                  !isLocked &&
                  values.gmToolsEnabled !== defaults.gmToolsEnabled
                }
                onReset={() =>
                  onChangeField("gmToolsEnabled", defaults.gmToolsEnabled, {
                    immediate: true,
                  })
                }
              />
            </div>
            <div className="form-hint" style={{ fontSize: "0.7rem" }}>
              Allow Neuromancer to run read-only Codex/turn lookups and propose World Codex entries conversationally. Requires a tool-capable GM model (tip: keep a prose model on Primary and assign a tool-capable model to Clerk).
            </div>
          </div>
        </div>
      </section>

      <section className="behavior-card">
        {renderCardHeader("chapters")}
        <div className="behavior-card-body">
          <IntegerField
            label="Chapter Max Output Tokens"
            value={chapterMaxTokensVal}
            min={512}
            max={16384}
            disabled={isLocked}
            hint="Maximum output tokens per novel chapter generation pass (512–16384, default 4096)."
            onCommit={(v) => onChangeField("chapterMaxTokens", v)}
            onBlurSettled={onFieldBlurSettled}
            onValidityChange={(valid) => setFieldValidity("chapterMaxTokens", valid)}
            labelAction={
              <FieldResetButton
                fieldLabel="Chapter Max Output Tokens"
                defaultDisplay={String(chapterMaxTokensDefault)}
                visible={!isLocked && chapterMaxTokensVal !== chapterMaxTokensDefault}
                onReset={() =>
                  onChangeField("chapterMaxTokens", chapterMaxTokensDefault, {
                    immediate: true,
                  })
                }
              />
            }
          />

          <div className="form-group">
            <div className="behavior-field-label-row">
              <label htmlFor={chapterCtxInputId}>
                Chapter Context Window Override (Tokens)
              </label>
              <FieldResetButton
                fieldLabel="Chapter Context Window Override"
                defaultDisplay={
                  chapterCtxDefault !== null ? String(chapterCtxDefault) : "Inherit Actor"
                }
                visible={!isLocked && chapterCtxVal !== chapterCtxDefault}
                onReset={() => {
                  setChapterCtxDraft(
                    chapterCtxDefault !== null ? String(chapterCtxDefault) : ""
                  );
                  onChangeField("chapterContextSize", chapterCtxDefault, {
                    immediate: true,
                  });
                }}
              />
            </div>
            <input
              id={chapterCtxInputId}
              type="text"
              inputMode="numeric"
              className={`field-input ${!parsedChapterCtx.valid ? "nsf-input--invalid" : ""}`}
              value={chapterCtxDraft}
              placeholder="Inherit Actor context size"
              disabled={isLocked}
              onFocus={() => setChapterCtxFocused(true)}
              onBlur={() => {
                setChapterCtxFocused(false);
                if (!parsedChapterCtx.valid) {
                  setChapterCtxDraft(chapterCtxVal !== null ? String(chapterCtxVal) : "");
                } else if (parsedChapterCtx.value !== chapterCtxVal) {
                  onChangeField("chapterContextSize", parsedChapterCtx.value);
                }
                onFieldBlurSettled?.();
              }}
              onChange={(e) => {
                const raw = e.target.value;
                setChapterCtxDraft(raw);
                const t = raw.trim();
                if (!t) {
                  onChangeField("chapterContextSize", null);
                } else {
                  const num = Number(t);
                  if (Number.isInteger(num) && num >= 4096 && num <= 131072) {
                    onChangeField("chapterContextSize", num);
                  }
                }
              }}
            />
            <div className="form-hint" style={{ fontSize: "0.7rem" }}>
              Optional (4096–131072). Leave blank to inherit your Actor context size (recommended for local Ollama so chapter generation does not reload VRAM). Oversized chapters automatically fall back to multi-chunk drafting.
            </div>
            {!parsedChapterCtx.valid && (
              <div className="nsf-error" role="alert">
                Leave blank to inherit Actor, or enter an integer between 4096 and 131072.
              </div>
            )}
          </div>

          <div className="form-group">
            <div className="behavior-field-label-row">
              <label htmlFor={chapterTempInputId}>Chapter Temperature</label>
              <FieldResetButton
                fieldLabel="Chapter Temperature"
                defaultDisplay={String(chapterTempDefault)}
                visible={!isLocked && chapterTempVal !== chapterTempDefault}
                onReset={() => {
                  setChapterTempDraft(String(chapterTempDefault));
                  onChangeField("chapterTemperature", chapterTempDefault, {
                    immediate: true,
                  });
                }}
              />
            </div>
            <input
              id={chapterTempInputId}
              type="text"
              inputMode="decimal"
              className={`field-input ${!chapterTempValid ? "nsf-input--invalid" : ""}`}
              value={chapterTempDraft}
              disabled={isLocked}
              onFocus={() => setChapterTempFocused(true)}
              onBlur={() => {
                setChapterTempFocused(false);
                if (parsedChapterTemp === null) {
                  setChapterTempDraft(String(chapterTempVal));
                } else if (parsedChapterTemp !== chapterTempVal) {
                  onChangeField("chapterTemperature", parsedChapterTemp);
                }
                onFieldBlurSettled?.();
              }}
              onChange={(e) => {
                const raw = e.target.value;
                setChapterTempDraft(raw);
                const t = raw.trim();
                if (t) {
                  const num = Number(t);
                  if (Number.isFinite(num) && num >= 0 && num <= 2) {
                    const rounded = Math.round(num * 100) / 100;
                    if (rounded !== chapterTempVal) {
                      onChangeField("chapterTemperature", rounded);
                    }
                  }
                }
              }}
            />
            <div className="form-hint" style={{ fontSize: "0.7rem" }}>
              Sampling temperature (0.0–2.0, default 0.7) for literary chapter prose.
            </div>
            {!chapterTempValid && (
              <div className="nsf-error" role="alert">
                Enter a number between 0.0 and 2.0.
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
};
