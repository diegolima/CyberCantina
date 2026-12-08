"""Regression tests for Phase 2B: AppDomainError hierarchy, pre-lock ownership, and error sanitization."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.db.repository import (
    CantinaRepository,
    ChapterBoundaryConflictError,
    CharacterAlreadyInBranchError,
    DuplicatePersonaItemError,
    ForbiddenMovementPlanError,
    LeafCharacterRemovalForbiddenError,
    SaveWorldValidationError,
)
from app.errors import (
    AppDomainError,
    DomainBadRequestError,
    DomainConflictError,
    DomainForbiddenError,
    DomainNotFoundError,
    DomainUnprocessableError,
)
from app.main import create_app
from app.routers import campaigns as campaigns_facade
from app.routers.campaign_routes import turn_streaming
from app.routers.campaign_routes.guards import owned_campaign_turn_lock
from app.routers.campaign_routes.schemas_and_gate import campaign_turn_gate
from app.routers.campaign_routes.turn_exec.phase5_dispatch import execute_retry_turn_phase5
from app.schemas.turn import TurnSubmitRequest
from tests.factories import seed_minimal_scenario


def test_app_domain_error_hierarchy_and_str() -> None:
    """Verify AppDomainError subclasses, legacy stdlib compatibility, and unquoted KeyError strings."""
    bad_req = DomainBadRequestError("Invalid choice.", internal_detail="secret_row")
    assert isinstance(bad_req, ValueError)
    assert isinstance(bad_req, AppDomainError)
    assert bad_req.status_code == 400

    forbidden = DomainForbiddenError("GM Mode required.")
    assert isinstance(forbidden, PermissionError)
    assert forbidden.status_code == 403

    not_found = DomainNotFoundError("Campaign not found.", internal_detail="pk_secret_99")
    assert isinstance(not_found, KeyError)
    assert not_found.status_code == 404
    assert str(not_found) == "Campaign not found."
    assert "pk_secret_99" not in str(not_found)

    conflict = DomainConflictError("Conflict detected.")
    assert isinstance(conflict, ValueError)
    assert conflict.status_code == 409

    unprocessable = DomainUnprocessableError("Invalid entity.")
    assert isinstance(unprocessable, ValueError)
    assert unprocessable.status_code == 422

    # Reparented domain exceptions keep dual inheritance & safe public defaults
    assert isinstance(ForbiddenMovementPlanError("locked"), DomainForbiddenError)
    assert isinstance(CharacterAlreadyInBranchError("dup"), DomainConflictError)
    leaf_err = LeafCharacterRemovalForbiddenError()
    assert isinstance(leaf_err, DomainConflictError)
    assert leaf_err.public_detail == "Only characters added on the active leaf turn can be removed."
    assert isinstance(DuplicatePersonaItemError("dup"), DomainConflictError)
    assert isinstance(ChapterBoundaryConflictError("overlap"), DomainConflictError)
    save_err = SaveWorldValidationError("Safe user message")
    assert isinstance(save_err, DomainBadRequestError)
    assert save_err.user_message == "Safe user message"
    assert save_err.public_detail == "Safe user message"


def test_app_domain_error_handler_isolates_internal_detail(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """FastAPI's AppDomainError handler returns curated JSON and logs sanitized internal_detail only server-side."""
    ephemeral_app = create_app()

    @ephemeral_app.get("/api/_test/domain-error")
    def _raise_domain_error() -> None:
        raise DomainConflictError(
            "Safe public detail.",
            internal_detail="INTERNAL_DB_ROW_999\nFORGED_LOG",
        )

    client = TestClient(ephemeral_app)
    with caplog.at_level("WARNING", logger="app.main"):
        resp = client.get("/api/_test/domain-error")

    assert resp.status_code == 409
    assert resp.json() == {"detail": "Safe public detail."}
    assert "INTERNAL_DB_ROW_999" not in resp.text
    assert any("INTERNAL_DB_ROW_999 FORGED_LOG" in rec.message for rec in caplog.records)


def test_prelock_ownership_rejection_allocates_zero_locks(
    api_env: tuple[TestClient, CantinaRepository, Path],
    api_user_factory: Callable[..., tuple[dict[str, str], str, str]],
) -> None:
    """Unowned or nonexistent campaign IDs must be rejected before allocating campaign_turn_gate._locks."""
    client, repo, _media_dir = api_env
    scenario = seed_minimal_scenario(repo)
    other_headers, _other_uid, _other_tok = api_user_factory("intruder_user")

    owner_id = scenario.user.id
    camp_id = scenario.campaign.id
    turn_id = scenario.campaign.active_leaf_turn_id or "turn_root"
    char_id = scenario.character.id
    loc_id = scenario.world.locations[0].id

    from app.auth import generate_session_token

    owner_raw, owner_hash = generate_session_token()
    repo.create_session(session_id_hash=owner_hash, user_id=owner_id)
    owner_headers = {"Authorization": f"Bearer {owner_raw}"}

    # Sanity check: unrelated non-owner cannot mutate or trigger locks for either missing or owner's campaign
    requests_spec: list[tuple[str, str, dict[str, object] | None, dict[str, str]]] = [
        ("POST", "/api/campaigns/{cid}/characters", {"character_id": char_id}, other_headers),
        ("POST", "/api/campaigns/{cid}/checkout", {"turn_id": turn_id}, other_headers),
        ("DELETE", "/api/campaigns/{cid}/turns/last", None, other_headers),
        ("POST", "/api/campaigns/{cid}/chapters", {"end_turn_id": turn_id}, other_headers),
        ("PATCH", "/api/campaigns/{cid}/chapters/ch_missing", {"title": "Hacked"}, other_headers),
        ("POST", "/api/campaigns/{cid}/chapters/ch_missing/generate/stream", {}, other_headers),
        ("POST", "/api/campaigns/{cid}/gm/movement-proposals/prop_1/confirm", {}, other_headers),
        ("PATCH", "/api/campaigns/{cid}/gm/movement-proposals/prop_1", {"status": "cancelled"}, other_headers),
        ("POST", f"/api/campaigns/{{cid}}/turns/{turn_id}/delete-subtree", {}, other_headers),
        ("POST", "/api/campaigns/{cid}/persona-items", {"item": "Key", "action": "add", "target": "inventory"}, other_headers),
        ("POST", "/api/campaigns/{cid}/save-world", {"mode": "save_as", "name": "Stolen World"}, other_headers),
        ("POST", "/api/campaigns/{cid}/parties/party_1/location-override", {"location_id": loc_id}, other_headers),
        ("POST", "/api/campaigns/{cid}/turns", {"user_message": "Intrude"}, other_headers),
        ("POST", f"/api/campaigns/{{cid}}/turns/{turn_id}/retry-phase5", None, other_headers),
    ]

    campaign_turn_gate._locks.clear()

    # 1. Cross-user requests against owner's campaign + nonexistent campaign
    for target_cid, hdrs in ((camp_id, other_headers), ("nonexistent_camp_xyz", owner_headers)):
        for method, path_tpl, body, _default_hdrs in requests_spec:
            url = path_tpl.format(cid=target_cid)
            resp = client.request(method, url, json=body, headers=hdrs)
            assert resp.status_code == 404, f"{method} {url} returned {resp.status_code}: {resp.text}"
            assert dict(campaign_turn_gate._locks) == {}, f"{method} {url} allocated lock on rejected campaign!"

        # Streaming endpoints reject cleanly without touching campaign_turn_gate._locks
        sse_resp = client.post(
            f"/api/campaigns/{target_cid}/turns/stream",
            json={"user_message": "Intrude"},
            headers=hdrs,
        )
        assert sse_resp.status_code == 200
        assert "event: error" in sse_resp.text
        assert "Campaign or required entity not found." in sse_resp.text
        assert dict(campaign_turn_gate._locks) == {}, "/turns/stream allocated lock on rejected campaign!"


async def test_owned_campaign_turn_lock_rereads_fresh_campaign_state(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """owned_campaign_turn_lock must re-read CampaignRecord after acquiring lock, seeing updates & deletions."""
    scenario = seed_minimal_scenario(empty_repo)
    camp_id = scenario.campaign.id
    owner_id = scenario.user.id
    monkeypatch.setattr(campaigns_facade, "get_repo", lambda: empty_repo)

    # Case 1: campaign active_leaf_turn_id advances while coroutine waits on lock
    lock = campaign_turn_gate.lock_for(camp_id)
    await lock.acquire()
    captured: list[str | None] = []

    async def _enter_lock() -> None:
        async with owned_campaign_turn_lock(camp_id, owner_id) as (_repo, fresh_campaign):
            captured.append(fresh_campaign.active_leaf_turn_id)

    task = asyncio.create_task(_enter_lock())
    await asyncio.sleep(0.02)
    assert captured == []

    with empty_repo._connect() as conn:
        conn.execute(
            "UPDATE campaigns SET active_leaf_turn_id = ? WHERE id = ?",
            ("turn_advanced_while_locked", camp_id),
        )
        conn.commit()
    lock.release()
    await task
    assert captured == ["turn_advanced_while_locked"]

    # Case 2: campaign is deleted while coroutine waits on lock -> DomainNotFoundError
    await lock.acquire()
    deleted_task = asyncio.create_task(_enter_lock())
    await asyncio.sleep(0.02)
    empty_repo.delete_campaign(camp_id, owner_id=owner_id)
    lock.release()
    with pytest.raises(DomainNotFoundError) as exc_info:
        await deleted_task
    assert exc_info.value.status_code == 404


async def test_facade_monkeypatch_seams_honored(
    empty_repo: CantinaRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Patching campaigns.campaign_turn_gate and campaigns.get_repo applies to guards, turn_streaming, and retry-phase5."""
    scenario = seed_minimal_scenario(empty_repo)
    camp_id = scenario.campaign.id
    turn_id = scenario.campaign.active_leaf_turn_id or ""

    class _SpyGate:
        def __init__(self) -> None:
            self.locked_ids: list[str] = []
            self._locks: dict[str, asyncio.Lock] = {}

        def lock_for(self, cid: str) -> asyncio.Lock:
            self.locked_ids.append(cid)
            return self._locks.setdefault(cid, asyncio.Lock())

    spy_gate = _SpyGate()
    get_repo_calls = 0

    def _spy_get_repo() -> CantinaRepository:
        nonlocal get_repo_calls
        get_repo_calls += 1
        return empty_repo

    monkeypatch.setattr(campaigns_facade, "campaign_turn_gate", spy_gate)
    monkeypatch.setattr(campaigns_facade, "get_repo", _spy_get_repo)

    # 1. Endpoint using guards.owned_campaign_turn_lock
    res = await campaigns_facade.checkout_campaign_branch(
        camp_id,
        campaigns_facade.BranchCheckoutRequest(turn_id=turn_id),
        current_user=scenario.user,
    )
    assert res.campaign.id == camp_id
    assert camp_id in spy_gate.locked_ids
    assert get_repo_calls >= 2

    # 2. Streaming sync endpoint using turn_streaming.resolve_turn_attr
    spy_gate.locked_ids.clear()
    bundle = await turn_streaming.submit_campaign_turn_sync(
        camp_id,
        TurnSubmitRequest(user_message="", narrative_mode="describe"),
        current_user=scenario.user,
    )
    assert bundle.campaign.id == camp_id
    assert camp_id in spy_gate.locked_ids

    # 3. Retry Phase 5 using phase5_dispatch.resolve_turn_attr
    spy_gate.locked_ids.clear()
    retry_bundle = await execute_retry_turn_phase5(
        camp_id,
        bundle.campaign.active_leaf_turn_id or turn_id,
        scenario.user,
    )
    assert retry_bundle.campaign.id == camp_id
    assert camp_id in spy_gate.locked_ids


def test_negative_raw_exception_details_never_leak(
    api_env: tuple[TestClient, CantinaRepository, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Raw KeyError/ValueError/PermissionError strings from repository calls never reach HTTP responses."""
    client, repo, _media_dir = api_env
    scenario = seed_minimal_scenario(repo)
    camp_id = scenario.campaign.id

    from app.auth import generate_session_token

    raw_tok, tok_hash = generate_session_token()
    repo.create_session(session_id_hash=tok_hash, user_id=scenario.user.id)
    headers = {"Authorization": f"Bearer {raw_tok}"}

    class _ExplodingRepo:
        def __getattr__(self, name: str) -> object:
            return getattr(repo, name)

        def delete_last_turn(self, *_args: object, **_kwargs: object) -> None:
            raise ValueError("INTERNAL_SQLITE_CONSTRAINT_SECRET")

        def checkout_turn_branch(self, *_args: object, **_kwargs: object) -> None:
            raise KeyError("INTERNAL_ROW_PK_SECRET")

        def toggle_campaign_item_equip(self, *_args: object, **_kwargs: object) -> None:
            raise PermissionError("INTERNAL_POLICY_SECRET")

        def mutate_campaign_persona_item(self, *_args: object, **_kwargs: object) -> None:
            raise ValueError("INTERNAL_PERSONA_SECRET")

        def update_campaign_world_settings(self, *_args: object, **_kwargs: object) -> None:
            raise ValueError("INTERNAL_SETTINGS_SECRET")

        def update_campaign_chapter_content(self, *_args: object, **_kwargs: object) -> None:
            raise ValueError("INTERNAL_CHAPTER_SECRET")

        def update_turn_bookmark(self, *_args: object, **_kwargs: object) -> None:
            raise ValueError("INTERNAL_BOOKMARK_SECRET")

    monkeypatch.setattr(campaigns_facade, "get_repo", lambda: SimpleNamespace(
        **{
            name: getattr(_ExplodingRepo(), name)
            for name in (
                "get_campaign",
                "get_campaign_state_bundle",
                "delete_last_turn",
                "checkout_turn_branch",
                "toggle_campaign_item_equip",
                "mutate_campaign_persona_item",
                "update_campaign_world_settings",
                "update_campaign_chapter_content",
                "update_turn_bookmark",
            )
        }
    ))

    cases = [
        ("DELETE", f"/api/campaigns/{camp_id}/turns/last", None, 400, "Cannot delete the requested turn."),
        ("POST", f"/api/campaigns/{camp_id}/checkout", {"turn_id": "t_x"}, 404, "Campaign or turn not found."),
        (
            "POST",
            f"/api/campaigns/{camp_id}/item-equip",
            {"item": "Dagger", "action": "equip"},
            403,
            "Action requires GM Mode.",
        ),
        (
            "POST",
            f"/api/campaigns/{camp_id}/persona-items",
            {"item": "Key", "action": "add", "target": "inventory"},
            400,
            "Invalid persona item update request.",
        ),
        (
            "PATCH",
            f"/api/campaigns/{camp_id}/world-settings",
            {"unlock_lore": True},
            400,
            "Invalid campaign world settings update.",
        ),
        (
            "PATCH",
            f"/api/campaigns/{camp_id}/chapters/ch_1",
            {"title": "X"},
            400,
            "Invalid chapter content update.",
        ),
        (
            "PATCH",
            f"/api/campaigns/{camp_id}/turns/{scenario.campaign.active_leaf_turn_id}/bookmark",
            {"is_bookmarked": True},
            400,
            "Invalid turn bookmark update.",
        ),
    ]

    for method, url, body, expected_status, expected_detail in cases:
        resp = client.request(method, url, json=body, headers=headers)
        assert resp.status_code == expected_status, f"{method} {url}: {resp.status_code} {resp.text}"
        assert resp.json()["detail"] == expected_detail
        assert "SECRET" not in resp.text
