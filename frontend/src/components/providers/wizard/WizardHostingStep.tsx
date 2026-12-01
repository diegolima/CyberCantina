import React from "react";
import { AlertTriangle, Check, Cloud, Cpu, ExternalLink, Loader2, Server, Sparkles } from "lucide-react";
import type { WebGpuCapabilities } from "../../../local/types";
import { formatWebGpuTierLabel } from "../../../local/webgpuCapabilities";
import { getWebGpuModelSpec } from "../../../local/webgpuCatalog";
import type { WizardScope } from "./wizardTypes";

export interface WizardHostingStepProps {
  scope: WizardScope;
  zeroInstall: boolean;
  localSelected: boolean;
  cloudSelected: boolean;
  probingWebGpu: boolean;
  webgpuCapabilities: WebGpuCapabilities | null;
  onSelectZeroInstall: () => void;
  onToggleLocal: () => void;
  onToggleCloud: () => void;
  onFallbackAiHorde: () => void;
  onFallbackCloud: () => void;
}

export const WizardHostingStep: React.FC<WizardHostingStepProps> = ({
  scope,
  zeroInstall,
  localSelected,
  cloudSelected,
  probingWebGpu,
  webgpuCapabilities,
  onSelectZeroInstall,
  onToggleLocal,
  onToggleCloud,
  onFallbackAiHorde,
  onFallbackCloud,
}) => {
  const defaultWebGpuSpec = webgpuCapabilities?.recommendedDefaultModel
    ? getWebGpuModelSpec(webgpuCapabilities.recommendedDefaultModel)
    : undefined;

  return (
    <div className="wizard-step-body">
      <div className="wizard-step-intro">
        <h3 className="wizard-step-title">How do you want to run AI?</h3>
        <p className="wizard-step-subtitle">
          Choose one starting point—or select <strong>both Local and Cloud</strong> to pair them
          together.
        </p>
      </div>

      <div className="wizard-hosting-stack">
        {/* Option 1: Nothing set up (mutually exclusive) */}
        <button
          type="button"
          className={`wizard-choice-card${zeroInstall ? " is-selected is-assistive" : ""}`}
          onClick={onSelectZeroInstall}
          aria-pressed={zeroInstall}
        >
          <div className="wizard-choice-card-main">
            <div className="wizard-choice-card-title-row">
              <Sparkles size={15} color="var(--accent-violet)" />
              <span className="wizard-choice-card-title">I don&apos;t have anything set up</span>
              <span className="ui-pill ui-pill--xs ui-pill--purple">Browser / Guided Fallback</span>
            </div>
            <div className="wizard-choice-card-desc">
              Run directly in your browser if supported, or start with a free community/cloud option.
            </div>
          </div>
          <span className={`wizard-choice-indicator wizard-choice-indicator--radio${zeroInstall ? " is-checked" : ""}`}>
            {zeroInstall && <Check size={12} />}
          </span>
        </button>

        {zeroInstall && (
          <div className="wizard-webgpu-panel">
            {probingWebGpu && (
              <div className="wizard-inline-status">
                <Loader2 size={14} className="spin" />
                <span>Checking your browser GPU readiness…</span>
              </div>
            )}

            {!probingWebGpu && webgpuCapabilities?.supported && (
              <div className="wizard-status-box wizard-status-box--success">
                <div className="wizard-status-box-title">
                  <Cpu size={14} />
                  <span>Browser GPU Ready ({formatWebGpuTierLabel(webgpuCapabilities.tier)})</span>
                </div>
                <div className="wizard-status-box-text">
                  Recommended model:{" "}
                  <code>
                    {defaultWebGpuSpec?.label || webgpuCapabilities.recommendedDefaultModel}
                  </code>{" "}
                  ({defaultWebGpuSpec ? `~${(defaultWebGpuSpec.size_mb / 1024).toFixed(1)} GB` : "~2.5 GB"}{" "}
                  one-time browser cache download,{" "}
                  {defaultWebGpuSpec ? `${Math.round(defaultWebGpuSpec.maxContextTokens / 1024)}k` : "4k"}{" "}
                  context cap). Storyteller &amp; Assistant run on the same model automatically.
                </div>
              </div>
            )}

            {!probingWebGpu && webgpuCapabilities && !webgpuCapabilities.supported && (
              <div className="wizard-status-box wizard-status-box--warning">
                <div className="wizard-status-box-title">
                  <AlertTriangle size={14} />
                  <span>WebGPU is unavailable on this browser or GPU</span>
                </div>
                <div className="wizard-status-box-text">
                  {webgpuCapabilities.reason || "Your browser could not initialize WebGPU."}{" "}
                  Pick another starting point:
                </div>
                <div className="wizard-fallback-grid">
                  <button
                    type="button"
                    className="wizard-fallback-card"
                    onClick={onFallbackAiHorde}
                  >
                    <div className="wizard-fallback-card-title">AI Horde (Free)</div>
                    <div className="wizard-fallback-card-desc">
                      Community GPUs, zero install{scope === "system" ? ", no account needed" : ""}.
                      Slower queued turns.
                    </div>
                  </button>
                  <button
                    type="button"
                    className="wizard-fallback-card"
                    onClick={onFallbackCloud}
                  >
                    <div className="wizard-fallback-card-title">Cloud AI Service</div>
                    <div className="wizard-fallback-card-desc">
                      OpenRouter offers free-tier (<code>:free</code>) models &amp; fast streaming.
                    </div>
                  </button>
                  <a
                    className="wizard-fallback-card wizard-fallback-card--link"
                    href="https://ollama.com/download"
                    target="_blank"
                    rel="noreferrer"
                  >
                    <div className="wizard-fallback-card-title">
                      <span>Install Ollama</span>
                      <ExternalLink size={12} />
                    </div>
                    <div className="wizard-fallback-card-desc">
                      Download Ollama on your computer, then come back and pick Local AI server.
                    </div>
                  </a>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Option 2 & 3: Local & Cloud (multi-selectable) */}
        <div className="wizard-dual-grid">
          <button
            type="button"
            className={`wizard-choice-card${localSelected ? " is-selected" : ""}`}
            onClick={onToggleLocal}
            aria-pressed={localSelected}
          >
            <div className="wizard-choice-card-main">
              <div className="wizard-choice-card-title-row">
                <Server size={15} color="var(--accent-cyan)" />
                <span className="wizard-choice-card-title">I have a local AI server</span>
              </div>
              <div className="wizard-choice-card-desc">
                Ollama, LM Studio, KoboldCpp, llama.cpp, or vLLM on your PC or home server.
              </div>
            </div>
            <span className={`wizard-choice-indicator${localSelected ? " is-checked" : ""}`}>
              {localSelected && <Check size={12} />}
            </span>
          </button>

          <button
            type="button"
            className={`wizard-choice-card${cloudSelected ? " is-selected" : ""}`}
            onClick={onToggleCloud}
            aria-pressed={cloudSelected}
          >
            <div className="wizard-choice-card-main">
              <div className="wizard-choice-card-title-row">
                <Cloud size={15} color="var(--accent-amber)" />
                <span className="wizard-choice-card-title">I want to use a cloud AI service</span>
              </div>
              <div className="wizard-choice-card-desc">
                OpenRouter, NanoGPT, AI Horde, OpenAI, DeepSeek, Groq, or Gemini.
              </div>
            </div>
            <span className={`wizard-choice-indicator${cloudSelected ? " is-checked" : ""}`}>
              {cloudSelected && <Check size={12} />}
            </span>
          </button>
        </div>

        <div className="wizard-pairing-hint">
          <span>
            Tip: You can select <strong>both Local and Cloud</strong> to pair them—for example,
            cloud storytelling with a local assistant to save costs.
          </span>
          {localSelected && cloudSelected && (
            <span className="ui-pill ui-pill--xs ui-pill--amber">Dual Path: Local → Cloud</span>
          )}
        </div>
      </div>
    </div>
  );
};
