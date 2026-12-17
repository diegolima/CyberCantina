import {
  BASELINE_MOOD_PRESETS,
  getTemperamentPresetMeta,
  type PersonaAutonomousProfile,
  type PersonaItemInstance,
  type PersonaLoreEntry,
} from "../../types";

export function createDefaultAutonomousProfile(): PersonaAutonomousProfile {
  const mood = BASELINE_MOOD_PRESETS[0];
  const preset = getTemperamentPresetMeta("balanced");
  return {
    baseline_psyche: {
      mood_label: mood.label,
      valence: mood.valence,
      arousal: mood.arousal,
      core_drive: "Protect their own footing and keep key ties intact.",
      core_fear: "Being cornered without leverage or allies.",
      default_want: "Read the room carefully before committing.",
      default_plan:
        "- Observe expressions and immediate exits\n- Respond in character without overplaying their hand",
      temperament: { ...preset.temperament },
      initial_worldview: { ...preset.worldview },
    },
    core_persona: "",
    communication_style: [],
    personality_traits: [],
    moral_code: [],
    quirks_flaws: [],
  };
}

function cleanStringList(values: readonly string[] | undefined): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const raw of values ?? []) {
    const clean = raw.trim();
    if (clean && !seen.has(clean)) {
      seen.add(clean);
      out.push(clean);
    }
  }
  return out;
}

export function sanitizeAutonomousProfileForSave(
  profile: PersonaAutonomousProfile | null | undefined
): PersonaAutonomousProfile | null {
  if (!profile) return null;
  const bp = profile.baseline_psyche;
  return {
    baseline_psyche: {
      ...bp,
      mood_label: (bp.mood_label || "").trim() || BASELINE_MOOD_PRESETS[0].label,
      core_drive: (bp.core_drive || "").trim(),
      core_fear: (bp.core_fear || "").trim(),
      default_want: (bp.default_want || "").trim(),
      default_plan: (bp.default_plan || "").trim(),
    },
    core_persona: (profile.core_persona || "").trim(),
    communication_style: cleanStringList(profile.communication_style),
    personality_traits: cleanStringList(profile.personality_traits),
    moral_code: cleanStringList(profile.moral_code),
    quirks_flaws: cleanStringList(profile.quirks_flaws),
  };
}

export function cleanPersonaItemsForSave(
  items: readonly PersonaItemInstance[]
): PersonaItemInstance[] {
  return items
    .filter((it) => it.name.trim())
    .map((it) => ({
      ...it,
      name: it.name.trim(),
      note: (it.note || "").trim().slice(0, 300),
      directives: (it.directives || "").trim().slice(0, 300),
      trigger_keywords:
        it.trigger_keywords && it.trigger_keywords.length > 0
          ? it.trigger_keywords
          : [it.name.trim().toLowerCase()],
    }));
}

export function cleanPersonaLoreForSave(
  entries: readonly PersonaLoreEntry[]
): PersonaLoreEntry[] {
  return entries
    .filter((l) => l.title.trim())
    .map((l) => ({
      ...l,
      title: l.title.trim(),
      content: l.content.trim(),
      trigger_keywords:
        l.trigger_keywords && l.trigger_keywords.length > 0
          ? l.trigger_keywords
          : [l.title.trim().toLowerCase()],
    }));
}
