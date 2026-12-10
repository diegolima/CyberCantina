import React, { useState } from "react";
import { AlertTriangle, Check, ChevronDown, ChevronRight, Sparkles } from "lucide-react";
import { AppSettings } from "../../types";
import { ModelDeck } from "../models/ModelDeck";
import { ModelRoutingPanel } from "./ModelRoutingPanel";
import { ChapterModelOverrideControl } from "./ChapterModelOverrideControl";
import {
  DEFAULT_ACTOR_CONTEXT_SIZE,
  DEFAULT_CLERK_CONTEXT_SIZE,
} from "../models/modelLimits";
import { useProviders } from "../providers/ProvidersContext";
import { InfoTooltip } from "../shared/InfoTooltip";

export interface AdminModelsTabProps {
  appSettingsForm: AppSettings | null;
  setAppSettingsForm: React.Dispatch<React.SetStateAction<AppSettings | null>>;
  savingSettings: boolean;
  modelsDeckInvalid: number;
  setModelsDeckInvalid: (count: number) => void;
  staleEmbeddings: number;
  reindexing: boolean;
  handleReindex: () => Promise<void>;
  handleSaveSettings: (e: React.FormEvent) => Promise<void>;
  singleUserMode?: boolean;
  onOpenProvidersTab?: () => void;
  onOpenWizard?: () => void;
}

/** Format a compact live summary for the collapsed Advanced Settings header. */
export function formatAdvancedSettingsSummary(settings: AppSettings): string {
  const dispatchLabel =
    (settings.agent_dispatch_mode ?? "sequential") === "parallel"
      ? "Parallel dispatch"
      : "Sequential dispatch";
  const fallbackLabel = settings.allow_offline_fallback
    ? "Offline fallback on"
    : "Offline fallback off";
  const chapterTokens = settings.chapter_max_tokens ?? 4096;
  const chapterCtx =
    settings.chapter_context_size != null
      ? ` · ${Math.round(settings.chapter_context_size / 1024)}k ctx`
      : "";
  const chapterModel = settings.chapter_actor_profile?.model
    ? ` · ${settings.chapter_actor_profile.model}`
    : "";
  return `${dispatchLabel} · ${fallbackLabel} · Chapter ${chapterTokens} tok${chapterCtx}${chapterModel}`;
}

export const AdminModelsTab: React.FC<AdminModelsTabProps> = ({
  appSettingsForm,
  setAppSettingsForm,
  savingSettings,
  modelsDeckInvalid,
  setModelsDeckInvalid,
  staleEmbeddings,
  reindexing,
  handleReindex,
  handleSaveSettings,
  singleUserMode = false,
  onOpenProvidersTab,
  onOpenWizard,
}) => {
  const providerStore = useProviders();
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [chapterSamplersValid, setChapterSamplersValid] = useState(true);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {!appSettingsForm ? (
        <div
          style={{
            padding: "24px 0",
            textAlign: "center",
            color: "var(--text-secondary)",
            fontSize: "0.85rem",
          }}
        >
          Loading system model configuration...
        </div>
      ) : (
        <form
          onSubmit={handleSaveSettings}
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 14,
          }}
        >
          {providerStore.providers.length === 0 && !providerStore.loading && (
            <div className="provider-note admin-empty-providers-notice">
              <span>
                No providers exist yet. Add a provider first before assigning models to roles.
              </span>
              <div className="providers-header-actions">
                {onOpenWizard && (
                  <button
                    type="button"
                    className="btn btn-sm btn-purple"
                    onClick={onOpenWizard}
                  >
                    <Sparkles size={13} /> Help me choose
                  </button>
                )}
                {onOpenProvidersTab && (
                  <button
                    type="button"
                    className="btn btn-sm btn-amber"
                    onClick={onOpenProvidersTab}
                  >
                    Open Providers
                  </button>
                )}
              </div>
            </div>
          )}

          <ModelDeck
            scope="admin"
            actorSelection={{
              providerId: appSettingsForm.actor_profile.provider_id ?? null,
              model: appSettingsForm.actor_profile.model,
            }}
            onActorSelection={(sel) =>
              setAppSettingsForm({
                ...appSettingsForm,
                actor_profile: {
                  ...appSettingsForm.actor_profile,
                  provider_id: sel.providerId,
                  model: sel.model,
                },
              })
            }
            actorTemp={appSettingsForm.actor_profile.temperature}
            onActorTemp={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                actor_profile: { ...appSettingsForm.actor_profile, temperature: v },
              })
            }
            actorTokens={appSettingsForm.actor_profile.max_tokens}
            onActorTokens={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                actor_profile: { ...appSettingsForm.actor_profile, max_tokens: v },
              })
            }
            actorKeepAlive={appSettingsForm.actor_profile.keep_alive_minutes ?? 30}
            onActorKeepAlive={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                actor_profile: { ...appSettingsForm.actor_profile, keep_alive_minutes: v },
              })
            }
            actorContextSize={appSettingsForm.actor_profile.context_size ?? DEFAULT_ACTOR_CONTEXT_SIZE}
            onActorContextSize={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                actor_profile: { ...appSettingsForm.actor_profile, context_size: v },
              })
            }
            actorSamplers={appSettingsForm.actor_profile.samplers ?? null}
            onActorSamplers={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                actor_profile: { ...appSettingsForm.actor_profile, samplers: v },
              })
            }
            actorReasoningEffort={appSettingsForm.actor_profile.reasoning_effort ?? "auto"}
            onActorReasoningEffort={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                actor_profile: { ...appSettingsForm.actor_profile, reasoning_effort: v },
              })
            }
            clerkSelection={{
              providerId: appSettingsForm.clerk_profile.provider_id ?? null,
              model: appSettingsForm.clerk_profile.model,
            }}
            onClerkSelection={(sel) => {
              const newProv = sel.providerId ? providerStore.byId(sel.providerId) : null;
              const isOllama =
                !newProv || newProv.type === "ollama" || newProv.type === "browser_ollama";
              setAppSettingsForm({
                ...appSettingsForm,
                clerk_profile: {
                  ...appSettingsForm.clerk_profile,
                  provider_id: sel.providerId,
                  model: sel.model,
                  run_on_cpu: isOllama ? appSettingsForm.clerk_profile.run_on_cpu : false,
                },
              });
            }}
            clerkTemp={appSettingsForm.clerk_profile.temperature}
            onClerkTemp={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                clerk_profile: { ...appSettingsForm.clerk_profile, temperature: v },
              })
            }
            clerkTokens={appSettingsForm.clerk_profile.max_tokens}
            onClerkTokens={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                clerk_profile: { ...appSettingsForm.clerk_profile, max_tokens: v },
              })
            }
            clerkKeepAlive={appSettingsForm.clerk_profile.keep_alive_minutes ?? 30}
            onClerkKeepAlive={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                clerk_profile: { ...appSettingsForm.clerk_profile, keep_alive_minutes: v },
              })
            }
            clerkContextSize={appSettingsForm.clerk_profile.context_size ?? DEFAULT_CLERK_CONTEXT_SIZE}
            onClerkContextSize={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                clerk_profile: { ...appSettingsForm.clerk_profile, context_size: v },
              })
            }
            clerkReasoningEffort={appSettingsForm.clerk_profile.reasoning_effort ?? "auto"}
            onClerkReasoningEffort={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                clerk_profile: { ...appSettingsForm.clerk_profile, reasoning_effort: v },
              })
            }
            clerkMirrorsActor={!!appSettingsForm.clerk_mirrors_actor}
            onToggleClerkMirror={(val) =>
              setAppSettingsForm({
                ...appSettingsForm,
                clerk_mirrors_actor: val,
              })
            }
            clerkRunOnCpu={!!appSettingsForm.clerk_profile.run_on_cpu}
            onToggleClerkRunOnCpu={(val) =>
              setAppSettingsForm({
                ...appSettingsForm,
                clerk_profile: {
                  ...appSettingsForm.clerk_profile,
                  run_on_cpu: val,
                },
              })
            }
            vectorMode={appSettingsForm.embedding_profile.mode}
            onChangeVectorMode={(mode) =>
              setAppSettingsForm({
                ...appSettingsForm,
                embedding_profile: {
                  ...appSettingsForm.embedding_profile,
                  mode,
                },
              })
            }
            vectorSelection={{
              providerId: appSettingsForm.embedding_profile.provider_id ?? null,
              model: appSettingsForm.embedding_profile.model,
            }}
            onVectorSelection={(sel) =>
              setAppSettingsForm({
                ...appSettingsForm,
                embedding_profile: {
                  ...appSettingsForm.embedding_profile,
                  provider_id: sel.providerId,
                  model: sel.model,
                },
              })
            }
            workingMemoryTurns={appSettingsForm.memory_config.working_memory_turns}
            onWorkingMemoryTurns={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, working_memory_turns: v },
              })
            }
            episodicChunkSize={appSettingsForm.memory_config.episodic_chunk_size}
            onEpisodicChunkSize={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, episodic_chunk_size: v },
              })
            }
            maxSceneFlags={appSettingsForm.memory_config.max_scene_flags ?? 10}
            onMaxSceneFlags={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, max_scene_flags: v },
              })
            }
            ephemeralLifespan={appSettingsForm.memory_config.ephemeral_memory_lifespan_turns ?? 40}
            onEphemeralLifespan={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, ephemeral_memory_lifespan_turns: v },
              })
            }
            minWorkingMemoryTurns={appSettingsForm.memory_config.min_working_memory_turns ?? 4}
            onMinWorkingMemoryTurns={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, min_working_memory_turns: v },
              })
            }
            lodSummaryChunks={appSettingsForm.memory_config.lod_summary_chunks ?? 6}
            onLodSummaryChunks={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, lod_summary_chunks: v },
              })
            }
            lodImportanceBonus={appSettingsForm.memory_config.lod_importance_bonus ?? 2}
            onLodImportanceBonus={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, lod_importance_bonus: v },
              })
            }
            zone2BudgetSharePct={appSettingsForm.memory_config.zone2_budget_share_pct ?? 45}
            onZone2BudgetSharePct={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, zone2_budget_share_pct: v },
              })
            }
            recallBudgetProseTokens={appSettingsForm.memory_config.recall_budget_prose_tokens ?? 450}
            onRecallBudgetProseTokens={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, recall_budget_prose_tokens: v },
              })
            }
            recallBudgetCognitionTokens={appSettingsForm.memory_config.recall_budget_cognition_tokens ?? 450}
            onRecallBudgetCognitionTokens={(v) =>
              setAppSettingsForm({
                ...appSettingsForm,
                memory_config: { ...appSettingsForm.memory_config, recall_budget_cognition_tokens: v },
              })
            }
            staleEmbeddingsCount={staleEmbeddings}
            reindexing={reindexing}
            onReindex={handleReindex}
            onInvalidChange={setModelsDeckInvalid}
          />

          <ModelRoutingPanel
            scope="admin"
            config={
              appSettingsForm.model_routing ?? {
                enabled: false,
                classifier_profile: null,
                fallback_rule_id: null,
                rules: [],
              }
            }
            onChange={(next) =>
              setAppSettingsForm((prev) =>
                prev
                  ? {
                      ...prev,
                      model_routing: next,
                    }
                  : prev
              )
            }
            defaultActorProfile={appSettingsForm.actor_profile}
            defaultClerkProfile={appSettingsForm.clerk_profile}
            clerkMirrorsActor={!!appSettingsForm.clerk_mirrors_actor}
          />

          {/* Provider & model override policies */}
          <div
            className={`model-role-card${singleUserMode ? " admin-policies-card--disabled" : ""}`}
            style={{
              background:
                !singleUserMode && appSettingsForm.allow_user_providers
                  ? "var(--emerald-bg-subtle)"
                  : "var(--bg-card)",
            }}
          >
            <div className="model-role-title">User policies</div>
            {singleUserMode && (
              <div className="form-hint admin-policies-single-user-note">
                User policies only apply in multi-user mode. Set an admin password in Profile → Account to enable multi-user accounts.
              </div>
            )}

            <div className="admin-policy-check-row">
              <label className="provider-inline-check" style={{ fontSize: "0.84rem", marginTop: 0 }}>
                <input
                  type="checkbox"
                  checked={!!appSettingsForm.allow_user_providers}
                  disabled={singleUserMode}
                  onChange={(e) =>
                    setAppSettingsForm({
                      ...appSettingsForm,
                      allow_user_providers: e.target.checked,
                      allow_user_model_overrides: e.target.checked
                        ? true
                        : appSettingsForm.allow_user_model_overrides,
                    })
                  }
                />
                <strong>Allow users to add their own providers (BYOP)</strong>
              </label>
              <InfoTooltip
                align="left"
                text="Personal providers are private to their owner and cannot target local or private-network addresses. System providers stay available to everyone."
              />
            </div>

            <div className="admin-policy-check-row">
              <label className="provider-inline-check" style={{ fontSize: "0.84rem", marginTop: 0 }}>
                <input
                  type="checkbox"
                  checked={
                    !!appSettingsForm.allow_user_providers ||
                    appSettingsForm.allow_user_model_overrides
                  }
                  disabled={singleUserMode || !!appSettingsForm.allow_user_providers}
                  onChange={(e) =>
                    setAppSettingsForm({
                      ...appSettingsForm,
                      allow_user_model_overrides: e.target.checked,
                    })
                  }
                />
                <strong>Allow per-user model overrides</strong>
                {appSettingsForm.allow_user_providers && (
                  <span className="scope-badge scope-badge--system">Locked on (required by BYOP)</span>
                )}
              </label>
              <InfoTooltip
                align="left"
                text="Users can pick their own provider, model, and sampling in Profile → Models. When off, the system defaults above apply to everyone."
              />
            </div>

            <div
              style={{
                marginTop: 4,
                paddingTop: 10,
                borderTop: "1px solid var(--border-subtle)",
                display: "flex",
                flexDirection: "column",
                gap: 6,
                opacity: !singleUserMode && appSettingsForm.allow_user_providers ? 1 : 0.6,
              }}
            >
              <div className="admin-label-row">
                <label
                  htmlFor="provider-credential-store-select"
                  style={{
                    fontWeight: 600,
                    fontSize: "0.84rem",
                    color: "var(--text-primary)",
                  }}
                >
                  Provider Credential Store
                </label>
                <InfoTooltip
                  align="left"
                  text="Applies only to personal (user-scoped) providers. Shared system providers, Ollama (Browser Relay), and WebGPU are unaffected."
                />
              </div>
              <select
                id="provider-credential-store-select"
                className="field-select"
                disabled={singleUserMode || !appSettingsForm.allow_user_providers}
                value={appSettingsForm.provider_credential_store ?? "prefer_server"}
                onChange={(e) =>
                  setAppSettingsForm({
                    ...appSettingsForm,
                    provider_credential_store: e.target.value as
                      | "server_only"
                      | "prefer_server"
                      | "prefer_browser"
                      | "browser_only",
                  })
                }
              >
                <option value="server_only">
                  Server Only (forbid browser-stored credentials)
                </option>
                <option value="prefer_server">
                  Prefer Server (default; users may opt into browser-only)
                </option>
                <option value="prefer_browser">
                  Prefer Browser (default new keys to browser-only; server allowed)
                </option>
                <option value="browser_only">
                  Browser Only (forbid server storage; purge personal DB keys)
                </option>
              </select>
              {appSettingsForm.provider_credential_store === "server_only" && (
                <div className="form-hint" style={{ fontSize: "0.74rem" }}>
                  Existing browser-stored providers are paused while preserving keys in users&apos; browsers.
                </div>
              )}
              {appSettingsForm.provider_credential_store === "browser_only" && (
                <div className="provider-warning" role="status">
                  <AlertTriangle size={13} />
                  <span>
                    Saving Browser Only will prompt to permanently purge any stored personal provider credentials from the database.
                  </span>
                </div>
              )}
            </div>
          </div>

          {/* Collapsed Advanced Settings */}
          <div className="model-role-card admin-advanced-card">
            <button
              type="button"
              className="admin-advanced-toggle"
              aria-expanded={advancedOpen}
              onClick={() => setAdvancedOpen((prev) => !prev)}
            >
              <span className="admin-advanced-toggle-left">
                {advancedOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                <span className="model-role-title">Advanced Settings</span>
              </span>
              <span className="admin-advanced-summary">
                {formatAdvancedSettingsSummary(appSettingsForm)}
              </span>
            </button>

            {advancedOpen && (
              <div className="admin-advanced-body">
                {/* LLM Resilience & Fallback */}
                <div className="admin-advanced-subsection">
                  <div className="admin-label-row">
                    <span className="admin-subsection-title">LLM Resilience &amp; Fallback</span>
                    <InfoTooltip
                      align="left"
                      text="When off, a failing provider produces an error instead of simulated output. A model is never silently re-routed to a different provider."
                    />
                  </div>
                  <label className="provider-inline-check" style={{ fontSize: "0.82rem", marginTop: 0 }}>
                    <input
                      type="checkbox"
                      checked={appSettingsForm.allow_offline_fallback}
                      onChange={(e) =>
                        setAppSettingsForm({
                          ...appSettingsForm,
                          allow_offline_fallback: e.target.checked,
                        })
                      }
                    />
                    Allow heuristic offline simulation if a provider is unreachable
                  </label>
                </div>

                {/* Character Agent Dispatch Mode */}
                <div className="admin-advanced-subsection">
                  <div className="admin-label-row">
                    <label htmlFor="agent-dispatch-mode-select" className="admin-subsection-title">
                      Character Agent Dispatch Mode
                    </label>
                    <InfoTooltip
                      align="left"
                      text="Controls whether per-character state agents execute one-by-one (avoiding queue timeouts on single-GPU setups) or concurrently via asyncio.gather."
                    />
                  </div>
                  <select
                    id="agent-dispatch-mode-select"
                    className="field-select"
                    value={appSettingsForm.agent_dispatch_mode ?? "sequential"}
                    onChange={(e) =>
                      setAppSettingsForm({
                        ...appSettingsForm,
                        agent_dispatch_mode: e.target.value as "sequential" | "parallel",
                      })
                    }
                  >
                    <option value="sequential">
                      Sequential — One Agent at a Time (Recommended for Single Local GPU / Ollama)
                    </option>
                    <option value="parallel">
                      Parallel — Concurrent Dispatch (Cloud APIs / Multi-Slot vLLM)
                    </option>
                  </select>
                </div>

                {/* Chapter Novelization Defaults */}
                <div className="admin-advanced-subsection">
                  <div className="admin-label-row">
                    <span className="admin-subsection-title">Chapter Novelization Defaults</span>
                    <InfoTooltip
                      align="left"
                      text="Exclusive limits for novelizing closed campaign chapters. Leave Chapter Novelization Model empty to inherit the Primary Prose Model, and leave Context Window blank to inherit the active model's window (recommended for local Ollama so VRAM is not reloaded). Oversized chapters automatically split into multi-chunk drafts."
                    />
                  </div>
                  <ChapterModelOverrideControl
                    idPrefix="admin-chapter-actor"
                    value={appSettingsForm.chapter_actor_profile ?? null}
                    fallbackProfile={appSettingsForm.actor_profile}
                    systemOnly={true}
                    maxTokens={appSettingsForm.chapter_max_tokens ?? 4096}
                    onSamplersValidityChange={setChapterSamplersValid}
                    onChange={(next) =>
                      setAppSettingsForm({
                        ...appSettingsForm,
                        chapter_actor_profile: next,
                      })
                    }
                  />
                  <div className="admin-chapter-settings-grid">
                    <div className="field-group">
                      <label>Chapter Max Output Tokens</label>
                      <input
                        type="number"
                        min={512}
                        max={16384}
                        className="field-input"
                        value={appSettingsForm.chapter_max_tokens ?? 4096}
                        onChange={(e) =>
                          setAppSettingsForm({
                            ...appSettingsForm,
                            chapter_max_tokens: Math.min(
                              16384,
                              Math.max(512, Number(e.target.value) || 4096)
                            ),
                          })
                        }
                      />
                    </div>
                    <div className="field-group">
                      <label>Chapter Context Window (Optional)</label>
                      <input
                        type="number"
                        min={4096}
                        max={131072}
                        placeholder="Inherit Actor"
                        className="field-input"
                        value={appSettingsForm.chapter_context_size ?? ""}
                        onChange={(e) => {
                          const raw = e.target.value.trim();
                          setAppSettingsForm({
                            ...appSettingsForm,
                            chapter_context_size: raw
                              ? Math.min(131072, Math.max(4096, Number(raw) || 12288))
                              : null,
                          });
                        }}
                      />
                    </div>
                    <div className="field-group">
                      <label>Chapter Temperature</label>
                      <input
                        type="number"
                        min={0}
                        max={2}
                        step={0.05}
                        className="field-input"
                        value={appSettingsForm.chapter_temperature ?? 0.7}
                        onChange={(e) => {
                          const num = Number(e.target.value);
                          setAppSettingsForm({
                            ...appSettingsForm,
                            chapter_temperature: Number.isFinite(num)
                              ? Math.min(2, Math.max(0, num))
                              : 0.7,
                          });
                        }}
                      />
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>

          <div
            style={{
              display: "flex",
              justifyContent: "flex-end",
              gap: 10,
              marginTop: 4,
            }}
          >
            <button
              type="submit"
              className="btn btn-amber"
              disabled={
                savingSettings ||
                modelsDeckInvalid > 0 ||
                !chapterSamplersValid ||
                (providerStore.providers.length > 0 &&
                  (!appSettingsForm.actor_profile.provider_id ||
                    !appSettingsForm.actor_profile.model ||
                    (!appSettingsForm.clerk_mirrors_actor &&
                      (!appSettingsForm.clerk_profile.provider_id ||
                        !appSettingsForm.clerk_profile.model)))) ||
                (appSettingsForm.chapter_actor_profile != null &&
                  (!appSettingsForm.chapter_actor_profile.provider_id ||
                    !appSettingsForm.chapter_actor_profile.model.trim()))
              }
            >
              <Check size={14} />
              <span>
                {savingSettings
                  ? "Saving Settings..."
                  : "Save System Model Settings"}
              </span>
            </button>
          </div>
        </form>
      )}
    </div>
  );
};
