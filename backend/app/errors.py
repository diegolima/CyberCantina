"""Shared leaf domain exception hierarchy for curated HTTP error responses."""

from __future__ import annotations


class AppDomainError(Exception):
    """Domain error carrying an HTTP status code and curated client-safe detail."""

    status_code: int = 400
    default_detail: str = "Request could not be completed."

    def __init__(
        self,
        public_detail: str | None = None,
        *,
        status_code: int | None = None,
        code: str | None = None,
        internal_detail: str | None = None,
    ) -> None:
        detail = (public_detail or self.default_detail).strip() or self.default_detail
        super().__init__(detail)
        self.status_code = self.__class__.status_code if status_code is None else status_code
        self.public_detail = detail
        self.code = code
        self.internal_detail = internal_detail


class DomainBadRequestError(AppDomainError, ValueError):
    """400 Bad Request domain validation error."""

    status_code = 400
    default_detail = "Invalid request."


class DomainForbiddenError(AppDomainError, PermissionError):
    """403 Forbidden domain authorization or mode-gate error."""

    status_code = 403
    default_detail = "Action is forbidden."


class DomainNotFoundError(AppDomainError, KeyError):
    """404 Not Found domain resource lookup error."""

    status_code = 404
    default_detail = "Resource not found."

    def __str__(self) -> str:
        # Prevent KeyError.__str__ from wrapping public_detail in extra quotes.
        return self.public_detail


class DomainConflictError(AppDomainError, ValueError):
    """409 Conflict domain concurrency or uniqueness error."""

    status_code = 409
    default_detail = "Resource conflict."


class DomainUnprocessableError(AppDomainError, ValueError):
    """422 Unprocessable Entity domain semantic validation error."""

    status_code = 422
    default_detail = "Request could not be processed."
