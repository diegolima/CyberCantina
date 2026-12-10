"""Configuration management for CyberCantina LLM roles and memory settings."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.providers.endpoint import ResolvedEndpoint
from app.providers.reasoning import (  # noqa: F401
    ReasoningEffort,
    normalize_reasoning_effort,
)
from app.providers.samplers import (  # noqa: F401
    SAMPLER_PRESETS,
    ProseSamplerConfig,
    SamplerPresetId,
    SamplerWireFormat,
    normalize_prose_samplers,
    resolve_sampler_values,
    resolve_wire_samplers,
)

logger = logging.getLogger("cybercantina.config")

DEFAULT_SETTINGS_PATH = Path(__file__).resolve().parent.parent / "cantina_settings.json"
SETTINGS_FILE_PATH = Path(
    os.environ.get("CYBERCANTINA_SETTINGS_PATH", str(DEFAULT_SETTINGS_PATH))
)

AgentDispatchMode = Literal["sequential", "parallel"]
ProviderCredentialStoreMode = Literal["server_only", "prefer_server", "prefer_browser", "browser_only"]
RoutingScope = Literal["actor_only", "actor_and_clerk"]
NarrativeModeTrigger = Literal["describe", "advance", "complication", "custom"]

DEFAULT_ACTOR_CONTEXT_SIZE = 12288
DEFAULT_CLERK_CONTEXT_SIZE = 8192
MAX_ROUTING_RULES: Final[int] = 16


class ModelProfile(BaseModel):
    """Model role profile for Actor or Clerk: which provider + model, and sampling parameters.

    Connection details live on the referenced provider (``provider_id``). ``base_url`` and
    ``api_key`` are LEGACY fields kept only so that unmigrated installs and offline tests keep
    working; whenever ``provider_id`` is set the provider always wins and these are ignored.
    ``api_key`` is never serialized.
    """

    provider_id: str | None = Field(
        default=None,
        description="ID of the provider (see /api/providers) that serves this role.",
    )
    base_url: str = Field(
        default="http://localhost:11434/v1",
        description="LEGACY: ignored when provider_id is set.",
    )
    api_key: str = Field(
        default="ollama",
        exclude=True,
        repr=False,
        description="LEGACY and never persisted: tokens now live (encrypted) on the provider.",
    )
    resolved: ResolvedEndpoint | None = Field(
        default=None,
        exclude=True,
        repr=False,
        description="Runtime-only endpoint resolved from provider_id for the current request.",
    )
    model: str = Field(
        default="llama3.1:8b",
        description="Model identifier in Ollama (e.g. 'llama3.2:latest', 'qwen2.5:7b', 'mistral:latest').",
    )
    temperature: float = Field(default=0.75, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=64, le=8192)
    timeout_seconds: float = Field(default=120.0, ge=5.0, le=600.0)
    run_on_cpu: bool = Field(
        default=False,
        description="Run on CPU by offloading 0 layers to GPU (injects num_gpu=0 for Ollama).",
    )
    keep_alive_minutes: int = Field(
        default=30,
        ge=-1,
        le=1440,
        description="Ollama keep_alive duration in minutes (-1 for indefinite, 0 to unload immediately, default 30).",
    )
    context_size: int | None = Field(
        default=None,
        ge=4096,
        le=262144,
        description="Ollama context window (num_ctx) in tokens; None uses the role default (12288 Actor, 8192 Clerk).",
    )
    samplers: ProseSamplerConfig | None = Field(
        default=None,
        description="Optional prose-only decoding & anti-repetition sampler configuration (ignored for Clerk/Classifier).",
    )
    reasoning_effort: ReasoningEffort = Field(
        default="auto",
        description="Reasoning/thinking effort policy ('auto', 'off', 'minimal', 'low', 'medium', 'high').",
    )

    @field_validator("samplers", mode="after")
    @classmethod
    def _normalize_samplers(cls, value: ProseSamplerConfig | None) -> ProseSamplerConfig | None:
        return normalize_prose_samplers(value)

    @field_validator("reasoning_effort", mode="before")
    @classmethod
    def _normalize_reasoning_effort(cls, value: object) -> ReasoningEffort:
        return normalize_reasoning_effort(value)


class EmbeddingProfile(BaseModel):
    """Configuration for semantic vector embeddings."""

    provider_id: str | None = Field(
        default=None,
        description="System-scope provider serving embeddings (mode 'openai_compat').",
    )
    mode: Literal["local_hash", "openai_compat", "fastembed"] = Field(
        default="local_hash",
        description=(
            "'local_hash' uses zero-dependency deterministic n-gram feature hashing; "
            "'openai_compat' calls Ollama /api/embed or /v1/embeddings; 'fastembed' uses local ONNX embeddings."
        ),
    )
    base_url: str = Field(default="http://localhost:11434/v1", description="LEGACY: ignored when provider_id is set.")
    api_key: str = Field(default="ollama", exclude=True, repr=False)
    model: str = Field(default="nomic-embed-text")
    dimensions: int = Field(default=384, ge=64, le=4096)


class ModelRoutingRule(BaseModel):
    """Single ordered situational model routing rule."""

    id: str = Field(
        default_factory=lambda: f"rule_{uuid.uuid4().hex[:8]}",
        min_length=1,
        max_length=64,
        description="Stable rule identifier.",
    )
    name: str = Field(..., min_length=1, max_length=60, description="Display label for this routing rule.")
    enabled: bool = Field(default=True, description="Whether this rule participates in routing.")
    condition: str = Field(
        default="",
        max_length=600,
        description="Natural-language condition evaluated by the classifier.",
    )
    confidence_threshold: float = Field(
        default=0.7,
        ge=0.1,
        le=1.0,
        description="Minimum classifier confidence required to trigger this rule.",
    )
    fast_trigger_keywords: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Optional literal phrases matched case-insensitively on word boundaries before LLM classification.",
    )
    fast_trigger_narrative_modes: list[NarrativeModeTrigger] = Field(
        default_factory=list,
        description="Optional narrator modes that deterministically trigger this rule.",
    )
    actor_profile: ModelProfile = Field(
        default_factory=ModelProfile,
        description="Target Actor (Prose) model profile used when this rule matches.",
    )
    scope: RoutingScope = Field(
        default="actor_only",
        description="Whether only Phase 4 Actor ('actor_only') or Actor + Clerk ('actor_and_clerk') switches.",
    )
    clerk_profile: ModelProfile | None = Field(
        default=None,
        description="Optional Clerk profile when scope='actor_and_clerk' (None mirrors actor_profile with Clerk sampling).",
    )
    cooldown_turns: int = Field(
        default=3,
        ge=0,
        le=12,
        description="Number of consecutive non-matching turns to remain on this route before reverting to Primary.",
    )
    prompt_addendum: str = Field(
        default="",
        max_length=600,
        description="Optional concise tone/style guidance injected into Zone 4 when this rule is active.",
    )
    strict_no_primary_fallback: bool = Field(
        default=False,
        description="When True, abort rather than silently falling back to Primary if this rule's provider is unavailable.",
    )

    @field_validator("id", mode="before")
    @classmethod
    def _normalize_id(cls, value: object) -> str:
        cleaned = str(value or "").strip()
        if not cleaned:
            return f"rule_{uuid.uuid4().hex[:8]}"
        return cleaned[:64]

    @field_validator("name", "condition", "prompt_addendum", mode="before")
    @classmethod
    def _clean_rule_text(cls, value: object) -> str:
        return " ".join(str(value or "").split()).strip()

    @field_validator("fast_trigger_keywords", mode="before")
    @classmethod
    def _clean_keywords(cls, value: object) -> list[str]:
        if not isinstance(value, list):
            return []
        seen: set[str] = set()
        cleaned: list[str] = []
        for raw in value:
            kw = " ".join(str(raw or "").split()).strip()[:64]
            if not kw:
                continue
            low = kw.casefold()
            if low in seen:
                continue
            seen.add(low)
            cleaned.append(kw)
            if len(cleaned) >= 20:
                break
        return cleaned

    @field_validator("fast_trigger_narrative_modes", mode="before")
    @classmethod
    def _dedupe_modes(cls, value: object) -> list[str]:
        if not isinstance(value, list):
            return []
        seen: set[str] = set()
        out: list[str] = []
        for raw in value:
            s = str(raw or "").strip()
            if s in ("describe", "advance", "complication", "custom") and s not in seen:
                seen.add(s)
                out.append(s)
        return out


class ModelRoutingConfig(BaseModel):
    """Ordered situational model routing configuration."""

    enabled: bool = Field(
        default=False,
        description="Master enable toggle for situational model routing.",
    )
    classifier_profile: ModelProfile | None = Field(
        default=None,
        description="Optional dedicated Classifier model profile (None piggybacks on Phase 1 Clerk).",
    )
    fallback_rule_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional rule ID used for reactive hard-block safety fallback.",
    )
    rules: list[ModelRoutingRule] = Field(
        default_factory=list,
        max_length=MAX_ROUTING_RULES,
        description="Ordered priority list of routing rules (index 0 is highest priority).",
    )

    @model_validator(mode="after")
    def _dedupe_rules_and_validate_fallback(self) -> ModelRoutingConfig:
        seen_ids: set[str] = set()
        unique_rules: list[ModelRoutingRule] = []
        for rule in self.rules[:MAX_ROUTING_RULES]:
            rid = rule.id
            if rid in seen_ids:
                rid = f"rule_{uuid.uuid4().hex[:8]}"
                rule = rule.model_copy(update={"id": rid})
            seen_ids.add(rid)
            unique_rules.append(rule)
        self.rules = unique_rules
        if self.fallback_rule_id:
            fb = self.fallback_rule_id.strip()
            self.fallback_rule_id = fb if fb in seen_ids else None
        else:
            self.fallback_rule_id = None
        return self


class MemoryTierConfig(BaseModel):
    """3-Tier context management thresholds."""

    working_memory_turns: int = Field(
        default=12,
        ge=4,
        le=64,
        description="Number of verbatim turns kept in Zone 3 Working Memory before compression.",
    )
    episodic_chunk_size: int = Field(
        default=6,
        ge=2,
        le=32,
        description="Number of oldest working memory turns compressed into a Zone 2 Episodic Summary.",
    )
    rag_top_k: int = Field(
        default=4,
        ge=1,
        le=15,
        description="Maximum recalled vector memories & lore entries injected into Zone 4.",
    )
    ephemeral_memory_lifespan_turns: int = Field(
        default=40,
        ge=4,
        le=200,
        description=(
            "Number of turns before unpromoted Clerk-extracted ephemeral character memories "
            "are compacted into a single permanent memory."
        ),
    )
    max_scene_flags: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of active scene flags kept in world snapshots via sliding FIFO.",
    )
    min_working_memory_turns: int = Field(
        default=4,
        ge=1,
        le=32,
        description="Minimum verbatim Zone 3 turns protected before Zone 2 LOD summaries are trimmed or dropped.",
    )
    lod_summary_chunks: int = Field(
        default=6,
        ge=1,
        le=32,
        description="Number of newest/salient Zone 2 episodic chunks rendered at full summary tier before demoting older chunks to 1-line synopsis tier.",
    )
    lod_importance_bonus: int = Field(
        default=2,
        ge=0,
        le=10,
        description="Effective-age bonus granted to high-salience (salience_score >= 8) episodic chunks in the Zone 2 LOD cascade.",
    )
    zone2_budget_share_pct: int = Field(
        default=45,
        ge=10,
        le=80,
        description="Maximum percentage of remaining history token budget allocated to Zone 2 episodic LOD summaries.",
    )
    recall_budget_prose_tokens: int = Field(
        default=450,
        ge=100,
        le=2000,
        description="Token budget for Zone 4 mixed full+short recalled memories in Phase 4 Actor Prose.",
    )
    recall_budget_cognition_tokens: int = Field(
        default=450,
        ge=60,
        le=1000,
        description="Token budget for mixed full+short recalled memories in Phase 3 Character Cognition.",
    )


class AppSettings(BaseModel):
    """Global runtime settings for CyberCantina."""

    db_path: str = Field(
        default_factory=lambda: os.environ.get(
            "CYBERCANTINA_DB_PATH",
            str(Path(__file__).resolve().parent.parent / "cybercantina.db"),
        )
    )
    media_dir: str = Field(
        default_factory=lambda: os.environ.get(
            "CYBERCANTINA_MEDIA_DIR",
            str(Path(__file__).resolve().parent.parent / "data" / "media"),
        )
    )
    actor_profile: ModelProfile = Field(
        default_factory=lambda: ModelProfile(
            base_url=os.environ.get("ACTOR_BASE_URL", "http://localhost:11434/v1"),
            api_key=os.environ.get("ACTOR_API_KEY", "ollama"),
            model=os.environ.get("ACTOR_MODEL", "llama3.1:8b"),
            temperature=0.8,
            max_tokens=1024,
            context_size=DEFAULT_ACTOR_CONTEXT_SIZE,
        )
    )
    clerk_profile: ModelProfile = Field(
        default_factory=lambda: ModelProfile(
            base_url=os.environ.get("CLERK_BASE_URL", "http://localhost:11434/v1"),
            api_key=os.environ.get("CLERK_API_KEY", "ollama"),
            model=os.environ.get("CLERK_MODEL", "llama3.1:8b"),
            temperature=0.2,
            max_tokens=768,
            context_size=DEFAULT_CLERK_CONTEXT_SIZE,
        )
    )
    embedding_profile: EmbeddingProfile = Field(default_factory=EmbeddingProfile)
    memory_config: MemoryTierConfig = Field(default_factory=MemoryTierConfig)
    allow_offline_fallback: bool = Field(
        default=False,
        description="When True, falls back to built-in heuristic simulation if the LLM endpoint is unreachable.",
    )
    allow_user_model_overrides: bool = Field(
        default=False,
        description="When True, users can customize their own Actor and Clerk models in their Profile.",
    )
    allow_user_providers: bool = Field(
        default_factory=lambda: os.environ.get("CYBERCANTINA_ALLOW_USER_PROVIDERS", "").strip().lower() in ("1", "true", "yes"),
        description=(
            "When True (BYOP), users can register their own private providers. Forces "
            "allow_user_model_overrides to True."
        ),
    )
    provider_credential_store: ProviderCredentialStoreMode = Field(
        default="prefer_server",
        description=(
            "Governs where personal (scope='user') provider credentials may be stored: "
            "'server_only', 'prefer_server', 'prefer_browser', or 'browser_only'."
        ),
    )
    clerk_mirrors_actor: bool = Field(
        default=False,
        description="When True, the Clerk uses the Actor's provider and model (sampling stays separate).",
    )
    settings_revision: int = Field(
        default=0,
        ge=0,
        description="Monotonic counter bumped on every admin save, for optimistic concurrency.",
    )
    gm_model_role: Literal["primary", "clerk"] = Field(
        default="primary",
        description="Which configured model profile ('primary' Actor or 'clerk') powers Neuromancer in GM Talk.",
    )
    gm_temperature: float = Field(
        default=0.5,
        ge=0.0,
        le=2.0,
        description="Default sampling temperature for out-of-character GM Talk completions.",
    )
    gm_max_tokens: int = Field(
        default=1024,
        ge=128,
        le=4096,
        description="Default maximum output tokens per GM Talk completion.",
    )
    gm_tools_enabled: bool = Field(
        default=False,
        description="When True, GM Talk uses native LLM tool calling for read-only lookups and World Codex proposals (requires a tool-capable GM model).",
    )
    gm_reasoning_effort: ReasoningEffort = Field(
        default="auto",
        description="Default reasoning/thinking effort policy for GM Talk and Workspace Neuromancer.",
    )
    chapter_actor_profile: ModelProfile | None = Field(
        default=None,
        description="Optional dedicated Actor/Prose model profile used as the Chapter Novelization baseline when no situational routing rule matches.",
    )
    chapter_max_tokens: int = Field(
        default=4096,
        ge=512,
        le=16384,
        description="Default maximum output tokens per novel chapter generation pass.",
    )
    chapter_context_size: int | None = Field(
        default=None,
        ge=4096,
        le=131072,
        description="Optional dedicated context window for novel chapter generation (None inherits Actor context_size to avoid Ollama VRAM reloads).",
    )
    chapter_temperature: float = Field(
        default=0.7,
        ge=0.0,
        le=2.0,
        description="Default sampling temperature for novel chapter generation.",
    )
    agent_dispatch_mode: AgentDispatchMode = Field(
        default="sequential",
        description=(
            "Execution mode for per-character agents: 'sequential' runs one agent at a time "
            "(safe for single-GPU local servers like Ollama), while 'parallel' dispatches "
            "agents concurrently via asyncio.gather (fast on cloud APIs or multi-slot vLLM)."
        ),
    )
    allow_self_registration: bool = Field(
        default_factory=lambda: os.environ.get("CYBERCANTINA_ALLOW_SELF_REGISTRATION", "true").strip().lower()
        not in ("0", "false", "no"),
        description="When True, unauthenticated visitors may self-register new standard user accounts.",
    )
    inactive_user_purge_days: int | None = Field(
        default=None,
        ge=1,
        le=3650,
        description=(
            "Days of inactivity after which standard user accounts and all their data are purged "
            "by Chloromancer (None = disabled; admin accounts are never purged)."
        ),
    )
    user_media_quota_mb: float | None = Field(
        default=None,
        ge=0.5,
        le=10240.0,
        description=(
            "Maximum persisted media storage (WebP images and MP4/WebM videos) per standard user account in MB "
            "(None = unlimited; admin accounts are exempt)."
        ),
    )
    allow_image_uploads: bool = Field(
        default=True,
        description="When False, standard users cannot upload or import private images (admin accounts are exempt).",
    )
    allow_video_uploads: bool = Field(
        default=True,
        description="When False, standard users cannot upload or import private videos (admin accounts are exempt).",
    )
    max_video_upload_mb: float = Field(
        default=15.0,
        ge=1.0,
        le=500.0,
        description="Maximum allowed file size per uploaded video file in MB.",
    )
    chloromancer_interval_minutes: int = Field(
        default=60,
        ge=5,
        le=10080,
        description="Background interval in minutes between scheduled Chloromancer housekeeping ticks.",
    )
    allow_user_prompt_storytelling: bool = Field(
        default=True,
        description="When True, standard users may create/edit Storytelling prompt overrides in custom presets.",
    )
    allow_user_prompt_cognition: bool = Field(
        default=False,
        description="When True, standard users may create/edit Cognition prompt overrides in custom presets.",
    )
    allow_user_prompt_wizards: bool = Field(
        default=False,
        description="When True, standard users may create/edit Wizard prompt overrides in custom presets.",
    )
    model_routing: ModelRoutingConfig = Field(
        default_factory=ModelRoutingConfig,
        description="Situational model routing rules, optional dedicated classifier, and safety fallback rule.",
    )

    def get_prompt_edit_permissions(self, *, is_admin: bool) -> dict[str, bool]:
        """Return per-category prompt editing permissions for the given privilege level."""
        if is_admin:
            return {
                "storytelling": True,
                "cognition": True,
                "wizard": True,
                "can_manage_custom_presets": True,
            }
        storytelling = bool(self.allow_user_prompt_storytelling)
        cognition = bool(self.allow_user_prompt_cognition)
        wizard = bool(self.allow_user_prompt_wizards)
        return {
            "storytelling": storytelling,
            "cognition": cognition,
            "wizard": wizard,
            "can_manage_custom_presets": storytelling or cognition or wizard,
        }

    @model_validator(mode="after")
    def enforce_byop_coupling(self) -> AppSettings:
        """BYOP implies per-user model overrides and backfills legacy missing role context defaults."""
        if self.allow_user_providers and not self.allow_user_model_overrides:
            self.allow_user_model_overrides = True
        if self.actor_profile.context_size is None:
            self.actor_profile.context_size = DEFAULT_ACTOR_CONTEXT_SIZE
        if self.clerk_profile.context_size is None:
            self.clerk_profile.context_size = DEFAULT_CLERK_CONTEXT_SIZE
        return self


def load_initial_settings() -> AppSettings:
    """Load persisted settings from cantina_settings.json if available, else defaults."""
    default_db_path = os.environ.get(
        "CYBERCANTINA_DB_PATH",
        str(Path(__file__).resolve().parent.parent / "cybercantina.db"),
    )
    default_media_dir = os.environ.get(
        "CYBERCANTINA_MEDIA_DIR",
        str(Path(__file__).resolve().parent.parent / "data" / "media"),
    )
    if SETTINGS_FILE_PATH.exists():
        try:
            raw = json.loads(SETTINGS_FILE_PATH.read_text(encoding="utf-8"))
            raw.pop("db_path", None)
            raw.pop("media_dir", None)
            loaded = AppSettings.model_validate(raw)
            loaded.db_path = default_db_path
            loaded.media_dir = default_media_dir
            return loaded
        except Exception:
            pass
    return AppSettings(db_path=default_db_path, media_dir=default_media_dir)


def persist_settings(current: AppSettings) -> None:
    """Atomically persist runtime settings to cantina_settings.json.

    Writes to a temp file in the same directory and ``os.replace``s it, so a crash can never leave
    a truncated file (which ``load_initial_settings`` would silently discard). Raises ``OSError``
    on failure instead of swallowing it.
    """
    target = Path(SETTINGS_FILE_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = current.model_dump_json(exclude={"db_path", "media_dir"}, indent=2)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".cantina_settings.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


settings = load_initial_settings()
