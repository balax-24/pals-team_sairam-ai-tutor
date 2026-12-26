import httpx
import pytest

from app.services import engine_link


@pytest.mark.asyncio
async def test_engine_is_skipped_after_a_refused_connection_and_retried_later(monkeypatch):
    calls = []
    now = [1000.0]
    online = [False]

    def handler(request):
        calls.append(request.url.path)
        if not online[0]:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json={"from": "engine"})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(engine_link.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(engine_link.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(engine_link, "_offline_until", 0.0)

    assert await engine_link.post_engine("/a", {}, 0.3) is None
    assert await engine_link.post_engine("/b", {}, 0.3) is None
    assert calls == ["/a"]

    online[0] = True
    now[0] += engine_link.RETRY_AFTER_SEC + 1
    assert await engine_link.post_engine("/c", {}, 0.3) == {"from": "engine"}
