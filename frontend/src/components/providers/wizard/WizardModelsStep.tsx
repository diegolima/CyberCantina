import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  RefreshCw,
  Search,
} from "lucide-react";
import type { WebGpuCapabilities } from "../../../local/types";
import { isClaudeModelId } from "../../../local/remoteProviderDriver";
import type { LLMProvider, PromptCacheTtl, ProviderModelInfo, ProviderType } from "../../../types";
import { InfoTooltip } from "../../shared/InfoTooltip";
import { OllamaEnvGuide, copyCommandText } from "../OllamaEnvGuide";
import { resolveCuratedSuggestions } from "./curatedModelSuggestions";
import { OLLAMA_PULL_RECOMMENDATIONS } from "./wizardPresets";
import type {
  AssistantMode,
  WizardConnectionSnapshot,
  WizardScope,
} from "./wizardTypes";

export interface WizardModelsStepProps {
  scope: WizardScope;
  singleUserMode: boolean;
  zeroInstall: boolean;
  webgpuCapabilities: WebGpuCapabilities | null;
  localSnapshot: WizardConnectionSnapshot | null;
  cloudSnapshot: WizardConnectionSnapshot | null;
  healthyOllamaProviders: readonly LLMProvider[];
  selectedHealthyOllamaId: string | null;
  healthyOllamaModels: readonly string[];
  healthyOllamaModelsInfo: readonly ProviderModelInfo[];
  actorModel: string;
  clerkModel: string;
  assistantMode: AssistantMode;
  clerkRunOnCpu: boolean;
  promptCacheTtl?: PromptCacheTtl;
  recheckingLocal: boolean;
  onChangeActorModel: (model: string) => void;
  onChangeClerkModel: (model: string) => void;
  onChangeAssistantMode: (mode: AssistantMode) => void;
  onSelectHealthyOllamaId: (id: string) => void;
  onChangeClerkRunOnCpu: (val: boolean) => void;
  onChangePromptCacheTtl?: (ttl: PromptCacheTtl) => void;
  onRecheckLocalModels: (providerId?: string | null) => void;
  onAddLocalAssistant: () => void;
}

const OllamaPullPanel: React.FC<{
  rechecking: boolean;
  onRecheck: () => void;
  collapsible?: boolean;
}> = ({ rechecking, onRecheck, collapsible = false }) => {
  const [open, setOpen] = useState(!collapsible);
  const [copiedTag, setCopiedTag] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null && typeof window !== "undefined") {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  if (collapsible && !open) {
    return (
      <div className="wizard-pull-collapsed">
        <button
          type="button"
          className="ollama-env-toggle-link"
          onClick={() => setOpen(true)}
          aria-expanded={false}
        >
          <ChevronRight size={13} />
          <span>Want recommendations to pull?</span>
        </button>
      </div>
    );
  }

  return (
    <div className="wizard-pull-panel">
      <div className="wizard-pull-header">
        {collapsible ? (
          <button
            type="button"
            className="ollama-env-toggle-link"
            onClick={() => setOpen(false)}
            aria-expanded={true}
          >
            <ChevronDown size={13} />
            <span>Recommended models to pull by VRAM</span>
          </button>
        ) : (
          <span className="wizard-pull-title">
            No chat models installed on Ollama yet — pull one below, then re-check:
          </span>
        )}
        <button
          type="button"
          className="btn btn-sm"
          disabled={rechecking}
          onClick={onRecheck}
        >
          <RefreshCw size={12} className={rechecking ? "spin" : ""} />
          <span>{rechecking ? "Checking…" : "Re-check models"}</span>
        </button>
      </div>

      <div className="wizard-pull-grid">
        {OLLAMA_PULL_RECOMMENDATIONS.map((tier) => (
          <div key={tier.id} className="wizard-pull-tier-card">
            <div className="wizard-pull-tier-label">{tier.tierLabel}</div>
            {tier.recommendations.map((rec) => {
              const cmd = `ollama pull ${rec.tag}`;
              return (
                <div key={rec.tag} className="wizard-pull-item">
                  <div className="ollama-env-cmd-row">
                    <code className="ollama-env-cmd-code">{cmd}</code>
                    <button
                      type="button"
                      className="btn btn-sm ollama-env-copy-btn"
                      onClick={async () => {
                        const ok = await copyCommandText(cmd);
                        if (!ok) return;
                        setCopiedTag(rec.tag);
                        if (typeof window !== "undefined") {
                          if (copyTimerRef.current !== null) {
                            window.clearTimeout(copyTimerRef.current);
                          }
                          copyTimerRef.current = window.setTimeout(
                            () => setCopiedTag((cur) => (cur === rec.tag ? null : cur)),
                            1500
                          );
                        }
                      }}
                      title={`Copy ${cmd}`}
                      aria-label={`Copy ${cmd}`}
                    >
                      {copiedTag === rec.tag ? <Check size={11} /> : <Copy size={11} />}
                    </button>
                  </div>
                  <div className="form-hint">{rec.roleNote}</div>
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
};

export const WizardModelsStep: React.FC<WizardModelsStepProps> = ({
  scope,
  singleUserMode,
  zeroInstall,
  webgpuCapabilities,
  localSnapshot,
  cloudSnapshot,
  healthyOllamaProviders,
  selectedHealthyOllamaId,
  healthyOllamaModels,
  healthyOllamaModelsInfo,
  actorModel,
  clerkModel,
  assistantMode,
  clerkRunOnCpu,
  promptCacheTtl = "off",
  recheckingLocal,
  onChangeActorModel,
  onChangeClerkModel,
  onChangeAssistantMode,
  onSelectHealthyOllamaId,
  onChangeClerkRunOnCpu,
  onChangePromptCacheTtl,
  onRecheckLocalModels,
  onAddLocalAssistant,
}) => {
  const [actorSearch, setActorSearch] = useState("");
  const [clerkSearch, setClerkSearch] = useState("");

  // Primary (Storyteller) uses Cloud when cloudSnapshot is present; otherwise Local/WebGPU.
  const actorSource = cloudSnapshot ?? localSnapshot;
  const actorProviderType: ProviderType = actorSource?.providerType ?? "webgpu";
  const actorModels = useMemo(
    () => actorSource?.chatModels ?? [],
    [actorSource?.chatModels]
  );
  const actorModelsInfo = useMemo(
    () => actorSource?.modelsInfo ?? [],
    [actorSource?.modelsInfo]
  );

  const isPureWebGpu = zeroInstall && actorProviderType === "webgpu";
  const isLocalOnly = Boolean(localSnapshot && !cloudSnapshot && !isPureWebGpu);
  const isActorOllama =
    actorProviderType === "ollama" || actorProviderType === "browser_ollama";
  const showClaudePromptCache =
    (actorProviderType === "openrouter" || actorProviderType === "openai_compat") &&
    isClaudeModelId(actorModel);

  const hasLocalForHybrid = Boolean(
    cloudSnapshot && (localSnapshot || healthyOllamaProviders.length > 0)
  );
  const hybridLocalProviderType: ProviderType | null = localSnapshot
    ? localSnapshot.providerType
    : healthyOllamaProviders.find((p) => p.id === selectedHealthyOllamaId)?.type ??
      healthyOllamaProviders[0]?.type ??
      null;
  const hybridLocalLabel = localSnapshot ? localSnapshot.providerName : "Ollama";
  const hybridModels = localSnapshot ? localSnapshot.chatModels : healthyOllamaModels;
  const hybridModelsInfo = localSnapshot
    ? localSnapshot.modelsInfo
    : healthyOllamaModelsInfo;

  const actorSuggestions = useMemo(
    () =>
      resolveCuratedSuggestions({
        providerType: actorProviderType,
        presetId: actorSource?.presetId,
        chatModels: actorModels,
        modelsInfo: actorModelsInfo,
        role: "actor",
        webgpuCapabilities,
      }),
    [actorProviderType, actorSource?.presetId, actorModels, actorModelsInfo, webgpuCapabilities]
  );

  const filteredActorModels = useMemo(() => {
    const q = actorSearch.trim().toLowerCase();
    if (!q) return actorModels;
    return actorModels.filter((m) => m.toLowerCase().includes(q));
  }, [actorModels, actorSearch]);

  const clerkTargetType: ProviderType =
    assistantMode === "hybrid_local" && hybridLocalProviderType
      ? hybridLocalProviderType
      : actorProviderType;
  const clerkTargetModels =
    assistantMode === "hybrid_local" ? hybridModels : actorModels;
  const clerkTargetModelsInfo =
    assistantMode === "hybrid_local" ? hybridModelsInfo : actorModelsInfo;
  const clerkTargetPresetId =
    assistantMode === "hybrid_local"
      ? localSnapshot?.presetId ?? "ollama"
      : actorSource?.presetId;

  const clerkSuggestions = useMemo(
    () =>
      assistantMode === "mirror" || isPureWebGpu
        ? []
        : resolveCuratedSuggestions({
            providerType: clerkTargetType,
            presetId: clerkTargetPresetId,
            chatModels: clerkTargetModels,
            modelsInfo: clerkTargetModelsInfo,
            role: "clerk",
            webgpuCapabilities,
          }),
    [
      assistantMode,
      isPureWebGpu,
      clerkTargetType,
      clerkTargetPresetId,
      clerkTargetModels,
      clerkTargetModelsInfo,
      webgpuCapabilities,
    ]
  );

  const filteredClerkModels = useMemo(() => {
    const q = clerkSearch.trim().toLowerCase();
    if (!q) return clerkTargetModels;
    return clerkTargetModels.filter((m) => m.toLowerCase().includes(q));
  }, [clerkTargetModels, clerkSearch]);

  const isSplittingSameOllama =
    isLocalOnly &&
    isActorOllama &&
    assistantMode === "same_provider" &&
    Boolean(clerkModel) &&
    clerkModel !== actorModel;

  const browserOrigin = typeof window !== "undefined" ? window.location.origin : "*";
  const showMultiUserBrowserOllamaWarning =
    scope === "system" &&
    !singleUserMode &&
    assistantMode === "hybrid_local" &&
    hybridLocalProviderType === "browser_ollama";

  return (
    <div className="wizard-step-body">
      <div className="wizard-step-intro">
        <h3 className="wizard-step-title">Choose Your Models</h3>
        <p className="wizard-step-subtitle">
          Curated suggestions based on public creative writing benchmarks and community
          feedback—you can pick any model below or change this anytime in Models.
        </p>
      </div>

      {/* 1. Storyteller (Primary / Actor) */}
      <div className="wizard-role-panel">
        <div className="wizard-role-panel-header">
          <div className="wizard-role-panel-title">
            <span>1. Storyteller (Prose &amp; Dialogue)</span>
            <InfoTooltip
              placement="bottom"
              align="left"
              text="Writes scenes, narration, and character dialogue."
            />
          </div>
          <span className="ui-pill ui-pill--xs ui-pill--amber">
            {actorSource?.providerName ?? "WebGPU"}
          </span>
        </div>

        {isActorOllama && actorModels.length === 0 ? (
          <OllamaPullPanel
            rechecking={recheckingLocal}
            onRecheck={() => onRecheckLocalModels(localSnapshot?.providerId)}
          />
        ) : (
          <>
            {actorSuggestions.length > 0 && (
              <div className="wizard-suggestion-grid">
                {actorSuggestions.map((sug) => {
                  const selected = actorModel === sug.modelId;
                  return (
                    <button
                      key={sug.slotId}
                      type="button"
                      className={`wizard-suggestion-card${selected ? " is-selected" : ""}`}
                      onClick={() => onChangeActorModel(sug.modelId)}
                    >
                      <span
                        className={`ui-pill ui-pill--xs${
                          selected ? " ui-pill--amber" : ""
                        }`}
                      >
                        {sug.badge}
                      </span>
                      <div className="wizard-suggestion-id">{sug.modelId}</div>
                      <div className="wizard-suggestion-rationale">{sug.rationale}</div>
                    </button>
                  );
                })}
              </div>
            )}

            <div className="wizard-model-picker-row">
              {actorModels.length > 8 && (
                <div className="wizard-search-wrap">
                  <Search size={13} />
                  <input
                    className="form-input wizard-search-input"
                    value={actorSearch}
                    placeholder="Filter live probed models…"
                    aria-label="Filter Storyteller models"
                    onChange={(e) => setActorSearch(e.target.value)}
                  />
                </div>
              )}
              <select
                className="field-select wizard-model-select"
                aria-label="Storyteller model"
                value={actorModel}
                onChange={(e) => onChangeActorModel(e.target.value)}
              >
                {!actorModel && <option value="">Select a model…</option>}
                {actorModel && !filteredActorModels.includes(actorModel) && (
                  <option value={actorModel}>{actorModel} (current)</option>
                )}
                {filteredActorModels.length === 0 && actorSearch.trim() !== "" && (
                  <option value="" disabled>
                    No matching models
                  </option>
                )}
                {filteredActorModels.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </div>

            {isActorOllama && (
              <OllamaPullPanel
                collapsible
                rechecking={recheckingLocal}
                onRecheck={() => onRecheckLocalModels(localSnapshot?.providerId)}
              />
            )}

            {showClaudePromptCache && (
              <div className="wizard-cache-box">
                <div className="provider-label-row">
                  <label className="form-label" htmlFor="wizard-claude-prompt-cache" style={{ marginBottom: 0 }}>
                    Prompt Cache (Claude)
                  </label>
                  <InfoTooltip
                    align="left"
                    text="Optional Anthropic cache_control breakpoints for Phase 4 Storyteller turns. Off avoids cache-write surcharges if you take >5 minutes between turns. 5m (1.25× write) and 1h (2.0× write) cut repeat prompt reads ~90% (0.1×)."
                  />
                </div>
                <select
                  id="wizard-claude-prompt-cache"
                  className="field-select"
                  value={promptCacheTtl}
                  onChange={(e) => onChangePromptCacheTtl?.(e.target.value as PromptCacheTtl)}
                >
                  <option value="off">Off — No write surcharge (Default)</option>
                  <option value="5m">5m TTL — 1.25× write, ~90% off steady-pace reads</option>
                  <option value="1h">1h TTL — 2.0× write, ~90% off across long pauses</option>
                </select>
              </div>
            )}
          </>
        )}
      </div>

      {/* 2. Behind-the-Scenes Assistant (Auxiliary / Clerk) */}
      <div className="wizard-role-panel">
        <div className="wizard-role-panel-header">
          <div className="wizard-role-panel-title">
            <span>2. Behind-the-Scenes Assistant (Thoughts, Memory &amp; Rules)</span>
            <InfoTooltip
              placement="top"
              align="right"
              text="Handles private character thoughts, intent checks, and memory updates on every turn."
            />
          </div>
          {!localSnapshot && cloudSnapshot && healthyOllamaProviders.length > 0 && (
            <span className="ui-pill ui-pill--xs ui-pill--emerald">
              Healthy Ollama detected
            </span>
          )}
        </div>

        {isPureWebGpu ? (
          <div className="provider-note">
            Locked to <strong>Same as Storyteller</strong> — WebGPU runs a single shared model in
            browser GPU memory.
          </div>
        ) : (
          <>
            <div className="wizard-assistant-modes">
              {!isLocalOnly ? (
                <button
                  type="button"
                  className={`wizard-mini-card${assistantMode === "same_provider" ? " is-selected" : ""}`}
                  onClick={() => onChangeAssistantMode("same_provider")}
                >
                  <div className="wizard-mini-card-title">Fast, cheap cloud model</div>
                  <div className="wizard-mini-card-desc">
                    Recommended for pure cloud: low cost, parallel speed, works on mobile.
                  </div>
                </button>
              ) : (
                <button
                  type="button"
                  className={`wizard-mini-card${assistantMode === "same_provider" ? " is-selected" : ""}`}
                  onClick={() => onChangeAssistantMode("same_provider")}
                >
                  <div className="wizard-mini-card-title">Separate local model</div>
                  <div className="wizard-mini-card-desc">
                    Pick a smaller local model dedicated to rules &amp; memory.
                  </div>
                </button>
              )}

              <button
                type="button"
                className={`wizard-mini-card${assistantMode === "mirror" ? " is-selected" : ""}`}
                onClick={() => onChangeAssistantMode("mirror")}
              >
                <div className="wizard-mini-card-title">Same as Storyteller</div>
                <div className="wizard-mini-card-desc">
                  {isLocalOnly
                    ? "Recommended on 1 GPU. Simpler setup and lower VRAM usage."
                    : "Simplest setup using one model for everything."}
                </div>
              </button>

              {hasLocalForHybrid ? (
                <button
                  type="button"
                  className={`wizard-mini-card${assistantMode === "hybrid_local" ? " is-selected" : ""}`}
                  onClick={() => onChangeAssistantMode("hybrid_local")}
                >
                  <div className="wizard-mini-card-title">
                    Local {hybridLocalLabel} (save costs)
                  </div>
                  <div className="wizard-mini-card-desc">
                    Runs character thoughts, memory, and rules locally so cloud usage only pays for
                    story prose.
                  </div>
                </button>
              ) : (
                !isLocalOnly && (
                  <div className="wizard-mini-card wizard-mini-card--dashed">
                    <div className="wizard-mini-card-desc">
                      Run Ollama locally? Pair it to save cloud costs on background turns.
                    </div>
                    <button
                      type="button"
                      className="wizard-text-link"
                      onClick={onAddLocalAssistant}
                    >
                      Want to add a local Ollama assistant? →
                    </button>
                  </div>
                )
              )}
            </div>

            {assistantMode !== "mirror" && (
              <div className="wizard-clerk-detail">
                {assistantMode === "hybrid_local" &&
                  !localSnapshot &&
                  healthyOllamaProviders.length > 1 && (
                    <div className="form-group">
                      <label className="form-label" htmlFor="wizard-hybrid-ollama-select">
                        Local Ollama provider
                      </label>
                      <select
                        id="wizard-hybrid-ollama-select"
                        className="field-select"
                        value={selectedHealthyOllamaId ?? healthyOllamaProviders[0].id}
                        onChange={(e) => onSelectHealthyOllamaId(e.target.value)}
                      >
                        {healthyOllamaProviders.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}

                {assistantMode === "hybrid_local" &&
                (hybridLocalProviderType === "ollama" ||
                  hybridLocalProviderType === "browser_ollama") &&
                clerkTargetModels.length === 0 ? (
                  <OllamaPullPanel
                    rechecking={recheckingLocal}
                    onRecheck={() =>
                      onRecheckLocalModels(
                        localSnapshot?.providerId ?? selectedHealthyOllamaId
                      )
                    }
                  />
                ) : (
                  <>
                    {clerkSuggestions.length > 0 && (
                      <div className="wizard-suggestion-grid">
                        {clerkSuggestions.map((sug) => {
                          const selected = clerkModel === sug.modelId;
                          return (
                            <button
                              key={sug.slotId}
                              type="button"
                              className={`wizard-suggestion-card${selected ? " is-selected" : ""}`}
                              onClick={() => onChangeClerkModel(sug.modelId)}
                            >
                              <span
                                className={`ui-pill ui-pill--xs${
                                  selected ? " ui-pill--amber" : ""
                                }`}
                              >
                                {sug.badge}
                              </span>
                              <div className="wizard-suggestion-id">{sug.modelId}</div>
                              <div className="wizard-suggestion-rationale">{sug.rationale}</div>
                            </button>
                          );
                        })}
                      </div>
                    )}

                    <div className="wizard-model-picker-row">
                      {clerkTargetModels.length > 8 && (
                        <div className="wizard-search-wrap">
                          <Search size={13} />
                          <input
                            className="form-input wizard-search-input"
                            value={clerkSearch}
                            placeholder="Filter live probed models…"
                            aria-label="Filter Assistant models"
                            onChange={(e) => setClerkSearch(e.target.value)}
                          />
                        </div>
                      )}
                      <select
                        className="field-select wizard-model-select"
                        aria-label="Assistant model"
                        value={clerkModel}
                        onChange={(e) => onChangeClerkModel(e.target.value)}
                      >
                        {!clerkModel && <option value="">Select an assistant model…</option>}
                        {clerkModel && !filteredClerkModels.includes(clerkModel) && (
                          <option value={clerkModel}>{clerkModel} (current)</option>
                        )}
                        {filteredClerkModels.length === 0 && clerkSearch.trim() !== "" && (
                          <option value="" disabled>
                            No matching models
                          </option>
                        )}
                        {filteredClerkModels.map((m) => (
                          <option key={m} value={m}>
                            {m}
                          </option>
                        ))}
                      </select>
                    </div>
                  </>
                )}

                {isLocalOnly && isActorOllama && (
                  <div className="provider-warning" role="status">
                    <AlertTriangle size={14} />
                    <div>
                      <div>
                        On a single GPU, using two different local models swaps weights in and out
                        of VRAM each turn unless the Assistant runs on CPU.
                      </div>
                      <label className="provider-inline-check" style={{ marginTop: 6 }}>
                        <input
                          type="checkbox"
                          checked={clerkRunOnCpu}
                          onChange={(e) => onChangeClerkRunOnCpu(e.target.checked)}
                        />
                        <span>Run Assistant on CPU (keep Storyteller pinned in VRAM)</span>
                      </label>
                    </div>
                  </div>
                )}

                {isSplittingSameOllama && (
                  <OllamaEnvGuide
                    title="Keep both models loaded in Ollama (OLLAMA_MAX_LOADED_MODELS=2)"
                    description="Even with Run Assistant on CPU enabled, Ollama counts the Assistant as a second loaded model slot. Increase loaded slots so Ollama does not reload weights on every turn:"
                    envVars={
                      actorProviderType === "browser_ollama"
                        ? [
                            { name: "OLLAMA_MAX_LOADED_MODELS", value: "2" },
                            { name: "OLLAMA_ORIGINS", value: browserOrigin },
                          ]
                        : [{ name: "OLLAMA_MAX_LOADED_MODELS", value: "2" }]
                    }
                  />
                )}

                {showMultiUserBrowserOllamaWarning && (
                  <div className="provider-warning" role="status">
                    <AlertTriangle size={14} />
                    <span>
                      <strong>Multi-user warning:</strong> this shared system Assistant uses{" "}
                      <strong>Ollama (Browser Relay)</strong>, so every player will need local
                      Ollama running on their own device.
                    </span>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};
