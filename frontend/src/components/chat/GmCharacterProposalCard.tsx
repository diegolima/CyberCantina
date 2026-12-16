import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  Loader2,
  Lock,
  MapPin,
  Plus,
  Trash2,
  UserPlus,
  X,
} from "lucide-react";
import type {
  CharacterJoinEntryMode,
  GmCharacterProposal,
  GmCharacterProposalDraft,
  ItemInstance,
  LocationNode,
  MemoryShard,
} from "../../types";
import {
  TEMPERAMENT_ARCHETYPE_OPTIONS,
  type VoiceAnchor,
} from "../../types/affective";
import { TagChipsInput } from "../TagChipsInput";
import { GmCharacterResolvedBanner } from "./GmProposalResolvedDetails";

export interface GmCharacterProposalCardProps {
  proposal: GmCharacterProposal;
  unlockLore: boolean;
  visibleLocations?: LocationNode[];
  activeLocationId?: string | null;
  defaultExpanded?: boolean;
  isBusy?: boolean;
  error?: string | null;
  onConfirm?: (draft: GmCharacterProposalDraft) => void;
  onCancel?: () => void;
}

export const GmCharacterProposalCard: React.FC<
  GmCharacterProposalCardProps
> = ({
  proposal,
  unlockLore,
  visibleLocations = [],
  activeLocationId = null,
  defaultExpanded = false,
  isBusy = false,
  error = null,
  onConfirm,
  onCancel,
}) => {
  const [draft, setDraft] = useState<GmCharacterProposalDraft>(
    () => proposal.draft
  );
  const [resolvedExpanded, setResolvedExpanded] = useState(defaultExpanded);
  const [showInitialState, setShowInitialState] = useState(
    Boolean(
      defaultExpanded ||
        proposal.draft.arc_objective_summary ||
        proposal.draft.active_want ||
        proposal.draft.active_plan
    )
  );

  useEffect(() => {
    setDraft(proposal.draft);
  }, [proposal.id, proposal.draft]);

  if (proposal.status !== "pending") {
    return (
      <GmCharacterResolvedBanner
        proposal={proposal}
        unlockLore={unlockLore}
        isExpanded={resolvedExpanded}
        onToggleExpanded={() => setResolvedExpanded((v) => !v)}
      />
    );
  }

  const isSecretMasked = Boolean(proposal.masked_secret) && !unlockLore;
  const locOptions = visibleLocations;
  const effectiveLocationId =
    draft.location_id ||
    (unlockLore ? activeLocationId || locOptions[0]?.id || "" : "");
  const isSameRoom = Boolean(
    activeLocationId && effectiveLocationId === activeLocationId
  );
  const canConfirm =
    !isBusy &&
    Boolean(draft.name.trim()) &&
    Boolean(draft.tagline.trim()) &&
    Boolean(draft.core_persona.trim()) &&
    (unlockLore || Boolean(effectiveLocationId));

  const updateField = <K extends keyof GmCharacterProposalDraft>(
    key: K,
    val: GmCharacterProposalDraft[K]
  ) => {
    setDraft((prev) => ({ ...prev, [key]: val }));
  };

  const handleLocationChange = (nextId: string) => {
    const matched = visibleLocations.find((l) => l.id === nextId);
    const sameRoom = Boolean(activeLocationId && nextId === activeLocationId);
    setDraft((prev) => ({
      ...prev,
      location_id: nextId,
      location_name: matched?.name || prev.location_name,
      entry_mode: sameRoom ? prev.entry_mode : "arrived",
      suppress_arrival_cue:
        sameRoom && prev.entry_mode === "arrived"
          ? prev.suppress_arrival_cue
          : false,
    }));
  };

  const handleEntryModeChange = (nextMode: CharacterJoinEntryMode) => {
    setDraft((prev) => ({
      ...prev,
      entry_mode: nextMode,
      suppress_arrival_cue:
        nextMode === "arrived" && isSameRoom ? prev.suppress_arrival_cue : false,
    }));
  };

  const updateVoiceAnchor = (idx: number, patch: Partial<VoiceAnchor>) => {
    const next = draft.voice_anchors.map((va, i) =>
      i === idx ? { ...va, ...patch } : va
    );
    updateField("voice_anchors", next);
  };

  const addVoiceAnchor = () => {
    if (draft.voice_anchors.length >= 3) return;
    updateField("voice_anchors", [
      ...draft.voice_anchors,
      { context: "In conversation", snippet: "" },
    ]);
  };

  const removeVoiceAnchor = (idx: number) => {
    updateField(
      "voice_anchors",
      draft.voice_anchors.filter((_, i) => i !== idx)
    );
  };

  const updateMemoryShard = (idx: number, patch: Partial<MemoryShard>) => {
    const next = draft.memory_shards.map((sh, i) =>
      i === idx ? { ...sh, ...patch } : sh
    );
    updateField("memory_shards", next);
  };

  const addMemoryShard = () => {
    if (draft.memory_shards.length >= 4) return;
    updateField("memory_shards", [
      ...draft.memory_shards,
      {
        title: `Campaign Note ${draft.memory_shards.length + 1}`,
        content: "",
        keywords: [],
        emotional_weight: 0.7,
        origin: "backstory",
      },
    ]);
  };

  const removeMemoryShard = (idx: number) => {
    updateField(
      "memory_shards",
      draft.memory_shards.filter((_, i) => i !== idx)
    );
  };

  const updateEquippedItem = (idx: number, patch: Partial<ItemInstance>) => {
    const next = draft.equipped.map((item, i) =>
      i === idx ? { ...item, ...patch } : item
    );
    updateField("equipped", next);
  };

  const addEquippedItem = () => {
    if (draft.equipped.length >= 6) return;
    updateField("equipped", [
      ...draft.equipped,
      {
        id: `eq_draft_${draft.equipped.length + 1}_${Date.now()}`,
        name: "",
        note: "",
        flags: [],
      },
    ]);
  };

  const removeEquippedItem = (idx: number) => {
    updateField(
      "equipped",
      draft.equipped.filter((_, i) => i !== idx)
    );
  };

  const handleSubmit = () => {
    if (!canConfirm) return;
    const cleanedAnchors = draft.voice_anchors.filter(
      (va) => va.context.trim() && va.snippet.trim()
    );
    const cleanedShards = draft.memory_shards.filter((ms) => ms.content.trim());
    const cleanedEquipped = draft.equipped
      .filter((eq) => eq.name.trim())
      .map((eq) => ({ ...eq, name: eq.name.trim(), note: eq.note.trim() }));
    onConfirm?.({
      ...draft,
      name: draft.name.trim(),
      tagline: draft.tagline.trim(),
      core_persona: draft.core_persona.trim(),
      location_id: effectiveLocationId,
      voice_anchors: cleanedAnchors,
      memory_shards: cleanedShards,
      equipped: cleanedEquipped,
      arc_objective_deadline: draft.arc_objective_summary?.trim()
        ? draft.arc_objective_deadline?.trim() || null
        : null,
      suppress_arrival_cue:
        isSameRoom && draft.entry_mode === "arrived"
          ? draft.suppress_arrival_cue
          : false,
    });
  };

  return (
    <div
      className="gm-char-proposal-card"
      role="region"
      aria-label={`NPC proposal for ${draft.name || "New NPC"}`}
    >
      <div className="gm-char-proposal-header">
        <div className="gm-char-proposal-title-row">
          <UserPlus size={14} color="var(--accent-cyan)" />
          <strong>New Campaign NPC Proposal</strong>
          <span className="gm-char-scope-pill">Campaign Cast</span>
        </div>
        {draft.source_turns.length > 0 && (
          <div className="gm-char-source-turns">
            {draft.source_turns.map((t) => (
              <span key={t} className="gm-char-turn-chip">
                Turn {t}
              </span>
            ))}
          </div>
        )}
      </div>

      {proposal.duplicate_name_warning && (
        <div className="gm-char-warning-banner" role="alert">
          <AlertTriangle size={14} />
          <span>{proposal.duplicate_name_warning}</span>
        </div>
      )}

      {isSecretMasked && (
        <div className="gm-char-secret-banner" role="note">
          <Lock size={13} />
          <span>
            Original placement targets a hidden location. Reassign to a
            reachable location below or enable GM Mode to confirm.
          </span>
        </div>
      )}

      {draft.rationale && (
        <p className="gm-char-rationale">{draft.rationale}</p>
      )}

      <div className="gm-char-grid-2">
        <label className="gm-char-field">
          <span>Name</span>
          <input
            type="text"
            className="gm-char-input"
            maxLength={120}
            disabled={isBusy}
            value={draft.name}
            onChange={(e) => updateField("name", e.target.value)}
          />
        </label>
        <label className="gm-char-field">
          <span>CARE Temperament</span>
          <select
            className="gm-char-input"
            disabled={isBusy}
            value={draft.temperament_archetype}
            onChange={(e) =>
              updateField("temperament_archetype", e.target.value)
            }
          >
            {TEMPERAMENT_ARCHETYPE_OPTIONS.map((opt) => (
              <option key={opt.archetype} value={opt.archetype}>
                {opt.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <label className="gm-char-field">
        <span>Tagline</span>
        <input
          type="text"
          className="gm-char-input"
          maxLength={240}
          disabled={isBusy}
          value={draft.tagline}
          onChange={(e) => updateField("tagline", e.target.value)}
        />
      </label>

      <div className="gm-char-field">
        <span>Address Aliases</span>
        <TagChipsInput
          value={draft.address_aliases}
          disabled={isBusy}
          onChange={(next) => updateField("address_aliases", next)}
          placeholder="Add title or nickname…"
          accentVariant="cyan"
        />
      </div>

      <label className="gm-char-field">
        <span>Core Persona</span>
        <textarea
          className="gm-char-textarea"
          rows={3}
          maxLength={2000}
          disabled={isBusy}
          value={draft.core_persona}
          onChange={(e) => updateField("core_persona", e.target.value)}
        />
      </label>

      <div className="gm-char-grid-4">
        <label className="gm-char-field">
          <span>Species</span>
          <input
            type="text"
            className="gm-char-input"
            maxLength={80}
            disabled={isBusy}
            value={draft.species}
            onChange={(e) => updateField("species", e.target.value)}
          />
        </label>
        <label className="gm-char-field">
          <span>Pronouns</span>
          <input
            type="text"
            className="gm-char-input"
            maxLength={40}
            disabled={isBusy}
            value={draft.pronouns}
            onChange={(e) => updateField("pronouns", e.target.value)}
          />
        </label>
        <label className="gm-char-field">
          <span>Sex / Pres.</span>
          <input
            type="text"
            className="gm-char-input"
            maxLength={40}
            disabled={isBusy}
            value={draft.sex}
            onChange={(e) => updateField("sex", e.target.value)}
          />
        </label>
        <label className="gm-char-field">
          <span>Age</span>
          <input
            type="text"
            className="gm-char-input"
            maxLength={40}
            disabled={isBusy}
            value={draft.age}
            onChange={(e) => updateField("age", e.target.value)}
          />
        </label>
      </div>

      <div className="gm-char-placement-box">
        <label className="gm-char-field">
          <span className="gm-char-icon-label">
            <MapPin size={12} /> Placement Location
          </span>
          <select
            className="gm-char-input"
            disabled={isBusy}
            value={effectiveLocationId}
            onChange={(e) => handleLocationChange(e.target.value)}
          >
            {!effectiveLocationId && (
              <option value="">Select reachable location…</option>
            )}
            {locOptions.map((loc) => (
              <option key={loc.id} value={loc.id}>
                {loc.name}
                {loc.id === activeLocationId ? " (Current Room)" : ""}
              </option>
            ))}
          </select>
        </label>

        {isSameRoom && (
          <div className="gm-char-same-room-controls">
            <label className="gm-char-field">
              <span>Scene Entry Context</span>
              <select
                className="gm-char-input"
                disabled={isBusy}
                value={draft.entry_mode}
                onChange={(e) =>
                  handleEntryModeChange(
                    e.target.value as CharacterJoinEntryMode
                  )
                }
              >
                <option value="arrived">Arrived in scene</option>
                <option value="present_for_stay">
                  Was already present here
                </option>
              </select>
            </label>
            {draft.entry_mode === "arrived" && (
              <label className="gm-char-checkbox-row">
                <input
                  type="checkbox"
                  checked={Boolean(draft.suppress_arrival_cue)}
                  disabled={isBusy}
                  onChange={(e) =>
                    updateField("suppress_arrival_cue", e.target.checked)
                  }
                />
                <span>Suppress &quot;just arrived&quot; cue</span>
              </label>
            )}
          </div>
        )}
      </div>

      <div className="gm-char-sublist">
        <div className="gm-char-sublist-head">
          <span>Voice Anchors ({draft.voice_anchors.length}/3)</span>
          {draft.voice_anchors.length < 3 && (
            <button
              type="button"
              className="gm-char-mini-btn"
              disabled={isBusy}
              onClick={addVoiceAnchor}
            >
              <Plus size={11} /> Add
            </button>
          )}
        </div>
        {draft.voice_anchors.map((va, idx) => (
          <div key={idx} className="gm-char-subcard">
            <div className="gm-char-subcard-row">
              <input
                type="text"
                className="gm-char-input"
                placeholder="Context"
                disabled={isBusy}
                value={va.context}
                onChange={(e) =>
                  updateVoiceAnchor(idx, { context: e.target.value })
                }
              />
              <button
                type="button"
                className="gm-char-remove-btn"
                disabled={isBusy}
                aria-label={`Remove voice anchor ${idx + 1}`}
                onClick={() => removeVoiceAnchor(idx)}
              >
                <Trash2 size={12} />
              </button>
            </div>
            <input
              type="text"
              className="gm-char-input"
              placeholder="Signature dialogue snippet…"
              disabled={isBusy}
              value={va.snippet}
              onChange={(e) =>
                updateVoiceAnchor(idx, { snippet: e.target.value })
              }
            />
          </div>
        ))}
      </div>

      <div className="gm-char-sublist">
        <div className="gm-char-sublist-head">
          <span>Memory Shards ({draft.memory_shards.length}/4)</span>
          {draft.memory_shards.length < 4 && (
            <button
              type="button"
              className="gm-char-mini-btn"
              disabled={isBusy}
              onClick={addMemoryShard}
            >
              <Plus size={11} /> Add
            </button>
          )}
        </div>
        {draft.memory_shards.map((shard, idx) => (
          <div key={idx} className="gm-char-subcard">
            <div className="gm-char-subcard-row">
              <input
                type="text"
                className="gm-char-input"
                placeholder="Shard title"
                disabled={isBusy}
                value={shard.title}
                onChange={(e) =>
                  updateMemoryShard(idx, { title: e.target.value })
                }
              />
              <button
                type="button"
                className="gm-char-remove-btn"
                disabled={isBusy}
                aria-label={`Remove memory shard ${idx + 1}`}
                onClick={() => removeMemoryShard(idx)}
              >
                <Trash2 size={12} />
              </button>
            </div>
            <textarea
              className="gm-char-textarea"
              rows={2}
              placeholder="Memory content grounded in campaign…"
              disabled={isBusy}
              value={shard.content}
              onChange={(e) =>
                updateMemoryShard(idx, { content: e.target.value })
              }
            />
            <TagChipsInput
              value={shard.keywords}
              disabled={isBusy}
              onChange={(kw) => updateMemoryShard(idx, { keywords: kw })}
              placeholder="Keywords…"
              accentVariant="amber"
            />
          </div>
        ))}
      </div>

      <div className="gm-char-collapsible">
        <button
          type="button"
          className="gm-char-collapse-toggle"
          aria-expanded={showInitialState}
          onClick={() => setShowInitialState((v) => !v)}
        >
          <ChevronDown
            size={12}
            className={showInitialState ? "gm-proposal-expand-chevron--open" : ""}
          />
          <span>Additional Details &amp; Initial State (Optional)</span>
        </button>
        {showInitialState && (
          <div className="gm-char-subcard">
            <div className="gm-char-field">
              <span>Distinctive Features</span>
              <TagChipsInput
                value={draft.distinctive_features}
                disabled={isBusy}
                onChange={(next) => updateField("distinctive_features", next)}
                placeholder="Add distinctive visual feature…"
                accentVariant="cyan"
              />
            </div>
            <div className="gm-char-field">
              <span>Personality Traits</span>
              <TagChipsInput
                value={draft.personality_traits}
                disabled={isBusy}
                onChange={(next) => updateField("personality_traits", next)}
                placeholder="Add personality trait…"
                accentVariant="cyan"
              />
            </div>
            <div className="gm-char-field">
              <span>Communication Style</span>
              <TagChipsInput
                value={draft.communication_style}
                disabled={isBusy}
                onChange={(next) => updateField("communication_style", next)}
                placeholder="Add speech or mannerism cue…"
                accentVariant="cyan"
              />
            </div>

            <div className="gm-char-sublist">
              <div className="gm-char-sublist-head">
                <span>Equipped ({draft.equipped.length}/6)</span>
                {draft.equipped.length < 6 && (
                  <button
                    type="button"
                    className="gm-char-mini-btn"
                    disabled={isBusy}
                    onClick={addEquippedItem}
                  >
                    <Plus size={11} /> Add
                  </button>
                )}
              </div>
              {draft.equipped.map((item, idx) => (
                <div key={item.id || idx} className="gm-char-subcard">
                  <div className="gm-char-subcard-row">
                    <input
                      type="text"
                      className="gm-char-input"
                      placeholder="Item name"
                      maxLength={120}
                      disabled={isBusy}
                      value={item.name}
                      onChange={(e) =>
                        updateEquippedItem(idx, { name: e.target.value })
                      }
                    />
                    <button
                      type="button"
                      className="gm-char-remove-btn"
                      disabled={isBusy}
                      aria-label={`Remove equipped item ${idx + 1}`}
                      onClick={() => removeEquippedItem(idx)}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                  <input
                    type="text"
                    className="gm-char-input"
                    placeholder="Item note / slot detail…"
                    maxLength={240}
                    disabled={isBusy}
                    value={item.note}
                    onChange={(e) =>
                      updateEquippedItem(idx, { note: e.target.value })
                    }
                  />
                </div>
              ))}
            </div>

            <label className="gm-char-field">
              <span>Arc Objective</span>
              <input
                type="text"
                className="gm-char-input"
                placeholder="Arc objective summary"
                maxLength={240}
                disabled={isBusy}
                value={draft.arc_objective_summary ?? ""}
                onChange={(e) =>
                  updateField("arc_objective_summary", e.target.value || null)
                }
              />
            </label>
            {Boolean(draft.arc_objective_summary?.trim()) && (
              <label className="gm-char-field">
                <span>Arc Objective Deadline</span>
                <input
                  type="text"
                  className="gm-char-input"
                  placeholder="Optional deadline (e.g. Before midnight)"
                  maxLength={80}
                  disabled={isBusy}
                  value={draft.arc_objective_deadline ?? ""}
                  onChange={(e) =>
                    updateField("arc_objective_deadline", e.target.value || null)
                  }
                />
              </label>
            )}
            <label className="gm-char-field">
              <span>Active Want</span>
              <input
                type="text"
                className="gm-char-input"
                placeholder="Active want"
                maxLength={400}
                disabled={isBusy}
                value={draft.active_want ?? ""}
                onChange={(e) =>
                  updateField("active_want", e.target.value || null)
                }
              />
            </label>
            <label className="gm-char-field">
              <span>Active Plan</span>
              <input
                type="text"
                className="gm-char-input"
                placeholder="Active plan"
                maxLength={800}
                disabled={isBusy}
                value={draft.active_plan ?? ""}
                onChange={(e) =>
                  updateField("active_plan", e.target.value || null)
                }
              />
            </label>
          </div>
        )}
      </div>

      {error && (
        <div className="gm-char-error-banner" role="alert">
          <AlertTriangle size={13} />
          <span>{error}</span>
        </div>
      )}

      <div className="gm-char-proposal-footer">
        <button
          type="button"
          className="btn gm-char-cancel-btn"
          disabled={isBusy}
          onClick={() => onCancel?.()}
        >
          <X size={12} />
          <span>Cancel</span>
        </button>
        <button
          type="button"
          className="btn btn-primary gm-char-confirm-btn"
          disabled={!canConfirm}
          onClick={handleSubmit}
        >
          {isBusy ? (
            <Loader2 size={12} className="spinning" />
          ) : (
            <UserPlus size={12} />
          )}
          <span>{isBusy ? "Creating…" : "Create & Add NPC"}</span>
        </button>
      </div>
    </div>
  );
};
