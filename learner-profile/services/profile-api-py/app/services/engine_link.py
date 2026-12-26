import time
from typing import Any

import httpx

from app.config import settings

RETRY_AFTER_SEC = 30.0
_offline_until = 0.0


async def post_engine(path: str, payload: dict[str, Any], timeout: float) -> Any | None:
    """POST to the Rust engine. Returns None when the caller should use its local calculation.

    A refused connection is slow on Windows, so after one the engine is skipped for RETRY_AFTER_SEC.
    """
    global _offline_until
    if time.monotonic() < _offline_until:
        return None
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(f"{settings.rust_engine_http_url}{path}", json=payload)
            return r.json() if r.status_code == 200 else None
    except (httpx.ConnectError, httpx.ConnectTimeout):
        _offline_until = time.monotonic() + RETRY_AFTER_SEC
    except Exception:
        pass
    return None
