import asyncio
from unittest.mock import patch

import httpx

from iptv_sync import crawler


def test_fetch_community_sources_skips_failed_and_discovers():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://good.test/list.m3u":
            return httpx.Response(200, text="#EXTM3U\n#EXTINF:-1,CCTV1\nhttp://a/1.m3u8\n")
        if url == "https://bad.test/404.m3u":
            return httpx.Response(404)
        if url.startswith("https://api.github.com/search/repositories"):
            return httpx.Response(
                200,
                json={"items": [{"full_name": "demo/iptv-repo", "default_branch": "main"}]},
            )
        if url == "https://raw.githubusercontent.com/demo/iptv-repo/main/live.m3u":
            return httpx.Response(200, text="#EXTM3U\n#EXTINF:-1,Demo\nhttp://b/2.m3u8\n")
        return httpx.Response(404)

    orig_async_client = httpx.AsyncClient

    def mock_client(*args, **kwargs):
        kwargs.pop("verify", None)
        kwargs.pop("trust_env", None)
        kwargs["transport"] = httpx.MockTransport(handler)
        return orig_async_client(*args, **kwargs)

    cfg = {
        "community_sources": [
            {"name": "good", "url": "https://good.test/list.m3u", "enabled": True},
            {"name": "bad", "url": "https://bad.test/404.m3u", "enabled": True},
            {"name": "disabled", "url": "https://disabled.test/a.m3u", "enabled": False},
        ],
        "github_discovery": {
            "enabled": False,
            "queries": ["iptv live m3u"],
            "max_repos": 2,
            "candidate_paths": ["live.m3u"],
        },
    }

    with patch.object(crawler.httpx, "AsyncClient", side_effect=mock_client), patch.object(
        crawler, "_get_github_token", return_value=None
    ):
        summary = asyncio.run(crawler.fetch_community_sources(cfg, "UA", enable_discovery=True))

    assert len(summary.succeeded) == 2
    assert {s.name for s in summary.succeeded} == {"good", "gh:demo/iptv-repo"}
    assert len(summary.failed) == 1
    assert summary.failed[0][0] == "bad"
    assert summary.discovered_repos == 1
