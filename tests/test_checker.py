import asyncio
from unittest.mock import patch

import httpx

from iptv_sync import checker
from iptv_sync.models import Channel


def _make_mock_client(handler):
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport, follow_redirects=True)


def test_probe_http_valid_m3u8_with_segment():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/live.m3u8":
            body = "#EXTM3U\n#EXTINF:5,\nseg1.ts\n"
            return httpx.Response(200, headers={"content-type": "application/vnd.apple.mpegurl"}, text=body)
        if request.url.path == "/seg1.ts":
            return httpx.Response(200, headers={"content-type": "video/mp2t"}, content=b"\x47" * 64)
        return httpx.Response(404)

    async def run():
        async with _make_mock_client(handler) as client:
            return await checker._probe_http(client, "http://test/live.m3u8", 5.0, 5.0, 2)

    ok, latency, status, reason, _ = asyncio.run(run())
    assert ok is True
    assert status == 200
    assert reason == "ok"
    assert latency >= 0


def test_probe_http_rejects_dead_segment_m3u8():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/live.m3u8":
            body = "#EXTM3U\n#EXTINF:5,\ndead.ts\n"
            return httpx.Response(200, headers={"content-type": "application/vnd.apple.mpegurl"}, text=body)
        return httpx.Response(404)

    async def run():
        async with _make_mock_client(handler) as client:
            return await checker._probe_http(client, "http://test/live.m3u8", 5.0, 5.0, 2)

    ok, _, status, reason, _ = asyncio.run(run())
    assert ok is False
    assert status == 404
    assert reason == "segment_http_404"


def test_probe_http_rejects_html_error_page():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<!DOCTYPE html><html>err</html>")

    async def run():
        async with _make_mock_client(handler) as client:
            return await checker._probe_http(client, "http://test/fake.m3u8", 5.0, 5.0, 2)

    ok, _, _, reason, _ = asyncio.run(run())
    assert ok is False
    assert reason == "html_error"


def test_overseas_falls_back_to_proxy():
    def direct_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    def proxy_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/hk.m3u8":
            return httpx.Response(
                200,
                headers={"content-type": "application/vnd.apple.mpegurl"},
                text="#EXTM3U\n#EXTINF:5,\nchunk.ts\n",
            )
        return httpx.Response(200, content=b"\x47" * 32)

    def fake_build_client(user_agent: str, proxy: str | None = None, verify: bool = False):
        return _make_mock_client(proxy_handler if proxy else direct_handler)

    channels = [
        Channel(name="HK TV", group="香港频道①", url="http://hk.test/hk.m3u8", is_overseas=True),
        Channel(name="Domestic Blocked", group="央视卫视-A", url="http://cn.test/dead.m3u8", is_overseas=False),
    ]
    cfg = {"concurrency_direct": 4, "concurrency_proxy": 2, "timeout_seconds": 5.0, "segment_timeout_seconds": 5.0}

    with patch.object(checker, "_build_client", side_effect=fake_build_client):
        results = asyncio.run(checker.check_channels(channels, cfg, proxy_url="http://127.0.0.1:7890"))

    by_name = {r.channel.name: r for r in results}
    assert by_name["HK TV"].ok is True
    assert by_name["HK TV"].mode == "proxy"
    assert by_name["Domestic Blocked"].ok is False
    assert by_name["Domestic Blocked"].mode == "failed"
