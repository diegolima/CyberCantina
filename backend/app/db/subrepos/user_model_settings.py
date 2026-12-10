"""Per-user model settings persistence composed sub-repository."""

from __future__ import annotations

from datetime import UTC, datetime

from app.config import ModelProfile, ModelRoutingConfig
from app.db.connection import ConnectionManager
from app.providers.reasoning import normalize_optional_reasoning_effort
from app.schemas.auth import UserModelSettingsPayload


class UserModelSettingsRepo:
    """CRUD helpers for per-user model settings overrides."""

    def __init__(self, db: ConnectionManager) -> None:
        self.db = db

    def get_user_model_settings_with_meta(
        self, user_id: str
    ) -> tuple[UserModelSettingsPayload | None, str | None]:
        """Fetch per-user model settings overrides plus the persisted row updated_at timestamp."""
        with self.db.connection() as conn:
            row = conn.execute(
                """
                SELECT actor_profile_json, clerk_profile_json, working_memory_turns,
                       active_prompt_preset_id, max_scene_flags,
                       agent_dispatch_mode, persona_disclosure_mode, clerk_mirrors_actor,
                       min_working_memory_turns, lod_summary_chunks, lod_importance_bonus,
                       zone2_budget_share_pct, recall_budget_prose_tokens, recall_budget_cognition_tokens,
                       gm_model_role, gm_temperature, gm_max_tokens, gm_tools_enabled, gm_reasoning_effort,
                       chapter_actor_profile_json, chapter_max_tokens, chapter_context_size, chapter_temperature,
                       model_routing_json, updated_at
                FROM user_model_settings WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
            if not row:
                return None, None
            rkeys = row.keys()
            actor = (
                ModelProfile.model_validate_json(row["actor_profile_json"])
                if row["actor_profile_json"]
                else None
            )
            clerk = (
                ModelProfile.model_validate_json(row["clerk_profile_json"])
                if row["clerk_profile_json"]
                else None
            )
            chapter_actor = None
            if "chapter_actor_profile_json" in rkeys and row["chapter_actor_profile_json"]:
                try:
                    chapter_actor = ModelProfile.model_validate_json(
                        row["chapter_actor_profile_json"]
                    )
                except Exception:
                    chapter_actor = None
            raw_dispatch = (
                row["agent_dispatch_mode"]
                if "agent_dispatch_mode" in rkeys
                else None
            )
            dispatch_mode = (
                raw_dispatch if raw_dispatch in ("sequential", "parallel") else None
            )
            raw_pdm = (
                row["persona_disclosure_mode"]
                if "persona_disclosure_mode" in rkeys
                else None
            )
            pdm = raw_pdm if raw_pdm in ("llm_intent", "token_matching", "hybrid") else "llm_intent"
            raw_gm_role = row["gm_model_role"] if "gm_model_role" in rkeys else None
            gm_role = raw_gm_role if raw_gm_role in ("primary", "clerk") else None
            routing_cfg = None
            if "model_routing_json" in rkeys and row["model_routing_json"]:
                try:
                    routing_cfg = ModelRoutingConfig.model_validate_json(row["model_routing_json"])
                except Exception:
                    routing_cfg = None
            payload = UserModelSettingsPayload(
                actor_profile=actor,
                clerk_profile=clerk,
                working_memory_turns=row["working_memory_turns"],
                active_prompt_preset_id=row["active_prompt_preset_id"],
                max_scene_flags=row["max_scene_flags"],
                agent_dispatch_mode=dispatch_mode,
                persona_disclosure_mode=pdm,
                clerk_mirrors_actor=(
                    bool(row["clerk_mirrors_actor"]) if row["clerk_mirrors_actor"] is not None else None
                ),
                min_working_memory_turns=row["min_working_memory_turns"] if "min_working_memory_turns" in rkeys else None,
                lod_summary_chunks=row["lod_summary_chunks"] if "lod_summary_chunks" in rkeys else None,
                lod_importance_bonus=row["lod_importance_bonus"] if "lod_importance_bonus" in rkeys else None,
                zone2_budget_share_pct=row["zone2_budget_share_pct"] if "zone2_budget_share_pct" in rkeys else None,
                recall_budget_prose_tokens=row["recall_budget_prose_tokens"] if "recall_budget_prose_tokens" in rkeys else None,
                recall_budget_cognition_tokens=row["recall_budget_cognition_tokens"] if "recall_budget_cognition_tokens" in rkeys else None,
                gm_model_role=gm_role,
                gm_temperature=row["gm_temperature"] if "gm_temperature" in rkeys else None,
                gm_max_tokens=row["gm_max_tokens"] if "gm_max_tokens" in rkeys else None,
                gm_tools_enabled=(
                    bool(row["gm_tools_enabled"])
                    if "gm_tools_enabled" in rkeys and row["gm_tools_enabled"] is not None
                    else None
                ),
                gm_reasoning_effort=(
                    normalize_optional_reasoning_effort(row["gm_reasoning_effort"])
                    if "gm_reasoning_effort" in rkeys
                    else None
                ),
                chapter_actor_profile=chapter_actor,
                chapter_max_tokens=row["chapter_max_tokens"] if "chapter_max_tokens" in rkeys else None,
                chapter_context_size=row["chapter_context_size"] if "chapter_context_size" in rkeys else None,
                chapter_temperature=row["chapter_temperature"] if "chapter_temperature" in rkeys else None,
                model_routing=routing_cfg,
            )
            updated_at = str(row["updated_at"]) if "updated_at" in rkeys and row["updated_at"] is not None else None
            return payload, updated_at

    def get_user_model_settings(self, user_id: str) -> UserModelSettingsPayload | None:
        """Fetch per-user model settings overrides if present."""
        payload, _updated_at = self.get_user_model_settings_with_meta(user_id)
        return payload

    def save_user_model_settings(
        self, user_id: str, payload: UserModelSettingsPayload
    ) -> UserModelSettingsPayload:
        """Upsert per-user model settings overrides."""
        with self.db.transaction() as conn:
            now = datetime.now(UTC).isoformat()
            actor_json = (
                payload.actor_profile.model_dump_json()
                if payload.actor_profile
                else None
            )
            clerk_json = (
                payload.clerk_profile.model_dump_json()
                if payload.clerk_profile
                else None
            )
            chapter_actor_json = (
                payload.chapter_actor_profile.model_dump_json()
                if payload.chapter_actor_profile
                else None
            )
            pdm_val = payload.persona_disclosure_mode or "llm_intent"
            mirror_val = (
                None if payload.clerk_mirrors_actor is None else (1 if payload.clerk_mirrors_actor else 0)
            )
            gm_tools_val = (
                None if payload.gm_tools_enabled is None else (1 if payload.gm_tools_enabled else 0)
            )
            routing_json = (
                payload.model_routing.model_dump_json()
                if payload.model_routing is not None
                else None
            )
            conn.execute(
                """
                INSERT INTO user_model_settings (
                    user_id, actor_profile_json, clerk_profile_json, working_memory_turns,
                    active_prompt_preset_id, max_scene_flags,
                    agent_dispatch_mode, persona_disclosure_mode, clerk_mirrors_actor,
                    min_working_memory_turns, lod_summary_chunks, lod_importance_bonus,
                    zone2_budget_share_pct, recall_budget_prose_tokens, recall_budget_cognition_tokens,
                    gm_model_role, gm_temperature, gm_max_tokens, gm_tools_enabled, gm_reasoning_effort,
                    chapter_actor_profile_json, chapter_max_tokens, chapter_context_size, chapter_temperature,
                    model_routing_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    actor_profile_json = excluded.actor_profile_json,
                    clerk_profile_json = excluded.clerk_profile_json,
                    working_memory_turns = excluded.working_memory_turns,
                    active_prompt_preset_id = excluded.active_prompt_preset_id,
                    max_scene_flags = excluded.max_scene_flags,
                    agent_dispatch_mode = excluded.agent_dispatch_mode,
                    persona_disclosure_mode = excluded.persona_disclosure_mode,
                    clerk_mirrors_actor = excluded.clerk_mirrors_actor,
                    min_working_memory_turns = excluded.min_working_memory_turns,
                    lod_summary_chunks = excluded.lod_summary_chunks,
                    lod_importance_bonus = excluded.lod_importance_bonus,
                    zone2_budget_share_pct = excluded.zone2_budget_share_pct,
                    recall_budget_prose_tokens = excluded.recall_budget_prose_tokens,
                    recall_budget_cognition_tokens = excluded.recall_budget_cognition_tokens,
                    gm_model_role = excluded.gm_model_role,
                    gm_temperature = excluded.gm_temperature,
                    gm_max_tokens = excluded.gm_max_tokens,
                    gm_tools_enabled = excluded.gm_tools_enabled,
                    gm_reasoning_effort = excluded.gm_reasoning_effort,
                    chapter_actor_profile_json = excluded.chapter_actor_profile_json,
                    chapter_max_tokens = excluded.chapter_max_tokens,
                    chapter_context_size = excluded.chapter_context_size,
                    chapter_temperature = excluded.chapter_temperature,
                    model_routing_json = excluded.model_routing_json,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    actor_json,
                    clerk_json,
                    payload.working_memory_turns,
                    payload.active_prompt_preset_id,
                    payload.max_scene_flags,
                    payload.agent_dispatch_mode,
                    pdm_val,
                    mirror_val,
                    payload.min_working_memory_turns,
                    payload.lod_summary_chunks,
                    payload.lod_importance_bonus,
                    payload.zone2_budget_share_pct,
                    payload.recall_budget_prose_tokens,
                    payload.recall_budget_cognition_tokens,
                    payload.gm_model_role,
                    payload.gm_temperature,
                    payload.gm_max_tokens,
                    gm_tools_val,
                    payload.gm_reasoning_effort,
                    chapter_actor_json,
                    payload.chapter_max_tokens,
                    payload.chapter_context_size,
                    payload.chapter_temperature,
                    routing_json,
                    now,
                ),
            )
            return payload

    def delete_user_model_settings(self, user_id: str) -> None:
        """Remove per-user model settings overrides, reverting back to global defaults."""
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM user_model_settings WHERE user_id = ?", (user_id,))
