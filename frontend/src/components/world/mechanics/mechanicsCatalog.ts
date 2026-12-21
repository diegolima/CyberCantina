import {
  DEFAULT_GATE_DC,
  MAX_CHOICE_OPTIONS,
  MAX_PHYSICAL_CONTEXT_LENGTH,
  PHYSICAL_STANCE_OPTIONS,
  STALE_TIME_SKIP_MINUTES,
  TEMPERAMENT_ARCHETYPE_OPTIONS,
  type MechanicsSubcategoryId,
  type MechanicsTopicId,
} from "../../../types";
import {
  SEARCH_COOLDOWN_TURNS,
  getSlashCommandSpec,
} from "../../../utils/slashCommands";
import {
  LINK_SPEED_PRESET_GROUPS,
  MAX_EDGE_SPEED_MODIFIER,
  MIN_EDGE_SPEED_MODIFIER,
  WALKING_METERS_PER_MINUTE,
} from "../../../utils/spatialDistance";
import {
  PHASE_DISPLAY_META,
  TELEMETRY_PHASE_ORDER,
} from "../../chat/contextHealthHelpers";
import { CONTAINER_DEPTH_LABELS } from "../../map/topologyProjection";
import {
  SAMPLER_PRESETS,
  SAMPLER_PRESET_META,
  SAMPLER_PRESET_ORDER,
  UNWINDOWED_LONG_FORM_MAX_TOKENS,
} from "../../../utils/samplerPresets";
import { PROSE_GUIDANCE_MAX_CHARS } from "../../../utils/mentions";
import { PROSE_DIAGNOSTICS_WINDOWS } from "../../chat/proseDiagnosticsHelpers";

export type MechanicsAccent =
  | "cyan"
  | "emerald"
  | "amber"
  | "violet"
  | "rose"
  | "muted";

export interface MechanicsSubcategoryMeta {
  id: MechanicsSubcategoryId;
  label: string;
  shortLabel: string;
  description: string;
  accent: MechanicsAccent;
}

export interface MechanicsScaleRow {
  label: string;
  rangeOrTag: string;
  meaning: string;
  accent?: MechanicsAccent;
}

export interface MechanicsUnderTheHoodItem {
  label: string;
  value: string;
  detail?: string;
}

export interface MechanicsUnderTheHoodSpec {
  title?: string;
  summary: string;
  items: readonly MechanicsUnderTheHoodItem[];
}

export interface MechanicsArticle {
  id: MechanicsTopicId;
  subcategoryId: MechanicsSubcategoryId;
  title: string;
  shortTitle?: string;
  keywords: readonly string[];
  inOneLine: string;
  scales?: readonly MechanicsScaleRow[];
  howItChanges: readonly string[];
  effectOnPlay: readonly string[];
  underTheHood?: MechanicsUnderTheHoodSpec;
  relatedTopicIds: readonly MechanicsTopicId[];
}

const LOOK_SPEC = getSlashCommandSpec("look");
const SEARCH_SPEC = getSlashCommandSpec("search");
const TRAVEL_SPEC = getSlashCommandSpec("travel");
const WAIT_SPEC = getSlashCommandSpec("wait");
const EVENT_SPEC = getSlashCommandSpec("event");
const NARRATE_SPEC = getSlashCommandSpec("narrate");
const CHOICE_SPEC = getSlashCommandSpec("choice");
const PARTY_SPEC = getSlashCommandSpec("party");
const GM_SPEC = getSlashCommandSpec("gm");
const KNOCK_SPEC = getSlashCommandSpec("knock");

function formatAliases(aliases: readonly string[]): string {
  return aliases.length > 0
    ? `Aliases: ${aliases.map((a) => `/${a}`).join(", ")}`
    : "No aliases";
}

function formatSigned(val: number): string {
  return val >= 0 ? `+${val.toFixed(1)}` : val.toFixed(1);
}

/** Ordered subcategories for the Codex Game Mechanics reference browser. */
export const MECHANICS_SUBCATEGORIES: readonly MechanicsSubcategoryMeta[] = [
  {
    id: "care",
    label: "CARE (Emotions & Bonds)",
    shortLabel: "CARE",
    description:
      "Deterministic 4-layer psychology: worldview, PAD mood & composure, scene appraisal, and relational bonds.",
    accent: "violet",
  },
  {
    id: "dice",
    label: "Dice & Action Resolution",
    shortLabel: "Dice & Choices",
    description:
      "d20 modes, the 5 outcome tiers, natural roll precedence, and Director Choices (/choice).",
    accent: "cyan",
  },
  {
    id: "directing",
    label: "Directing & Privacy",
    shortLabel: "Directing",
    description:
      "Public room actions, @Character whispers, remote comms, Narrator commands, and Persona gossip.",
    accent: "emerald",
  },
  {
    id: "spatial",
    label: "Parties, Map & Travel",
    shortLabel: "Parties & Map",
    description:
      "Co-located parties, nested containers and portals, metric distances, speed modifiers, and secret passages.",
    accent: "cyan",
  },
  {
    id: "memory",
    label: "Memory, Lore & Context",
    shortLabel: "Memory & Context",
    description:
      "3-tier memory, Context Health 4-zone KV-cache economy, hybrid RAG recall, secrets, and scene flags.",
    accent: "amber",
  },
  {
    id: "timelines",
    label: "Timelines & Chronicles",
    shortLabel: "Timelines",
    description:
      "Branch-safe timelines, Branch Graph episodes, out-of-context bookmarks, and Major Events.",
    accent: "violet",
  },
  {
    id: "gm",
    label: "GM Tools & Overrides",
    shortLabel: "GM Tools",
    description:
      "Neuromancer GM Talk, Unlock Lore & Secrets (GM Mode), manual relocations, and inventory locks.",
    accent: "amber",
  },
] as const;

const TEMPERAMENT_SCALES: readonly MechanicsScaleRow[] =
  TEMPERAMENT_ARCHETYPE_OPTIONS.map((opt) => ({
    label: opt.label,
    rangeOrTag: opt.archetype,
    meaning: opt.summary,
    accent:
      opt.archetype === "volatile" || opt.archetype === "paranoiac"
        ? "amber"
        : opt.archetype === "confidant"
          ? "emerald"
          : opt.archetype === "stoic"
            ? "cyan"
            : "violet",
  }));

const TEMPERAMENT_HOOD_ITEMS: readonly MechanicsUnderTheHoodItem[] =
  TEMPERAMENT_ARCHETYPE_OPTIONS.map((opt) => ({
    label: opt.label,
    value: `Inertia ${opt.temperament.relational_inertia.toFixed(2)} · Negativity ${opt.temperament.negativity_ratio.toFixed(1)}× · Resilience ${opt.temperament.composure_resilience.toFixed(1)}`,
    detail: `Default worldview: Benevolence ${formatSigned(opt.worldview.benevolence)}, Belonging ${formatSigned(opt.worldview.belonging)}, Agency ${formatSigned(opt.worldview.agency)}`,
  }));

const NARRATOR_SCALES: readonly MechanicsScaleRow[] = [
  {
    label: LOOK_SPEC.syntax,
    rangeOrTag: formatAliases(LOOK_SPEC.aliases),
    meaning: LOOK_SPEC.description,
    accent: "cyan",
  },
  {
    label: WAIT_SPEC.syntax,
    rangeOrTag: formatAliases(WAIT_SPEC.aliases),
    meaning: `${WAIT_SPEC.description} Supports durations like 30m or 2h and decays CARE states across elapsed time.`,
    accent: "amber",
  },
  {
    label: EVENT_SPEC.syntax,
    rangeOrTag: formatAliases(EVENT_SPEC.aliases),
    meaning: EVENT_SPEC.description,
    accent: "amber",
  },
  {
    label: NARRATE_SPEC.syntax,
    rangeOrTag: formatAliases(NARRATE_SPEC.aliases),
    meaning: NARRATE_SPEC.description,
    accent: "violet",
  },
];

const CONTAINER_DEPTH_SCALES: readonly MechanicsScaleRow[] = (
  [4, 3, 2, 1] as const
).map((depth) => ({
  label: `Level ${depth} Container`,
  rangeOrTag: CONTAINER_DEPTH_LABELS[depth],
  meaning:
    depth === 1
      ? "Innermost structure (e.g., building or deck) that can carry local lore and enclose Level 0 Locations."
      : `Macro geographic tier grouping ${depth === 2 ? "Level 1 structures or rooms" : `Level ${depth - 1} areas`} on the spatial map.`,
  accent: depth === 1 ? "emerald" : "cyan",
}));

const SPEED_PRESET_HOOD_ITEMS: readonly MechanicsUnderTheHoodItem[] =
  LINK_SPEED_PRESET_GROUPS.map((grp) => ({
    label: grp.label,
    value: grp.items.map((p) => `${p.label} (${p.modifier}×)`).join(" · "),
  }));

const PHASE_CONTEXT_SCALES: readonly MechanicsScaleRow[] =
  TELEMETRY_PHASE_ORDER.map((key) => {
    const meta = PHASE_DISPLAY_META[key];
    return {
      label: `${meta.shortLabel} · ${meta.title}`,
      rangeOrTag:
        key === "phase4_prose"
          ? "Actor (4-Zone)"
          : key === "phase3_cognition"
            ? "Actor or Clerk"
            : "Clerk",
      meaning: meta.subtitle,
      accent: key === "phase4_prose" ? "cyan" : "violet",
    };
  });

/** Static read-only reference articles across all 7 CyberCantina mechanics subcategories. */
export const MECHANICS_ARTICLES: readonly MechanicsArticle[] = [
  // =========================================================================
  // 1. CARE (Emotions & Bonds) — Layer 1 -> Layer 4 progression
  // =========================================================================
  {
    id: "care-overview",
    subcategoryId: "care",
    title: "How CARE Works",
    keywords: [
      "care",
      "affective",
      "psychology",
      "emotion",
      "layers",
      "qualitative",
      "decay",
      "half-life",
    ],
    inOneLine:
      "CARE (CyberCantina Affective & Relational Engine) is a deterministic 4-layer psychology solver that tracks each NPC's worldview, mood, composure, scene appraisal, and relationships across turns.",
    scales: [
      {
        label: "Layer 1 · Active Worldview",
        rangeOrTag: "Slow Baseline",
        meaning:
          "Temperament preset, existential beliefs (Benevolence, Belonging, Agency), Core Drive, and Core Fear.",
        accent: "violet",
      },
      {
        label: "Layer 2 · Mood & Composure",
        rangeOrTag: "PAD + Mask",
        meaning:
          "4D emotional state (Valence, Arousal, Dominance, Composure) driving outward demeanor and portrait expressions.",
        accent: "cyan",
      },
      {
        label: "Layer 3 · Scene Appraisal",
        rangeOrTag: "Tactical Read",
        meaning:
          "Immediate read of Threat, Coping, Goal Fit, and Surprise shaping Active Scene Want and Tactical Plan.",
        accent: "amber",
      },
      {
        label: "Layer 4 · Dyadic Bonds",
        rangeOrTag: "Per-Actor Edges",
        meaning:
          "Directed trust, warmth, respect, power, grievance, and obligation toward you and other characters.",
        accent: "emerald",
      },
    ],
    howItChanges: [
      "Before updating each turn, elapsed in-world minutes gently relax active emotions and acute threat back toward the character's resting baseline.",
      "During Phase 3, the character evaluates the scene using compact qualitative tags (<feeling>, <want>, <plan>).",
      "After prose finishes in Phase 5, the Clerk records categorical social impacts and grievances, and Python updates continuous state deterministically.",
    ],
    effectOnPlay: [
      "LLMs never see or emit raw decimal floats—CARE converts continuous numbers into clear qualitative directives so small and large models react consistently.",
      "Every turn's CARE snapshot is stored per timeline node, so branching, swiping, or rewinding automatically restores exact emotional and relational state.",
      "Use /wait (or travel across distant map links) to let high arousal and acute danger cool down naturally while long-term bonds remain anchored.",
    ],
    underTheHood: {
      summary:
        "Symmetric Semantic Quantization keeps math deterministic in Python while feeding clean qualitative cues to prompts, with continuous-time exponential decay between turns.",
      items: [
        {
          label: "Acute Threat half-life",
          value: "30 minutes",
          detail: "Situational threat fades quickly once danger passes.",
        },
        {
          label: "Arousal half-life",
          value: "45 minutes",
          detail: "Adrenaline and startle responses settle within an hour of calm.",
        },
        {
          label: "Dominance half-life",
          value: "180 minutes (3 hours)",
          detail: "Feeling cornered or in command lingers across a scene.",
        },
        {
          label: "Composure rest half-life",
          value: "240 minutes (4 hours)",
          detail: "Safe downtime gradually rebuilds a character's emotional mask.",
        },
        {
          label: "Valence half-life",
          value: "360 minutes (6 hours)",
          detail: "Overall warmth or distress shifts slowly across the day.",
        },
        {
          label: "Consolidated Bond anchor",
          value: "14 days",
          detail: "Deep-rooted trust and warmth resist sudden resets after one tense moment.",
        },
      ],
    },
    relatedTopicIds: [
      "care-worldview-temperament",
      "care-mood-composure",
      "care-scene-appraisal",
      "care-dyadic-bonds",
    ],
  },
  {
    id: "care-worldview-temperament",
    subcategoryId: "care",
    title: "Worldview & Temperament (Layer 1)",
    shortTitle: "Worldview & Temperament",
    keywords: [
      "layer 1",
      "worldview",
      "benevolence",
      "belonging",
      "agency",
      "temperament",
      "stoic",
      "volatile",
      "paranoiac",
      "confidant",
      "proud rival",
      "balanced",
    ],
    inOneLine:
      "Layer 1 defines a character's deep-seated existential assumptions and emotional reactivity profile—explaining why two NPCs react very differently to the exact same event.",
    scales: [
      {
        label: "Benevolence",
        rangeOrTag: "-1.0 to +1.0",
        meaning:
          "How fair vs. predatory the character believes the world and other people's motives are.",
        accent: "emerald",
      },
      {
        label: "Belonging",
        rangeOrTag: "-1.0 to +1.0",
        meaning:
          "Rooted ally/protector mindset (+1) versus isolated outsider detachment (-1).",
        accent: "cyan",
      },
      {
        label: "Agency",
        rangeOrTag: "-1.0 to +1.0",
        meaning:
          "Self-determined belief in shaping outcomes (+1) versus fatalistic helplessness (-1).",
        accent: "violet",
      },
      ...TEMPERAMENT_SCALES,
    ],
    howItChanges: [
      "Temperament Archetype, Baseline Mood, Core Drive, and Core Fear are authored on the character's Personality profile.",
      "Active Worldview starts from the character's baseline profile (or Temperament preset) and shifts only slowly through sustained, transformative campaign experiences: memory deltas scale by temperament openness (`1 - relational_inertia`), compress near `±1.0` via boundary damping, remain tethered within `±0.65` of `initial_worldview`, and require corroboration for `bonding` shifts.",
    ],
    effectOnPlay: [
      "A Guarded Paranoiac discounts small favors and treats insults harshly, whereas a Warm Confidant builds trust quickly but feels betrayal deeply.",
      "A Stoic Guardian holds a thick emotional mask under pressure, while a Volatile Firebrand swings rapidly and leaks feelings right away.",
      "Core Drive and Core Fear act as permanent motivational anchors inside Phase 1 static prompts (Zone 1).",
    ],
    underTheHood: {
      summary:
        "Each Temperament Archetype configures relational inertia, Gottman negativity ratio (how much harder negative events hit than positive ones), trust-step thresholds, and composure resilience.",
      items: TEMPERAMENT_HOOD_ITEMS,
    },
    relatedTopicIds: [
      "care-overview",
      "care-mood-composure",
      "care-dyadic-bonds",
    ],
  },
  {
    id: "care-mood-composure",
    subcategoryId: "care",
    title: "Mood & Composure (PAD · Layer 2)",
    shortTitle: "Mood & Composure (PAD)",
    keywords: [
      "layer 2",
      "valence",
      "arousal",
      "tension",
      "dominance",
      "composure",
      "emotional mask",
      "outward demeanor",
      "expression",
      "portrait",
      "leakage",
    ],
    inOneLine:
      "Layer 2 tracks a character's current emotional coordinates (Valence, Arousal/Tension, Dominance) gated by their Composure & Emotional Mask.",
    scales: [
      {
        label: "Valence (Distressed ↔ Warm)",
        rangeOrTag: "-1.00 to +1.00",
        meaning:
          "Overall emotional tone from distressed/hostile (rose) to warm/pleased (emerald).",
        accent: "emerald",
      },
      {
        label: "Arousal / Tension",
        rangeOrTag: "0.00 to 1.00",
        meaning:
          "Physiological activation and alertness—from calm/sedate to wired, frantic, or explosive.",
        accent: "amber",
      },
      {
        label: "Dominance (Cornered ↔ Commanding)",
        rangeOrTag: "-1.00 to +1.00",
        meaning:
          "Perceived social or tactical leverage in the moment: cornered/submissive (-) vs. commanding (+).",
        accent: "cyan",
      },
      {
        label: "Composure & Emotional Mask",
        rangeOrTag: "0% to 100%",
        meaning:
          "Self-control shielding raw feelings. Below 35% (rose), cracks and involuntary somatic tells leak into prose.",
        accent: "violet",
      },
    ],
    howItChanges: [
      "Phase 3 emotional tags (<feeling> tone, intensity, agency) nudge PAD coordinates through a composure-gated filter.",
      "Acute threat and shocks drain Composure toward a threat- and coping-scaled equilibrium floor rather than flatlining permanently at 0%.",
      "Coping-assisted steadying helps characters recover part of their poise during lulls and short /wait pauses under moderate threat, while calm scenes and longer /wait advances restore Arousal (45m half-life), Dominance (3h), Composure (4h), and Valence (6h) toward baseline.",
    ],
    effectOnPlay: [
      "High Composure dampens wild turn-to-turn emotional swings and lets an NPC project a cool Outward Demeanor even while inwardly uneasy.",
      "When Composure drops below 35%, CARE allows somatic leakage—trembling hands, clipped breathing, flushed voice—into Phase 4 directives.",
      "Layer 2 resolves a discrete Expression (happy, sad, afraid, angry, disgusted, surprised, contempt, or default) that swaps character portraits in the UI.",
    ],
    underTheHood: {
      summary:
        "Discretized Ornstein-Uhlenbeck mean reversion combined with a Composure-Gated Kalman Gain resists single-turn noise unless a severe shock triggers bypass strain.",
      items: [
        {
          label: "Somatic Leakage Threshold",
          value: "Composure < 35% (0.35)",
          detail: "Mask breaks; involuntary physical tells surface in outward demeanor.",
        },
        {
          label: "Composure Damper (Beta)",
          value: "2.0 × resilience",
          detail: "High composure scales down Kalman gain on routine emotional fluctuations.",
        },
        {
          label: "Shock Bypass (Psi)",
          value: "3.5× gain multiplier",
          detail: "Severe shocks bypass the composure damper and strain the mask directly.",
        },
        {
          label: "Strain Coefficient (Eta)",
          value: "0.14",
          detail: "Controls how fast threat + vulnerability erode Composure per turn.",
        },
      ],
    },
    relatedTopicIds: [
      "care-overview",
      "care-worldview-temperament",
      "care-scene-appraisal",
      "directing-narrator-clock",
    ],
  },
  {
    id: "care-scene-appraisal",
    subcategoryId: "care",
    title: "Scene Appraisal & Intent (Layer 3)",
    shortTitle: "Scene Appraisal & Intent",
    keywords: [
      "layer 3",
      "appraisal",
      "threat",
      "coping",
      "goal fit",
      "goal congruence",
      "surprise",
      "ambiguity",
      "want",
      "plan",
      "cognition",
    ],
    inOneLine:
      "Layer 3 captures how a character tactically reads the immediate room—Threat, Coping, Goal Fit, and Surprise—to form their Active Scene Want and Tactical Plan.",
    scales: [
      {
        label: "Threat",
        rangeOrTag: "0% to 100%",
        meaning:
          "Immediate perceived physical, social, or exposure danger in the active scene.",
        accent: "rose",
      },
      {
        label: "Coping",
        rangeOrTag: "-1.00 to +1.00",
        meaning:
          "Confidence in handling the situation: overwhelmed (-) vs. adequate/mastery (+).",
        accent: "cyan",
      },
      {
        label: "Goal Fit",
        rangeOrTag: "-1.00 to +1.00",
        meaning:
          "Whether recent turns help (+1) or obstruct (-1) what the character wants right now.",
        accent: "emerald",
      },
      {
        label: "Surprise",
        rangeOrTag: "0% to 100%",
        meaning:
          "Unexpectedness or ambiguity of current events—spikes when sudden twists occur.",
        accent: "amber",
      },
    ],
    howItChanges: [
      "Updated every turn from Phase 3 <feeling> threat/coping attributes alongside Phase 5 social/hazard outcomes.",
      "High Threat combined with negative Coping rapidly drains Layer 2 Composure and Dominance.",
      "Acute Threat decays rapidly with a 30-minute half-life once the scene stabilizes.",
    ],
    effectOnPlay: [
      "Active Scene Want summarizes what the NPC is pursuing right now; Active Tactical Plan captures their next concrete move.",
      "If a character feels overwhelmed (negative Coping + high Threat), their cognition shifts toward deflection, retreat, or crisis containment rather than bold offense.",
      "Staged Director Choices (/choice) and d20 outcomes inject directly alongside Layer 3 appraisal inside Phase 3 private <cognition>.",
    ],
    underTheHood: {
      summary:
        "Backend stores Goal Fit as `goal_congruence` and Surprise as `ambiguity` inside `SituationalAppraisal`, decaying acute threat toward zero with LN(2)/30 per minute.",
      items: [
        {
          label: "Phase 3 Categorical Inputs",
          value: "threat (none..critical) · coping (overwhelmed..mastery)",
          detail: "Discrete XML attributes parsed from private <cognition> blocks.",
        },
        {
          label: "Acute Threat Half-Life",
          value: "30 minutes",
          detail: "Shortest CARE decay timer; cleared rapidly by /wait or safe travel.",
        },
      ],
    },
    relatedTopicIds: [
      "care-mood-composure",
      "care-dyadic-bonds",
      "dice-director-choices",
    ],
  },
  {
    id: "care-dyadic-bonds",
    subcategoryId: "care",
    title: "Dyadic Relational Bonds (Layer 4)",
    shortTitle: "Dyadic Relational Bonds",
    keywords: [
      "layer 4",
      "bonds",
      "warmth",
      "trust",
      "respect",
      "power",
      "grievance",
      "obligation",
      "indebted",
      "owed debt",
      "witness coupling",
      "chart",
      "history",
    ],
    inOneLine:
      "Layer 4 tracks how a character specifically feels about you and every other known actor across Warmth, Trust, Respect, Power, Grievance, and Obligation.",
    scales: [
      {
        label: "Warmth",
        rangeOrTag: "-1.00 to +1.00",
        meaning:
          "Personal fondness or hostility toward that actor (does not require trusting them).",
        accent: "emerald",
      },
      {
        label: "Trust",
        rangeOrTag: "-1.00 to +1.00",
        meaning:
          "Confidence that the actor is reliable, honest, and won't betray them.",
        accent: "cyan",
      },
      {
        label: "Respect",
        rangeOrTag: "-1.00 to +1.00",
        meaning:
          "Admiration for competence, resolve, or stature—especially decisive for Proud Rivals.",
        accent: "violet",
      },
      {
        label: "Power",
        rangeOrTag: "-1.00 to +1.00",
        meaning:
          "Perceived leverage balance: whether the target holds upper hand (+) or the character does (-).",
        accent: "amber",
      },
      {
        label: "Grievance",
        rangeOrTag: "0% to 100%",
        meaning:
          "Accumulated resentment from slights or grave wrongs; resists quick flattery until addressed.",
        accent: "rose",
      },
      {
        label: "Obligation",
        rangeOrTag: "-1.00 to +1.00",
        meaning:
          "Favor ledger: Indebted (+) means the NPC owes the target; Owed Debt (-) means the target owes them.",
        accent: "amber",
      },
    ],
    howItChanges: [
      "Phase 5 Clerk scores directed interactions on a 5-point ordinal scale (strong negative to strong positive) plus Grievance shifts (reconciled, eased, none, slighted, grave wrong).",
      "Symmetric corroboration gates severe shifts in both directions: uncorroborated severe ruptures soften to mild slights, while unearned reconciliation or strong positive leaps under distrust/grievance soften to eased/mild positive unless backed by an item handover, player-favorable d20 Clean/Critical Success (not contested enemy reactions), explicit restitution/sacrifice phrasing, or a target-scoped costly vow memory.",
      "Public room actions trigger Co-Present Witness Coupling: bystanders in the same room adjust their bonds with you based on what they saw and how allied they are with the target.",
      "Local @Character whispers keep relational shifts strictly between you and that character.",
      "Standing up an appointment owner (or failing to show up to an Ongoing (partial) meeting) logs an ephemeral memory and fires a deterministic no-show relational event scaled by temperament (deduplicated if Phase 5 already scored an in-scene relational event between that pair).",
    ],
    effectOnPlay: [
      "Strong positive or negative bonds change tone, candor, willingness to share secrets, and whether an NPC accepts /party invitations; Phase 1 also surfaces categorical Trust and Grievance tiers so social persuasion checks scale against hostile or aggrieved NPCs.",
      "Un-aggrieved guarded strangers (including Guarded Paranoiacs) thaw slowly at bounded sub-threshold rates through consistent positive actions, whereas once genuine grievance or deep hostility sets in, Negative Sentiment Override blocks cheap flattery until costly proof or corroborated reconciliation.",
      "Negative shocks hit harder than positive compliments (scaled by Temperament negativity ratio).",
      "Click any bond card on a character's Current tab to expand its turn-by-turn line chart (toggle Grievance/Obligation pills, switch All / Last 25 on long branches, and inspect per-turn episodic notes).",
    ],
    underTheHood: {
      summary:
        "Each edge pairs fast dynamic signals with slow 14-day consolidated anchors (`consolidated_warmth`, `consolidated_trust`), Weber-Fechner diminishing returns, and Gottman override dampening.",
      items: [
        {
          label: "Two-Timescale Consolidation",
          value: "Continuous 14-day anchor half-life",
          detail: "Bond relaxation toward consolidated anchors runs smoothly across all elapsed minutes (no 24h step cliff); pivotal memories consolidate per referenced target while gradual relationship turns consolidate gently (~10% blend) so earned bonds endure multi-day gaps.",
        },
        {
          label: "Gottman Negativity Override",
          value: "Base slope 1.35 × negativity_ratio",
          detail: "Betrayals carry multiplied weight scaled by the character's Temperament.",
        },
        {
          label: "Chart Filtering",
          value: "Excludes __arrival__ waypoints",
          detail: "Bond charts plot narrative turns starting from the first turn that actor appeared.",
        },
      ],
    },
    relatedTopicIds: [
      "care-worldview-temperament",
      "directing-whispers-privacy",
      "spatial-parties",
    ],
  },

  // =========================================================================
  // 2. Dice & Action Resolution
  // =========================================================================
  {
    id: "dice-modes",
    subcategoryId: "dice",
    title: "d20 Modes (Auto, Forced, Disabled)",
    shortTitle: "d20 Modes",
    keywords: [
      "d20",
      "dice",
      "auto",
      "forced",
      "disabled",
      "dc",
      "modifier",
      "check",
      "contested",
      "hazard",
      "bystander",
      "/search",
    ],
    inOneLine:
      "The footer dice pill controls whether Phase 1 triggers real 1d20 + modifier checks automatically, forces a roll on every turn, or suppresses dice for pure dialogue.",
    scales: [
      {
        label: "Auto (Default)",
        rangeOrTag: "auto",
        meaning:
          "Phase 1 Clerk decides when an uncertain/risky action needs a roll, assigning skill, DC (5–25), and modifier (-5 to +8).",
        accent: "cyan",
      },
      {
        label: "Forced",
        rangeOrTag: "forced · 1–20",
        meaning:
          "Guarantees a d20 check on this turn. Leave the override box blank for a random 1–20 roll, or pin an exact natural roll.",
        accent: "amber",
      },
      {
        label: "Disabled",
        rangeOrTag: "disabled",
        meaning:
          "Skips dice rolls for slice-of-life or pure roleplay scenes (automatically promoted to Auto if gated choices or blocked exits require a check).",
        accent: "muted",
      },
    ],
    howItChanges: [
      "Click the dice pill in the bottom-right composer footer to cycle Auto → Forced → Disabled.",
      "Staging gated Director Choices (/choice with @success, @fail, etc.) or stepping onto Blocked/Obstacle exits promotes Disabled to Auto automatically.",
      `${SEARCH_SPEC.syntax} forces a fixed DC ${DEFAULT_GATE_DC} room-search roll even in empty rooms (promoting Disabled to Forced; pinned manual rolls are respected but disable Crit prop auto-spawn).`,
      "Narrator turns (/look, /wait, /event, /narrate) never roll dice.",
    ],
    effectOnPlay: [
      "Phase 1 supports multiple per-character check roles on a single turn: active attempts, contested reactions, scene hazards, and co-present bystanders.",
      "Every roll resolves before Phase 3 cognition so NPC thoughts and Phase 4 prose must respect the dice result.",
    ],
    underTheHood: {
      summary:
        "Phase 1 evaluates player intent, location obstacles, and character checks before assembling Zone 4 roll directives.",
      items: [
        {
          label: "Check Roles",
          value: "active_attempt · contested_reaction · scene_hazard · co_present_bystander",
        },
        {
          label: "DC & Modifier Clamps",
          value: "DC 5–25 · Modifier -5 to +8",
        },
      ],
    },
    relatedTopicIds: [
      "dice-outcome-tiers",
      "dice-director-choices",
      "spatial-links-travel",
    ],
  },
  {
    id: "dice-outcome-tiers",
    subcategoryId: "dice",
    title: "The 5 Outcome Tiers",
    shortTitle: "5 Outcome Tiers",
    keywords: [
      "outcome tier",
      "critical failure",
      "critical success",
      "clean success",
      "simple failure",
      "consequences",
      "margin",
      "nat 1",
      "nat 20",
    ],
    inOneLine:
      "Every d20 check classifies into 5 narrative tiers where natural 1 and natural 20 always override total margin against Difficulty Class (DC).",
    scales: [
      {
        label: "Critical Success",
        rangeOrTag: "d20 = 20 or margin ≥ +5",
        meaning:
          "Attempt succeeds with outstanding flair, extra advantage, or bonus insight.",
        accent: "emerald",
      },
      {
        label: "Clean Success",
        rangeOrTag: "0 ≤ margin ≤ +4",
        meaning:
          "Attempt succeeds smoothly as intended without unexpected complications.",
        accent: "cyan",
      },
      {
        label: "Simple Failure",
        rangeOrTag: "-2 ≤ margin ≤ -1",
        meaning:
          "Clean miss or narrow shortfall without piling on extra disasters.",
        accent: "amber",
      },
      {
        label: "Failure with Consequences",
        rangeOrTag: "-5 ≤ margin ≤ -3",
        meaning:
          "Attempt fails with noticeable resistance, lost leverage, or secondary trouble.",
        accent: "amber",
      },
      {
        label: "Critical Failure",
        rangeOrTag: "d20 = 1 or margin ≤ -6",
        meaning:
          "Catastrophic backfire with severe fallout—Phase 4 prose is forbidden from narrating success.",
        accent: "rose",
      },
    ],
    howItChanges: [
      "Margin is computed deterministically as (d20_raw + modifier) - DC after checking strict natural 1 and natural 20 precedence.",
    ],
    effectOnPlay: [
      "Outcome tiers inject strict plan and narrative directives into Phase 3 cognition and Phase 4 prose so models cannot soft-retcon failures into wins.",
      "Critical Success and Critical Failure turns automatically boost episodic salience (+2), keeping pivotal moments in full summary memory longer.",
    ],
    relatedTopicIds: [
      "dice-modes",
      "dice-director-choices",
      "memory-3-tier",
    ],
  },
  {
    id: "dice-director-choices",
    subcategoryId: "dice",
    title: "Director Choices (/choice)",
    shortTitle: "Director Choices",
    keywords: [
      "choice",
      "choices",
      "director",
      "gate",
      "odds",
      "dc",
      "coerced",
      "complied",
      "slash",
    ],
    inOneLine:
      "Director Choices let you steer what an NPC chooses to do next—optionally gating options behind d20 outcome tiers—without writing their dialogue yourself.",
    scales: [
      {
        label: "Slash Syntax",
        rangeOrTag: CHOICE_SPEC.syntax,
        meaning: `Stage up to ${MAX_CHOICE_OPTIONS} options per present character (default DC ${DEFAULT_GATE_DC}).`,
        accent: "cyan",
      },
      {
        label: "Gate Tags",
        rangeOrTag: "@any · @success · @crit · @fail · @critfail",
        meaning:
          "Restrict which options remain eligible depending on the turn's resolved outcome tier.",
        accent: "violet",
      },
      {
        label: "Compliance Badges",
        rangeOrTag: "followed · coerced · free_fallback",
        meaning:
          "Cognition cards show whether the NPC complied naturally, was coerced within bounds, or hit free fallback when every gate was eliminated.",
        accent: "emerald",
      },
    ],
    howItChanges: [
      "Open the Choices tray in the composer or type /choice ...; submitting with an empty message box continues the scene straight from your staged choices.",
      "Staging gated options displays live backend odds per outcome tier and automatically upgrades Disabled dice mode to Auto.",
    ],
    effectOnPlay: [
      "Available options are presented inside Phase 3 <cognition> so characters weigh them against their CARE mood and bonds before speaking.",
      "Cannot be combined with Narrator commands (/look, /wait, /event, /narrate).",
    ],
    underTheHood: {
      summary:
        "Choice odds are evaluated server-side (`POST /api/mechanics/choice-preview`) across all 20 faces of the d20 using the active DC, modifier, and any pinned roll.",
      items: [
        {
          label: "Gate Mapping",
          value: "@success → Clean/Crit · @crit → Crit Success · @fail → Any Failure · @critfail → Crit Failure",
        },
        {
          label: "Example",
          value: CHOICE_SPEC.example,
        },
      ],
    },
    relatedTopicIds: [
      "dice-modes",
      "dice-outcome-tiers",
      "care-scene-appraisal",
    ],
  },

  // =========================================================================
  // 3. Directing & Privacy
  // =========================================================================
  {
    id: "directing-whispers-privacy",
    subcategoryId: "directing",
    title: "Whispers, Remote Comms & @narrator Guidance",
    shortTitle: "Whispers & @narrator",
    keywords: [
      "whisper",
      "mention",
      "@",
      "@narrator",
      "prose guidance",
      "ephemeral",
      "remote",
      "comms",
      "privacy",
      "isolation",
      "quotes",
      "solo",
      "epistemic",
    ],
    inOneLine:
      "Use @Character Name: blocks for private whispers or remote comms, and @narrator: lines to steer Phase 4 prose style or continuity for a single turn without polluting future context.",
    scales: [
      {
        label: "Shared Public Action",
        rangeOrTag: "Outside @Name:",
        meaning:
          "Observed by every character physically present in the active location and kept in shared history.",
        accent: "cyan",
      },
      {
        label: "Local Whisper (In Room)",
        rangeOrTag: '@Name: "speech" + cue',
        meaning:
          'Text inside "double quotes" is spoken dialogue for that character; unquoted text is private perception/GM guidance hidden from peers and scrubbed from summaries.',
        accent: "violet",
      },
      {
        label: "Remote Comms (Off-Site)",
        rangeOrTag: "@Name: (max 3/turn)",
        meaning:
          "First-class comms channel reaching off-site or in-transit NPCs (even in solo rooms) with full Phase 3 cognition, verbal/social d20 checks, isolated comms-only Phase 4 replies, Phase 5 CARE/memories/recaps, and scheduled appointments—without moving them into the room.",
        accent: "emerald",
      },
      {
        label: "Threshold Contact (Locked Doors)",
        rangeOrTag: `${KNOCK_SPEC.syntax} · @Name:`,
        meaning: `${KNOCK_SPEC.description} Triggers via prose ('I knock on the office door'), ${KNOCK_SPEC.syntax} (${formatAliases(KNOCK_SPEC.aliases)}), the Live Inspector Blocked-Exit Knock button, or proximity @Name: whispers to occupants behind adjacent visible locked doors or visitors waiting outside yours—even when Remote Comms are disabled.`,
        accent: "amber",
      },
      {
        label: "Ephemeral Prose Guidance",
        rangeOrTag: "@narrator: <note>",
        meaning:
          "Steers the Phase 4 prose writer for this turn only (e.g. removing repetitions or pacing tweaks); stripped before saving so it never enters Zone 2/3, RAG, or character cognition.",
        accent: "amber",
      },
    ],
    howItChanges: [
      "Type @ and pick @narrator, open Narrator → Prose Guidance (Next Turn)…, or type @narrator: <note> and press Shift+Enter to stage entries into the collapsed Prose Guidance bar above the composer.",
      "Click the collapsed Prose Guidance bar to expand the slide-up drawer, edit or delete individual entries, add rows, or watch your shared 1,000-character budget.",
      "World & Campaign Settings include a Remote Comms toggle (enabled by default; disable for pre-radio/unwired worlds) and an optional Comms Medium label (up to 60 characters). When disabled, off-site targets are hidden from the @ picker and off-site @Name: text flows into normal public room action.",
      "World-Bundled Locals can be addressed naturally in the room using @Name:, their name, or configured Address Aliases (such as role or nickname tags) with lightweight 1-turn conversational continuity—without cluttering off-site remote @mentions until you have met them, invited them into your party or an appointment, or enabled GM Mode.",
      "Characters only retain Zone 3 verbatim turns from scenes where they were physically present, plus isolated remote comms exchanges (using a sanitized [Remote Comms Recap] on mixed-room turns so co-present room prose never leaks across rooms).",
      "Proximity-aware @Name: lets you speak through an adjacent visible locked door (or to visitors waiting at your threshold) even when Remote Comms are turned off—without bypassing spoiler locks on undiscovered secret rooms.",
      "Staged Prose Guidance applies and clears on your next turn across actions, /commands, Narrator actions, Search, and Quick Exits; standalone guidance requires an action or choice (use /narrate for Narrator-only turns).",
    ],
    effectOnPlay: [
      "Co-present characters never see private whispers or unquoted cues directed at someone else—preventing accidental omniscient AI leaks.",
      "Threshold NPCs behind a locked door evaluate what comes through the door with isolated room context and pick one of 5 <door_decision> outcomes: admit_once (lets you in while keeping the door locked), unlock_door, step_out, talk_through_door, or ignore_silent (narrating outward silence without leaking their thoughts); NPCs trapped inside without key or bypass access clamp to talk_through_door or ignore_silent.",
      "On mixed turns (local bystanders + up to 3 remote comms targets), bystanders only hear your spoken quoted words on the call (not remote NPC thoughts or unquoted cues), while remote targets see only their own @Name: transmission and personal memories.",
      "Committed turns remember @narrator guidance in a collapsible pill for Edit and Swipe without injecting it back into future LLM prompts, and Edit Last Turn restores it into the collapsed bar.",
    ],
    relatedTopicIds: [
      "directing-narrator-clock",
      "directing-knowledge-gossip",
      "care-dyadic-bonds",
      "memory-3-tier",
    ],
  },
  {
    id: "directing-narrator-clock",
    subcategoryId: "directing",
    title: "Narrator Mode & World Clock",
    shortTitle: "Narrator & World Clock",
    keywords: [
      "narrator",
      "world clock",
      "time",
      "/look",
      "/wait",
      "/event",
      "/narrate",
      "complication",
      "slash",
    ],
    inOneLine:
      "Narrator mode runs neutral environmental prose, external complications, or explicit time passage via the World Clock without rolling dice or forcing NPC turns.",
    scales: NARRATOR_SCALES,
    howItChanges: [
      "Trigger via the Narrator menu in the composer footer or type /look, /wait, /event, or /narrate directly.",
      `/${LOOK_SPEC.name} stays strictly neutral and highlights visible tracked Location Props without rolling; use ${SEARCH_SPEC.syntax} (DC ${DEFAULT_GATE_DC}, ${SEARCH_COOLDOWN_TURNS}-turn room cooldown) for an active character inspection roll.`,
      "On normal dialogue/action turns, Phase 5 Clerk estimates elapsed minutes; on /wait or map travel, explicit intervals (and the Pass Time tray presets or Custom Until time / Duration selector) lock the World Clock deterministically before Phase 4 while unparseable narrative cues (/wait until Yulia arrives) fall back to the Clerk.",
      "Wait visitor interruption: if an NPC reaches and knocks at your locked door during a long /wait interval, /wait clamps to the knock minute (minimum 1m) so you can respond instead of missing their knock.",
    ],
    effectOnPlay: [
      "Narrator turns never trigger d20 checks and use a neutral narrator prefix rather than adopting an NPC persona.",
      "Advancing the clock with /wait 2h, /wait until 08:00, or long travel relaxes NPC Arousal, acute Threat, Valence, and Composure along CARE's real half-life curves.",
    ],
    underTheHood: {
      summary:
        "Narrator turns bypass character <cognition> unless NPCs react to an external complication, inject the exact start → end clock transition for deterministic waits, and hard-lock the updated world_timestamp onto the new turn node.",
      items: [
        {
          label: "Supported /wait Formats",
          value: "Spans (30m, 1h 30m, 1.5h, 2d), clock targets (until 18:00, until 5pm, until dawn, tomorrow 08:00), Pass Time Custom picker, or narrative cues (Clerk decides)",
        },
        {
          label: "Dice Rule",
          value: "Narrator turns strictly suppress d20 checks (/search is a character action)",
        },
      ],
    },
    relatedTopicIds: [
      "directing-whispers-privacy",
      "care-overview",
      "spatial-links-travel",
      "dice-modes",
    ],
  },
  {
    id: "directing-knowledge-gossip",
    subcategoryId: "directing",
    title: "Knowledge of You & Gossip",
    shortTitle: "Knowledge & Gossip",
    keywords: [
      "knowledge of you",
      "persona",
      "secrets",
      "gossip",
      "direct",
      "provenance",
      "unlocked",
      "age",
      "lore",
    ],
    inOneLine:
      "NPCs only learn your Player Persona's hidden facts (secret age, concealed items, personal lore) when revealed directly in play or passed along via Gossip.",
    scales: [
      {
        label: "Direct",
        rangeOrTag: "Learned from you",
        meaning:
          "Fact unlocked when you openly showed, wore, or disclosed it in that character's presence.",
        accent: "emerald",
      },
      {
        label: "Gossip",
        rangeOrTag: "Gossiped by NPC",
        meaning:
          "Fact heard secondhand from another NPC who already knew it, tagged with the original source's name.",
        accent: "violet",
      },
    ],
    howItChanges: [
      "Phase 5 Clerk inspects each turn to unlock newly disclosed Persona keys for co-present witnesses.",
      "Between turns, co-located NPCs with sufficient trust/rapport can propagate known Persona facts to peers via background gossip.",
    ],
    effectOnPlay: [
      "Until a Persona secret is unlocked for a specific NPC, that fact is omitted from their prompts so they cannot meta-read your sheet.",
      "Inspect any NPC's Current tab under Knowledge of You to verify exactly which secrets they know and hover chips for Direct vs. Gossip provenance.",
    ],
    relatedTopicIds: [
      "directing-whispers-privacy",
      "care-dyadic-bonds",
      "memory-lore-flags",
    ],
  },
  {
    id: "directing-prose-samplers",
    subcategoryId: "directing",
    title: "Prose Samplers & Anti-Repetition Presets",
    shortTitle: "Prose Samplers",
    keywords: [
      "samplers",
      "anti-slop",
      "anti-repetition",
      "preset",
      "balanced",
      "anti-cliche",
      "grounded",
      "dry",
      "xtc",
      "min_p",
      "top_p",
      "repeat_penalty",
      "frequency_penalty",
      "presence_penalty",
    ],
    inOneLine:
      "Optional Actor-only decoding presets (Default, Balanced, Anti-Cliché, Grounded, or Custom) curb repetitive phrasing during Phase 4 storytelling and Chapter Novelization without touching Clerk or JSON logic.",
    scales: SAMPLER_PRESET_ORDER.map((presetId) => ({
      label: SAMPLER_PRESET_META[presetId].label,
      rangeOrTag:
        presetId === "default"
          ? "Zero extra fields"
          : presetId === "custom"
            ? "Advanced overrides"
            : `Preset (${Object.keys(SAMPLER_PRESETS[presetId]).length} params)`,
      meaning: SAMPLER_PRESET_META[presetId].description,
      accent:
        presetId === "anti_cliche"
          ? "amber"
          : presetId === "balanced"
            ? "emerald"
            : presetId === "grounded"
              ? "cyan"
              : "muted",
    })),
    howItChanges: [
      "Configure Anti-Repetition Presets on Primary Actor (Model Deck), Situational Routing rules (Target Actor), or dedicated Chapter Novelization models; leaving Chapter models inherited reuses your Primary Actor preset.",
      "Expand Advanced Samplers only when you want fine-grained Core (Top-P, Min-P, Top-K, Frequency/Presence/Repeat Penalty) or Extended Anti-Slop (DRY & XTC) sliders; editing any slider automatically promotes the preset to Custom.",
    ],
    effectOnPlay: [
      "Applies strictly to Phase 4 Actor prose and Chapter Novelization streaming—never to Phase 1 routing/checks, Phase 3 cognition, Phase 5 Clerk/CARE memory updates, or tool calls.",
      `Window-aware cloud & long-form guard: because cloud gateways without repeat_last_n (OpenRouter, NanoGPT, WebGPU) apply frequency_penalty cumulatively across an entire completion, named presets automatically omit frequency_penalty and repeat_penalty on unwindowed providers (relying on Min-P, Top-P, and bounded Presence Penalty). Explicit Custom values remain active on short RP turns (<= ${UNWINDOWED_LONG_FORM_MAX_TOKENS.toLocaleString("en-US")} tokens), while long-form outputs (Chapters or > ${UNWINDOWED_LONG_FORM_MAX_TOKENS.toLocaleString("en-US")} tokens without repeat_last_n) also drop unwindowed frequency/repeat penalties to prevent punctuation and function-word starvation.`,
      "Unsupported parameters for a backend (such as DRY/XTC on Ollama or Top-P alongside Temperature on Claude) are filtered automatically, with a 3-tier HTTP 400/422 fallback so turns never fail on strict gateways.",
    ],
    underTheHood: {
      summary:
        "Engine-native samplers run inside the inference server during token decoding, preserving live SSE streaming and 4-zone KV-cache prefixes with zero extra round-trips.",
      items: [
        {
          label: "Balanced Preset",
          value: `Min-P ${SAMPLER_PRESETS.balanced.min_p}, Freq ${SAMPLER_PRESETS.balanced.frequency_penalty}, Pres ${SAMPLER_PRESETS.balanced.presence_penalty}, Rep ${SAMPLER_PRESETS.balanced.repeat_penalty}, DRY ${SAMPLER_PRESETS.balanced.dry_multiplier}`,
        },
        {
          label: "Anti-Cliché Preset",
          value: `Min-P ${SAMPLER_PRESETS.anti_cliche.min_p}, Freq ${SAMPLER_PRESETS.anti_cliche.frequency_penalty}, Pres ${SAMPLER_PRESETS.anti_cliche.presence_penalty}, DRY ${SAMPLER_PRESETS.anti_cliche.dry_multiplier}, XTC ${SAMPLER_PRESETS.anti_cliche.xtc_probability}`,
        },
        {
          label: "Grounded Preset",
          value: `Top-P ${SAMPLER_PRESETS.grounded.top_p}, Min-P ${SAMPLER_PRESETS.grounded.min_p}, Freq ${SAMPLER_PRESETS.grounded.frequency_penalty}, Rep ${SAMPLER_PRESETS.grounded.repeat_penalty}`,
        },
      ],
    },
    relatedTopicIds: [
      "directing-narrator-clock",
      "directing-prose-diagnostics",
      "timelines-chapters",
      "memory-context-health",
    ],
  },
  {
    id: "directing-prose-diagnostics",
    subcategoryId: "directing",
    title: "Campaign Prose Variety & Slop Diagnostics",
    shortTitle: "Prose Variety",
    keywords: [
      "prose variety",
      "slop",
      "repetition",
      "diagnostics",
      "mannerism",
      "cliche",
      "ngram",
      "openers",
      "mattr",
      "@narrator",
      "auto mode",
      "snooze",
      "effectiveness",
    ],
    inOneLine:
      "Zero-LLM statistical diagnostics surface a quiet-when-idle header indicator, default-on Gentle Auto Mode for new campaigns, actor/scene-scoped steering, and before/after effectiveness tracking inside Context Health → Prose Variety.",
    scales: [
      {
        label: "Clean",
        rangeOrTag: "Healthy variety",
        meaning: "No recurring phrases, mannerisms, or opener loops crossed repetition thresholds.",
        accent: "emerald",
      },
      {
        label: "Mild Repetition",
        rangeOrTag: "Watch list",
        meaning: "A few repeated beats or lower MATTR lexical diversity appeared in recent turns.",
        accent: "amber",
      },
      {
        label: "Elevated Repetition",
        rangeOrTag: "High signal",
        meaning: "Multiple recurring clichés, phrases, or sentence-starter patterns are crowding recent prose.",
        accent: "rose",
      },
    ],
    howItChanges: [
      `The header Prose Variety pill stays hidden when prose is Clean and no Auto hints are staged; it surfaces as Auto · N when Auto Mode stages hints or as N tics when Mild/Elevated repetition appears—click it to jump straight to Context Health → Prose Variety (${PROSE_DIAGNOSTICS_WINDOWS.map((w) => `Last ${w}`).join(", ")}), including a 1-click Enable Auto Mode callout whenever repetition reaches Elevated.`,
      `New campaigns start with Auto Mode enabled in Gentle sensitivity (toggle Off or switch Gentle / Balanced / Strict anytime in Prose Variety or the Prose Guidance drawer) to stage up to 3 top offenders from the trailing 20 turns (≤ 400 chars out of ${PROSE_GUIDANCE_MAX_CHARS}) and release them once clean; click × to snooze a pattern for 10 turns or edit an Auto row to customize it.`,
      `Inspect the Branch Trend chart (which retains historical hit bars for resolved tracked patterns), per-finding Turn Presence dots, capability-aware Guidance Impact Ledger (Effective / Improving / Low Effect / Evaluating, actor-scoped when a tic belongs to one character), and TurnCard pill outcomes (✓ avoided / ↻ still appeared) to see whether hints worked.`,
      `To break stubborn in-context imitation directly, click Tweak on any unchaptered turn (or use Find & Replace inside Prose Variety with one-click Replace… pre-fill, Working memory vs All unchaptered scope, literal matching, dry-run diff preview with inline overrides, and single-click Undo). Tweaks are strictly prose-only (mood, inventory, and world state stay unchanged), sync turn_verbatim recall indexes, show an Edited pill with Revert, and lock turns inside closed chapters.`,
    ],
    effectOnPlay: [
      "Works identically across every local and cloud provider—including closed models without DRY or XTC samplers—and keeps Zone 1–3 KV-cache prefixes untouched.",
      "Auto Mode scopes single-actor tics to the active speaker (filtering out mismatched hints after Phase 1 and keeping hysteresis/breaker streaks intact across interleaved turns), exempts visited location-description and prop nouns, and uses a stricter bar with gentle rest nudges for character-card traits and equipment.",
      "On rewritten POV Replay cards, Tweak stays disabled until you switch back to canonical view or original POV so cached POV projections and canonical prose never diverge.",
      "Campaign character, persona, and location names, stopwords, numeric/timestamp openers, and quoted dialogue starters are filtered automatically; a 4-turn circuit breaker cools down stubborn patterns for 5 turns and offers provider-aware next steps (DRY/XTC samplers where supported, or Auto Mode / prompt adjustments on closed cloud models).",
    ],
    underTheHood: {
      summary:
        "Runs pure-Python sentence-bounded 2–4 stemmed n-gram subsumption with rate-normalized thresholds, contiguous token-sequence tic matching, narrative opener ratios, 50-word MATTR, actor/scene-scoped recency-gated Auto Mode hysteresis, and deterministic avoided_on_turn scoring on your active branch with zero LLM calls.",
      items: [
        {
          label: "Window Sizes",
          value: PROSE_DIAGNOSTICS_WINDOWS.map((w) => `${w} turns`).join(" / "),
        },
        {
          label: "Auto Cap & Breaker",
          value: "Max 3 hints (≤ 400 chars) · 5-turn cooldown after 4 stubborn turns",
        },
      ],
    },
    relatedTopicIds: [
      "directing-prose-samplers",
      "directing-whispers-privacy",
      "memory-context-health",
    ],
  },
  {
    id: "viewpoint-switching",
    subcategoryId: "directing",
    title: "Live Viewpoint Switching & Handover",
    shortTitle: "Viewpoint Switch",
    keywords: [
      "pov",
      "viewpoint",
      "switch",
      "handover",
      "autonomous",
      "cautious",
      "hold position",
      "pov cut",
      "offscreen",
      "digest",
    ],
    inOneLine:
      "Switch your active protagonist anytime across enrolled campaign cast members via the Switch Viewpoint drawer, with cached CARE handover synthesis, Hold Position / Cautious stance, and POV Cut feed isolation.",
    scales: [
      {
        label: "Autonomous Handover",
        rangeOrTag: "Full NPC Parity",
        meaning:
          "The outgoing character keeps participating normally under AI control—joining scenes, traveling routes, and reacting via CARE.",
        accent: "emerald",
      },
      {
        label: "Hold Position / Cautious",
        rangeOrTag: "autonomy_stance = cautious",
        meaning:
          "Keeps the handed-over character anchored in place and avoids drastic unilateral moves while you play another actor.",
        accent: "amber",
      },
      {
        label: "POV Turn Replay Rewriter",
        rangeOrTag: "Replay Mode · Default · Prefix-Cached",
        meaning:
          "Rewrites the recent 20 witnessed turns from the active protagonist's perspective via live SSE progress ([Pause] / [Resume] / [Switch to POV Cut]), with on-demand backfill for earlier turns and Multi-POV chapter tracking.",
        accent: "violet",
      },
      {
        label: "POV Cut & Offscreen Digests",
        rangeOrTag: "Player Mode · Instant Cut",
        meaning:
          "Collapses earlier witnessed turns into a [Viewed as Original POV] archive and replaces unwitnessed spans with deterministic location and travel digests.",
        accent: "cyan",
      },
    ],
    howItChanges: [
      "Click the active POV switcher in the campaign header to open the slide-up Viewpoint Switch drawer without polluting GM Talk history.",
      "If switching away from a Player Persona that lacks a minimum Autonomous Profile (Core Demeanor, Communication Style, CARE Baseline Psyche), an inline quick-setup card with 1-Click AI Draft and optional master save unlocks handover right in place.",
      "Review or refine the target-independent handover mood, bonds, want, and plan—or choose Skip / Keep Baseline—then pick Hold Position / Cautious and either Replay Turns (default) or POV Cut before confirming.",
      "In Replay Turns mode, witnessed turns stream rewritten prose and action summaries into a cached per-(turn, viewer) view while canonical turns stay untouched; you can also click Rewrite POV now from POV Cut or Rewrite earlier turns to backfill older witnessed history.",
      "Switching mid-journey pauses the newly controlled actor's autonomous MovementPlan (anchoring mid-leg travel at their current location) and adopts any NPC party they belong to as your active controlled party.",
    ],
    effectOnPlay: [
      "Map, World Codex, and Chat immediately switch to the new POV actor's Fog-of-War, disclosures, and relationships; Multi-POV Chapter cards and Branch Graph badge turns by their original POV actor, and GM Mode unlocks canonical unwitnessed turns.",
    ],
    relatedTopicIds: [
      "care-overview",
      "directing-knowledge-gossip",
      "spatial-parties",
      "timelines-branching",
    ],
  },

  // =========================================================================
  // 4. Parties, Map & Travel
  // =========================================================================
  {
    id: "spatial-parties",
    subcategoryId: "spatial",
    title: "Parties & Strict Co-Location (/party)",
    shortTitle: "Parties & Co-Location",
    keywords: [
      "party",
      "parties",
      "co-location",
      "invite",
      "kick",
      "leave",
      "disband",
      "npc party",
      "leader",
      "persuasion",
      "routine",
      "schedule",
      "clock",
      "Daily Routines",
      "daily routine",
      "appointments",
      "one-time appointments",
      "meeting with",
      "no-show",
      "departure",
      "excuse self",
      "excused departure",
      "schedule pressure",
      "suggest routine",
      "auto extract appointments",
    ],
    inOneLine:
      "Parties group co-located characters so companions travel together across exits while off-screen NPC parties and solo NPCs follow 3-layer schedules (Route > Appointment > Routine) and excuse themselves when overdue.",
    scales: [
      {
        label: PARTY_SPEC.syntax,
        rangeOrTag: "In-Character",
        meaning:
          "Invite co-located NPCs, kick companions, leave, or disband via a narrative turn (with scoped @Name autocomplete).",
        accent: "violet",
      },
      {
        label: "Player Party",
        rangeOrTag: "In Party",
        meaning:
          "Companions who follow you automatically across Exits, prose travel, and Narrator travel unless they choose to stay behind.",
        accent: "emerald",
      },
      {
        label: "NPC-Only Party",
        rangeOrTag: "NPC Party · Leader",
        meaning:
          "Groups of 2+ co-located NPCs traveling together under an elected leader (formed in New Campaign Step 3, via Party modal, or when you leave 2+ companions behind).",
        accent: "cyan",
      },
      {
        label: "Layered Schedules (Route > Appointment > Routine)",
        rangeOrTag: "Weekdays · Dated · Attendees · Linger",
        meaning:
          "Characters and NPC parties combine three priority layers: active manual Routes run first, one-time dated Appointments (YYYY-MM-DD HH:MM, optional 'Meeting with' attendees, 15m+ duration, and grace ≤ duration) interrupt baseline Routines dynamically (starting up to 15 minutes early once co-located), and weekday-aware Routines resume automatically afterward (suppressing conflicting Routine stops whose return misses an upcoming appointment).",
        accent: "amber",
      },
      {
        label: "Appointment Lifecycle & Suspension",
        rangeOrTag: "Waiting · Ongoing · Ongoing (partial) · Ending…",
        meaning:
          "At arrival/co-location, appointments become Ongoing (all attendees present, or solo if none) or Ongoing (partial) (at least one listed attendee present); missing attendees can join mid-meeting to promote Ongoing (partial) to Ongoing. While ongoing, Routines and pre-existing Routes suspend without overdue/late pressure; moving together keeps the meeting alive, while 15+ minutes apart, explicit dialogue wrap-ups, End now, or saving a new Route end it cleanly. Timed Routine stops or Waiting/overdue Appointments still allow excuse_self at >= 15m late (or player-party personal reminders), while Completed/Missed rows archive to branch-scoped appointment history (also carried in .zcc exports).",
        accent: "amber",
      },
      {
        label: "Schedule Insight in Thought & Dialogue",
        rangeOrTag: "Cognition · Zone 4 · Privacy",
        meaning:
          "Characters maintain compact passive awareness of their active Routes, upcoming Appointments, and daily/weekly Routines (including paused schedules while traveling with you) so they can answer questions about their day or plans naturally in-genre without double-booking, while keeping secret destinations undisclosed and respecting personal privacy or deception.",
        accent: "cyan",
      },
    ],
    howItChanges: [
      "Open any character's Dossier -> Schedule tab (Current | Inventory | Memories | Schedule) or expand an NPC Party in the Party Management modal to manage their one-time Appointments (top section), recurring Routine, and temporary/looping Route in a unified editor with Map Location Picker selection, Today/+1d/+2d quick date chips, optional Meeting with chips (Player, NPCs, or NPC parties with reciprocal mirroring toggle), Ongoing/Partial/Ending status badges, and amber End now controls (Appointments require a parseable YYYY-MM-DD HH:MM world clock).",
      "Joining a Player Party or NPC Party preserves and pauses that character's personal Routine, Route, and Appointments without erasing them; stale missed appointments reconcile when the character returns solo, and player-party companions with due personal appointments receive non-departing reminder pressure in cognition.",
      "During New Campaign setup, solo characters can start at the player's hub or any Character Starting Location, while 2+ NPCs can be grouped into starting NPC parties with a leader, optional goal, and (on parseable YYYY-MM-DD HH:MM clocks) a Daily Routine drafted manually or via the Sparkles Magic Wand ('Suggest Routine') across reachable non-secret locations when 2+ reachable locations exist. Characters linked to a clocked world can also store a pre-populated Default Daily Routine (picked via the Map Location Picker, with weekday masks, All/Weekdays/Weekends quick filtering when day-restricted stops exist, and optional travel/link overrides) in Character Creation/Edit: matching-world campaigns prefill it in Step 3 (masking secret-only stops as ???? while preserving them across edits to visible stops) and offer a pre-checked toggle on mid-campaign character join, while launching in a different world clears the template routine.",
      "Worlds can also include bundled supporting locals managed under the World Editor's Cast tab (kept separate from your main Characters library). During campaign setup, toggling 'Include world cast' activates them at their authored starting rooms and routines (spoiler-free even with zero library characters selected). In Player Mode they remain omitted from mini/full maps and Elsewhere—appearing only in Here when co-located—and auto-promote to full map/Elsewhere visibility as soon as they join your party or hold an active player-facing appointment.",
      "Completed or Missed appointments (including Disbanded-party fallback attendee checks and no-show CARE/memory outcomes) are archived to branch-scoped appointment history rather than lingering in the active editor, while in-app/narrative dialogue can still trigger natural appointment wrap-ups or no-show consequences.",
      "Invited NPCs weigh CARE trust/warmth/grievance, active goals, existing NPC-party ties, and any Social/Persuasion d20 check inside Phase 3 cognition.",
      "If a party splits across rooms—or an NPC-party leader excuses themselves while a follower picks stay_behind—any 2+ cluster remaining together stays an NPC-only party while isolated singletons resume their personal schedules cleanly (and 2-member NPC parties splitting down to 1 transfer any active group route or routine when the survivor had none).",
      "On static stay turns when an overdue (late by 15+ minutes) solo NPC or NPC-party leader on a Routine or due Appointment (no active Route) is unrestrained, Phase 3 cognition unlocks excuse_self so Phase 4 narrates a grounded farewell and Phase 5 steps them onto their next stop without double-advancing.",
      "In the Character Schedule tab or NPC Party editor, use the Sparkles Magic Wand ('Suggest') to draft either a weekday-aware Routine or ordered Route, use 'Import' in any category (Appointments, Routine, or Route) to copy another character's or NPC party's configured schedule into your unsaved draft without overwriting unrelated layers or travel settings, check 'Depart next turn' on eligible on-scene Routes to leave immediately on the next turn (showing a 'Departing next turn' status badge and Player-Mode-redacted Turn Card / Clerk departure pills), or ask Neuromancer in GM Talk to propose an interactive confirmable movement plan card; opt-in World Settings toggles can also auto-extract routines when new NPC parties form or auto-extract one-time appointments from co-present or remote comms dialogue.",
      "Spoiler gating keeps secret destinations and unrevealed shortcut overrides locked behind GM Mode (Unlock Lore), while masking secret departure destinations, transit waypoints, Map Location Picker targets, and secret routine stop labels in Player Mode.",
      "Relocating an NPC out of the room (via Current tab or Party modal) removes them from that party automatically, unpausing and re-anchoring personal schedules cleanly.",
      "Off-screen character visibility: emerald map badges mark stationary occupants (User icon for 1, Users icon for 2+ or parties) on visible minimap nodes, full-map locations, container supernodes (with numeric count rollups including intra-container transit), and ghost portals; mid-link emerald pins mark active visible in-transit characters and NPC parties in both Player and GM modes.",
      "Hovering or focusing a character in Here or Elsewhere highlights their 1-hop minimap node/transit ray or shows a cyan dashed route-to exit cue toward reachable distant characters; clicking Present, Elsewhere, or In Transit pills in the World Codex character detail jumps straight to the Full Map centered on that location or transit leg.",
    ],
    effectOnPlay: [
      "Passive non-party bystanders stay behind in their current room when you depart rather than teleporting silently, while non-party NPCs who actively lead, guide, or accompany you in the scene move along with you.",
      "Party membership and movement plans are snapshotted per turn node, so branching, swiping, or deleting restores exact group lineups and schedules.",
      "Selecting any minimap node, full-map location, container, ghost portal, or link drawer lists its visible stationary or in-transit occupants while Player Mode hides anyone in unrevealed secret rooms or secret transit legs.",
    ],
    underTheHood: {
      summary:
        "Strict command validation blocks misspelled, off-site, or ineligible @Name targets instead of falling back to inviting the entire room.",
      items: (PARTY_SPEC.subcommands ?? []).map((sub) => ({
        label: sub.syntax,
        value: sub.description,
      })),
    },
    relatedTopicIds: [
      "spatial-links-travel",
      "care-dyadic-bonds",
      "gm-neuromancer",
      "gm-overrides-locks",
    ],
  },
  {
    id: "spatial-hierarchy-portals",
    subcategoryId: "spatial",
    title: "Locations, Containers & Portals",
    shortTitle: "Locations & Portals",
    keywords: [
      "location",
      "container",
      "portal",
      "entry/exit",
      "ghost stub",
      "arrival",
      "depth",
      "hierarchy",
      "building",
      "district",
      "minimap",
      "cluster",
      "props",
      "location props",
    ],
    inOneLine:
      "Worlds organize Level 0 Locations inside nested Level 1–4 Containers connected across thresholds by [Entry/Exit Portal] rooms and cross-boundary links.",
    scales: CONTAINER_DEPTH_SCALES,
    howItChanges: [
      "Opening or entering an interior building/structure drills inside its Level 1 Container, rendering exterior destinations as Ghost Stubs.",
      "Outside campaigns, container layer levels (L1–L4) can be adjusted in the World Map Editor or via Workspace Neuromancer within parent/child hierarchy and Level 1 lore bounds.",
      "Crossing outside a building uses designated [Entry/Exit Portal] threshold rooms so indoor hallways don't leak straight onto city highways.",
      "On the Inspector Mini-Map, all connected exits remain visible: compass directions with 2+ destinations group into a stacked 'N locations' cluster node (click or press Enter/Space to inspect destinations, knock on blocked doors, or move directly via the split action button).",
      "Entering an unvisited location or container emits collapsible First-Visit Arrival descriptions/visuals in chat (zero LLM prompt bloat).",
    ],
    effectOnPlay: [
      "Phase 2 injects hierarchical <spatial_hierarchy> breadcrumbs and Level 1 ambient lore so characters understand where they are in the world.",
      "Only Level 0 Locations and Level 1 Containers carry local lore nodes; tracked portable Location Props attach exclusively to Level 0 Locations and stay excluded from World Codex and RAG.",
    ],
    relatedTopicIds: [
      "spatial-links-travel",
      "memory-lore-flags",
      "gm-mode",
    ],
  },
  {
    id: "spatial-links-travel",
    subcategoryId: "spatial",
    title: "Links, Travel Time & Secret Passages",
    shortTitle: "Links & Secret Passages",
    keywords: [
      "link",
      "edge",
      "distance",
      "metric",
      "speed modifier",
      "travel time",
      "blocked",
      "obstacle",
      "unlocks_links",
      "key item",
      "branch lock",
      "standing clearance",
      "secret passage",
      "secret link",
      "distance rule",
      "flexible",
      "locked",
      "non-euclidean",
      "vertical",
      "spatial anchor",
      "consistency",
      "reconcile",
      "fast move",
      "fast travel",
      "connected exits",
      "exits",
    ],
    inOneLine:
      "Every map connection carries a metric distance, Distance Rule (Flexible, Locked, or Non-Euclidean), optional Vertical transition flag, speed modifier, obstacles/blocked flags, and optional Secret gating.",
    scales: [
      {
        label: "Metric Distance & Base Pace",
        rangeOrTag: `m / km · ${WALKING_METERS_PER_MINUTE}m/min`,
        meaning:
          "Default walking pace (~4.2 km/h) sets a deterministic travel duration floor on the World Clock when crossing a link.",
        accent: "cyan",
      },
      {
        label: "Distance Rules & Vertical",
        rangeOrTag: "Flexible / Locked / Non-Euclidean",
        meaning:
          "Flexible links adjust during consistency reconciliation; Locked links act as fixed ground truth; Non-Euclidean links (magic portals, folded space) bypass 2D geometry checks; Vertical links add 0m horizontal offset while keeping travel meters/time.",
        accent: "cyan",
      },
      {
        label: "Speed Modifier",
        rangeOrTag: `${MIN_EDGE_SPEED_MODIFIER}× to ${MAX_EDGE_SPEED_MODIFIER}×`,
        meaning:
          "Scales pace for terrain or transit—from Crawl/Swamp (0.25×–0.3×) up to Rail (25×) or High-Speed Air (60×).",
        accent: "emerald",
      },
      {
        label: "Blocked, Keys & Branch Access",
        rangeOrTag: "Blocked / Accessible / Unlocked",
        meaning:
          "Blocked passages display live effective status on the map: rose Blocked, emerald Accessible (Key/Pass item in equipped/carried inventory, active Party escort item/clearance, or standing clearance), or amber Branch-Unlocked (unlocked on this timeline branch).",
        accent: "amber",
      },
      {
        label: "Secret Passages",
        rangeOrTag: "Hidden Until Found",
        meaning:
          "Excluded from Exits (N), Mini-Map, Full Map, Phase 1/Zone 4 prompts, and Neuromancer until discovered in play (or revealed in GM Mode).",
        accent: "violet",
      },
    ],
    howItChanges: [
      "Multiple links can share the same compass direction (N..NW) directly without intermediate Passage Hubs: drag a single-exit port along the ring to move it, drag outward past the ring to branch another link from the same port, and click or tap shared ports to cycle links.",
      "Scoped Auto-Layout symmetrically fans sibling branches sharing a compass sector with minimum angular separation so overlapping multi-exit corridors stay readable.",
      "Shift+Click any map distance badge to toggle an instant speed-adjusted duration preview; double-click a link badge (when editing is unlocked) to edit metric distance inline.",
      "Containerized Level 0 locations can pin an External Spatial Anchor so upper/outer container distances constrain underground/interior links; open Consistency in the map toolbar to inspect diagnostics, Preview Reconciliation, or enable Auto-Sync Unlocked Links.",
      "During live play, improvising a new room aligns stated walk duration/distance to 70 m/min and enforces the travel-time clock floor, retracing known rooms steps along existing visible routes without spawning duplicates, and improvising a direct shortcut back to a known location clamps to 2D geometry unless described as a vertical shaft or Non-Euclidean portal.",
      "Props, inventory items (on library Characters, Campaign NPCs, or your Persona), and Standing Player Clearances support container-grouped passage dropdowns and a visual 'Pick on Map' multi-select topology picker (`MapPassagePickerModal`) to bind `unlocks_links` to specific blocked passages (one-way ↔ or bidirectional ⇄), enabling NPC/party schedule planning and player passage without manually clearing the edge lock for everyone.",
      "In play, succeeding on a discovery roll or searching when dice are Disabled reveals both directions of a Secret Link on the active timeline branch.",
      "Visible non-secret passages display mid-link emerald in-transit pins for traveling solo NPCs and NPC parties during live campaigns (without exposing GM-only route lines), while unrevealed secret passages and secret-only rooms omit occupant badges, Elsewhere names, and Codex map-jump targets until discovered or unlocked in GM Mode.",
      "Fast Move via Connected Exits (toggle in the Composer Exits popover header, on by default) moves you directly into visited, effectively accessible exits (open, key/pass, standing clearance, escort, or branch-unlocked) without calling an LLM when the origin room is clear, the destination has no awake non-party NPCs or NPC parties (and nobody arrives mid-transit), and no draft text, prose guidance, forced dice, /choice, /whisper, or slash command is active. You can trigger 1-hop exits directly from the single Exits (N) popover below the composer or via the default action of the map movement split button on Mini-Map previews, cluster rows, and the Full Map. Spoiler-safe exit cues rely solely on visited state, effective passage access, and origin occupancy—never destination occupancy—while any encounter, blocked passage, or override falls back seamlessly to full prose narration while preserving World Clock, CARE decay, off-screen movement, and appointment outcomes across coalesced chat banners (with Undo on the latest hop).",
      `Multi-hop travel (${TRAVEL_SPEC.syntax}${TRAVEL_SPEC.aliases.length > 0 ? `, alias /${TRAVEL_SPEC.aliases[0]}` : ""}, Travel to… in the Exits menu, or Travel Here on the Full Map split button) lets you pick any visited location reachable strictly through effectively accessible corridors (up to 32 hops, even when the single-exit Fast Move toggle is OFF; obstacle tags add a soft routing weight preference without blocking fast travel) while preserving staged @narrator, Forced dice, and /choice modifiers; if a mid-route room holds an active NPC, arriving traveler, or starting appointment, prior clean hops remain committed and the same stream narrates stepping into that encounter. Selecting an ineligible distant location on the Full Map with a revealed accessible route instead offers Head Toward (via the best 1st-hop exit).`,
      `Bidirectional threshold interactions: NPCs on appointments, routines, or routes whose destination is a locked room you occupy stage outside the adjacent visible hallway ('Waiting at threshold') and emit a knock event across turns—appointments hold through their linger window before resolving missed_locked_out—until you admit them one-time (keeping the door locked) or unlock the passage. Conversely, you can knock on any blocked visible adjacent room via ${KNOCK_SPEC.syntax}, natural prose, proximity @Name:, or the Live Inspector Blocked-Exit Knock button (including inside Mini-Map cluster rows) even while alone in a hallway.`,
    ],
    effectOnPlay: [
      "Travel time derived from a link prevents instant cross-city teleports from passing 0 minutes—long transit visibly advances the clock and decays CARE states.",
      "Even when GM Mode shows secret ghost links visually on your map, AI characters still cannot use or mention unrevealed passages.",
      "Fast Move lets you backtrack quickly through cleared corridors across consecutive turns (coalesced into one compact summary banner in chat) without breaking timeline continuity or missing off-screen arrivals and appointments.",
    ],
    underTheHood: {
      summary:
        "Traversal duration floor formula: `distance_meters / (WALKING_METERS_PER_MINUTE * speed_modifier)` minutes (minimum 1m when nonzero). Authoring consistency uses a 2D compass-vector solver (Schur-complement weighted reconciliation) purely at edit time.",
      items: [
        {
          label: "Base Walking Speed",
          value: `${WALKING_METERS_PER_MINUTE} m/min (4.2 km/h)`,
        },
        ...SPEED_PRESET_HOOD_ITEMS,
      ],
    },
    relatedTopicIds: [
      "spatial-hierarchy-portals",
      "spatial-physical-stance",
      "directing-narrator-clock",
      "gm-mode",
    ],
  },
  {
    id: "spatial-physical-stance",
    subcategoryId: "spatial",
    title: "Physical Stance & Motion Continuity",
    shortTitle: "Physical Stance",
    keywords: [
      "stance",
      "posture",
      "position",
      "motion",
      "continuity",
      "prone",
      "stomach",
      "kneeling",
      "crouching",
      "sitting",
      "restrained",
      "incapacitated",
      "physical context",
    ],
    inOneLine:
      "Tracks each present NPC's and the Player's bodily stance and micro-position across turns so characters do not teleport out of cover, kneel abruptly after lying prone, or shrug off restraints.",
    scales: [
      {
        label: "Canonical Stances",
        rangeOrTag: `${PHYSICAL_STANCE_OPTIONS.length} Stances`,
        meaning: PHYSICAL_STANCE_OPTIONS.map((opt) => opt.label).join(" · "),
        accent: "cyan",
      },
      {
        label: "Position Context",
        rangeOrTag: `<= ${MAX_PHYSICAL_CONTEXT_LENGTH} chars`,
        meaning:
          "Concise anchor capturing body orientation (on stomach/back/side), room cover, hands/props, or physical contact.",
        accent: "emerald",
      },
      {
        label: "Smart Staleness Reset",
        rangeOrTag: `Travel / >=${STALE_TIME_SKIP_MINUTES}m`,
        meaning:
          "Relocating rooms or skipping 30+ minutes clears untouched pose context (moving -> Standing, time skip -> Unspecified) while keeping Restrained/Incapacitated intact.",
        accent: "amber",
      },
      {
        label: "Manual Overrides",
        rangeOrTag: "Always Available",
        meaning:
          "Edit live in the right-pane Here persona card, Codex → Current, or Codex → Player Persona without needing GM Mode.",
        accent: "violet",
      },
    ],
    howItChanges: [
      "Phase 5 World Clerk (for You) and Character State Agents (for present NPCs) carry forward prior physical state verbatim unless turn prose depicts an explicit bodily or micro-spatial change.",
      "Returning off-screen NPCs measure staleness using their full accumulated campaign idle minutes (`char_idle_elapsed`), so transient poses like Lying Down or Grappling reset naturally after prolonged absence.",
      "Zone 4 injects non-unspecified positions as Starting Physical State—explicitly framed as a starting point, never a static lock—paired with a blocking continuity cue.",
      "Zone 1 renders static character card Posture separately as Habitual Bearing so lasting mannerisms never collide with transient turn poses.",
    ],
    effectOnPlay: [
      "Both Phase 3 Cognition and Phase 4 Prose account for starting physical constraints (such as scrambling up from Lying Down before rushing an exit, or fighting while Restrained).",
      "Turn Clerk inspection modals display exact before -> after stance diffs and note whenever travel or a time skip triggered an automatic staleness reset.",
    ],
    underTheHood: {
      summary:
        "Zero extra LLM calls: physical fields piggyback on WorldPostTurnDelta and CharacterAgentDelta, silently omitted from prompts whenever Unspecified + empty.",
      items: PHYSICAL_STANCE_OPTIONS.map((opt) => ({
        label: opt.label,
        value: opt.value,
        detail: opt.shortHint,
      })),
    },
    relatedTopicIds: [
      "spatial-links-travel",
      "gm-overrides-locks",
      "directing-narrator-clock",
    ],
  },

  // =========================================================================
  // 5. Memory, Lore & Context
  // =========================================================================
  {
    id: "memory-3-tier",
    subcategoryId: "memory",
    title: "How the AI Remembers (3-Tier Memory)",
    shortTitle: "3-Tier Memory",
    keywords: [
      "memory",
      "working memory",
      "episodic",
      "summary",
      "synopsis",
      "lod",
      "shard",
      "rag",
      "rrf",
      "mmr",
      "compaction",
    ],
    inOneLine:
      "CyberCantina layers verbatim Working Memory, sealed Episodic Summaries with Level-of-Detail compression, and Hybrid RRF/MMR long-term vector recall.",
    scales: [
      {
        label: "Tier 1 · Working Memory",
        rangeOrTag: "Zone 3 · 12 turns",
        meaning:
          "Recent verbatim turns filtered strictly to rooms where that NPC was present (with private whispers to others removed).",
        accent: "emerald",
      },
      {
        label: "Tier 2 · Episodic Summaries",
        rangeOrTag: "Zone 2 · LOD Cascade",
        meaning:
          "Older 6-turn slices sealed into narrative Episode chunks; newest/pivotal stay full summaries while ancient ones fold to 1-line synopses.",
        accent: "violet",
      },
      {
        label: "Tier 3 · Long-Term Shards & Vectors",
        rangeOrTag: "Zone 4 · Hybrid Search",
        meaning:
          "Character Memory Shards, Lore, Episode chunks, and compacted Verbatim Turns (turn_verbatim) embedded with local ONNX (BAAI/bge-small-en-v1.5 default), ranked via multi-query max-cosine MMR + BM25/IDF RRF, deduplicated by turn/span, and dynamically elevated on recall.",
        accent: "amber",
      },
    ],
    howItChanges: [
      "Once active history exceeds working_memory_turns (default 12), Phase 5 Clerk compresses the oldest 6-turn slice (starting from Turn 0) into an EpisodicChunkRecord.",
      "Every committed non-arrival turn is also indexed as a branch-scoped turn_verbatim vector row (with private whisper-only turns and mixed-room remote comms recaps under turn_remote_ strictly isolated to their recipients) and excluded from active Zone 3 working windows.",
      "High-salience episodes (salience ≥ 8 from critical d20 rolls, shattered composure, room transitions, or secret reveals) resist LOD synopsis compression longer, and tight Zone 2 token budgets drop lowest-salience old chunks first while protecting high-salience and the newest 2 chunks.",
      "Phase 5 Clerk also extracts transformative personal memories across 6 categories—including 'commitment' shards for concrete deals, contracts, and deadlines—and tracks multi-scene Arc Objectives between core_drive and active_want (guarding refinements for continuity, gating early abandons on disruption/failure, and waking scene characters on parallel Major Events).",
      "After 40 turns, aged clerk_ephemeral shards batch-compact (≥ 3 aged shards or +20 turn buffer) into permanent compacted shards capped at 20 active consolidated entries per character, while Vector Search breaks character_shard ties using stored emotional_weight (up to +0.06 boost).",
    ],
    effectOnPlay: [
      "Even hundreds of turns later, recalling a compacted turn_verbatim entry, event hit, or episode chunk dynamically elevates the matching exchange (up to 300 user / 800 prose chars on >=32k contexts, strictly filtered by room presence and full-roster whispers) into Zone 4—and GM Talk surfaces deduplicated Turn Recaps.",
      "Zone 4 and Phase 3 Cognition both merge shared scene hits with personal character_shard quota protection sorted by hybrid relevance score so high-impact personal shards claim Rank 0 budget, while Vector Search reserves at least 1 non-episodic slot when lore/shard matches exist.",
      "Open Context Health → Episodic Memory (or use the 1-click AI episodic memory link inside Story → Chapters) to inspect sealed Zone 2 chunks, salience scores, witness rosters, and keywords—scoped automatically when inspecting historical turns.",
    ],
    underTheHood: {
      summary:
        "Default memory pipeline parameters (tunable in User Profile / Server Settings).",
      items: [
        { label: "Working Memory Default / Floor", value: "12 turns (min 4 protected)" },
        { label: "Episodic Chunk Size / Full LOD Cap", value: "6 turns (from Turn 0) / 6 full chunks" },
        { label: "High-Salience LOD Bonus", value: "salience ≥ 8 → +2 longevity & protected eviction" },
        { label: "Ephemeral & Permanent Compaction", value: "≥ 3 aged shards @ 40 turns (+20t max) · cap 20 active compacted" },
        { label: "Verbatim Turn Recall", value: "turn_verbatim rows · Zone 3 excluded, whisper-scoped, deduplicated with chunks" },
        { label: "Default Vector Engine", value: "Local ONNX FastEmbed (BAAI/bge-small-en-v1.5, 384-dim) · RRF + emotional_weight salience" },
      ],
    },
    relatedTopicIds: [
      "memory-context-health",
      "memory-lore-flags",
      "timelines-branching",
    ],
  },
  {
    id: "memory-context-health",
    subcategoryId: "memory",
    title: "Context Health & 4-Zone Economy",
    shortTitle: "Context Health & Zones",
    keywords: [
      "context health",
      "4-zone",
      "kv cache",
      "tokens",
      "phase 1",
      "phase 3",
      "phase 4",
      "phase 5",
      "num_ctx",
      "truncation",
    ],
    inOneLine:
      "Every Actor turn partitions prompts into 4 cache-friendly Zones, and the Context Health pill monitors token headroom across all 4 LLM phases.",
    scales: [
      {
        label: "Zone 1 · Static Prefix",
        rangeOrTag: "Cached Forever",
        meaning:
          "World genre/rules, character identity, drives, voice anchors, and public persona summary—byte-identical across turns.",
        accent: "cyan",
      },
      {
        label: "Zone 2 · Episodic Summaries",
        rangeOrTag: "Shared Semi-Static",
        meaning:
          "Sealed Episode summaries shared across characters; capped at 45% of remaining history budget during tight context windows.",
        accent: "violet",
      },
      {
        label: "Zone 3 · Working Memory",
        rangeOrTag: "Recent Verbatim",
        meaning:
          "Last N turns; protects at least 4 turns before Zone 2 LOD chunks are cascaded or dropped.",
        accent: "emerald",
      },
      {
        label: "Zone 4 · Ephemeral Frame",
        rangeOrTag: "Tail Volatility",
        meaning:
          "World Clock, exits, scene flags, budget-packed RAG recalls, CARE state, d20 results, cognition directives, and your message.",
        accent: "amber",
      },
      ...PHASE_CONTEXT_SCALES,
    ],
    howItChanges: [
      "Click the 4-bar Context Health pill in the top stage header (Green / Amber / Red) after any turn—or via a turn's Prose Model Pill (including its View Routing shortcut when routing data is present)—to inspect Telemetry (including prompt-cache read/write tokens and `(N thinking)` completion token annotations when thinking tokens are reported or estimated), Scene & Recall (flags and recalled items), Episodic Memory (sealed Zone 2 rolling summaries with salience, witnesses, and keywords), the searchable Lore Index, and the Routing tab (active route/source, classifier mode/model/latency, sticky preemption notices, and per-rule confidence scores).",
      "When endpoints near their context ceiling—resolved from Ollama num_ctx or OpenRouter / OpenAI-compat / NanoGPT / AI Horde model metadata (catalog, live probe, or persisted cache)—overflow protection cascades oldest Zone 2 summaries down to synopses before trimming recent turns.",
      "For Claude models on OpenRouter or opted-in OpenAI-compatible gateways, you can optionally enable Prompt Cache (Off / 5m / 1h, Off by default) in Provider Editor or the Guided Model Setup Wizard to place explicit cache_control breakpoints at Zone 1, Zone 2, and the Zone 3 tail (never ephemeral Zone 4).",
      "Configure per-role Reasoning Effort (`Auto` / `Off` / `Minimal` / `Low` / `Medium` / `High`, defaulting to `Auto`) under Model Settings → Advanced Parameters (and `GM Reasoning` under Profile Preferences): `Auto` suppresses reasoning on fast/prose phases while keeping provider-default thinking active for Phase 3 Cognition, Clerk, and Wizards (and defaults Ollama to `Off`).",
      "Co-present world-bundled locals run through a zero-prompt-overhead pre-cognition wake-up gate: unless addressed (`@Name`, name token, or Address Alias), continuing a direct 1-turn reply, or selected by Phase 1 when needed, dormant locals stay out of full Zone 1 / Phase 3 cognition (appearing only as compact background presence stubs in Zone 4) and use a deterministic Phase 5 fast-path for CARE decay and off-screen routines.",
    ],
    effectOnPlay: [
      "Keeping volatile data in Zone 4 preserves local KV-cache prefixes so turns respond much faster on Ollama, llama.cpp, and vLLM.",
      "If Context Health turns Amber or Red, you can raise context_size, lower working_memory_turns, or compact lore without losing earlier summaries.",
    ],
    underTheHood: {
      summary:
        "Two-form RAG packing (`recall_budget_prose_tokens` auto-scaled 450 → 900 → 1200 across <32k / 32k–63k / ≥64k contexts unless user-overridden; `recall_budget_cognition_tokens = 450`) gives Zone 4 full Rank 0 detail (capped ≤ 55% of budget when multiple hits exist) while Phase 3 Cognition packs short-first alongside a witnessed Zone 2 synopsis strip (~350 tok) and recent tail (~300 tok).",
      items: [
        { label: "Zone 2 Budget Share Cap", value: "45% of history budget" },
        { label: "Zone 3 Protected Floor", value: "4 turns (min_working_memory_turns)" },
        { label: "Auto Recall Prose Budget", value: "450 tok (<32k / unknown) · 900 tok (32k–63k) · 1200 tok (≥64k)" },
        { label: "Rank-0 Recall Share Cap", value: "≤ 55% of Zone 4 prose budget (120 tok floor)" },
      ],
    },
    relatedTopicIds: [
      "memory-3-tier",
      "memory-lore-flags",
    ],
  },
  {
    id: "memory-lore-flags",
    subcategoryId: "memory",
    title: "Lore Recall, Secrets & Scene Flags",
    shortTitle: "Lore, Secrets & Flags",
    keywords: [
      "lore",
      "secret",
      "scene flags",
      "internals",
      "recalled",
      "artifact",
      "fifo",
      "rag",
      "props",
      "hidden props",
      "/search",
      "auto-spawn",
    ],
    inOneLine:
      "Global, Location, Level 1 Container, Artifact lore, and hidden Location Props stay spoiler-gated until discovered, while Scene Flags track temporary room state via FIFO inside Context Health → Scene & Recall.",
    scales: [
      {
        label: "World / Artifact Lore",
        rangeOrTag: "Hybrid Recalled",
        meaning:
          "Recalled automatically into Zone 4 via keywords/embeddings; equipped Artifacts link directly to World Codex entries.",
        accent: "violet",
      },
      {
        label: "Location & L1 Container Lore",
        rangeOrTag: "Room-Scoped",
        meaning:
          "Active room lore injects deterministically; secret entries stay hidden from UI/Phase 1 until revealed in public prose.",
        accent: "cyan",
      },
      {
        label: "Location Props & /search",
        rangeOrTag: `DC ${DEFAULT_GATE_DC} · ${SEARCH_COOLDOWN_TURNS}-turn cooldown`,
        meaning:
          "Tracked Level 0 portable items (excluded from Codex/RAG). Visible props hint on /look; hidden props unlock on Clean/Critical Success via /search or discovery rolls. Optional Critical auto-spawn creates 1 bounded utility prop in an empty room.",
        accent: "amber",
      },
      {
        label: "Scene Flags",
        rangeOrTag: "FIFO · Max 10",
        meaning:
          'Short-lived tactical state markers (e.g., "alarm tripped", "vault door ajar") updated each turn by Phase 5 Clerk.',
        accent: "emerald",
      },
    ],
    howItChanges: [
      "Phase 5 Clerk detects when the substance of a secret location/container lore entry is spoken or uncovered in public prose and reveals it on that branch.",
      "When a Player or co-present NPC explicitly picks up a visible room prop, the Step-2 Inventory Clerk claims it into their inventory (or directly equipped) and removes it from the room on that branch.",
      "Single-owner Inventory Clerk automation tracks player and NPC equip, unequip, consume, drop (spawning a room prop), acquire_new (with near-duplicate checks), and uncontested item transfers while enforcing \"permanent\" custody locks and preserving concurrent UI inventory edits.",
      "Scene Flags append on turn resolution and automatically evict oldest flags once the active cap (default 10) is reached.",
    ],
    effectOnPlay: [
      "Open Context Health → Scene & Recall to inspect active Scene Flags and exact Recalled item scores, or switch to Context Health → Lore Index to browse visible shards and lore.",
      "Rewinding or branching prior to a secret reveal re-hides that secret cleanly on the earlier branch.",
    ],
    relatedTopicIds: [
      "memory-3-tier",
      "memory-context-health",
      "gm-mode",
    ],
  },

  // =========================================================================
  // 6. Timelines & Chronicles
  // =========================================================================
  {
    id: "timelines-branching",
    subcategoryId: "timelines",
    title: "Branching, Swiping & Editing",
    shortTitle: "Branching & Swiping",
    keywords: [
      "branch",
      "timeline",
      "swipe",
      "edit",
      "delete",
      "rewind",
      "checkout",
      "multiverse",
    ],
    inOneLine:
      "Campaign history is an acyclic turn tree—letting you Branch from any earlier turn, Swipe responses, or Edit prompts while keeping every state snapshot branch-isolated.",
    scales: [
      {
        label: "Branch",
        rangeOrTag: "Any Earlier Turn",
        meaning:
          "Rewinds the active view to that turn (including Turn #0) without deleting your existing continuation—your next message forks a new timeline.",
        accent: "cyan",
      },
      {
        label: "Swipe / Edit",
        rangeOrTag: "Sibling Variants",
        meaning:
          "Swipe regenerates an alternate reply from the same parent state; Edit revises your latest prompt into a sibling turn. Compare and switch siblings via the compact ‹ v#/N › stepper and preview popover (showing Active, Edited prompt tags, bookmarks, descendant counts, and 1-line previews).",
        accent: "violet",
      },
      {
        label: "Delete",
        rangeOrTag: "Chat Rewind vs. Graph Subtree",
        meaning:
          "Chat's inline two-tap Delete removes only a true leaf turn (and unfollowed unbookmarked sibling swipes). In Story → Timelines, clicking Delete… (or pressing Delete/Backspace) on any non-root turn node opens a blast-radius confirmation modal highlighting affected nodes in rose, warning on bookmarked turns, offering an option to prune an entire alternate branch back to its fork, and blocking closed Campaign Chapters on any timeline.",
        accent: "amber",
      },
    ],
    howItChanges: [
      "Checking out another branch tip inside Story → Timelines switches atomically to that branch's lineage.",
    ],
    effectOnPlay: [
      "World Clock, character positions, improvised rooms, secret reveals, parties, inventories, CARE states, episodic summaries, and RAG vectors all switch atomically—zero cross-branch contamination.",
    ],
    relatedTopicIds: [
      "timelines-graph-bookmarks",
      "timelines-major-events",
      "care-overview",
    ],
  },
  {
    id: "timelines-graph-bookmarks",
    subcategoryId: "timelines",
    title: "Branch Graph & Bookmarks",
    shortTitle: "Branch Graph & Bookmarks",
    keywords: [
      "branch graph",
      "bookmark",
      "note",
      "episode",
      "summary",
      "magic wand",
      "unfollowed swipes",
    ],
    inOneLine:
      "Story → Timelines renders your campaign multiverse as a collapsible pan/zoom tree, paired with Bookmarks for out-of-character notes that never leak to the AI.",
    scales: [
      {
        label: "Summarized Episodes",
        rangeOrTag: "+N turns pill",
        meaning:
          "Summarized turn spans fold into stacked episode nodes while keeping Turn #0, recent turns, and your active branch tip expanded.",
        accent: "violet",
      },
      {
        label: "Episode in Progress",
        rangeOrTag: "Spoiler-Safe",
        meaning:
          "Shows when another timeline summarized turns your current branch hasn't sealed yet, with ‹ › controls to preview alternates.",
        accent: "cyan",
      },
      {
        label: "Bookmark Notes",
        rangeOrTag: "100% OOC · Private",
        meaning:
          "Stored on the turn (and retained even if un-bookmarked temporarily); strictly excluded from LLM prompts and vector memory.",
        accent: "amber",
      },
    ],
    howItChanges: [
      "Pan by dragging the canvas with a mouse or single finger, zoom smoothly with the mouse wheel or two-finger pinch gesture on touchscreens, and tap Fit All / Active Leaf to refocus.",
      "Click the Bookmark icon on any narrative turn after Turn #0; click the Magic Wand inside the note editor to ask your Clerk for an objective 1-sentence summary.",
      "Unfollowed same-prompt swipes stay tucked behind +N swipes pills unless bookmarked or toggled via Show swipes.",
    ],
    effectOnPlay: [
      "Click any bookmark in Story → Bookmarks to scroll straight to it on the active branch or locate it on an alternate branch inside the Branch Graph.",
      "Select any non-root turn, waypoint, or expanded swipe node in the Branch Graph and click Delete… (or press Delete/Backspace) to preview and delete its subtree—or prune an entire alternate branch back to its fork—while collapsed Episode cards must be expanded first so you see the exact cut turn.",
      "Personal bookmark notes help you track theories and pacing without polluting context tokens.",
    ],
    relatedTopicIds: [
      "timelines-branching",
      "timelines-major-events",
      "memory-3-tier",
    ],
  },
  {
    id: "timelines-major-events",
    subcategoryId: "timelines",
    title: "Major Events & Copy-on-Write",
    shortTitle: "Major Events & CoW",
    keywords: [
      "major events",
      "copy-on-write",
      "cow",
      "history",
      "chronicle",
      "location change",
      "campaign lore",
      "event_timestamp",
      "prior world history",
      "save world",
    ],
    inOneLine:
      "Permanent world-shaking milestones and physical location transformations are saved as branch-safe Copy-on-Write history Codex entries with a dedicated timestamp and recalled automatically by characters.",
    scales: [
      {
        label: "World Scope",
        rangeOrTag: "History Codex Entry",
        meaning:
          "Permanent world-level shifts (e.g., ruler fallen, faction dissolved) stored as branch-scoped World Codex history lore with a clean title and event_timestamp.",
        accent: "amber",
      },
      {
        label: "Location Scope",
        rangeOrTag: "Room Override + Lore",
        meaning:
          "Permanent physical or regime changes revise the room's branch-scoped description/tags and record a Major Event history entry under that location.",
        accent: "emerald",
      },
    ],
    howItChanges: [
      "Phase 5 Clerk records Major Events automatically as World or Location history LoreNodes with a clean evocative headline and dedicated event_timestamp (formatted as [date] only when injected for recall).",
      "Story → Major Events separates inherited World/Location Major Events (Prior World History, sorted chronologically) from active-campaign milestones (This Campaign, Turn #N).",
      "With GM Mode enabled, active-campaign events can be edited inline (including date) or reverted, while Codex History controls on World/Locations let authors and GMs mark entries as Major Events and jump back via Open in Codex / Return to Story · Major Events.",
    ],
    effectOnPlay: [
      "Characters can recall both World and Location Major Events from semantic vector memory and World Lore triggers.",
      "Reused base Worlds stay pristine across campaigns—all Codex edits, location lore overrides, and Major Events apply strictly to the campaign branch.",
      "Save World from Campaign preserves Major Event flags and enforces a starting-clock cutoff (excluding dated history after the target starting clock unless you explicitly enable the time-travel override).",
    ],
    relatedTopicIds: [
      "timelines-branching",
      "gm-mode",
      "memory-lore-flags",
    ],
  },
  {
    id: "timelines-chapters",
    subcategoryId: "timelines",
    title: "Campaign Chapters & Novelization",
    shortTitle: "Campaign Chapters",
    keywords: [
      "chapters",
      "novel",
      "prose",
      "collapse",
      "fold",
      "split",
      "merge",
      "export story",
      "markdown",
      "editor",
      "word count",
    ],
    inOneLine:
      "Close contiguous active-branch turns into collapsible novel chapters with Prose LLM novelization, a literary Markdown reader & Split/Preview editor, and Story Markdown export—without altering AI memory.",
    scales: [
      {
        label: "Contiguous Folding",
        rangeOrTag: "From Turn #0",
        meaning:
          "Chapter 1 starts at Turn #0 with no gaps or overlaps. Closed chapters collapse by default when opening a campaign.",
        accent: "cyan",
      },
      {
        label: "Branch & Turn Safety",
        rangeOrTag: "Dynamic Numbering",
        meaning:
          "Chapters belong only to the active branch; deleting a chapter-closing turn is blocked until the chapter is reopened or adjusted.",
        accent: "amber",
      },
    ],
    howItChanges: [
      "Completely isolated from episodic summaries, RAG vectors, and Phase 2–4 turn prompts—editing or regenerating novel prose never mutates AI memory.",
      "Dedicated chapter token limits (chapter_max_tokens, chapter_context_size, chapter_temperature) and an optional Chapter Novelization Model override (configured under Preferences → Behavior or Admin Advanced Settings) keep normal roleplay limits intact, with automatic multi-chunk drafting for long chapters.",
      "Situational content routing rules always take precedence over the Chapter Novelization Model when Auto routing matches; if no situational rule matches (or routing is off), chapter generation falls back to your Chapter Novelization Model (or Primary Actor if unset), or you can force Auto / Chapter Default / Primary / a specific Rule per chapter.",
      "Campaign Neuromancer can read active-branch chapter titles, summaries, and turn spans (even on non-tool models via the compact <chapters> TOC and @chapter mentions), inspect full paginated prose (`get_campaign_chapter`) and verbatim source turns (`get_campaign_turns`) with GM Agentic Tools on, and stage diff-reviewed title, summary, or targeted prose-hunk edits (`propose_chapter_update`) without altering turn boundaries or splitting/merging/reopening chapters.",
    ],
    effectOnPlay: [
      "Click the Close Chapter icon on any unchaptered turn card or open Story (which opens directly to Chapters) to create, read (with book-styled Markdown, scene breaks, and word count/reading time), edit (Write / Preview / Split Markdown editor with Ctrl/Cmd+B/I/S shortcuts and unsaved-changes protection), split, merge, or export your campaign story (.md). Use Ask Neuromancer on any chapter card or Story reader to jump straight into GM Talk with that chapter pinned.",
    ],
    relatedTopicIds: [
      "timelines-branching",
      "timelines-graph-bookmarks",
      "memory-3-tier",
    ],
  },

  // =========================================================================
  // 7. GM Tools & Overrides
  // =========================================================================
  {
    id: "gm-neuromancer",
    subcategoryId: "gm",
    title: "GM Talk (Neuromancer)",
    shortTitle: "GM Talk (Neuromancer)",
    keywords: [
      "neuromancer",
      "gm talk",
      "workspace neuromancer",
      "alt+shift+n",
      "ooc",
      "/gm",
      "@mechanics",
      "@worlds",
      "@settings",
      "game rules",
      "draft codex",
      "agentic tools",
      "clerk",
      "spoiler",
      "movement plan",
      "routine",
      "get_movement_plans",
      "propose_movement_plan",
      "get_spatial_access",
      "propose_spatial_access_change",
      "branch lock",
      "get_campaign_chapter",
      "propose_chapter_update",
      "@chapter",
      "chapter model",
      "propose_asset_changes",
      "propose_world_cast_create",
      "propose_note_change",
      "propose_config_changes",
      "propose_campaign_npc",
      "search_campaign_turns",
      "checklist proposal",
      "copy-on-write",
      "world cast",
      "world-bundled",
      "address_aliases",
    ],
    inOneLine:
      "Neuromancer is your out-of-character GM assistant inside campaigns (recaps, Codex & schedules via /gm) and your global Workspace companion on the Home screen and workspace/settings modals (Alt+Shift+N).",
    scales: [
      {
        label: GM_SPEC.syntax,
        rangeOrTag: formatAliases(GM_SPEC.aliases),
        meaning:
          "Opens Campaign GM Talk above the composer without spending a turn.",
        accent: "violet",
      },
      {
        label: "Workspace Mode",
        rangeOrTag: "Alt+Shift+N · Home & Modals",
        meaning:
          "Opens the docked right-hand Workspace Neuromancer drawer from Home or World/Character/Persona/Notes/Profile/Admin modals when your effective GM model is configured and healthy.",
        accent: "cyan",
      },
      {
        label: "Spoiler & RBAC Boundary",
        rangeOrTag: "Tracks GM Mode & Role",
        meaning:
          "In campaigns, Spoiler-Safe hides unrevealed secrets, secret routine stops, and un-met off-site world-bundled locals (plus NPC-only parties composed solely of them) until met, co-located, or promoted; GM Mode unlocks full behind-the-scenes visibility across all enrolled world-bundled locals (including `World Cast` metadata and `address_aliases`). In Workspace mode, Neuromancer strictly respects your user role and never exposes admin-only settings, credentials, URLs, or another user's assets.",
        accent: "emerald",
      },
      {
        label: "GM Agentic Tools (Opt-In)",
        rangeOrTag: "Primary or Clerk Role",
        meaning:
          "Read-only lookups across Codex, keyword/phrase turn search (`search_campaign_turns`), chapters (`get_campaign_chapter`), cast, visited rooms, spatial locks/keys (`get_spatial_access`), and NPC movement schedules (`get_movement_plans`)—plus confirmation-gated `propose_world_lore_entry`, `propose_movement_plan`, `propose_spatial_access_change`, `propose_chapter_update`, and `propose_campaign_npc` cards inside campaigns, and role-scoped Workspace read/explain & batched change-proposal tools (`propose_asset_changes`, `propose_world_cast_create`, `propose_note_change`, `propose_config_changes`) across Worlds, Characters, Personas, Notes, permitted Settings, and Game Mechanics outside campaigns (with a Read-Only Advisory fallback when disabled or unsupported).",
        accent: "cyan",
      },
    ],
    howItChanges: [
      "Inside a campaign, type @ inside GM Mode to browse or live-search Characters, Lore, Locations, Containers, Turns, Chapters (@chapters:), and Game Mechanics (@mechanics:).",
      "With GM Agentic Tools enabled, Neuromancer can paginate chapter prose (`get_campaign_chapter`), inspect 1–2 source turns verbatim (`get_campaign_turns`), and stage targeted hunk diffs (`propose_chapter_update`) for title, summary, or prose on a Batched Checklist Diff Card—without altering chapter boundaries or reopening/splitting/merging chapters; non-tool models still receive read-only chapter titles, summaries, and turn spans. When a distinct Chapter Novelization Model is configured, your first `@chapter` prompt offers a session-only switch (with a 1-click Switch Back pill in the header and automatic read-only fallback if the chapter model lacks tool support).",
      "Reference @mechanics (or pin an article with @mechanics:) whenever you want Neuromancer to inspect CyberCantina rules—leaving normal campaign turns uncluttered; inside campaigns, mechanic context carries over for 1 follow-up turn if a mechanic source was cited.",
      "Ask Neuromancer to inspect active routes, routines, appointments, and paused in-party schedules (get_movement_plans) or stage a new Route with per-stop linger (and optional one-shot 'Depart next turn' flag), a weekday-aware Routine, dated Appointments, or targeted clearing (clear / clear_route / clear_routine / clear_appointments via propose_movement_plan); every proposal stays pending on an editable card until you click Confirm & Apply (with GM-Mode enforcement when secret venues are redacted).",
      "Ask Neuromancer to audit doors, keys, and standing clearances (`get_spatial_access`) or stage world unlock/relock, actor clearance, or item key-binding changes (`propose_spatial_access_change`) on a per-change checklist card with include and Both Ways / One-Way toggles; confirming requires GM Mode (`Unlock Lore`) and rejects hidden secret links until revealed.",
      "Ask Neuromancer inside a campaign to stage a new supporting NPC (`propose_campaign_npc`, up to 3/turn, grounded via `search_campaign_turns` mention windows and placed at a non-secret reachable room in Player Mode or any room in GM Mode). You can edit Quick-Edit identity fields, voice anchors, memory shards, placement, and same-room entry mode (including suppressing the 'just arrived' narration cue) before clicking Create & Add NPC; overlapping names/aliases surface a non-spoiler duplicate warning. Confirmed NPCs stay isolated to that campaign (`origin_campaign_id`) until you promote them onto a library World via the `Include campaign-created cast` toggle in Save World from Campaign.",
      "Click any mechanic chip in Sources used to jump directly to its Game Mechanics Codex article, or click Draft Codex on a story reply to prepare an editable World Codex card.",
      "Outside campaigns (or from Notes, Profile, or Admin during a session), click the Neuromancer compass button or press Alt+Shift+N to open Workspace Neuromancer with separate persistent history, active-modal context pinning, and @worlds:, @characters:, @personas:, @notes:, @settings:, and @mechanics: mentions. Inside a World Sheet's Cast tab, existing World-Bundled Characters also expose an Ask Neuromancer trigger in their Full Sheet and Quick Edit headers (`World Cast · <World>` context pinning and world-badged `@characters` mentions with `address_aliases` search), allowing field edits across all active world rooms as starting locations, while `propose_world_cast_create` stages up to 3 new base World-Bundled cast members per turn via checklist cards (`name`, `tagline`, and `core_persona` locked required) without disrupting open cast editors. On desktop, drag the left border to resize (persisted across sessions; double-click the border to reset or snap wide) and retract the drawer with the header chevron (`Esc` or `Alt+Shift+N`) without losing your draft or active response.",
      "Ask Workspace Neuromancer to propose refinements for saved Worlds (including `get_asset(kind=\"world\", section=\"cast\")` lookups), Library or existing World-Bundled Characters, Personas (`propose_asset_changes`), personal Notes (`propose_note_change`), or permitted Profile and Server Settings (`propose_config_changes`). Every suggestion arrives on an interactive Batched Checklist card showing Before -> After diffs, per-item checkboxes, inline text/number/enum/tag-chip editing, Copy-on-Write campaign safety notices, coupled `{provider_id, model}` & BYOP validation, optimistic concurrency checks (`settings_revision` / `updated_at`), and dirty-modal conflict guards across World/Bundled Cast/Character/Persona/Notes/Profile/Admin modals before Apply Selected writes changes.",
      "Configuration editing strictly enforces your user role (standard users can only edit `profile_preferences` and `user_model_settings`; admins gain `global_models`, `gm_settings`, `memory_config`, `model_routing`, `server_policies`, and `chloromancer_settings`) and permanently blocklists secrets, API keys, provider `base_url`s, `provider_credential_store`, `embedding_profile`, user accounts/roles, and destructive maintenance actions.",
    ],
    effectOnPlay: [
      "Conversations with Neuromancer never advance the World Clock, mutate CARE states, or add story turns.",
      "Confirmed Codex entries and confirmed movement plan proposals write strictly to the active branch.",
    ],
    relatedTopicIds: [
      "gm-mode",
      "spatial-parties",
      "timelines-major-events",
      "memory-lore-flags",
    ],
  },
  {
    id: "gm-mode",
    subcategoryId: "gm",
    title: "Unlock Lore & Secrets (GM Mode)",
    shortTitle: "GM Mode",
    keywords: [
      "gm mode",
      "unlock lore",
      "secrets",
      "auto-layout",
      "ghost",
      "spoiler",
      "edit lore",
      "props",
      "search cooldown",
    ],
    inOneLine:
      "Toggling Unlock Lore & Secrets (GM Mode) in World Settings reveals hidden secrets and props, bypasses /search room cooldowns, and unlocks campaign-scoped authoring tools—while AI characters still obey in-game discovery rules.",
    scales: [
      {
        label: "Codex, Map, Props & Index",
        rangeOrTag: "UI-Only Reveal",
        meaning:
          "Shows undiscovered secret lore entries, hidden Location Props, unrevealed Secret Map Links (dashed violet lines), and Reveal/Hide toggles.",
        accent: "amber",
      },
      {
        label: "Editing, Props & Major Events",
        rangeOrTag: "Branch-Scoped CoW",
        meaning:
          "Unlocks adding/editing/deleting campaign Codex lore, Location/L1 lore, Level 0 Location Props (including instant Transfer to Player/NPC), visited room details, and Major Events.",
        accent: "violet",
      },
      {
        label: "Scoped Auto-Layout & /search",
        rangeOrTag: "GM Mode Only",
        meaning:
          `Exposes Auto-Layout preview on the map toolbar and bypasses the ${SEARCH_COOLDOWN_TURNS}-turn per-room cooldown on /search (also allowing Crit auto-spawn even when manual dice are pinned).`,
        accent: "cyan",
      },
    ],
    howItChanges: [
      "Toggle in Campaign → World → World Settings; takes effect immediately across Codex, Map Inspector, Context Health → Lore Index, Story Major Events, and Neuromancer.",
      "Also reveals un-met World Cast / Locals in the Codex and surfaces world-bundled locals in map/Elsewhere panels for inspection without altering player-side AI knowledge; you can promote any local to your standalone Character Library at any time via Copy to Library.",
    ],
    effectOnPlay: [
      "Critical invariant: enabling GM Mode never leaks unrevealed secrets into AI character prompts—NPCs still only react to what they discovered in play.",
      "All campaign edits apply from the current turn onward on that timeline branch and never modify the reusable base World.",
    ],
    relatedTopicIds: [
      "gm-neuromancer",
      "gm-overrides-locks",
      "spatial-links-travel",
    ],
  },
  {
    id: "gm-overrides-locks",
    subcategoryId: "gm",
    title: "Manual Overrides & Item Locks",
    shortTitle: "Overrides & Item Locks",
    keywords: [
      "override",
      "relocate",
      "move scene",
      "move party",
      "permanent",
      "artifact",
      "inventory",
      "memory shards",
      "branch lock",
      "player access",
      "unlocks_links",
      "directives",
      "bake lock overrides",
    ],
    inOneLine:
      "Manual overrides let you correct room placement, relocate individual NPCs, edit campaign memory shards, and lock pivotal equipment without breaking turn lineage.",
    scales: [
      {
        label: "Scene Location Override",
        rangeOrTag: "Chevron ▾ → Override (Teleport)",
        meaning:
          "Available from the chevron menu on the Mini-Map, cluster rows, and Full Map split movement button; re-anchors the active leaf turn without advancing time or narration (Move Scene Here / Move Party / Alone / Selected, preserving 2+ left-behind companions as an NPC party).",
        accent: "cyan",
      },
      {
        label: "NPC & Party Relocation",
        rangeOrTag: "Current Tab / Party Modal",
        meaning:
          "Use the 1-step Map Location Picker (Move… / Move Party) to relocate one NPC cleanly (auto-leaving any party) or move an entire NPC or Player party together without firing player arrival cards.",
        accent: "emerald",
      },
      {
        label: "Branch Locks & Player Access",
        rangeOrTag: "GM Mode · Map / Persona / Party",
        meaning:
          "Use Branch Lock & Access in the Map Link Inspector to Unlock, Lock, or Reset a passage (one direction or Both Ways) strictly on the active branch, or manage standing Player Access clearances in Codex -> Persona Inventory and Party Management.",
        accent: "emerald",
      },
      {
        label: "Inventory Locks, Keys & NPC Directives",
        rangeOrTag: "permanent · artifact · unlocks_links · directives",
        meaning:
          "permanent guards essential items against accidental deletion or Phase 5 drops; artifact links an item to World Codex lore; Key/Pass unlocks_links bind passages a prop or item lets its holder (and active Player Party) traverse (via grouped dropdown or visual 'Pick on Map'); NPC Handling Directives (up to 300 chars) steer non-player-controlled NPC behavior in Phase 3 Cognition and Zone 4 whenever an NPC holds the item, stay dormant while player/Persona/possessed-POV-held or resting as a Location Prop, stay hidden in Player Mode, and appear as dormant-editable in GM Mode when already populated.",
        accent: "amber",
      },
      {
        label: "Campaign Memory & Objective Edits",
        rangeOrTag: "Codex → Memories / Current",
        meaning:
          "Add, edit, or prune an NPC's Memory Shards, or set/clear their multi-scene Arc Objective in GM Mode without mutating the base Character template.",
        accent: "violet",
      },
    ],
    howItChanges: [
      "Inventory changes, Memory Shard edits, Arc Objective overrides, Branch Lock overrides, Standing Player Access clearances, and Location overrides apply directly on the active leaf turn without mutating the base World template.",
      "When running Save World from Campaign, branch lock differences appear in the preview and an explicit Bake campaign branch lock overrides toggle (unchecked by default) lets you choose whether base world passages retain their original locks or bake the branch overrides.",
    ],
    effectOnPlay: [
      "Gives you clean surgical control whenever an LLM makes a spatial or inventory slip—preserving smooth play across future turns and swipes.",
    ],
    relatedTopicIds: [
      "spatial-parties",
      "spatial-physical-stance",
      "gm-mode",
      "memory-lore-flags",
    ],
  },
] as const;
