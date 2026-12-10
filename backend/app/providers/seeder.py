"""One-way migration: derive providers from the pre-existing actor/clerk/embedding settings."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, UTC
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from app.config import AppSettings, EmbeddingProfile, ModelProfile, persist_settings
from app.db.provider_store import ProviderStore
from app.db.vector_math import (
    FASTEMBED_MODEL_NAME,
    _embed_fastembed_sync,
    combine_entry_text,
    load_fastembed_model_sync,
)
from app.providers.reasoning import normalize_optional_reasoning_effort
from app.providers.settings_service import (
    ADMIN_UI_BEHAVIOR_FIELDS,
    SHARED_BEHAVIOR_FIELDS,
    get_app_setting_behavior_value,
)
from app.providers.webgpu_catalog import (
    DEFAULT_WEBGPU_CONTEXT_SIZE,
    DEFAULT_WEBGPU_MODEL,
    get_webgpu_model_infos,
)
from app.schemas.auth import UserModelSettingsPayload
from app.security.url_policy import WEBGPU_SENTINEL_URL, UrlBlockedError, normalize_base_url

logger = logging.getLogger("cybercantina.providers.seeder")

SEED_META_KEY = "providers_seeded_v1"
FASTEMBED_MIGRATION_META_KEY = "fastembed_default_migrated_v1"
TURN_VERBATIM_BACKFILL_META_KEY = "turn_verbatim_backfilled_v1"
LOCATION_MAJOR_EVENT_VECTOR_BACKFILL_META_KEY = "location_major_event_vector_backfill_v1"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_DUMMY_KEYS = {"", "ollama"}


@dataclass
class SeedReport:
    skipped: bool = False
    created: list[str] = field(default_factory=list)
    discarded_overrides: list[str] = field(default_factory=list)
    backups: list[Path] = field(default_factory=list)


def _legacy_token(api_key: str) -> str | None:
    return None if api_key in _DUMMY_KEYS else api_key


def backup_before_migration(db_path: str, settings_path: Path) -> list[Path]:
    """Copy the DB (via the SQLite backup API) and settings file once, before the one-way migration."""
    backups: list[Path] = []
    db_file = Path(db_path)
    if db_file.exists():
        target = db_file.with_name(db_file.name + ".bak-pre-providers")
        if not target.exists():
            src = sqlite3.connect(str(db_file))
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            backups.append(target)
    if settings_path.exists():
        target = settings_path.with_name(settings_path.name + ".bak-pre-providers")
        if not target.exists():
            shutil.copy2(settings_path, target)
            backups.append(target)
    return backups


def _provider_name(host: str, port: int, taken: set[str]) -> str:
    base = "Local Ollama" if host in _LOCAL_HOSTS else f"Ollama ({host})"
    name = base
    if name.casefold() in taken:
        name = f"{base[:-1]}:{port})" if base.endswith(")") else f"{base} :{port}"
    suffix = 2
    while name.casefold() in taken:
        name = f"{base} {suffix}"
        suffix += 1
    taken.add(name.casefold())
    return name


def seed_providers(
    store: ProviderStore,
    app_settings: AppSettings,
    *,
    settings_path: Path | None = None,
) -> SeedReport:
    """Create system providers from current profiles. Idempotent via ``app_meta`` and transactional."""
    if store.get_meta(SEED_META_KEY) is not None:
        return SeedReport(skipped=True)

    report = SeedReport()
    if os.environ.get("CYBERCANTINA_NO_DEFAULT_PROVIDER", "").strip().lower() in ("1", "true", "yes"):
        store.set_meta(SEED_META_KEY, "1")
        return report
    if settings_path is not None:
        report.backups = backup_before_migration(store.db_path, settings_path)

    candidates: list[tuple[str, ModelProfile | object]] = [
        ("actor", app_settings.actor_profile),
        ("clerk", app_settings.clerk_profile),
    ]
    if app_settings.embedding_profile.mode == "openai_compat":
        candidates.append(("embedding", app_settings.embedding_profile))

    groups: dict[tuple[str, str | None], str] = {}
    taken = {p.name_key for p in store.list_system()}
    conn = store._connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        root_to_id: dict[str, str] = {}
        for role, profile in candidates:
            if getattr(profile, "provider_id", None):
                continue
            try:
                url = normalize_base_url(profile.base_url)  # type: ignore[attr-defined]
            except UrlBlockedError as exc:
                logger.warning("Cannot migrate %s endpoint %r: %s", role, profile.base_url, exc)  # type: ignore[attr-defined]
                continue
            token = _legacy_token(profile.api_key)  # type: ignore[attr-defined]
            key = (url.root, token)
            provider_id = groups.get(key)
            if provider_id is None:
                record = store.create(
                    name=_provider_name(url.host, url.port, taken),
                    type="ollama",
                    scope="system",
                    owner_id=None,
                    color="cyan" if not groups else "neutral",
                    is_enabled=True,
                    base_url=url.root,
                    bearer_token=token,
                    network_restricted=False,
                    conn=conn,
                )
                provider_id = record.id
                groups[key] = provider_id
                root_to_id.setdefault(url.root, provider_id)
                report.created.append(provider_id)
            profile.provider_id = provider_id  # type: ignore[attr-defined]
            profile.api_key = "ollama"  # type: ignore[attr-defined]  # token now lives sealed on the provider

        default_id = app_settings.actor_profile.provider_id
        for row in conn.execute(
            "SELECT user_id, actor_profile_json, clerk_profile_json FROM user_model_settings"
        ).fetchall():
            updates: dict[str, str] = {}
            for col in ("actor_profile_json", "clerk_profile_json"):
                raw = row[col]
                if not raw:
                    continue
                data = json.loads(raw)
                if data.get("provider_id"):
                    continue
                matched = None
                try:
                    matched = root_to_id.get(normalize_base_url(data.get("base_url", "")).root)
                except UrlBlockedError:
                    pass
                if matched is None:
                    report.discarded_overrides.append(f"{row['user_id']}:{col}")
                data["provider_id"] = matched or default_id
                data.pop("api_key", None)
                updates[col] = json.dumps(data)
            for col, value in updates.items():
                conn.execute(f"UPDATE user_model_settings SET {col} = ? WHERE user_id = ?", (value, row["user_id"]))

        store.set_meta(SEED_META_KEY, "1", conn=conn)
        conn.commit()
    except BaseException:
        conn.rollback()
        # Undo in-memory assignments so a failed migration leaves settings untouched.
        for _role, profile in candidates:
            if profile.provider_id in report.created:  # type: ignore[attr-defined]
                profile.provider_id = None  # type: ignore[attr-defined]
        raise
    finally:
        conn.close()

    if report.created:
        persist_settings(app_settings)
    return report


def reconcile_settings_references(app_settings: AppSettings, store: ProviderStore) -> list[str]:
    """Startup guard against JSON/DB split-brain. Returns human-readable findings (also logged)."""
    findings: list[str] = []
    system = {p.id: p for p in store.list_system()}
    by_root = {}
    for p in system.values():
        by_root.setdefault(p.base_url, p.id)
    repaired = False
    for role, profile in (
        ("actor", app_settings.actor_profile),
        ("clerk", app_settings.clerk_profile),
        ("embedding", app_settings.embedding_profile),
    ):
        if profile.provider_id:
            if profile.provider_id not in system:
                findings.append(f"{role} profile references missing provider {profile.provider_id}")
            continue
        if isinstance(profile, EmbeddingProfile) and profile.mode != "openai_compat":
            continue
        try:
            root = normalize_base_url(profile.base_url).root
        except UrlBlockedError:
            continue
        if root in by_root:
            profile.provider_id = by_root[root]
            findings.append(f"{role} profile re-linked to provider {by_root[root]}")
            repaired = True
    for message in findings:
        logger.warning("Provider reconciliation: %s", message)
    if repaired:
        try:
            persist_settings(app_settings)
        except OSError as exc:
            logger.error("Could not persist reconciled settings: %s", exc)
    return findings


def auto_provision_webgpu_for_user(
    repo,  # type: ignore[no-untyped-def]
    user_id: str,
    app_settings: AppSettings,
) -> str | None:
    """When BYOP is active and no enabled global providers exist, give new users a WebGPU provider."""
    if not app_settings.allow_user_providers:
        return None
    store: ProviderStore = repo.providers
    if store.get_meta(SEED_META_KEY) is None:
        return None
    if any(p.is_enabled for p in store.list_system()):
        return None
    if store.list_for_owner(user_id) or repo.get_user_model_settings(user_id) is not None:
        return None

    record = store.create(
        name="WebGPU",
        type="webgpu",
        scope="user",
        owner_id=user_id,
        color="purple",
        is_enabled=True,
        base_url=WEBGPU_SENTINEL_URL,
        bearer_token=None,
        network_restricted=True,
    )
    store.record_probe(
        record.id,
        models=get_webgpu_model_infos(),
        error_code=None,
        probed_at=datetime.now(UTC).isoformat(),
    )
    repo.save_user_model_settings(
        user_id,
        UserModelSettingsPayload(
            actor_profile=ModelProfile(
                provider_id=record.id,
                model=DEFAULT_WEBGPU_MODEL,
                context_size=DEFAULT_WEBGPU_CONTEXT_SIZE,
            ),
            clerk_mirrors_actor=True,
        ),
    )
    return record.id


async def _is_default_ollama_reachable(url: str = "http://localhost:11434") -> bool:
    try:
        async with httpx.AsyncClient(timeout=1.5, follow_redirects=False) as client:
            resp = await client.get(f"{url.rstrip('/')}/api/tags")
            return resp.status_code == 200
    except Exception:  # noqa: BLE001
        return False


async def ensure_first_boot_webgpu_default(
    store: ProviderStore,
    app_settings: AppSettings,
    *,
    seed_report: SeedReport,
    settings_path: Path | None = None,
    probe_ollama: Callable[[], Awaitable[bool]] | None = None,
) -> bool:
    """On a brand-new install with no reachable server Ollama, pre-configure system WebGPU.

    Leaves existing installs (``seed_report.skipped``) and explicitly configured endpoints
    (``ACTOR_BASE_URL`` / ``CLERK_BASE_URL``) untouched.
    """
    meta_key = "first_boot_provider_checked_v1"
    if store.get_meta(meta_key) is not None:
        return False
    if seed_report.skipped or not seed_report.created:
        store.set_meta(meta_key, "1")
        return False
    if os.environ.get("ACTOR_BASE_URL") or os.environ.get("CLERK_BASE_URL"):
        store.set_meta(meta_key, "1")
        return False

    ollama_ok = await (probe_ollama() if probe_ollama is not None else _is_default_ollama_reachable())
    if ollama_ok:
        store.set_meta(meta_key, "1")
        return False

    wg = store.create(
        name="WebGPU",
        type="webgpu",
        scope="system",
        owner_id=None,
        color="purple",
        is_enabled=True,
        base_url=WEBGPU_SENTINEL_URL,
        bearer_token=None,
        network_restricted=False,
    )
    store.record_probe(
        wg.id,
        models=get_webgpu_model_infos(),
        error_code=None,
        probed_at=datetime.now(UTC).isoformat(),
    )
    for old_id in seed_report.created:
        store.delete(old_id)

    app_settings.actor_profile = app_settings.actor_profile.model_copy(
        update={
            "provider_id": wg.id,
            "model": DEFAULT_WEBGPU_MODEL,
            "context_size": DEFAULT_WEBGPU_CONTEXT_SIZE,
        }
    )
    app_settings.clerk_profile = app_settings.clerk_profile.model_copy(
        update={
            "provider_id": wg.id,
            "model": DEFAULT_WEBGPU_MODEL,
            "context_size": DEFAULT_WEBGPU_CONTEXT_SIZE,
        }
    )
    app_settings.clerk_mirrors_actor = True
    app_settings.allow_user_providers = True
    app_settings.allow_user_model_overrides = True
    if settings_path is not None:
        persist_settings(app_settings)
    store.set_meta(meta_key, "1")
    logger.info("Pre-configured WebGPU as default system provider (no server Ollama detected on first boot).")
    return True


async def ensure_fastembed_default_and_migrate(
    repo: Any,
    app_settings: AppSettings,
    *,
    settings_path: Path | None = None,
    probe_fastembed: Callable[[], bool] | None = None,
    embed_batch: Callable[[list[str]], Awaitable[list[np.ndarray]]] | None = None,
    batch_size: int = 8,
) -> asyncio.Task[None] | None:
    """Promote default local_hash installs to fastembed, migrating existing vectors in background without RAG downtime.

    * Skips when ``CYBERCANTINA_DISABLE_AUTO_FASTEMBED`` is truthy (for offline tests).
    * Preserves ``openai_compat`` and any subsequent admin switch back to ``local_hash`` via ``app_meta``.
    * Leaves ``local_hash`` active while computing ONNX vectors in batches, then swaps atomically.
    """
    if os.environ.get("CYBERCANTINA_DISABLE_AUTO_FASTEMBED", "").strip().lower() in ("1", "true", "yes"):
        return None

    store: ProviderStore = repo.providers
    if store.get_meta(FASTEMBED_MIGRATION_META_KEY) is not None:
        return None

    if app_settings.embedding_profile.mode == "openai_compat":
        store.set_meta(FASTEMBED_MIGRATION_META_KEY, "skipped_openai_compat")
        return None

    if app_settings.embedding_profile.mode == "fastembed":
        store.set_meta(FASTEMBED_MIGRATION_META_KEY, "1")
        return None

    ready = await asyncio.to_thread(
        probe_fastembed if probe_fastembed is not None else load_fastembed_model_sync
    )
    if not ready:
        return None

    target_fp = f"fastembed|{FASTEMBED_MODEL_NAME}"
    conn = repo.vector_store._connect()
    try:
        todo = conn.execute(
            """
            SELECT id, title, content, keywords_json
            FROM vector_entries
            WHERE embedding_fingerprint IS NULL OR embedding_fingerprint != ?
            """,
            (target_fp,),
        ).fetchall()
    finally:
        conn.close()

    if not todo:
        app_settings.embedding_profile.mode = "fastembed"
        if settings_path is not None:
            persist_settings(app_settings)
        store.set_meta(FASTEMBED_MIGRATION_META_KEY, "1")
        logger.info("Defaulted embedding engine to fastembed (%s).", FASTEMBED_MODEL_NAME)
        return None

    async def _run_background_migration() -> None:
        try:
            computed_updates: list[tuple[str, str, str, str, bytes]] = []
            step = max(1, batch_size)
            for start in range(0, len(todo), step):
                if app_settings.embedding_profile.mode != "local_hash":
                    logger.info("Aborting background fastembed migration because embedding mode changed.")
                    return
                batch = todo[start : start + step]
                texts = [
                    combine_entry_text(
                        r["title"],
                        r["content"],
                        json.loads(r["keywords_json"] or "[]"),
                    )
                    for r in batch
                ]
                if embed_batch is not None:
                    vecs = await embed_batch(texts)
                else:
                    vecs = await asyncio.to_thread(_embed_fastembed_sync, texts, is_query=False)
                for row, vec in zip(batch, vecs, strict=True):
                    computed_updates.append(
                        (
                            row["id"],
                            row["title"],
                            row["content"],
                            row["keywords_json"],
                            np.asarray(vec, dtype=np.float32).tobytes(),
                        )
                    )
                await asyncio.sleep(0.05)

            if app_settings.embedding_profile.mode != "local_hash":
                return

            write_conn = repo.vector_store._connect()
            try:
                for row_id, orig_title, orig_content, orig_kw_json, blob in computed_updates:
                    write_conn.execute(
                        """
                        UPDATE vector_entries
                        SET embedding_blob = ?, embedding_fingerprint = ?
                        WHERE id = ? AND title = ? AND content = ? AND keywords_json = ?
                        """,
                        (blob, target_fp, row_id, orig_title, orig_content, orig_kw_json),
                    )
                write_conn.commit()
            finally:
                write_conn.close()

            app_settings.embedding_profile.mode = "fastembed"
            if settings_path is not None:
                persist_settings(app_settings)
            store.set_meta(FASTEMBED_MIGRATION_META_KEY, "1")
            logger.info(
                "Migrated %d vector entries to fastembed (%s) with zero downtime.",
                len(computed_updates),
                FASTEMBED_MODEL_NAME,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception(
                "Background fastembed migration failed; keeping local_hash active."
            )

    return asyncio.create_task(_run_background_migration())


async def ensure_turn_verbatim_backfill(
    repo: Any,
    *,
    wait_for_task: asyncio.Task[None] | None = None,
    batch_size: int = 8,
) -> asyncio.Task[None] | None:
    """One-shot background backfill indexing pre-existing campaign turns as turn_verbatim entries.

    Chained after any startup fastembed migration task so turns are embedded once into the final space.
    """
    if os.environ.get("CYBERCANTINA_DISABLE_AUTO_TURN_BACKFILL", "").strip().lower() in ("1", "true", "yes"):
        return None

    store: ProviderStore = repo.providers
    if store.get_meta(TURN_VERBATIM_BACKFILL_META_KEY) is not None:
        return None

    async def _run_backfill() -> None:
        try:
            if wait_for_task is not None:
                try:
                    await wait_for_task
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001
                    pass
            inserted = await repo.vector_store.backfill_missing_turn_verbatim(
                batch_size=batch_size
            )
            store.set_meta(TURN_VERBATIM_BACKFILL_META_KEY, "1")
            if inserted:
                logger.info(
                    "Backfilled %d historical turn_verbatim vector entries in background.",
                    inserted,
                )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Background turn_verbatim backfill failed.")

    return asyncio.create_task(_run_backfill())


async def ensure_location_major_event_vector_backfill(
    repo: Any,
    *,
    wait_for_task: asyncio.Task[None] | None = None,
    batch_size: int = 8,
) -> asyncio.Task[None] | None:
    """One-shot background backfill indexing pre-0.94.0 location Major Event lore rows."""
    if os.environ.get("CYBERCANTINA_DISABLE_AUTO_TURN_BACKFILL", "").strip().lower() in ("1", "true", "yes"):
        return None

    store: ProviderStore = repo.providers
    if store.get_meta(LOCATION_MAJOR_EVENT_VECTOR_BACKFILL_META_KEY) is not None:
        return None

    async def _run_backfill() -> None:
        try:
            if wait_for_task is not None:
                try:
                    await wait_for_task
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001
                    pass
            inserted = await repo.vector_store.backfill_missing_location_major_event_vectors(
                batch_size=batch_size
            )
            store.set_meta(LOCATION_MAJOR_EVENT_VECTOR_BACKFILL_META_KEY, "1")
            if inserted:
                logger.info(
                    "Backfilled %d legacy location Major Event vector entries in background.",
                    inserted,
                )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Background location Major Event vector backfill failed.")

    return asyncio.create_task(_run_backfill())


def consolidate_single_user_overrides(
    repo: Any,
    app_settings: AppSettings,
    *,
    settings_path: Path | None = None,
) -> bool:
    """In single-user passwordless mode, promote server-stored personal providers and model overrides to global settings.

    Preserves provider IDs, never deletes browser-stored providers/keys, and keeps Behavior & Prompt Preset fields.
    """
    if not repo.is_single_user_passwordless_mode():
        return False
    admin = repo.get_passwordless_admin()
    if admin is None:
        return False

    store: ProviderStore = repo.providers
    changed = False
    for p in store.list_for_owner(admin.id):
        if p.credential_storage != "browser":
            if store.promote_to_system(p.id) is not None:
                changed = True

    user_settings, user_updated_at = repo.get_user_model_settings_with_meta(admin.id)
    if user_settings is None:
        return changed

    pre_persist_settings_mtime: datetime | None = None
    if settings_path is not None and settings_path.exists():
        try:
            pre_persist_settings_mtime = datetime.fromtimestamp(
                settings_path.stat().st_mtime, tz=UTC
            )
        except OSError:
            pre_persist_settings_mtime = None

    has_model_overrides = (
        user_settings.actor_profile is not None
        or user_settings.clerk_profile is not None
        or user_settings.chapter_actor_profile is not None
        or user_settings.clerk_mirrors_actor is not None
        or user_settings.model_routing is not None
    )

    if has_model_overrides:
        usable_system_ids = {p.id for p in store.list_system() if p.is_enabled}
        settings_changed = False

        if user_settings.actor_profile is not None:
            pid = user_settings.actor_profile.provider_id
            if pid is None or pid in usable_system_ids:
                app_settings.actor_profile = user_settings.actor_profile
                settings_changed = True

        if user_settings.clerk_profile is not None:
            pid = user_settings.clerk_profile.provider_id
            if pid is None or pid in usable_system_ids:
                app_settings.clerk_profile = user_settings.clerk_profile
                settings_changed = True

        if user_settings.clerk_mirrors_actor is not None:
            app_settings.clerk_mirrors_actor = user_settings.clerk_mirrors_actor
            settings_changed = True

        if user_settings.chapter_actor_profile is not None:
            pid = user_settings.chapter_actor_profile.provider_id
            if pid is None or pid in usable_system_ids:
                app_settings.chapter_actor_profile = user_settings.chapter_actor_profile
                settings_changed = True

        if user_settings.model_routing is not None:
            routing = user_settings.model_routing
            classifier_ok = (
                routing.classifier_profile is None
                or routing.classifier_profile.provider_id is None
                or routing.classifier_profile.provider_id in usable_system_ids
            )
            rules_ok = all(
                (r.actor_profile.provider_id is None or r.actor_profile.provider_id in usable_system_ids)
                and (
                    r.clerk_profile is None
                    or r.clerk_profile.provider_id is None
                    or r.clerk_profile.provider_id in usable_system_ids
                )
                for r in routing.rules
            )
            if classifier_ok and rules_ok:
                app_settings.model_routing = routing
                settings_changed = True

        if settings_changed:
            app_settings.settings_revision = app_settings.settings_revision + 1
            if settings_path is not None:
                persist_settings(app_settings)

    updates: dict[str, Any] = {}
    if has_model_overrides:
        updates.update(
            {
                "actor_profile": None,
                "clerk_profile": None,
                "chapter_actor_profile": None,
                "clerk_mirrors_actor": None,
                "model_routing": None,
            }
        )

    for field_name in SHARED_BEHAVIOR_FIELDS:
        user_val = getattr(user_settings, field_name)
        if user_val is None:
            continue
        app_val = get_app_setting_behavior_value(app_settings, field_name)
        user_cmp = (
            (normalize_optional_reasoning_effort(user_val) or "auto")
            if field_name == "gm_reasoning_effort"
            else user_val
        )
        if user_cmp == app_val:
            updates[field_name] = None

    if pre_persist_settings_mtime is not None and user_updated_at:
        try:
            user_dt = datetime.fromisoformat(user_updated_at.replace("Z", "+00:00"))
            if user_dt.tzinfo is None:
                user_dt = user_dt.replace(tzinfo=UTC)
            if pre_persist_settings_mtime > user_dt:
                factory = AppSettings()
                for field_name in ADMIN_UI_BEHAVIOR_FIELDS:
                    if getattr(user_settings, field_name) is not None and field_name not in updates:
                        if get_app_setting_behavior_value(
                            app_settings, field_name
                        ) != get_app_setting_behavior_value(factory, field_name):
                            updates[field_name] = None
        except ValueError:
            pass

    if updates:
        repo.save_user_model_settings(admin.id, user_settings.model_copy(update=updates))
        return True
    return changed
