"""Request-scoped slim bundle projection context and FastAPI APIRoute wrapper."""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from fastapi.routing import APIRoute

from app.db.repos.turns.slim_bundle import (
    project_slim_campaign_state_bundle,
    slim_chapter_record,
)
from app.schemas.turn import CampaignStateBundle, CampaignTurnDelta


@dataclass(frozen=True)
class SlimBundleRequestOptions:
    """Parsed slim bundle request preferences from HTTP headers."""

    slim: bool = True
    unchaptered_limit: int = 25


slim_bundle_request_context: ContextVar[SlimBundleRequestOptions | None] = ContextVar(
    "slim_bundle_request_context",
    default=None,
)


def parse_slim_bundle_headers(
    headers: Mapping[str, str],
) -> SlimBundleRequestOptions | None:
    """Parse X-Cantina-Bundle-Mode and X-Cantina-Unchaptered-Limit headers."""
    mode = (headers.get("x-cantina-bundle-mode") or "").strip().lower()
    if mode != "slim":
        return None
    raw_limit = (headers.get("x-cantina-unchaptered-limit") or "").strip()
    limit = 25
    if raw_limit:
        try:
            limit = int(raw_limit)
        except ValueError:
            limit = 25
    limit = max(5, min(200, limit))
    return SlimBundleRequestOptions(slim=True, unchaptered_limit=limit)


def project_campaign_response_for_slim(
    result: Any,
    opts: SlimBundleRequestOptions | None = None,
) -> Any:
    """Project CampaignStateBundle or nested `.bundle` wrappers when slim mode is active."""
    eff_opts = opts if opts is not None else slim_bundle_request_context.get()
    if eff_opts is None or not eff_opts.slim:
        return result

    if isinstance(result, CampaignStateBundle):
        return project_slim_campaign_state_bundle(
            result,
            unchaptered_limit=eff_opts.unchaptered_limit,
        )

    if isinstance(result, dict) and isinstance(result.get("bundle"), CampaignStateBundle):
        return {
            **result,
            "bundle": project_slim_campaign_state_bundle(
                result["bundle"],
                unchaptered_limit=eff_opts.unchaptered_limit,
            ),
        }

    bundle_attr = getattr(result, "bundle", None)
    if isinstance(bundle_attr, CampaignStateBundle) and hasattr(result, "model_copy"):
        return result.model_copy(
            update={
                "bundle": project_slim_campaign_state_bundle(
                    bundle_attr,
                    unchaptered_limit=eff_opts.unchaptered_limit,
                )
            }
        )

    return result


def project_turn_delta_for_slim(
    delta: CampaignTurnDelta,
    opts: SlimBundleRequestOptions | None = None,
) -> CampaignTurnDelta:
    """Omit chapter novel_prose from SSE CampaignTurnDelta when slim mode is active."""
    eff_opts = opts if opts is not None else slim_bundle_request_context.get()
    if eff_opts is None or not eff_opts.slim:
        return delta
    if not delta.chapters:
        return delta
    return delta.model_copy(
        update={"chapters": [slim_chapter_record(ch) for ch in delta.chapters]}
    )


def build_chapter_done_sse_payload(
    updated_bundle: CampaignStateBundle,
    chapter_id: str,
    opts: SlimBundleRequestOptions | None,
) -> dict[str, object]:
    """Build SSE `done` payload with slimmed bundle (when active) plus full generated chapter."""
    updated_ch = next((c for c in updated_bundle.chapters if c.id == chapter_id), None)
    done_bundle = project_campaign_response_for_slim(updated_bundle, opts)
    payload: dict[str, object] = {
        "chapter_id": chapter_id,
        "bundle": done_bundle.model_dump(),
    }
    if opts is not None and opts.slim and updated_ch is not None:
        payload["chapter"] = updated_ch.model_copy(
            update={
                "prose_loaded": True,
                "has_prose": bool((updated_ch.novel_prose or "").strip()),
            }
        ).model_dump()
    return payload


def _wrap_endpoint_for_slim(endpoint: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap an endpoint callable so returned CampaignStateBundle models project cleanly before serialization."""
    if getattr(endpoint, "_slim_wrapped", False):
        return endpoint
    if inspect.iscoroutinefunction(endpoint):

        @functools.wraps(endpoint)
        async def _wrapped_async(*args: Any, **kwargs: Any) -> Any:
            res = await endpoint(*args, **kwargs)
            return project_campaign_response_for_slim(res)

        _wrapped_async._slim_wrapped = True  # type: ignore[attr-defined]
        return _wrapped_async

    @functools.wraps(endpoint)
    def _wrapped_sync(*args: Any, **kwargs: Any) -> Any:
        res = endpoint(*args, **kwargs)
        return project_campaign_response_for_slim(res)

    _wrapped_sync._slim_wrapped = True  # type: ignore[attr-defined]
    return _wrapped_sync


class SlimCampaignBundleRoute(APIRoute):
    """Custom APIRoute that projects returned CampaignStateBundle models before serialization."""

    def __init__(self, path: str, endpoint: Callable[..., Any], **kwargs: Any) -> None:
        super().__init__(path, _wrap_endpoint_for_slim(endpoint), **kwargs)
