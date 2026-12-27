"""Authentication, passkeys, user profiles, and admin user management router."""

from __future__ import annotations

import logging
from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.auth import (
    create_passkey_authentication_challenge,
    create_passkey_registration_challenge,
    extract_raw_token,
    generate_random_password,
    get_current_user,
    get_optional_user,
    hash_password,
    hash_session_token,
    require_admin,
    resolve_rp_id_and_origin,
    verify_passkey_authentication,
    verify_passkey_registration,
    verify_password,
)
from app.config import settings
from app.db.repos.base import utc_now_iso
from app.db.seed import seed_showcase_for_user
from app.db.seed_catalog import (
    SHOWCASE_CHARACTER_SEED_KEY,
    SHOWCASE_CHARACTER_SEED_VERSION,
    SHOWCASE_WORLD_SEED_KEY,
    SHOWCASE_WORLD_SEED_VERSION,
)
from app.dependencies import (
    attach_user_media_stats,
    clear_session_cookie,
    get_repo,
    get_user_media_lock,
    issue_session_response,
)
from app.providers.seeder import auto_provision_webgpu_for_user
from app.routers.error_boundary import http_error_boundary
from app.schemas.admin_messages import PublicAdminMessage
from app.schemas.auth import (
    AdminChangeUsernameRequest,
    AdminCreateUserRequest,
    AdminResetPasswordResponse,
    AuthSessionResponse,
    AuthStatusResponse,
    ChangePasswordRequest,
    InitialSetupRequest,
    LoginRequest,
    PasskeyDeleteRequest,
    PasskeyLoginFinishRequest,
    PasskeyLoginStartRequest,
    PasskeyLoginStartResponse,
    PasskeyRegisterFinishRequest,
    PasskeyRegisterStartRequest,
    PasskeyRegisterStartResponse,
    ProfileDeleteAccountRequest,
    ProfileResetDataRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    RestoreDefaultsResponse,
    UserProfile,
)
from app.security.log_sanitize import sanitize_log_value
from app.security.rate_limit import (
    clear_rate_limit_key,
    enforce_rate_limit,
    record_rate_limit_hit,
)
from app.security.transport import resolve_client_ip

logger = logging.getLogger("cybercantina.routers.auth")
router = APIRouter(tags=["auth"])


def _client_ip(request: Request) -> str:
    return resolve_client_ip(
        request.headers, request.client.host if request.client else None
    )


@router.get("/api/auth/status", response_model=AuthStatusResponse)
def get_auth_status(
    current_user: UserProfile | None = Depends(get_optional_user),
) -> AuthStatusResponse:
    repo = get_repo()
    user_count = repo.count_users()
    setup_required = user_count == 0
    single_user_mode = repo.is_single_user_passwordless_mode()
    login_messages: list[PublicAdminMessage] = []
    if not setup_required and not single_user_mode:
        login_messages = [
            PublicAdminMessage.model_validate(row)
            for row in repo.list_visible_admin_messages("login", utc_now_iso())
        ]
    return AuthStatusResponse(
        setup_required=setup_required,
        single_user_mode=single_user_mode,
        authenticated=current_user is not None,
        allow_self_registration=bool(settings.allow_self_registration),
        inactive_user_purge_days=settings.inactive_user_purge_days,
        login_messages=login_messages,
        user=attach_user_media_stats(repo, current_user) if current_user else None,
    )


@router.post("/api/auth/setup", response_model=AuthSessionResponse)
def initial_setup(
    req: InitialSetupRequest,
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    enforce_rate_limit("auth_setup_ip", _client_ip(request))
    repo = get_repo()
    if repo.count_users() > 0:
        raise HTTPException(
            status_code=403,
            detail="Initial setup has already been completed.",
        )

    clean_username = req.username.strip()
    if not clean_username:
        raise HTTPException(status_code=400, detail="Username is required.")

    if not req.password and not req.confirm_blank_password:
        raise HTTPException(
            status_code=400,
            detail=(
                "Leaving the admin user's password blank will disable multi-user support. "
                "Please confirm to proceed."
            ),
        )

    pwd_hash = hash_password(req.password) if req.password else None
    with http_error_boundary(
        bad_request_detail="Invalid initial setup request.",
    ):
        admin_user = repo.create_user(
            username=clean_username,
            display_name=req.display_name or clean_username,
            password_hash=pwd_hash,
            role="admin",
        )

    repo.claim_unowned_entities(admin_user.id)
    seed_showcase_for_user(repo, admin_user.id, restore_missing_only=True)
    logger.info(
        "Initial setup completed for admin user '%s'",
        sanitize_log_value(admin_user.username),
    )
    return issue_session_response(repo, admin_user, request, response)


@router.post("/api/auth/login", response_model=AuthSessionResponse)
def login_with_password(
    req: LoginRequest,
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    client_ip = _client_ip(request)
    norm_username = req.username.strip().lower()
    enforce_rate_limit("auth_login_ip", client_ip)
    enforce_rate_limit(
        "auth_login_user_fail",
        norm_username,
        record_hit=False,
        detail="Too many failed login attempts for this account. Please wait and try again.",
    )
    repo = get_repo()
    try:
        user = repo.get_user_by_username(req.username)
    except KeyError as exc:
        record_rate_limit_hit("auth_login_user_fail", norm_username)
        raise HTTPException(
            status_code=401, detail="Invalid username or password."
        ) from exc

    pwd_hash = repo.get_user_password_hash(user.id)
    if pwd_hash is None:
        if repo.is_single_user_passwordless_mode():
            clear_rate_limit_key("auth_login_user_fail", norm_username)
            return issue_session_response(repo, user, request, response)
        record_rate_limit_hit("auth_login_user_fail", norm_username)
        raise HTTPException(
            status_code=401,
            detail="Password login is not configured for this account. Use a passkey or contact an administrator.",
        )

    if not verify_password(req.password, pwd_hash):
        record_rate_limit_hit("auth_login_user_fail", norm_username)
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    clear_rate_limit_key("auth_login_user_fail", norm_username)
    return issue_session_response(repo, user, request, response)


@router.post("/api/auth/register", response_model=AuthSessionResponse)
def register_user(
    req: RegisterRequest,
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    enforce_rate_limit("auth_register_ip", _client_ip(request))
    repo = get_repo()
    if repo.count_users() == 0:
        raise HTTPException(
            status_code=400,
            detail="Complete initial administrator setup before registering accounts.",
        )
    if repo.is_single_user_passwordless_mode():
        raise HTTPException(
            status_code=403,
            detail="Multi-user support is disabled while the admin account has no password.",
        )
    if not settings.allow_self_registration:
        raise HTTPException(
            status_code=403,
            detail="Self-registration is currently disabled by the server administrator.",
        )
    if not req.password:
        raise HTTPException(
            status_code=400,
            detail="A password is required for new user accounts.",
        )

    pwd_hash = hash_password(req.password)
    with http_error_boundary(
        bad_request_detail="Invalid user registration request.",
    ):
        user = repo.create_user(
            username=req.username,
            display_name=req.display_name or req.username,
            password_hash=pwd_hash,
            role="user",
        )

    auto_provision_webgpu_for_user(repo, user.id, settings)
    seed_showcase_for_user(repo, user.id)
    logger.info("Registered new user '%s'", sanitize_log_value(user.username))
    return issue_session_response(repo, user, request, response)


@router.post("/api/auth/logout")
def logout_user(
    request: Request,
    response: Response,
    raw_token: str | None = Depends(extract_raw_token),
) -> dict[str, str]:
    repo = get_repo()
    if raw_token:
        repo.delete_session(hash_session_token(raw_token))
    clear_session_cookie(response, request)
    return {"status": "logged_out"}


@router.post("/api/auth/passkey/login/start", response_model=PasskeyLoginStartResponse)
def start_passkey_login(
    req: PasskeyLoginStartRequest,
    request: Request,
) -> PasskeyLoginStartResponse:
    enforce_rate_limit("auth_passkey_ip", _client_ip(request))
    repo = get_repo()
    rp_id, origin = resolve_rp_id_and_origin(request)
    allowed_ids: list[str] | None = None
    target_user_id: str | None = None

    if req.username and req.username.strip():
        try:
            user = repo.get_user_by_username(req.username.strip())
        except KeyError as exc:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Unable to start passkey sign-in for the supplied username. "
                    "Try password sign-in or discoverable passkey login."
                ),
            ) from exc
        if not user.passkeys:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Unable to start passkey sign-in for the supplied username. "
                    "Try password sign-in or discoverable passkey login."
                ),
            )
        allowed_ids = [pk.id for pk in user.passkeys]
        target_user_id = user.id

    challenge_id, options = create_passkey_authentication_challenge(
        rp_id=rp_id,
        origin=origin,
        allowed_credential_ids=allowed_ids,
        user_id=target_user_id,
    )
    return PasskeyLoginStartResponse(challenge_id=challenge_id, options=options)


@router.post("/api/auth/passkey/login/finish", response_model=AuthSessionResponse)
def finish_passkey_login(
    req: PasskeyLoginFinishRequest,
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    enforce_rate_limit("auth_passkey_ip", _client_ip(request))
    repo = get_repo()
    cred_id = str(req.credential.get("id", "")).strip()
    if not cred_id:
        raise HTTPException(status_code=400, detail="Missing credential ID in assertion.")

    try:
        _pk_info, user_id, pub_key_bytes, sign_count = repo.get_passkey_record(cred_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=401, detail="Passkey credential not recognized."
        ) from exc

    try:
        new_sign_count = verify_passkey_authentication(
            challenge_id=req.challenge_id,
            credential_payload=req.credential,
            credential_public_key=pub_key_bytes,
            credential_current_sign_count=sign_count,
        )
    except Exception as exc:
        logger.warning(
            "Passkey authentication verification failed: %s",
            sanitize_log_value(exc),
        )
        raise HTTPException(
            status_code=401, detail="Passkey verification failed."
        ) from exc

    repo.update_passkey_sign_count(cred_id, new_sign_count)
    user = repo.get_user_by_id(user_id)
    return issue_session_response(repo, user, request, response)


@router.get("/api/profile", response_model=UserProfile)
def get_my_profile(
    current_user: UserProfile = Depends(get_current_user),
) -> UserProfile:
    return attach_user_media_stats(get_repo(), current_user)


@router.put("/api/profile", response_model=UserProfile)
def update_my_profile(
    req: ProfileUpdateRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> UserProfile:
    repo = get_repo()
    with http_error_boundary(
        bad_request_detail="Invalid profile update.",
    ):
        return repo.update_user_display_name(current_user.id, req.display_name)


@router.post("/api/profile/password", response_model=AuthStatusResponse)
def change_my_password(
    req: ChangePasswordRequest,
    current_user: UserProfile = Depends(get_current_user),
    raw_token: str | None = Depends(extract_raw_token),
) -> AuthStatusResponse:
    enforce_rate_limit("profile_sensitive_user", current_user.id)
    repo = get_repo()
    existing_hash = repo.get_user_password_hash(current_user.id)

    if existing_hash is not None:
        if not verify_password(req.current_password, existing_hash):
            raise HTTPException(
                status_code=400,
                detail="Current password confirmation failed.",
            )

    if not req.new_password:
        if current_user.role != "admin":
            raise HTTPException(
                status_code=400,
                detail="Standard user accounts cannot have a blank password.",
            )
        if repo.count_users() > 1:
            raise HTTPException(
                status_code=400,
                detail="Admin accounts cannot have a blank password while other users exist in the system.",
            )
        if not req.confirm_blank_password:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Leaving the admin user's password blank will disable multi-user support. "
                    "Please confirm to proceed."
                ),
            )
        new_hash = None
    else:
        new_hash = hash_password(req.new_password)

    with http_error_boundary(
        bad_request_detail="Invalid password update.",
    ):
        updated_user = repo.update_user_password_hash(current_user.id, new_hash)

    keep_hash = hash_session_token(raw_token) if raw_token else None
    repo.delete_all_user_sessions(current_user.id, except_session_hash=keep_hash)

    return AuthStatusResponse(
        setup_required=False,
        single_user_mode=repo.is_single_user_passwordless_mode(),
        authenticated=True,
        user=updated_user,
    )


@router.post(
    "/api/profile/passkeys/register/start",
    response_model=PasskeyRegisterStartResponse,
)
def start_passkey_registration(
    req: PasskeyRegisterStartRequest,
    request: Request,
    current_user: UserProfile = Depends(get_current_user),
) -> PasskeyRegisterStartResponse:
    enforce_rate_limit("profile_sensitive_user", current_user.id)
    repo = get_repo()
    existing_hash = repo.get_user_password_hash(current_user.id)
    if existing_hash is None:
        raise HTTPException(
            status_code=400,
            detail="Set an account password before registering or renewing passkeys.",
        )
    if not verify_password(req.current_password, existing_hash):
        raise HTTPException(
            status_code=400,
            detail="Current password confirmation failed.",
        )

    if req.replace_credential_id:
        owned_ids = {pk.id for pk in current_user.passkeys}
        if req.replace_credential_id not in owned_ids:
            raise HTTPException(
                status_code=404,
                detail=f"Passkey '{req.replace_credential_id}' not found on your account.",
            )

    rp_id, origin = resolve_rp_id_and_origin(request)
    challenge_id, options = create_passkey_registration_challenge(
        user=current_user,
        rp_id=rp_id,
        origin=origin,
        friendly_name=req.friendly_name,
        replace_credential_id=req.replace_credential_id,
    )
    return PasskeyRegisterStartResponse(challenge_id=challenge_id, options=options)


@router.post("/api/profile/passkeys/register/finish", response_model=UserProfile)
def finish_passkey_registration(
    req: PasskeyRegisterFinishRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> UserProfile:
    repo = get_repo()
    try:
        (
            pending,
            cred_id_b64,
            pub_key_bytes,
            sign_count,
            aaguid,
            transports,
        ) = verify_passkey_registration(
            challenge_id=req.challenge_id,
            credential_payload=req.credential,
        )
    except Exception as exc:
        logger.warning(
            "Passkey registration verification failed: %s",
            sanitize_log_value(exc),
        )
        raise HTTPException(
            status_code=400,
            detail="Passkey registration verification failed.",
        ) from exc

    if pending.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Passkey challenge user mismatch.")

    repo.add_passkey(
        credential_id=cred_id_b64,
        user_id=current_user.id,
        friendly_name=pending.friendly_name,
        public_key=pub_key_bytes,
        sign_count=sign_count,
        transports=transports,
        aaguid=aaguid,
        replace_credential_id=pending.replace_credential_id,
    )
    return repo.get_user_by_id(current_user.id)


@router.post("/api/profile/passkeys/{credential_id}/delete", response_model=UserProfile)
def delete_my_passkey(
    credential_id: str,
    req: PasskeyDeleteRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> UserProfile:
    enforce_rate_limit("profile_sensitive_user", current_user.id)
    repo = get_repo()
    existing_hash = repo.get_user_password_hash(current_user.id)
    if existing_hash is not None and not verify_password(
        req.current_password, existing_hash
    ):
        raise HTTPException(
            status_code=400,
            detail="Current password confirmation failed.",
        )
    with http_error_boundary(
        not_found_detail="Passkey not found.",
    ):
        repo.delete_passkey(current_user.id, credential_id)
    return repo.get_user_by_id(current_user.id)


@router.post("/api/profile/reset-data")
def reset_my_data(
    req: ProfileResetDataRequest,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, str]:
    enforce_rate_limit("profile_sensitive_user", current_user.id)
    repo = get_repo()
    pwd_hash = repo.get_user_password_hash(current_user.id)
    if pwd_hash is not None and not verify_password(req.current_password, pwd_hash):
        raise HTTPException(
            status_code=400,
            detail="Current password confirmation failed.",
        )
    repo.reset_user_data(current_user.id)
    logger.info("Reset all data for user '%s'", sanitize_log_value(current_user.username))
    return {
        "status": "ok",
        "message": "All user data (characters, worlds, and campaigns) has been reset.",
    }


@router.post("/api/profile/restore-defaults", response_model=RestoreDefaultsResponse)
def restore_default_assets(
    current_user: UserProfile = Depends(get_current_user),
) -> RestoreDefaultsResponse:
    """Restore deleted default showcase assets ('The Green Lie' / 'Yulia Halim') without overwriting existing copies."""
    repo = get_repo()
    with get_user_media_lock(current_user.id):
        res = seed_showcase_for_user(
            repo, current_user.id, restore_missing_only=True
        )
    rw = res["restored_world"]
    rc = res["restored_character"]
    if rw and rc:
        msg = "Restored default world 'The Green Lie' and character 'Yulia Halim'."
    elif rw:
        msg = (
            "Restored default world 'The Green Lie'. "
            "Skipped 'Yulia Halim' because an active copy (or edited version) already exists."
        )
    elif rc:
        msg = (
            "Restored default character 'Yulia Halim'. "
            "Skipped 'The Green Lie' because an active copy (or edited version) already exists."
        )
    else:
        msg = (
            "Nothing restored — 'The Green Lie' and 'Yulia Halim' "
            "(or edited versions) already exist in your library."
        )

    outdated_defaults: list[str] = []
    if res["skipped_world"] or res["skipped_character"]:
        conn = repo._connect()
        try:
            if res["skipped_world"]:
                w_ver_row = conn.execute(
                    """
                    SELECT seed_version FROM worlds
                    WHERE owner_id = ? AND seed_key = ? AND pending_deletion = 0
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (current_user.id, SHOWCASE_WORLD_SEED_KEY),
                ).fetchone()
                if w_ver_row and int(w_ver_row["seed_version"] or 0) < SHOWCASE_WORLD_SEED_VERSION:
                    outdated_defaults.append("The Green Lie")
            if res["skipped_character"]:
                c_ver_row = conn.execute(
                    """
                    SELECT seed_version FROM characters
                    WHERE owner_id = ? AND seed_key = ? AND pending_deletion = 0
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (current_user.id, SHOWCASE_CHARACTER_SEED_KEY),
                ).fetchone()
                if c_ver_row and int(c_ver_row["seed_version"] or 0) < SHOWCASE_CHARACTER_SEED_VERSION:
                    outdated_defaults.append("Yulia Halim")
        finally:
            conn.close()
    if outdated_defaults:
        joined = " and ".join(outdated_defaults)
        msg += f" Update available for {joined} — use the Update button in the Worlds or Characters library."
    return RestoreDefaultsResponse(
        restored_world=rw,
        restored_character=rc,
        skipped_world=res["skipped_world"],
        skipped_character=res["skipped_character"],
        message=msg,
    )


@router.delete("/api/profile")
@router.post("/api/profile/delete")
def delete_my_account(
    req: ProfileDeleteAccountRequest,
    request: Request,
    response: Response,
    current_user: UserProfile = Depends(get_current_user),
) -> dict[str, str]:
    enforce_rate_limit("profile_sensitive_user", current_user.id)
    repo = get_repo()
    if current_user.role == "admin":
        if repo.count_admin_users() <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot delete the only remaining administrator account. At least 1 admin user must remain in the system.",
            )
    pwd_hash = repo.get_user_password_hash(current_user.id)
    if pwd_hash is not None and not verify_password(req.current_password, pwd_hash):
        raise HTTPException(
            status_code=400,
            detail="Current password confirmation failed.",
        )
    repo.delete_user(current_user.id)
    clear_session_cookie(response, request)
    logger.info("Deleted account for user '%s'", sanitize_log_value(current_user.username))
    return {"status": "deleted"}


# ------------------------------------------------------------------
# Admin Area Endpoints
# ------------------------------------------------------------------


@router.get("/api/admin/users", response_model=list[UserProfile])
def admin_list_users(
    q: str | None = None,
    _admin: UserProfile = Depends(require_admin),
) -> list[UserProfile]:
    repo = get_repo()
    return [attach_user_media_stats(repo, u) for u in repo.list_users(search_query=q)]


@router.post("/api/admin/users", response_model=UserProfile)
def admin_create_user(
    req: AdminCreateUserRequest,
    _admin: UserProfile = Depends(require_admin),
) -> UserProfile:
    repo = get_repo()
    if repo.is_single_user_passwordless_mode():
        raise HTTPException(
            status_code=403,
            detail="Cannot create additional users while the admin account has a blank password.",
        )
    if not req.password:
        raise HTTPException(
            status_code=400,
            detail="A password is required when creating a user account.",
        )
    pwd_hash = hash_password(req.password)
    with http_error_boundary(
        bad_request_detail="Invalid user creation request.",
    ):
        created = repo.create_user(
            username=req.username,
            display_name=req.display_name or req.username,
            password_hash=pwd_hash,
            role=req.role,
        )
    if created.role == "user":
        auto_provision_webgpu_for_user(repo, created.id, settings)
    seed_showcase_for_user(repo, created.id)
    return created


@router.put("/api/admin/users/{user_id}/username", response_model=UserProfile)
def admin_change_username(
    user_id: str,
    req: AdminChangeUsernameRequest,
    _admin: UserProfile = Depends(require_admin),
) -> UserProfile:
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="User not found.",
        bad_request_detail="Invalid username update.",
    ):
        return repo.update_user_username(user_id, req.username)


@router.post(
    "/api/admin/users/{user_id}/reset-password",
    response_model=AdminResetPasswordResponse,
)
def admin_reset_user_password(
    user_id: str,
    admin_user: UserProfile = Depends(require_admin),
    raw_token: str | None = Depends(extract_raw_token),
) -> AdminResetPasswordResponse:
    repo = get_repo()
    generated_pwd = generate_random_password(16)
    pwd_hash = hash_password(generated_pwd)
    with http_error_boundary(
        not_found_detail="User not found.",
        bad_request_detail="Invalid password reset request.",
    ):
        updated = repo.update_user_password_hash(user_id, pwd_hash)

    keep_hash = (
        hash_session_token(raw_token)
        if (raw_token and user_id == admin_user.id)
        else None
    )
    repo.delete_all_user_sessions(user_id, except_session_hash=keep_hash)
    return AdminResetPasswordResponse(
        user=updated,
        generated_password=generated_pwd,
    )


@router.delete("/api/admin/users/{user_id}")
def admin_delete_user(
    user_id: str,
    request: Request,
    response: Response,
    admin_user: UserProfile = Depends(require_admin),
) -> dict[str, str]:
    repo = get_repo()
    with http_error_boundary(
        not_found_detail="User not found.",
    ):
        target_user = repo.get_user_by_id(user_id)

    if target_user.role == "admin":
        if repo.count_admin_users() <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot delete the only remaining administrator account. At least 1 admin user must remain in the system.",
            )

    repo.delete_user(user_id)
    if user_id == admin_user.id:
        clear_session_cookie(response, request)
    return {"status": "deleted", "user_id": user_id}
