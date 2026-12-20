from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Any

import httpx

_PLAYLIST_PATH_RE = re.compile(r"\.(?:m3u8?|txt)$", re.IGNORECASE)
_SKIP_TREE_PATH_RE = re.compile(
    r"(?:^|/)(?:requirements|cmakelists|license|readme|robots|changelog|package|version|"
    r"epg|backup|archive|old|deprecated|test|tests|demo|sample|ipv6|onlyv6|v6)[^/]*$",
    re.IGNORECASE,
)


@dataclass
class FetchedSource:
    name: str
    url: str
    text: str
    default_group: str | None = None
    is_overseas: bool | None = None
    discovered: bool = False
    max_channels: int | None = None


@dataclass
class CrawlSummary:
    succeeded: list[FetchedSource] = field(default_factory=list)
    failed: list[tuple[str, str, str]] = field(default_factory=list)
    discovered_repos: int = 0


def _get_github_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    if shutil.which("gh"):
        try:
            res = subprocess.run(
                ["gh", "auth", "token"],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except Exception:  # noqa: BLE001
            return None
    return None


def _looks_like_playlist(text: str) -> bool:
    head = text[:4096]
    return "#EXTM3U" in head or "#EXTINF" in head or ",#genre#" in head


def _rank_tree_playlist_path(path: str) -> tuple[int, int, str]:
    low = path.lower()
    base = low.rsplit("/", 1)[-1]
    preferred_names = ("ipv4.m3u", "live.m3u", "result.m3u", "iptv.m3u", "iptv4.m3u", "gather.m3u", "playlist.m3u8")
    name_score = 0 if base in preferred_names else (1 if low.endswith((".m3u", ".m3u8")) else 2)
    depth = path.count("/")
    return (name_score, depth, path)


async def _list_repo_playlist_paths_via_tree(
    client: httpx.AsyncClient,
    full_name: str,
    branch: str,
    headers: dict[str, str],
    timeout: float,
) -> list[str]:
    """Query GitHub Git Trees API to find playlist files inside subdirectories."""
    url = f"https://api.github.com/repos/{full_name}/git/trees/{branch}"
    try:
        resp = await client.get(url, params={"recursive": "1"}, headers=headers, timeout=timeout)
        if resp.status_code != 200:
            return []
        tree = resp.json().get("tree") or []
    except Exception:  # noqa: BLE001
        return []

    candidates: list[str] = []
    for node in tree:
        if node.get("type") != "blob":
            continue
        path = str(node.get("path", ""))
        size = int(node.get("size") or 0)
        if not path or size < 128 or size > 15_000_000:
            continue
        if not _PLAYLIST_PATH_RE.search(path):
            continue
        if _SKIP_TREE_PATH_RE.search(path):
            continue
        candidates.append(path)

    candidates.sort(key=_rank_tree_playlist_path)
    return candidates[:6]


async def _fetch_one(
    client: httpx.AsyncClient,
    name: str,
    url: str,
    timeout: float,
    sem: asyncio.Semaphore,
    default_group: str | None = None,
    is_overseas: bool | None = None,
    discovered: bool = False,
    max_channels: int | None = None,
) -> tuple[FetchedSource | None, str | None]:
    async with sem:
        try:
            resp = await client.get(url, timeout=timeout)
            if resp.status_code != 200:
                return None, f"http_{resp.status_code}"
            text = resp.text
            if not _looks_like_playlist(text):
                return None, "not_playlist"
            return (
                FetchedSource(
                    name=name,
                    url=url,
                    text=text,
                    default_group=default_group,
                    is_overseas=is_overseas,
                    discovered=discovered,
                    max_channels=max_channels,
                ),
                None,
            )
        except Exception as exc:  # noqa: BLE001
            return None, type(exc).__name__


async def _discover_github_sources(
    client: httpx.AsyncClient,
    discovery_cfg: dict[str, Any],
    existing_urls: set[str],
    timeout: float,
    sem: asyncio.Semaphore,
) -> tuple[list[FetchedSource], int]:
    queries = list(discovery_cfg.get("queries", ["iptv live m3u"]))
    max_repos = int(discovery_cfg.get("max_repos", 8))
    max_files_per_repo = max(1, int(discovery_cfg.get("max_files_per_repo", 2)))
    raw_cap = discovery_cfg.get("max_channels_per_discovered_repo", 5000)
    discovered_cap = int(raw_cap) if raw_cap else None
    candidate_paths = list(
        discovery_cfg.get(
            "candidate_paths",
            ["live.m3u", "ipv4.m3u", "result.m3u", "iptv.m3u", "Gather.m3u", "playlist.m3u8", "live.txt"],
        )
    )

    headers = {"Accept": "application/vnd.github+json"}
    token = _get_github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    repos_seen: set[str] = set()
    repos: list[tuple[str, str]] = []

    for q in queries:
        if len(repos) >= max_repos:
            break
        try:
            resp = await client.get(
                "https://api.github.com/search/repositories",
                params={"q": q, "sort": "updated", "per_page": min(15, max_repos * 2)},
                headers=headers,
                timeout=timeout,
            )
            if resp.status_code != 200:
                continue
            items = resp.json().get("items", [])
            for item in items:
                full_name = item.get("full_name", "")
                branch = item.get("default_branch", "main")
                if not full_name or full_name in repos_seen:
                    continue
                if full_name.lower().endswith("/iptv-live-sources"):
                    continue
                repos_seen.add(full_name)
                repos.append((full_name, branch))
                if len(repos) >= max_repos:
                    break
        except Exception:  # noqa: BLE001
            continue

    found: list[FetchedSource] = []
    for full_name, branch in repos:
        tree_paths = await _list_repo_playlist_paths_via_tree(client, full_name, branch, headers, timeout)
        paths_to_try = tree_paths if tree_paths else candidate_paths

        files_taken = 0
        for rel_path in paths_to_try:
            raw_url = f"https://raw.githubusercontent.com/{full_name}/{branch}/{rel_path}"
            if raw_url in existing_urls:
                continue
            label = f"gh:{full_name}" if files_taken == 0 else f"gh:{full_name}#{rel_path}"
            src, _ = await _fetch_one(
                client,
                name=label,
                url=raw_url,
                timeout=timeout,
                sem=sem,
                default_group=None,
                is_overseas=None,
                discovered=True,
                max_channels=discovered_cap,
            )
            if src is not None:
                existing_urls.add(raw_url)
                found.append(src)
                files_taken += 1
                if files_taken >= max_files_per_repo:
                    break

    return found, len(repos)


async def fetch_community_sources(
    config: dict[str, Any],
    user_agent: str,
    enable_discovery: bool = False,
    timeout: float = 15.0,
    concurrency: int = 10,
) -> CrawlSummary:
    """Fetch curated community IPTV sources and optionally discover new GitHub repos."""
    summary = CrawlSummary()
    curated = [s for s in (config.get("community_sources") or []) if s.get("enabled", True)]
    existing_urls = {str(s["url"]).strip() for s in curated if s.get("url")}
    sem = asyncio.Semaphore(max(1, concurrency))

    async with httpx.AsyncClient(
        headers={"User-Agent": user_agent, "Accept": "*/*"},
        follow_redirects=True,
        verify=False,
        trust_env=False,
    ) as client:
        tasks = [
            _fetch_one(
                client,
                name=str(src.get("name", src["url"])),
                url=str(src["url"]).strip(),
                timeout=timeout,
                sem=sem,
                default_group=src.get("default_group"),
                is_overseas=src.get("is_overseas"),
                discovered=False,
                max_channels=int(src["max_channels"]) if src.get("max_channels") else None,
            )
            for src in curated
            if src.get("url")
        ]
        results = await asyncio.gather(*tasks)

        for src_cfg, (fetched, err) in zip(curated, results):
            if fetched is not None:
                summary.succeeded.append(fetched)
            else:
                summary.failed.append(
                    (str(src_cfg.get("name", src_cfg["url"])), str(src_cfg["url"]), err or "unknown")
                )

        discovery_cfg = config.get("github_discovery") or {}
        if enable_discovery or bool(discovery_cfg.get("enabled", False)):
            discovered, repo_count = await _discover_github_sources(
                client,
                discovery_cfg=discovery_cfg,
                existing_urls=existing_urls,
                timeout=timeout,
                sem=sem,
            )
            summary.discovered_repos = repo_count
            summary.succeeded.extend(discovered)

    return summary
