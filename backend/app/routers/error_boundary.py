"""Shared non-campaign router error translation boundary."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from app.errors import (
    AppDomainError,
    DomainBadRequestError,
    DomainConflictError,
    DomainForbiddenError,
    DomainNotFoundError,
    DomainUnprocessableError,
)


@contextmanager
def http_error_boundary(
    *,
    not_found_detail: str = "Resource not found.",
    bad_request_detail: str = "Invalid request.",
    forbidden_detail: str = "Forbidden.",
    conflict_detail: str | None = None,
    override_forbidden_detail: str | None = None,
    value_error_status: int = 400,
    permission_error_status: int = 403,
) -> Iterator[None]:
    """Translate raw domain/lookup exceptions into curated AppDomainError responses."""
    try:
        yield
    except HTTPException:
        raise
    except AppDomainError as exc:
        if override_forbidden_detail and isinstance(exc, DomainForbiddenError):
            raise DomainForbiddenError(
                override_forbidden_detail,
                code=exc.code,
                internal_detail=exc.internal_detail or exc.public_detail,
            ) from exc
        if conflict_detail and isinstance(exc, DomainConflictError):
            raise DomainConflictError(
                conflict_detail,
                code=exc.code,
                internal_detail=exc.internal_detail or exc.public_detail,
            ) from exc
        raise
    except KeyError as exc:
        raise DomainNotFoundError(not_found_detail, internal_detail=str(exc)) from exc
    except PermissionError as exc:
        if permission_error_status == 403:
            raise DomainForbiddenError(forbidden_detail, internal_detail=str(exc)) from exc
        raise AppDomainError(
            forbidden_detail,
            status_code=permission_error_status,
            internal_detail=str(exc),
        ) from exc
    except ValueError as exc:
        if value_error_status == 400:
            raise DomainBadRequestError(bad_request_detail, internal_detail=str(exc)) from exc
        if value_error_status == 422:
            raise DomainUnprocessableError(bad_request_detail, internal_detail=str(exc)) from exc
        raise AppDomainError(
            bad_request_detail,
            status_code=value_error_status,
            internal_detail=str(exc),
        ) from exc
