import React, { useState } from "react";
import { Check, ChevronDown, ChevronRight, Copy } from "lucide-react";

export type ClientOs = "windows" | "macos" | "linux";

export interface OllamaEnvVarSpec {
  name: string;
  value: string;
}

export interface OllamaEnvGuideProps {
  title: string;
  description?: string;
  envVars: ReadonlyArray<OllamaEnvVarSpec>;
  /** Optional extra hint displayed below the tabs (e.g. Local Network Access reminder). */
  extraNote?: string;
  /** Optional initial collapsed state (e.g. when CORS couldn't be confirmed). */
  defaultCollapsed?: boolean;
  collapseToggleLabel?: string;
}

interface NavigatorLike {
  userAgentData?: { platform?: string };
  platform?: string;
  userAgent?: string;
}

/**
 * Pure, SSR-safe client OS detector.
 * Defaults to "windows" when the OS cannot be determined (including SSR/Node environments).
 */
export function detectClientOs(nav?: NavigatorLike | null): ClientOs {
  const target =
    nav === undefined
      ? typeof window !== "undefined" && typeof navigator !== "undefined"
        ? (navigator as unknown as NavigatorLike)
        : null
      : nav;
  if (!target) return "windows";
  const rawPlatform = (
    target.userAgentData?.platform ||
    target.platform ||
    target.userAgent ||
    ""
  ).toLowerCase();

  if (!rawPlatform) return "windows";
  if (rawPlatform.includes("mac") || rawPlatform.includes("darwin") || rawPlatform.includes("iphone") || rawPlatform.includes("ipad")) {
    return "macos";
  }
  if (rawPlatform.includes("win")) {
    return "windows";
  }
  if (rawPlatform.includes("linux") || rawPlatform.includes("x11")) {
    return "linux";
  }
  return "windows";
}

interface OsStep {
  title: string;
  cmd?: string;
}

function buildOsSteps(os: ClientOs, envVars: ReadonlyArray<OllamaEnvVarSpec>): OsStep[] {
  const manualPrefix = envVars.map((v) => `${v.name}="${v.value}"`).join(" ");
  if (os === "windows") {
    return [
      ...envVars.map((v) => ({
        title: `Step 1 — Save ${v.name} (PowerShell or Command Prompt):`,
        cmd: `setx ${v.name} "${v.value}"`,
      })),
      {
        title: "Step 2 — Quit & reopen Ollama from the Windows system tray (bottom-right taskbar).",
      },
      {
        title: "Or, if running Ollama manually in PowerShell without the tray app:",
        cmd: `${envVars.map((v) => `$env:${v.name}="${v.value}"`).join("; ")}; ollama serve`,
      },
    ];
  }
  if (os === "macos") {
    return [
      ...envVars.map((v) => ({
        title: `Step 1 — Run in Terminal (${v.name}):`,
        cmd: `launchctl setenv ${v.name} "${v.value}"`,
      })),
      {
        title: "Step 2 — Quit & reopen Ollama from the macOS menu bar (top-right icon).",
      },
    ];
  }
  // Linux
  const systemdLines = envVars.map((v) => `Environment="${v.name}=${v.value}"`).join(" and ");
  return [
    {
      title: `If using systemd (ollama.service), add ${systemdLines} under [Service] via:`,
      cmd: "sudo systemctl edit ollama.service",
    },
    {
      title: "Then reload and restart the service:",
      cmd: "sudo systemctl restart ollama",
    },
    {
      title: "Or, if running Ollama manually in a terminal:",
      cmd: `${manualPrefix} ollama serve`,
    },
  ];
}

const OS_TABS: ReadonlyArray<{ id: ClientOs; label: string }> = [
  { id: "windows", label: "Windows" },
  { id: "macos", label: "macOS" },
  { id: "linux", label: "Linux" },
];

/**
 * Reusable 3-tab OS guide for setting Ollama environment variables (CORS origins,
 * OLLAMA_MAX_LOADED_MODELS, etc.). Automatically selects the browser's detected OS.
 */
export const OllamaEnvGuide: React.FC<OllamaEnvGuideProps> = ({
  title,
  description,
  envVars,
  extraNote,
  defaultCollapsed = false,
  collapseToggleLabel = "Show setup instructions",
}) => {
  const [selectedOs, setSelectedOs] = useState<ClientOs>(() => detectClientOs());
  const [expanded, setExpanded] = useState<boolean>(!defaultCollapsed);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  if (defaultCollapsed && !expanded) {
    return (
      <div className="ollama-env-collapsed">
        <button
          type="button"
          className="ollama-env-toggle-link"
          onClick={() => setExpanded(true)}
          aria-expanded={false}
        >
          <ChevronRight size={13} />
          <span>{collapseToggleLabel}</span>
        </button>
      </div>
    );
  }

  const steps = buildOsSteps(selectedOs, envVars);

  return (
    <div className="ollama-env-guide">
      <div className="ollama-env-guide-header">
        <div className="ollama-env-guide-title">
          {defaultCollapsed && (
            <button
              type="button"
              className="ollama-env-toggle-link"
              onClick={() => setExpanded(false)}
              aria-expanded={true}
            >
              <ChevronDown size={13} />
              <span>{title}</span>
            </button>
          )}
          {!defaultCollapsed && <span>{title}</span>}
        </div>
        <div className="ollama-env-os-tabs" role="tablist" aria-label="Operating system instructions">
          {OS_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={selectedOs === tab.id}
              className={`ollama-env-os-tab${selectedOs === tab.id ? " active" : ""}`}
              onClick={() => setSelectedOs(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {description && <div className="ollama-env-guide-desc">{description}</div>}

      <div className="ollama-env-steps" role="tabpanel">
        {steps.map((step, idx) => {
          const stepKey = `${selectedOs}-${idx}`;
          return (
            <div key={stepKey} className="ollama-env-step">
              <div className="ollama-env-step-title">{step.title}</div>
              {step.cmd && (
                <div className="ollama-env-cmd-row">
                  <code className="ollama-env-cmd-code">{step.cmd}</code>
                  <button
                    type="button"
                    className="btn btn-sm ollama-env-copy-btn"
                    onClick={() => {
                      void navigator.clipboard?.writeText(step.cmd!);
                      setCopiedId(stepKey);
                      window.setTimeout(() => setCopiedId((cur) => (cur === stepKey ? null : cur)), 1500);
                    }}
                    title="Copy command"
                    aria-label={`Copy ${selectedOs} command`}
                  >
                    {copiedId === stepKey ? <Check size={12} /> : <Copy size={12} />}
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {extraNote && <div className="ollama-env-guide-note">{extraNote}</div>}
    </div>
  );
};
