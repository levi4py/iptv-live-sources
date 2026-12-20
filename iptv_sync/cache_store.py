from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from .models import Channel, CheckMode, CheckResult
from .parser import normalize_url, parse_m3u

EnvMode = Literal["direct", "proxy"]

_VPN_IFACE_RE = re.compile(r"^(?:surfshark_tun|tun\d+|wg\d+|clash\w*|singtun\w*|utun\d+)$", re.IGNORECASE)
_MODE_PRIORITY: dict[CheckMode, int] = {
    "direct": 3,
    "proxy": 2,
    "geo_proxy": 1,
    "failed": 0,
}


def detect_vpn_interface(sys_net_dir: Path = Path("/sys/class/net")) -> str | None:
    """Return active VPN/TUN interface name (e.g. 'surfshark_tun') if UP, else None."""
    if not sys_net_dir.exists():
        return None
    for entry in sorted(sys_net_dir.iterdir(), key=lambda p: p.name):
        if not _VPN_IFACE_RE.match(entry.name):
            continue
        flags_file = entry / "flags"
        try:
            raw_flags = flags_file.read_text(encoding="utf-8").strip()
            flags = int(raw_flags, 16)
            if flags & 0x1:  # IFF_UP
                return entry.name
        except (OSError, ValueError):
            continue
    return None


def _serialize_result(res: CheckResult) -> dict[str, Any]:
    ch = res.channel
    return {
        "name": ch.name,
        "group": ch.group,
        "url": ch.url,
        "tvg_id": ch.tvg_id,
        "tvg_name": ch.tvg_name,
        "tvg_logo": ch.tvg_logo,
        "is_overseas": ch.is_overseas,
        "source": ch.source,
        "mode": res.mode,
        "latency_ms": res.latency_ms,
        "status_code": res.status_code,
    }


def _deserialize_result(item: dict[str, Any]) -> CheckResult:
    ch = Channel(
        name=str(item.get("name", "")),
        group=str(item.get("group", "未分组")),
        url=str(item["url"]),
        tvg_id=str(item.get("tvg_id", "")),
        tvg_name=str(item.get("tvg_name", "")),
        tvg_logo=str(item.get("tvg_logo", "")),
        is_overseas=bool(item.get("is_overseas", False)),
        source=str(item.get("source", "primary")),
    )
    mode_val = str(item.get("mode", "direct"))
    mode: CheckMode = mode_val if mode_val in ("direct", "proxy", "geo_proxy") else "direct"  # type: ignore[assignment]
    lat = item.get("latency_ms")
    return CheckResult(
        channel=ch,
        ok=True,
        mode=mode,
        latency_ms=float(lat) if lat is not None else None,
        status_code=item.get("status_code"),
        reason=f"cached_{mode}",
        resolved_url=ch.url,
    )


def save_cache(cache_dir: Path, env_mode: EnvMode, results: list[CheckResult]) -> tuple[Path, int]:
    """Persist verified ('direct' or 'proxy') results for env_mode into cache/<env_mode>.json."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{env_mode}.json"

    # Merge with existing non-expired entries of the SAME mode so partial/incremental runs don't erase cache
    entries: dict[str, dict[str, Any]] = {}
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(old.get("entries"), dict):
                entries.update(old["entries"])
        except Exception:  # noqa: BLE001
            pass

    now = time.time()
    for r in results:
        key = normalize_url(r.channel.url)
        if r.ok and r.mode in ("direct", "proxy"):
            rec = _serialize_result(r)
            rec["verified_at"] = now
            entries[key] = rec
        elif not r.ok and r.status_code in (404, 410):
            # Explicitly purge confirmed 404/410 dead links from same-mode cache
            entries.pop(key, None)

    payload = {
        "env_mode": env_mode,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "timestamp": now,
        "count": len(entries),
        "entries": entries,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path, len(entries)


def _load_cache_file(path: Path, max_age_days: float) -> dict[str, CheckResult]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}

    now = time.time()
    max_age_sec = max_age_days * 86400.0
    file_ts = float(data.get("timestamp", now))
    raw_entries = data.get("entries") or {}
    if not isinstance(raw_entries, dict):
        return {}

    out: dict[str, CheckResult] = {}
    for url_key, item in raw_entries.items():
        if not isinstance(item, dict) or "url" not in item:
            continue
        item_ts = float(item.get("verified_at", file_ts))
        if max_age_days > 0 and (now - item_ts) > max_age_sec:
            continue
        out[url_key] = _deserialize_result(item)
    return out


def load_verified_cache_map(cache_dir: Path, max_age_days: float = 7.0) -> dict[str, CheckResult]:
    """Load all non-expired verified results across direct + proxy caches (direct wins on tie)."""
    merged = _load_cache_file(cache_dir / "proxy.json", max_age_days)
    direct_map = _load_cache_file(cache_dir / "direct.json", max_age_days)
    merged.update(direct_map)
    return merged


def merge_with_other_env_cache(
    cache_dir: Path,
    current_results: list[CheckResult],
    current_env: EnvMode,
    max_age_days: float = 7.0,
    append_missing: bool = True,
) -> tuple[list[CheckResult], int]:
    """Merge current run results with the opposite environment's cache (direct > proxy > geo_proxy)."""
    other_env: EnvMode = "proxy" if current_env == "direct" else "direct"
    other_map = _load_cache_file(cache_dir / f"{other_env}.json", max_age_days)
    if not other_map:
        return current_results, 0

    merged: list[CheckResult] = []
    seen_urls: set[str] = set()
    restored = 0

    for res in current_results:
        key = normalize_url(res.channel.url)
        seen_urls.add(key)
        cached = other_map.get(key)
        if cached is not None and _MODE_PRIORITY[cached.mode] > _MODE_PRIORITY[res.mode]:
            # Preserve latest channel metadata/source while restoring verified connectivity mode & latency
            upgraded = CheckResult(
                channel=res.channel,
                ok=True,
                mode=cached.mode,
                latency_ms=cached.latency_ms,
                status_code=cached.status_code,
                reason=cached.reason,
                resolved_url=cached.resolved_url,
            )
            merged.append(upgraded)
            if not res.ok or res.mode == "geo_proxy":
                restored += 1
        else:
            merged.append(res)

    if append_missing:
        for key, cached in other_map.items():
            if key not in seen_urls:
                merged.append(cached)
                restored += 1

    return merged, restored


def bootstrap_cache_from_m3u(
    m3u_path: Path,
    cache_dir: Path,
    env_mode: EnvMode,
    config: dict[str, Any],
    community_m3u_path: Path | None = None,
) -> tuple[Path, int]:
    """Import an existing verified live.m3u into cache/<env_mode>.json without re-probing."""
    community_urls: set[str] = set()
    if community_m3u_path and community_m3u_path.exists():
        c_parsed = parse_m3u(
            community_m3u_path.read_text(encoding="utf-8", errors="ignore"),
            config,
            source="community",
        )
        community_urls = {normalize_url(ch.url) for ch in c_parsed.channels}

    raw_text = m3u_path.read_text(encoding="utf-8", errors="ignore")
    parsed = parse_m3u(raw_text, config, source="primary")

    results: list[CheckResult] = []
    for ch in parsed.channels:
        if normalize_url(ch.url) in community_urls:
            ch.source = "community"
        results.append(
            CheckResult(
                channel=ch,
                ok=True,
                mode=env_mode,
                latency_ms=None,
                status_code=200,
                reason=f"bootstrapped_{env_mode}",
                resolved_url=ch.url,
            )
        )
    return save_cache(cache_dir=cache_dir, env_mode=env_mode, results=results)
