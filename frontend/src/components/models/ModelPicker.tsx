import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { assessWebGpuModelFit } from "../../local/webgpuCapabilities";
import { getWebGpuModelSpec } from "../../local/webgpuCatalog";
import { useOptionalLocalRelay } from "../../providers/LocalRelayContext";
import { LLMProvider } from "../../types";
import { ProviderColorPill, ScopeBadge, StatusDot } from "../providers/ProviderBadges";
import { useProviders } from "../providers/ProvidersContext";
import { isImeComposing } from "../../utils/keyboard";
import {
  ModelKind,
  RoleSelection,
  describeIssue,
  filterByKind,
  filterHordeSuggestions,
  modelAfterProviderChange,
  modelsForProvider,
  pickerIssues,
  sameModel,
} from "./modelPickerLogic";

export interface ModelPickerProps {
  /** Used for element ids and accessible names. */
  role: string;
  value: RoleSelection;
  onChange: (next: RoleSelection) => void;
  modelKind: ModelKind;
  /** Embedding uses a global, system-scope provider only. */
  systemOnly?: boolean;
  disabled?: boolean;
}

/**
 * Provider -> model cascade. Rules: a selection is NEVER replaced silently (a saved model that is
 * missing stays visible with a warning); changing provider keeps the model only if the new provider
 * has it, otherwise clears it so the form is invalid until the user picks one.
 */
export const ModelPicker: React.FC<ModelPickerProps> = ({
  role,
  value,
  onChange,
  modelKind,
  systemOnly,
  disabled,
}) => {
  const store = useProviders();
  const relay = useOptionalLocalRelay();
  const [showAll, setShowAll] = useState(false);
  const [comboboxOpen, setComboboxOpen] = useState(false);
  const [highlightIndex, setHighlightIndex] = useState(-1);
  const comboboxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleOutsideClick = (e: MouseEvent) => {
      if (comboboxRef.current && !comboboxRef.current.contains(e.target as Node)) {
        setComboboxOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  const selected = store.byId(value.providerId);
  const live = value.providerId ? store.status[value.providerId]?.result : undefined;
  const { models, source } = useMemo(() => modelsForProvider(selected, live), [selected, live]);
  const visibleModels = filterByKind(models, modelKind, showAll);
  const hidden = models.length - filterByKind(models, modelKind, false).length;
  const unreachable = value.providerId ? store.status[value.providerId]?.state === "unreachable" : false;
  const issues = pickerIssues(value, selected, visibleModels, source, unreachable ? false : undefined);

  const isAihorde = selected?.type === "aihorde";
  const isOpenrouter = selected?.type === "openrouter";
  const isNanoGpt = selected?.type === "nanogpt";
  const isOpenAiCompat = selected?.type === "openai_compat";
  const isWebGpu = selected?.type === "webgpu";
  const isCombobox = isOpenrouter || isAihorde || isNanoGpt || isOpenAiCompat;
  const webgpuSpec = isWebGpu ? getWebGpuModelSpec(value.model) : undefined;
  const selectedWebGpuFit =
    isWebGpu && webgpuSpec
      ? assessWebGpuModelFit(
          webgpuSpec,
          relay?.webgpuCapabilities,
          Boolean(relay?.cachedWebGpuModels?.has(webgpuSpec.name))
        )
      : null;

  const catalogSuggestions = useMemo(() => {
    if (!isOpenrouter && !isNanoGpt && !isOpenAiCompat) return [];
    const query = (value.model || "").trim().toLowerCase();
    if (query.length < 2) {
      return visibleModels.slice(0, 15);
    }
    return visibleModels
      .filter((m) => m.name.toLowerCase().includes(query) || m.family.toLowerCase().includes(query))
      .slice(0, 15);
  }, [isOpenrouter, isNanoGpt, isOpenAiCompat, value.model, visibleModels]);

  const aihordeSuggestions = useMemo(() => {
    if (!isAihorde) return [];
    return filterHordeSuggestions(visibleModels, value.model || "", 5);
  }, [isAihorde, value.model, visibleModels]);

  const suggestions = isAihorde ? aihordeSuggestions : catalogSuggestions;

  const selectable = (p: LLMProvider) =>
    (!systemOnly || p.scope === "system") && ((p.is_enabled && p.usable) || p.id === value.providerId);
  const options = store.providers.filter(selectable);
  const groups: { label: string; items: LLMProvider[] }[] = [
    { label: "System providers", items: options.filter((p) => p.scope === "system") },
    { label: "Personal providers", items: options.filter((p) => p.scope === "user") },
  ];

  const handleProvider = (providerId: string) => {
    const next = store.byId(providerId);
    const nextLive = store.status[providerId]?.result;
    const { models: nextModels } = modelsForProvider(next, nextLive);
    onChange({
      providerId: providerId || null,
      model: modelAfterProviderChange(value.model, filterByKind(nextModels, modelKind, showAll)),
    });
  };

  const modelInList = visibleModels.some((m) => sameModel(m.name, value.model));
  const providerId = `${role}-provider`;
  const modelId = `${role}-model`;

  return (
    <div className="model-picker">
      <div className="grid-2">
        <div className="form-group">
          <label className="form-label" htmlFor={providerId}>
            Provider
          </label>
          <select
            id={providerId}
            className="form-input"
            value={value.providerId ?? ""}
            disabled={disabled}
            onChange={(e) => handleProvider(e.target.value)}
          >
            <option value="">Select a provider…</option>
            {value.providerId && !selected && (
              <option value={value.providerId}>(missing provider)</option>
            )}
            {groups.map(
              (g) =>
                g.items.length > 0 && (
                  <optgroup key={g.label} label={g.label}>
                    {g.items.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                        {!p.is_enabled ? " (disabled)" : !p.usable ? " (unavailable)" : ""}
                      </option>
                    ))}
                  </optgroup>
                )
            )}
          </select>
          {selected && (
            <div className="model-picker-provider-line">
              <StatusDot provider={selected} status={store.status[selected.id]} />
              <ProviderColorPill color={selected.color}>{selected.name}</ProviderColorPill>
              <ScopeBadge scope={selected.scope} />
            </div>
          )}
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor={modelId}>
            Model
            {isAihorde && value.model && !modelInList && (
              <span className="badge badge--warning" style={{ fontSize: "0.75rem", marginLeft: "6px" }}>
                ⚠️ Worker Offline
              </span>
            )}
          </label>
          {isCombobox ? (
            <div className="model-combobox" ref={comboboxRef}>
              <input
                id={modelId}
                className="form-input"
                value={value.model}
                disabled={disabled || !value.providerId}
                placeholder={
                  isAihorde
                    ? "Search active Horde models (e.g. Stheno, L3, Gemma)..."
                    : isNanoGpt
                      ? "Type 2+ chars to filter (e.g. openai/gpt-5, deepseek/deepseek-r1)..."
                      : "Type 2+ chars to filter (e.g. anthropic/claude-3.5-sonnet)..."
                }
                autoComplete="off"
                onChange={(e) => {
                  onChange({ ...value, model: e.target.value });
                  setComboboxOpen(true);
                  setHighlightIndex(-1);
                }}
                onFocus={() => {
                  setComboboxOpen(true);
                  setHighlightIndex(-1);
                }}
                onKeyDown={(e) => {
                  if (!comboboxOpen) {
                    if (e.key === "ArrowDown") setComboboxOpen(true);
                    return;
                  }
                  if (e.key === "ArrowDown") {
                    e.preventDefault();
                    setHighlightIndex((prev) =>
                      prev + 1 < suggestions.length ? prev + 1 : 0
                    );
                  } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    setHighlightIndex((prev) =>
                      prev > 0 ? prev - 1 : suggestions.length - 1
                    );
                  } else if (
                    !isImeComposing(e) &&
                    e.key === "Enter" &&
                    highlightIndex >= 0 &&
                    highlightIndex < suggestions.length
                  ) {
                    e.preventDefault();
                    const chosen = suggestions[highlightIndex];
                    onChange({ ...value, model: chosen.name });
                    setComboboxOpen(false);
                  } else if (e.key === "Escape") {
                    setComboboxOpen(false);
                  }
                }}
              />
              {comboboxOpen && suggestions.length > 0 && (
                <ul className="model-suggestions-list" role="listbox">
                  {suggestions.map((m, idx) => (
                    <li
                      key={m.name}
                      className={`model-suggestion-item ${idx === highlightIndex ? "highlighted" : ""}`}
                      role="option"
                      aria-selected={m.name === value.model}
                      onMouseDown={(e) => {
                        e.preventDefault();
                        onChange({ ...value, model: m.name });
                        setComboboxOpen(false);
                      }}
                    >
                      <span className="model-suggestion-name">{m.name}</span>
                      {m.parameter_size && (
                        <span className="model-suggestion-meta">{m.parameter_size}</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : models.length > 0 ? (
            <select
              id={modelId}
              className="form-input"
              value={value.model}
              disabled={disabled || !value.providerId}
              onChange={(e) => onChange({ ...value, model: e.target.value })}
            >
              {!value.model && <option value="">Select a model…</option>}
              {value.model && !modelInList && (
                <option value={value.model}>{value.model} (not installed)</option>
              )}
              {visibleModels.map((m) => {
                let webgpuSuffix = "";
                if (isWebGpu) {
                  const spec = getWebGpuModelSpec(m.name);
                  const isCached = Boolean(relay?.cachedWebGpuModels?.has(m.name));
                  const fit = spec
                    ? assessWebGpuModelFit(spec, relay?.webgpuCapabilities, isCached)
                    : null;
                  if (fit?.status === "incompatible") {
                    webgpuSuffix = " · Unsupported";
                  } else if (fit?.status === "risky") {
                    webgpuSuffix = fit.reason?.startsWith("Tight storage")
                      ? " · Tight storage"
                      : " · High VRAM risk";
                    if (isCached) webgpuSuffix += " · Cached";
                  } else if (fit?.status === "recommended") {
                    webgpuSuffix = isCached ? " · Recommended · Cached" : " · Recommended";
                  } else if (isCached) {
                    webgpuSuffix = " · Cached";
                  }
                }
                return (
                  <option key={m.name} value={m.name}>
                    {m.name}
                    {m.parameter_size
                      ? ` (${m.parameter_size}${m.quantization_level ? `, ${m.quantization_level}` : ""})`
                      : ""}
                    {m.size_mb ? ` · ${m.size_mb} MB` : ""}
                    {!isWebGpu && source === "cached" ? " · cached" : ""}
                    {webgpuSuffix}
                  </option>
                );
              })}
            </select>
          ) : (
            <input
              id={modelId}
              className="form-input"
              value={value.model}
              disabled={disabled || !value.providerId}
              placeholder="No model list available. Type a model name"
              onChange={(e) => onChange({ ...value, model: e.target.value })}
            />
          )}
          {hidden > 0 && (
            <label className="provider-inline-check">
              <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
              Show all {models.length} models (not only {modelKind === "chat" ? "chat" : "embedding"} models)
            </label>
          )}
        </div>
      </div>

      {issues.map((issue, i) => (
        <div key={i} className="provider-warning" role="alert">
          <AlertTriangle size={13} /> {describeIssue(issue)}
        </div>
      ))}
      {!value.providerId && !disabled && store.providers.length > 0 && (
        <div className="provider-warning" role="alert">
          <AlertTriangle size={13} /> Choose a provider to continue.
        </div>
      )}
      {selectedWebGpuFit &&
        (selectedWebGpuFit.status === "risky" ||
          selectedWebGpuFit.status === "incompatible") &&
        selectedWebGpuFit.reason && (
          <div className="provider-warning" role="alert">
            <AlertTriangle size={13} /> {selectedWebGpuFit.reason}
          </div>
        )}
      {webgpuSpec && (
        <div className="form-hint" style={{ marginTop: 4 }}>
          {webgpuSpec.note} · Max context: {webgpuSpec.maxContextTokens} tokens
        </div>
      )}
    </div>
  );
};
