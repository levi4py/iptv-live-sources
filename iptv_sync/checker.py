from __future__ import annotations

import asyncio
import shutil
import time
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

import httpx

from .models import Channel, CheckMode, CheckResult

_ENTRY_READ_LIMIT = 65536
_SEGMENT_READ_LIMIT = 4096
_HTML_SNIFF_PREFIXES = (b"<!doctype html", b"<html", b"<head", b"<?xml")
_RETRYABLE_REASONS = (
    "err:ConnectTimeout",
    "err:ReadTimeout",
    "err:PoolTimeout",
    "err:RemoteProtocolError",
    "err:ConnectError",
    "segment_err:ConnectTimeout",
    "segment_err:ReadTimeout",
    "segment_err:PoolTimeout",
    "segment_err:RemoteProtocolError",
)


def _is_m3u8_content(content_type: str, head: bytes, url: str) -> bool:
    stripped = head.lstrip()
    if stripped.startswith(b"#EXTM3U"):
        return True
    ct = content_type.lower()
    if "mpegurl" in ct:
        return True
    path = urlsplit(url).path.lower()
    return path.endswith(".m3u8") or path.endswith(".m3u")


def _extract_first_m3u8_uri(text: str, base_url: str) -> str | None:
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        return urljoin(base_url, line)
    return None


def _is_obvious_error_body(head: bytes, content_type: str) -> bool:
    ct = content_type.lower()
    low = head.lstrip()[:128].lower()
    if any(low.startswith(prefix) for prefix in _HTML_SNIFF_PREFIXES):
        return True
    if "text/html" in ct and not low.startswith(b"#extm3u"):
        return True
    if ("application/json" in ct or "text/json" in ct) and not low.startswith(b"#extm3u"):
        return True
    if "text/plain" in ct and not low.startswith(b"#extm3u"):
        return True
    if low.startswith((b"{", b"[")) and not low.startswith(b"#extm3u"):
        return True
    return False


async def _read_prefix(response: httpx.Response, limit: int) -> bytes:
    buf = bytearray()
    async for chunk in response.aiter_bytes():
        buf.extend(chunk)
        if len(buf) >= limit:
            break
    return bytes(buf[:limit])


async def _probe_segment(
    client: httpx.AsyncClient,
    url: str,
    timeout: float,
) -> tuple[bool, int | None, str]:
    """Check whether the first media segment or child playlist is reachable."""
    try:
        resp = await client.head(url, timeout=timeout, follow_redirects=True)
        if resp.status_code in (200, 206):
            return True, resp.status_code, "ok"
        if resp.status_code in (403, 405, 501):
            # Some CDNs block HEAD; retry with small streaming GET
            async with client.stream("GET", url, timeout=timeout, follow_redirects=True) as gresp:
                if gresp.status_code not in (200, 206):
                    return False, gresp.status_code, f"segment_http_{gresp.status_code}"
                head = await _read_prefix(gresp, _SEGMENT_READ_LIMIT)
                if not head:
                    return False, gresp.status_code, "segment_empty"
                ct = gresp.headers.get("content-type", "")
                if _is_obvious_error_body(head, ct):
                    return False, gresp.status_code, "segment_html_error"
                return True, gresp.status_code, "ok"
        return False, resp.status_code, f"segment_http_{resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        return False, None, f"segment_err:{type(exc).__name__}"


async def _probe_http(
    client: httpx.AsyncClient,
    url: str,
    timeout: float,
    segment_timeout: float,
    max_depth: int,
) -> tuple[bool, float, int | None, str, str | None]:
    """Two-stage HTTP/M3U8 check. Returns (ok, latency_ms, status, reason, resolved_url)."""
    start = time.monotonic()
    current_url = url
    depth = 0
    last_status: int | None = None

    while True:
        try:
            async with client.stream("GET", current_url, timeout=timeout, follow_redirects=True) as resp:
                last_status = resp.status_code
                resolved = str(resp.url)
                if resp.status_code not in (200, 206):
                    elapsed = (time.monotonic() - start) * 1000.0
                    return False, elapsed, resp.status_code, f"http_{resp.status_code}", resolved

                ct = resp.headers.get("content-type", "")
                head = await _read_prefix(resp, _ENTRY_READ_LIMIT)
                if not head:
                    elapsed = (time.monotonic() - start) * 1000.0
                    return False, elapsed, resp.status_code, "empty_body", resolved

                if _is_obvious_error_body(head, ct):
                    elapsed = (time.monotonic() - start) * 1000.0
                    return False, elapsed, resp.status_code, "html_error", resolved

                if _is_m3u8_content(ct, head, resolved):
                    text = head.decode("utf-8", errors="ignore")
                    if "#EXTM3U" not in text:
                        elapsed = (time.monotonic() - start) * 1000.0
                        return False, elapsed, resp.status_code, "invalid_m3u8", resolved

                    next_uri = _extract_first_m3u8_uri(text, resolved)
                    if not next_uri:
                        elapsed = (time.monotonic() - start) * 1000.0
                        return False, elapsed, resp.status_code, "empty_playlist", resolved

                    next_path = urlsplit(next_uri).path.lower()
                    is_nested_playlist = (
                        "#EXT-X-STREAM-INF" in text
                        or next_path.endswith(".m3u8")
                        or next_path.endswith(".m3u")
                    )
                    if is_nested_playlist and depth < max_depth:
                        current_url = next_uri
                        depth += 1
                        continue

                    seg_ok, seg_status, seg_reason = await _probe_segment(
                        client, next_uri, timeout=segment_timeout
                    )
                    elapsed = (time.monotonic() - start) * 1000.0
                    return (
                        seg_ok,
                        elapsed,
                        seg_status if seg_status is not None else last_status,
                        "ok" if seg_ok else seg_reason,
                        resolved,
                    )

                # Non-M3U8 direct media stream (ts/mp4/flv/aac/mp3/no-ext binary)
                elapsed = (time.monotonic() - start) * 1000.0
                return True, elapsed, resp.status_code, "ok", resolved

        except Exception as exc:  # noqa: BLE001
            elapsed = (time.monotonic() - start) * 1000.0
            return False, elapsed, last_status, f"err:{type(exc).__name__}", current_url


async def _probe_rtmp(url: str, timeout: float) -> tuple[bool, float, int | None, str, str | None]:
    """Fallback probe for rtmp:// / rtmps:// streams using local ffprobe."""
    if shutil.which("ffprobe") is None:
        return False, 0.0, None, "ffprobe_missing", url

    start = time.monotonic()
    timeout_us = str(int(timeout * 1_000_000))
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-timeout",
        timeout_us,
        "-show_entries",
        "stream=codec_type",
        "-of",
        "csv=p=0",
        url,
    ]
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout + 2.0)
        elapsed = (time.monotonic() - start) * 1000.0
        output = stdout.decode("utf-8", errors="ignore").strip()
        if proc.returncode == 0 and ("video" in output or "audio" in output):
            return True, elapsed, None, "ok", url
        return False, elapsed, None, f"ffprobe_rc_{proc.returncode}", url
    except asyncio.TimeoutError:
        if proc is not None:
            proc.kill()
            await proc.communicate()
        elapsed = (time.monotonic() - start) * 1000.0
        return False, elapsed, None, "ffprobe_timeout", url
    except Exception as exc:  # noqa: BLE001
        elapsed = (time.monotonic() - start) * 1000.0
        return False, elapsed, None, f"ffprobe_err:{type(exc).__name__}", url


def _build_client(user_agent: str, proxy: str | None = None, verify: bool = False) -> httpx.AsyncClient:
    headers = {"User-Agent": user_agent, "Accept": "*/*"}
    limits = httpx.Limits(max_keepalive_connections=40, max_connections=120)
    kwargs: dict[str, Any] = {
        "headers": headers,
        "limits": limits,
        "verify": verify,
        "follow_redirects": True,
        "trust_env": False,
    }
    if proxy:
        kwargs["proxy"] = proxy
    return httpx.AsyncClient(**kwargs)


async def check_channels(
    channels: list[Channel],
    config: dict[str, Any],
    proxy_url: str | None = None,
    default_mode: CheckMode = "direct",
    progress_cb: Callable[[int, int, CheckResult], None] | None = None,
) -> list[CheckResult]:
    """Check all channels concurrently with optional proxy fallback and geo/event preservation."""
    user_agent = str(config.get("user_agent", "AptvPlayer/1.4.2"))
    timeout = float(config.get("timeout_seconds", 6.0))
    segment_timeout = float(config.get("segment_timeout_seconds", 5.0))
    max_depth = int(config.get("max_playlist_depth", 2))
    conc_direct = int(config.get("concurrency_direct", 60))
    conc_proxy = int(config.get("concurrency_proxy", 20))
    conc_rtmp = int(config.get("concurrency_rtmp", 4))
    max_per_host = max(1, int(config.get("max_per_host", 6)))
    geo_statuses = {int(s) for s in (config.get("geo_blocked_statuses") or [])}
    event_groups = set(config.get("event_groups") or [])

    def _should_keep_as_geo_or_event(
        ch: Channel,
        status: int | None,
        reason: str,
    ) -> tuple[bool, str]:
        if status in (404, 410):
            return False, reason
        if ch.is_overseas and status is not None and status in geo_statuses:
            return True, f"geo_keep_{status}"
        if ch.group in event_groups and reason not in ("err:ConnectError", "invalid_m3u8"):
            return True, "event_keep"
        return False, reason

    sem_direct = asyncio.Semaphore(max(1, conc_direct))
    sem_proxy = asyncio.Semaphore(max(1, conc_proxy))
    sem_rtmp = asyncio.Semaphore(max(1, conc_rtmp))
    host_sems: dict[str, asyncio.Semaphore] = {}

    def _get_host_sem(url: str) -> asyncio.Semaphore:
        host = (urlsplit(url).hostname or "").lower()
        sem = host_sems.get(host)
        if sem is None:
            sem = asyncio.Semaphore(max_per_host)
            host_sems[host] = sem
        return sem

    async def _probe_http_with_retry(
        client: httpx.AsyncClient,
        url: str,
    ) -> tuple[bool, float, int | None, str, str | None]:
        hard_timeout = timeout + segment_timeout + 3.0
        for attempt in range(2):
            try:
                res = await asyncio.wait_for(
                    _probe_http(client, url, timeout, segment_timeout, max_depth),
                    timeout=hard_timeout,
                )
            except asyncio.TimeoutError:
                res = (False, hard_timeout * 1000.0, None, "err:HardTimeout", url)
            if res[0] or attempt == 1 or res[3] not in _RETRYABLE_REASONS:
                return res
        return res  # pragma: no cover

    total = len(channels)
    done = 0
    done_lock = asyncio.Lock()

    async with _build_client(user_agent=user_agent, proxy=None) as direct_client:
        proxy_client_ctx = _build_client(user_agent=user_agent, proxy=proxy_url) if proxy_url else None
        proxy_client = await proxy_client_ctx.__aenter__() if proxy_client_ctx else None

        try:
            async def _check_one(ch: Channel) -> CheckResult:
                nonlocal done
                scheme = urlsplit(ch.url).scheme.lower()
                if scheme in ("rtmp", "rtmps"):
                    async with sem_rtmp:
                        ok, latency, status, reason, resolved = await _probe_rtmp(ch.url, timeout)
                    mode: CheckMode = default_mode if ok else "failed"
                    res = CheckResult(
                        channel=ch,
                        ok=ok,
                        mode=mode,
                        latency_ms=round(latency, 1) if ok else None,
                        status_code=status,
                        reason=reason,
                        resolved_url=resolved,
                    )
                else:
                    host_sem = _get_host_sem(ch.url)
                    # Acquire host_sem BEFORE sem_direct so queued URLs on one slow host
                    # never starve global concurrency slots needed by other hosts.
                    async with host_sem, sem_direct:
                        ok, latency, status, reason, resolved = await _probe_http_with_retry(
                            direct_client, ch.url
                        )
                    if ok:
                        res = CheckResult(
                            channel=ch,
                            ok=True,
                            mode=default_mode,
                            latency_ms=round(latency, 1),
                            status_code=status,
                            reason=reason,
                            resolved_url=resolved,
                        )
                    elif ch.is_overseas and proxy_client is not None:
                        async with host_sem, sem_proxy:
                            p_ok, p_latency, p_status, p_reason, p_resolved = await _probe_http_with_retry(
                                proxy_client, ch.url
                            )
                        if p_ok:
                            res = CheckResult(
                                channel=ch,
                                ok=True,
                                mode="proxy",
                                latency_ms=round(p_latency, 1),
                                status_code=p_status,
                                reason=p_reason,
                                resolved_url=p_resolved,
                            )
                        else:
                            keep_geo, geo_reason = _should_keep_as_geo_or_event(ch, p_status, p_reason)
                            res = CheckResult(
                                channel=ch,
                                ok=keep_geo,
                                mode="geo_proxy" if keep_geo else "failed",
                                latency_ms=None,
                                status_code=p_status,
                                reason=geo_reason,
                                resolved_url=p_resolved,
                            )
                    else:
                        keep_geo, geo_reason = _should_keep_as_geo_or_event(ch, status, reason)
                        res = CheckResult(
                            channel=ch,
                            ok=keep_geo,
                            mode="geo_proxy" if keep_geo else "failed",
                            latency_ms=None,
                            status_code=status,
                            reason=geo_reason,
                            resolved_url=resolved,
                        )

                async with done_lock:
                    done += 1
                    if progress_cb:
                        progress_cb(done, total, res)
                return res

            tasks = [asyncio.create_task(_check_one(ch)) for ch in channels]
            return await asyncio.gather(*tasks)
        finally:
            if proxy_client_ctx is not None:
                await proxy_client_ctx.__aexit__(None, None, None)
