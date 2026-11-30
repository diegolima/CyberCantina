"""Comprehensive tests for customizable UI themes, migrations, media governance, and .zcc theme portability."""

from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import settings
from app.db.repository import CantinaRepository
from app.housekeeping.purge_inactive import _sweep_orphan_media_dirs
from app.schemas.theme import BUILTIN_THEMES, MAX_CUSTOM_THEMES_PER_USER, ThemeConfig
from app.schemas.world import LocationNodeDraft, WorldGlobalRules, WorldWizardDraft
from app.security.media_path import safe_resolve_asset_file_path


def _png_bytes(w: int = 240, h: int = 160, color: tuple[int, int, int] = (40, 80, 140)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="PNG")
    return buf.getvalue()


def test_theme_crud_builtin_immutability_and_asset_ownership(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    client, repo, _media_dir = api_env
    headers_a, user_a, _ = api_user_factory("theme_alice")
    headers_b, user_b, _ = api_user_factory("theme_bob")

    # 1. Default library lists 3 built-in presets with Sci-Fi active
    res = client.get("/api/themes", headers=headers_a)
    assert res.status_code == 200
    lib = res.json()
    assert lib["active_theme_id"] == "builtin_scifi"
    ids = [t["id"] for t in lib["themes"]]
    assert ids[:3] == ["builtin_scifi", "builtin_fantasy", "builtin_anime"]

    # Activate built-in Fantasy preset and verify UserProfile hydration
    act = client.put(
        "/api/themes/active",
        json={"theme_id": "builtin_fantasy"},
        headers=headers_a,
    )
    assert act.status_code == 200
    assert act.json()["active_theme_id"] == "builtin_fantasy"
    assert repo.get_user_by_id(user_a).active_theme_id == "builtin_fantasy"

    # Built-in presets are immutable
    assert (
        client.put(
            "/api/themes/builtin_fantasy",
            json={"name": "Hacked Fantasy"},
            headers=headers_a,
        ).status_code
        == 400
    )
    assert client.delete("/api/themes/builtin_fantasy", headers=headers_a).status_code == 400

    # 2. Duplicate built-in Fantasy and upload a background image
    dup = client.post(
        "/api/themes/builtin_fantasy/duplicate",
        json={"name": "Alice Tavern", "activate": True},
        headers=headers_a,
    )
    assert dup.status_code == 201
    custom = dup.json()
    custom_id = custom["id"]
    assert custom["is_builtin"] is False
    assert repo.get_active_theme_id(user_a) == custom_id

    up = client.post(
        f"/api/themes/{custom_id}/backgrounds/home_bg",
        files={"file": ("tavern.png", _png_bytes(3000, 1800), "image/png")},
        headers=headers_a,
    )
    assert up.status_code == 200
    up_data = up.json()
    asset_id = up_data["config"]["backgrounds"]["home_bg"]["image_asset_id"]
    assert asset_id
    assert up_data["config"]["backgrounds"]["home_bg"]["image_url"] == f"/api/media/assets/{asset_id}"
    # Verify downscaled <= 2560px WebP on disk
    asset_row = repo.get_media_asset(asset_id)
    assert asset_row is not None
    disk_file = repo.resolve_asset_disk_path(asset_row)
    assert disk_file.is_file()
    with Image.open(disk_file) as im:
        assert im.format == "WEBP"
        assert max(im.size) <= 2560

    # 3. PUT preserves server-owned image_asset_id (cannot attach/detach assets via PUT)
    put_cfg = up_data["config"]
    put_cfg["colors"]["accent_primary"] = "#e0a94f"
    put_cfg["labels"]["home_title"] = "<b>Tavern</b>\nHall"
    put_cfg["backgrounds"]["home_bg"]["image_asset_id"] = "forged_asset_id"
    put_cfg["backgrounds"]["campaign_chat_bg"]["image_asset_id"] = asset_id
    upd = client.put(
        f"/api/themes/{custom_id}",
        json={"name": "Alice Tavern v2", "config": put_cfg},
        headers=headers_a,
    )
    assert upd.status_code == 200
    upd_json = upd.json()
    assert upd_json["config"]["colors"]["accent_primary"] == "#e0a94f"
    assert upd_json["config"]["labels"]["home_title"] == "Tavern Hall"
    assert upd_json["config"]["backgrounds"]["home_bg"]["image_asset_id"] == asset_id
    assert upd_json["config"]["backgrounds"]["campaign_chat_bg"]["image_asset_id"] is None

    # 4. POST /api/themes strips cross-tenant or non-theme image_asset_id
    bob_cfg = ThemeConfig().model_dump()
    bob_cfg["backgrounds"]["home_bg"]["image_asset_id"] = asset_id
    bob_created = client.post(
        "/api/themes",
        json={"name": "Bob Snatch", "config": bob_cfg},
        headers=headers_b,
    )
    assert bob_created.status_code == 201
    assert bob_created.json()["config"]["backgrounds"]["home_bg"]["image_asset_id"] is None
    # Cross-tenant asset access rejected
    assert client.get(f"/api/media/assets/{asset_id}", headers=headers_b).status_code == 404
    assert client.get(f"/api/media/assets/{asset_id}", headers=headers_a).status_code == 200

    # 5. Enforce MAX_CUSTOM_THEMES_PER_USER
    for i in range(MAX_CUSTOM_THEMES_PER_USER - 1):
        r = client.post(
            "/api/themes",
            json={"name": f"Extra {i}", "config": ThemeConfig().model_dump()},
            headers=headers_a,
        )
        assert r.status_code == 201
    overflow = client.post(
        "/api/themes",
        json={"name": "One Too Many", "config": ThemeConfig().model_dump()},
        headers=headers_a,
    )
    assert overflow.status_code == 400
    assert user_b != user_a


def test_theme_background_governance_refcounting_purge_and_reset(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _media_dir = api_env
    headers_admin, _admin_id, _ = api_user_factory("gov_admin", role="admin")
    headers_user, user_id, _ = api_user_factory("gov_user", role="user")

    created = client.post(
        "/api/themes",
        json={"name": "User Theme", "config": ThemeConfig().model_dump(), "activate": True},
        headers=headers_user,
    ).json()
    tid = created["id"]

    # allow_image_uploads=False blocks non-admin uploads (403)
    monkeypatch.setattr(settings, "allow_image_uploads", False)
    blocked = client.post(
        f"/api/themes/{tid}/backgrounds/home_bg",
        files={"file": ("bg.png", _png_bytes(), "image/png")},
        headers=headers_user,
    )
    assert blocked.status_code == 403

    # Re-enable uploads and upload a background image
    monkeypatch.setattr(settings, "allow_image_uploads", True)
    up1 = client.post(
        f"/api/themes/{tid}/backgrounds/home_bg",
        files={"file": ("bg1.png", _png_bytes(640, 480), "image/png")},
        headers=headers_user,
    )
    assert up1.status_code == 200
    asset1_id = up1.json()["config"]["backgrounds"]["home_bg"]["image_asset_id"]
    asset1_row = repo.get_media_asset(asset1_id)
    assert asset1_row is not None
    asset1_path = repo.resolve_asset_disk_path(asset1_row)
    assert asset1_path.is_file()

    # Chloromancer orphan sweep must preserve active theme_bg files
    monkeypatch.setattr("app.housekeeping.purge_inactive.time.time", lambda: 9999999999.0)
    assert _sweep_orphan_media_dirs(repo) == 0
    assert asset1_path.is_file()

    # Duplicate shares asset1_id; deleting duplicate keeps asset1_id alive for original
    dup = client.post(
        f"/api/themes/{tid}/duplicate",
        json={"name": "User Theme Copy"},
        headers=headers_user,
    ).json()
    dup_id = dup["id"]
    assert dup["config"]["backgrounds"]["home_bg"]["image_asset_id"] == asset1_id
    assert repo.count_theme_asset_references(user_id, asset1_id) == 2

    # Replacing image on duplicate when refcount == 2 does NOT delete asset1 or credit its bytes
    asset1_size = int(asset1_row["byte_size"])
    monkeypatch.setattr(
        settings,
        "user_media_quota_mb",
        (asset1_size + 512) / (1024 * 1024),
    )
    too_tight_shared = client.post(
        f"/api/themes/{dup_id}/backgrounds/home_bg",
        files={"file": ("bg2.png", _png_bytes(900, 900, (180, 90, 30)), "image/png")},
        headers=headers_user,
    )
    assert too_tight_shared.status_code == 413
    assert asset1_path.is_file()

    # Delete duplicate -> asset1 still alive because original references it
    assert client.delete(f"/api/themes/{dup_id}", headers=headers_user).status_code == 200
    assert repo.count_theme_asset_references(user_id, asset1_id) == 1
    assert asset1_path.is_file()

    # Simulate DB failure during upload -> orphan WebP file is unlinked cleanly
    monkeypatch.setattr(settings, "user_media_quota_mb", 10.0)
    before_files = set(Path(repo.media_dir).rglob("*.webp"))

    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated DB failure")

    with monkeypatch.context() as m:
        m.setattr(CantinaRepository, "set_theme_background_asset", _boom)
        failed_up = client.post(
            f"/api/themes/{tid}/backgrounds/campaign_chat_bg",
            files={"file": ("boom.png", _png_bytes(320, 240), "image/png")},
            headers=headers_user,
        )
    assert failed_up.status_code == 500
    after_files = set(Path(repo.media_dir).rglob("*.webp"))
    assert before_files == after_files

    # Admin Media Purge clears user_themes image_asset_id back to None and deletes disk file
    purge_preview = client.get(
        "/api/admin/media/purge-preview?images=true&videos=false",
        headers=headers_admin,
    )
    assert purge_preview.status_code == 200
    assert purge_preview.json()["images_count"] >= 1

    purge_res = client.post(
        "/api/admin/media/purge",
        json={"purge_images": True, "purge_videos": False},
        headers=headers_admin,
    )
    assert purge_res.status_code == 200
    assert not asset1_path.is_file()
    refetched = repo.get_user_theme(user_id, tid)
    assert refetched.config.backgrounds.home_bg.image_asset_id is None
    assert refetched.config.backgrounds.home_bg.image_url is None

    # Re-upload, then verify Reset Account Data deletes custom themes, media, and resets active_theme_id
    up2 = client.post(
        f"/api/themes/{tid}/backgrounds/home_bg",
        files={"file": ("bg3.png", _png_bytes(320, 240), "image/png")},
        headers=headers_user,
    )
    assert up2.status_code == 200
    a2_id = up2.json()["config"]["backgrounds"]["home_bg"]["image_asset_id"]
    a2_path = safe_resolve_asset_file_path(repo.media_dir, "images", f"{a2_id}.webp")
    assert a2_path.is_file()

    monkeypatch.setattr("app.routers.auth.verify_password", lambda pw, _h: pw == "confirm-reset")
    reset_res = client.post(
        "/api/profile/reset-data",
        json={"current_password": "confirm-reset"},
        headers=headers_user,
    )
    assert reset_res.status_code == 200
    assert repo.get_active_theme_id(user_id) == "builtin_scifi"
    assert [t for t in repo.list_user_themes(user_id) if not t.is_builtin] == []
    assert not a2_path.is_file()

    # Create another theme + image, then verify delete_user cleans up DB and disk files
    t2 = repo.create_user_theme(user_id, name="Temp", config=ThemeConfig(), activate=True)
    a3_path = safe_resolve_asset_file_path(repo.media_dir, "images", "tbg_deltest01.webp")
    a3_path.parent.mkdir(parents=True, exist_ok=True)
    a3_path.write_bytes(b"webp-placeholder")
    repo.set_theme_background_asset(
        user_id,
        t2.id,
        "home_bg",
        asset_id="tbg_deltest01",
        filename="tbg_deltest01.webp",
        mime_type="image/webp",
        byte_size=16,
    )
    repo.delete_user(user_id)
    assert not a3_path.is_file()


def test_legacy_media_assets_check_migration_preserves_foreign_keys(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_media.db"
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    # Create a pre-theme DB with old media_assets CHECK constraints and linked world/location rows
    conn = sqlite3.connect(db_file)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(
        """
        CREATE TABLE users (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL,
            password_hash TEXT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE worlds (
            id TEXT PRIMARY KEY,
            owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            global_rules_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE media_assets (
            id TEXT PRIMARY KEY,
            owner_id TEXT NULL REFERENCES users(id) ON DELETE CASCADE,
            entity_scope TEXT NOT NULL CHECK (entity_scope IN ('character', 'persona', 'world')),
            media_type TEXT NOT NULL CHECK (media_type IN ('image', 'video', 'audio')),
            role TEXT NOT NULL CHECK (role IN ('portrait', 'album', 'world_scene', 'linked_video')),
            filename TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT '',
            mime_type TEXT NOT NULL,
            byte_size INTEGER NOT NULL DEFAULT 0,
            is_public INTEGER NOT NULL DEFAULT 0,
            seed_key TEXT NULL,
            parent_image_id TEXT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
            duration_ms INTEGER NULL,
            width INTEGER NULL,
            height INTEGER NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE world_media_links (
            world_id TEXT NOT NULL REFERENCES worlds(id) ON DELETE CASCADE,
            media_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE CASCADE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            PRIMARY KEY (world_id, media_id)
        );
        INSERT INTO users (id, username, display_name, role, created_at, updated_at)
        VALUES ('u1', 'legacy_user', 'Legacy', 'user', '2026-01-01', '2026-01-01');
        INSERT INTO worlds (id, owner_id, name, global_rules_json, created_at)
        VALUES ('w1', 'u1', 'Legacy World', '{}', '2026-01-01');
        INSERT INTO media_assets (id, owner_id, entity_scope, media_type, role, filename, mime_type, byte_size, created_at)
        VALUES ('wmed_1', 'u1', 'world', 'image', 'world_scene', 'wmed_1.webp', 'image/webp', 123, '2026-01-01');
        INSERT INTO world_media_links (world_id, media_id, sort_order, created_at)
        VALUES ('w1', 'wmed_1', 0, '2026-01-01');
        """
    )
    conn.commit()
    conn.close()

    repo = CantinaRepository(str(db_file), media_dir=str(media_dir))
    repo.init_db()

    # Verify old rows survived, FK check passes, and 'theme'/'theme_bg' inserts succeed
    check_conn = repo._connect()
    try:
        assert check_conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert (
            check_conn.execute("SELECT COUNT(*) FROM world_media_links").fetchone()[0]
            == 1
        )
        # Verify child DDL was not corrupted to reference media_assets_old
        wml_sql = check_conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='world_media_links'"
        ).fetchone()[0]
        assert "media_assets_old" not in wml_sql
    finally:
        check_conn.close()

    t = repo.create_user_theme("u1", name="Migrated Theme", config=ThemeConfig())
    repo.set_theme_background_asset(
        "u1",
        t.id,
        "home_bg",
        asset_id="tbg_mig1",
        filename="tbg_mig1.webp",
        mime_type="image/webp",
        byte_size=42,
    )
    assert repo.get_user_theme("u1", t.id).config.backgrounds.home_bg.image_asset_id == "tbg_mig1"


def test_zcc_theme_export_import_conflicts_and_graceful_fallbacks(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, repo, _media_dir = api_env
    headers_src, _src_id, _ = api_user_factory("zcc_author")
    headers_dst, dst_id, _ = api_user_factory("zcc_importer")

    # Author creates a custom theme with a background image
    cfg = BUILTIN_THEMES[1].config.model_copy(deep=True)
    cfg.backgrounds.home_bg.fallback_color = "#22110b"
    src_theme = client.post(
        "/api/themes",
        json={"name": "Exportable Tavern", "description": "Warm tavern", "config": cfg.model_dump()},
        headers=headers_src,
    ).json()
    src_tid = src_theme["id"]
    client.post(
        f"/api/themes/{src_tid}/backgrounds/home_bg",
        files={"file": ("bg.png", _png_bytes(800, 600), "image/png")},
        headers=headers_src,
    )

    # 1. Standalone theme export + theme-only bundle export return 200 valid .zcc
    exp_single = client.get(f"/api/export/theme/{src_tid}", headers=headers_src)
    assert exp_single.status_code == 200
    exp_bundle = client.post(
        "/api/export/bundle",
        json={"character_ids": [], "world_ids": [], "persona_ids": [], "theme_ids": [src_tid]},
        headers=headers_src,
    )
    assert exp_bundle.status_code == 200

    # 2. Inspect + Commit with uploads disabled -> imports cleanly with fallback_color + warning
    monkeypatch.setattr(settings, "allow_image_uploads", False)
    insp_disabled = client.post(
        "/api/import/inspect",
        files={"file": ("theme.zcc", exp_single.content, "application/octet-stream")},
        headers=headers_dst,
    )
    assert insp_disabled.status_code == 200
    insp_data = insp_disabled.json()
    assert len(insp_data["themes"]) == 1
    assert insp_data["themes"][0]["will_strip_images_reason"] == "uploads_disabled"

    commit_disabled = client.post(
        "/api/import/commit",
        json={
            "staged_token": insp_data["staged_token"],
            "activate_theme_id": src_tid,
        },
        headers=headers_dst,
    )
    assert commit_disabled.status_code == 200
    cd_json = commit_disabled.json()
    assert len(cd_json["imported_themes"]) == 1
    assert cd_json["activated_theme_id"] == cd_json["imported_themes"][0]
    assert len(cd_json["warnings"]) >= 1
    imported_id = cd_json["imported_themes"][0]
    imported_rec = repo.get_user_theme(dst_id, imported_id)
    assert imported_rec.config.backgrounds.home_bg.image_asset_id is None
    assert imported_rec.config.backgrounds.home_bg.fallback_color == "#22110b"

    # 3. Re-enable uploads & overwrite existing active theme with image -> replaces old, stays active
    monkeypatch.setattr(settings, "allow_image_uploads", True)
    insp_ow = client.post(
        "/api/import/inspect",
        files={"file": ("theme.zcc", exp_single.content, "application/octet-stream")},
        headers=headers_dst,
    ).json()
    assert any(c["category"] == "theme" for c in insp_ow["conflicts"])
    commit_ow = client.post(
        "/api/import/commit",
        json={
            "staged_token": insp_ow["staged_token"],
            "conflict_strategies": {src_tid: "overwrite"},
        },
        headers=headers_dst,
    )
    assert commit_ow.status_code == 200
    assert commit_ow.json()["imported_themes"] == [imported_id]
    assert repo.get_active_theme_id(dst_id) == imported_id
    after_ow = repo.get_user_theme(dst_id, imported_id)
    assert after_ow.config.backgrounds.home_bg.image_asset_id is not None

    # 4. Mixed bundle (World + Theme) where World fits quota but Theme exceeds remaining headroom:
    # World commits with media, Theme commits using fallback_color + warning (no 413!)
    world = repo.create_world_from_draft(
        WorldWizardDraft(
            name="Mixed Bundle World",
            global_rules=WorldGlobalRules(
                genre="Fantasy",
                tone="Warm",
                setting_overview="Keep.",
                tech_or_magic_rules="Magic.",
            ),
            locations=[LocationNodeDraft(key="hall", name="Hall", summary="Hall", description="Warm hall", is_starting_location=True)],
            edges=[],
            lore_nodes=[],
        ),
        owner_id=_src_id,
    )
    small_wmed = _png_bytes(64, 64, (10, 120, 80))
    up_wm = client.post(
        f"/api/worlds/{world.id}/media",
        files={"file": ("w.png", small_wmed, "image/png")},
        headers=headers_src,
    )
    assert up_wm.status_code == 200

    # Also upload a huge noisy image on theme so theme WebP > remaining quota while world WebP fits
    noisy = Image.effect_noise((1600, 1200), 80.0).convert("RGB")
    nbuf = io.BytesIO()
    noisy.save(nbuf, format="PNG")
    client.post(
        f"/api/themes/{src_tid}/backgrounds/campaign_chat_bg",
        files={"file": ("noisy.png", nbuf.getvalue(), "image/png")},
        headers=headers_src,
    )

    mixed_zcc = client.post(
        "/api/export/bundle",
        json={
            "character_ids": [],
            "world_ids": [world.id],
            "persona_ids": [],
            "theme_ids": [src_tid],
        },
        headers=headers_src,
    )
    assert mixed_zcc.status_code == 200

    # Set dst_user quota just above current usage + small world image (~15KB), below huge theme image
    from app.dependencies import get_user_media_usage_bytes

    used_now = get_user_media_usage_bytes(repo, dst_id)
    monkeypatch.setattr(settings, "user_media_quota_mb", (used_now + 40_000) / (1024 * 1024))
    insp_mix = client.post(
        "/api/import/inspect",
        files={"file": ("mixed.zcc", mixed_zcc.content, "application/octet-stream")},
        headers=headers_dst,
    ).json()
    commit_mix = client.post(
        "/api/import/commit",
        json={
            "staged_token": insp_mix["staged_token"],
            "default_conflict_strategy": "copy",
        },
        headers=headers_dst,
    )
    assert commit_mix.status_code == 200
    mix_res = commit_mix.json()
    assert len(mix_res["imported_worlds"]) == 1
    assert len(mix_res["imported_themes"]) == 1
    assert any("remaining media quota" in w for w in mix_res["warnings"])

    # 5. Malicious CSS/hex payload inside .zcc archive is rejected with 400
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        bad_theme = {
            "id": "thm_evil",
            "name": "Evil Theme",
            "config": {
                "colors": {
                    "bg_deep": "url(https://evil.invalid/x)",
                    "bg_panel": "#111621",
                    "bg_card": "#171e2c",
                    "border_subtle": "#252f42",
                    "accent_primary": "#f59e0b",
                    "accent_secondary": "#06b6d4",
                }
            },
        }
        zf.writestr("themes.json", json.dumps([bad_theme]))
    bad_inspect = client.post(
        "/api/import/inspect",
        files={"file": ("evil.zcc", bad_buf.getvalue(), "application/octet-stream")},
        headers=headers_dst,
    )
    assert bad_inspect.status_code == 400


def test_theme_security_clamping_sanitization_and_zcc_edge_cases(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory,
) -> None:
    """Cover audit findings: accent_error clamp, label sanitization, skip/ID-precedence, dedup, corrupt fallback."""
    from app.schemas.theme import ThemeRecord
    from app.services.import_export_service import _serialize_theme_for_zcc

    client, repo, _media_dir = api_env
    headers_a, user_a, _ = api_user_factory("audit_owner_a")
    headers_b, user_b, _ = api_user_factory("audit_owner_b")

    # 1. Protected accent_error: non-error hexes clamp to #f43f5e; built-in reds preserved
    cfg_spoof = BUILTIN_THEMES[0].config.model_copy(deep=True)
    cfg_spoof.colors.accent_error = "#10b981"
    created = client.post(
        "/api/themes",
        json={"name": "Safe Err", "config": cfg_spoof.model_dump()},
        headers=headers_a,
    )
    assert created.status_code == 201
    assert created.json()["config"]["colors"]["accent_error"] == "#f43f5e"

    cfg_red = BUILTIN_THEMES[1].config.model_copy(deep=True)
    assert cfg_red.colors.accent_error == "#e11d48"
    kept = client.post(
        "/api/themes",
        json={"name": "Crimson Err", "config": cfg_red.model_dump()},
        headers=headers_a,
    )
    assert kept.status_code == 201
    assert kept.json()["config"]["colors"]["accent_error"] == "#e11d48"

    # 2. Direct repository sanitization strips HTML tags and control characters
    sanitized_rec = repo.create_user_theme(
        user_a,
        name="  <b>Neon</b>\x07 Guild  ",
        description="<script>alert(1)</script>Warm\tNotes",
        config=ThemeConfig(),
    )
    assert sanitized_rec.name == "Neon Guild"
    assert sanitized_rec.description == "alert(1)Warm Notes"

    # 3. _serialize_theme_for_zcc refuses cross-tenant asset_id even if forced in config
    up_a = client.post(
        f"/api/themes/{created.json()['id']}/backgrounds/home_bg",
        files={"file": ("bg.png", _png_bytes(120, 120), "image/png")},
        headers=headers_a,
    )
    assert up_a.status_code == 200
    a_asset_id = up_a.json()["config"]["backgrounds"]["home_bg"]["image_asset_id"]
    evil_rec = ThemeRecord(
        id="thm_cross",
        name="Cross",
        description="",
        is_builtin=False,
        config=up_a.json()["config"],
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    media_out: dict[str, Path] = {}
    _serialize_theme_for_zcc(
        evil_rec, repo=repo, owner_id=user_b, media_sources=media_out, include_media=True
    )
    assert media_out == {}

    # 4. .zcc import: default_conflict_strategy="skip" imports non-conflicting themes & skips conflicting
    existing_b = repo.create_user_theme(user_b, name="Conflict Only", config=ThemeConfig())
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        shared_png = _png_bytes(160, 120, (70, 90, 140))
        zf.writestr("media/themes/shared.png", shared_png)
        zf.writestr("media/themes/corrupt.png", b"not-a-valid-image-payload")
        themes_payload = [
            {
                "id": existing_b.id,
                "name": "Conflict Only",
                "description": "",
                "config": ThemeConfig().model_dump(),
            },
            {
                "id": "",  # ID-less brand-new theme sharing image across 2 slots + 1 corrupt slot
                "name": "<i>Brand New Multi</i>",
                "description": "<b>Fresh</b> theme",
                "config": {
                    "backgrounds": {
                        "home_bg": {"fallback_color": "#111621", "bundled_image": "media/themes/shared.png"},
                        "campaign_chat_bg": {"fallback_color": "#111621", "bundled_image": "media/themes/shared.png"},
                        "campaign_left_pane_bg": {"fallback_color": "#111621", "bundled_image": "media/themes/corrupt.png"},
                    }
                },
            },
        ]
        zf.writestr("themes.json", json.dumps(themes_payload))

    insp = client.post(
        "/api/import/inspect",
        files={"file": ("audit_edge.zcc", zbuf.getvalue(), "application/octet-stream")},
        headers=headers_b,
    )
    assert insp.status_code == 200
    insp_data = insp.json()
    assert insp_data["themes"][1]["name"] == "Brand New Multi"
    assert insp_data["themes"][1]["description"] == "Fresh theme"
    assert any(c["incoming_id"] == existing_b.id for c in insp_data["conflicts"])

    commit_skip = client.post(
        "/api/import/commit",
        json={
            "staged_token": insp_data["staged_token"],
            "default_conflict_strategy": "skip",
        },
        headers=headers_b,
    )
    assert commit_skip.status_code == 200
    cs = commit_skip.json()
    assert len(cs["imported_themes"]) == 1  # Brand New Multi imported; Conflict Only skipped
    assert "Theme: Conflict Only" in cs["skipped_entities"]
    assert any("could not be processed" in w for w in cs["warnings"])

    imported_multi = repo.get_user_theme(user_b, cs["imported_themes"][0])
    a1 = imported_multi.config.backgrounds.home_bg.image_asset_id
    a2 = imported_multi.config.backgrounds.campaign_chat_bg.image_asset_id
    assert a1 is not None and a1 == a2  # deduplicated to a single media_assets row
    assert imported_multi.config.backgrounds.campaign_left_pane_bg.image_asset_id is None
    assert repo.count_theme_asset_references(user_b, a1) == 2

    # 5. ID-first conflict precedence on overwrite (ID match wins over another theme matching name)
    id_target = repo.create_user_theme(user_b, name="Original By ID", description="before", config=ThemeConfig())
    _name_decoy = repo.create_user_theme(user_b, name="Target Name", description="decoy", config=ThemeConfig())
    zbuf2 = io.BytesIO()
    with zipfile.ZipFile(zbuf2, "w") as zf:
        zf.writestr(
            "themes.json",
            json.dumps(
                [
                    {
                        "id": id_target.id,
                        "name": "Target Name",
                        "description": "updated by id",
                        "config": ThemeConfig().model_dump(),
                    },
                    {
                        "id": "",  # ID-less conflict matching name
                        "name": "Original By ID",
                        "description": "",
                        "config": ThemeConfig().model_dump(),
                    },
                ]
            ),
        )
    insp2 = client.post(
        "/api/import/inspect",
        files={"file": ("precedence.zcc", zbuf2.getvalue(), "application/octet-stream")},
        headers=headers_b,
    ).json()
    assert all(c["incoming_id"] for c in insp2["conflicts"])
    assert any(
        c["incoming_id"] == id_target.id and c["existing_id"] == id_target.id
        for c in insp2["conflicts"]
    )
    ow_res = client.post(
        "/api/import/commit",
        json={
            "staged_token": insp2["staged_token"],
            "conflict_strategies": {
                id_target.id: "overwrite",
                "Original By ID": "skip",
            },
        },
        headers=headers_b,
    )
    assert ow_res.status_code == 200
    assert repo.get_user_theme(user_b, id_target.id).description == "updated by id"
    assert a_asset_id != a1
