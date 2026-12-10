import React, { useEffect, useId, useState } from "react";
import { RotateCcw } from "lucide-react";
import type { ModelProfile } from "../../types";
import { isChapterProfileChanged } from "../../utils/profilePreferences";
import { cloneSamplers } from "../../utils/samplerPresets";
import { IntegerField } from "../models/IntegerField";
import { ChapterModelOverrideControl } from "./ChapterModelOverrideControl";

export interface ChapterBehaviorValues {
  chapterActorProfile?: ModelProfile | null;
  chapterMaxTokens?: number;
  chapterContextSize?: number | null;
  chapterTemperature?: number;
}

export interface ProfileChapterBehaviorCardProps {
  header: React.ReactNode;
  values: ChapterBehaviorValues;
  defaults: ChapterBehaviorValues;
  isLocked: boolean;
  singleUserMode?: boolean;
  defaultActorProfile?: ModelProfile | null;
  onChangeField: <K extends keyof ChapterBehaviorValues>(
    key: K,
    value: ChapterBehaviorValues[K],
    opts?: { immediate?: boolean }
  ) => void;
  onFieldBlurSettled?: () => void;
  setFieldValidity: (fieldKey: string, valid: boolean) => void;
}

const ChapterFieldResetButton: React.FC<{
  fieldLabel: string;
  defaultDisplay: string;
  visible: boolean;
  onReset: () => void;
}> = ({ fieldLabel, defaultDisplay, visible, onReset }) => {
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

export const ProfileChapterBehaviorCard: React.FC<ProfileChapterBehaviorCardProps> = ({
  header,
  values,
  defaults,
  isLocked,
  singleUserMode = false,
  defaultActorProfile = null,
  onChangeField,
  onFieldBlurSettled,
  setFieldValidity,
}) => {
  const chapterTempInputId = useId();
  const chapterCtxInputId = useId();

  const chapterMaxTokensVal = values.chapterMaxTokens ?? defaults.chapterMaxTokens ?? 4096;
  const chapterMaxTokensDefault = defaults.chapterMaxTokens ?? 4096;
  const chapterCtxVal = values.chapterContextSize ?? null;
  const chapterCtxDefault = defaults.chapterContextSize ?? null;
  const chapterTempVal = values.chapterTemperature ?? defaults.chapterTemperature ?? 0.7;
  const chapterTempDefault = defaults.chapterTemperature ?? 0.7;

  const [chapterTempDraft, setChapterTempDraft] = useState(
    chapterTempVal.toFixed(2).replace(/\.?0+$/, (m) => (m === ".00" ? ".0" : m))
  );
  const [chapterTempFocused, setChapterTempFocused] = useState(false);
  const [chapterCtxDraft, setChapterCtxDraft] = useState(
    chapterCtxVal !== null ? String(chapterCtxVal) : ""
  );
  const [chapterCtxFocused, setChapterCtxFocused] = useState(false);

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

  useEffect(() => {
    setFieldValidity("chapterTemperature", chapterTempValid);
  }, [chapterTempValid, setFieldValidity]);

  useEffect(() => {
    setFieldValidity("chapterContextSize", parsedChapterCtx.valid);
  }, [parsedChapterCtx.valid, setFieldValidity]);

  const fallbackProfile: ModelProfile = defaultActorProfile ?? {
    provider_id: null,
    model: "",
    temperature: chapterTempVal,
    max_tokens: chapterMaxTokensVal,
    timeout_seconds: 120,
  };
  const currentChapterModel = values.chapterActorProfile ?? null;
  const defaultChapterModel = defaults.chapterActorProfile ?? null;
  const chapterModelChanged = isChapterProfileChanged(
    currentChapterModel,
    defaultChapterModel
  );

  return (
    <section className="behavior-card">
      {header}
      <div className="behavior-card-body">
        {singleUserMode ? (
          <div className="form-hint" style={{ fontSize: "0.74rem" }}>
            Configure a dedicated Chapter Novelization model in{" "}
            <strong>Admin → Models → Advanced Settings</strong>.
          </div>
        ) : (
          <ChapterModelOverrideControl
            idPrefix="profile-behavior"
            value={currentChapterModel}
            fallbackProfile={fallbackProfile}
            systemOnly={false}
            disabled={isLocked}
            maxTokens={chapterMaxTokensVal}
            onSamplersValidityChange={(valid) =>
              setFieldValidity("chapterSamplers", valid)
            }
            onChange={(next) =>
              onChangeField("chapterActorProfile", next, { immediate: true })
            }
            labelAction={
              <ChapterFieldResetButton
                fieldLabel="Chapter Novelization Model"
                defaultDisplay={
                  defaultChapterModel?.model
                    ? defaultChapterModel.model
                    : "Inherit Primary"
                }
                visible={!isLocked && chapterModelChanged}
                onReset={() =>
                  onChangeField(
                    "chapterActorProfile",
                    defaultChapterModel
                      ? {
                          ...defaultChapterModel,
                          samplers: cloneSamplers(defaultChapterModel.samplers),
                        }
                      : null,
                    { immediate: true }
                  )
                }
              />
            }
          />
        )}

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
            <ChapterFieldResetButton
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
            <ChapterFieldResetButton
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
            placeholder="Inherit Actor"
            className={`field-input ${!parsedChapterCtx.valid ? "nsf-input--invalid" : ""}`}
            value={chapterCtxDraft}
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
            <ChapterFieldResetButton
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
  );
};
