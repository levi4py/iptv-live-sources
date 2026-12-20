from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

from .models import Channel, ParseStats, ParsedPlaylist

# Match key="value", key=value" (missing opening quote), or key=value
_ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)\s*=\s*(?:"([^"]*)"|([^\s",]+)"?|([^,\s]+))')
_EPG_ATTR_RE = re.compile(r'(?:x-tvg-url|url-tvg)\s*=\s*"([^"]*)"', re.IGNORECASE)
_SUPPORTED_SCHEMES = {"http", "https", "rtmp", "rtmps"}


def is_ipv6_url(url: str) -> bool:
    """Return True if the URL host is an IPv6 literal."""
    try:
        parsed = urlsplit(url.strip())
    except ValueError:
        return False
    host = parsed.hostname
    if not host:
        return False
    try:
        return isinstance(ipaddress.ip_address(host), ipaddress.IPv6Address)
    except ValueError:
        return False


def normalize_url(url: str) -> str:
    """Normalize URL for deduplication without breaking query tokens."""
    return url.strip()


def _parse_extinf(line: str) -> tuple[str, dict[str, str]]:
    """Parse a tolerant #EXTINF line into (channel_name, attributes)."""
    # Strip leading #EXTINF:
    body = line.split(":", 1)[1].strip() if ":" in line else ""

    # Handle quirk: `#EXTINF:-1,tvg-id="CCTV1" ...,CCTV1`
    if re.match(r"^-?\d+(?:\.\d+)?,\s*[A-Za-z0-9_-]+=", body):
        body = re.sub(r"^(-?\d+(?:\.\d+)?),\s*", r"\1 ", body, count=1)

    # Split at the LAST comma that is not inside double quotes
    in_quotes = False
    split_idx = -1
    for i, ch in enumerate(body):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "," and not in_quotes:
            split_idx = i

    if split_idx != -1:
        meta_part = body[:split_idx]
        name = body[split_idx + 1 :].strip()
    else:
        meta_part = body
        name = ""

    attrs: dict[str, str] = {}
    for m in _ATTR_RE.finditer(meta_part):
        key = m.group(1).lower()
        val = (m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))) or ""
        attrs[key] = val.strip()

    if not name:
        name = attrs.get("tvg-name", "").strip()

    return name, attrs


def _extract_epg_urls(line: str) -> list[str]:
    urls: list[str] = []
    for m in _EPG_ATTR_RE.finditer(line):
        for item in m.group(1).split(","):
            u = item.strip()
            if u:
                urls.append(u)
    return urls


def parse_m3u(text: str, config: dict[str, Any]) -> ParsedPlaylist:
    """Parse raw M3U text, merge EPG headers, filter ads/IPv6, and deduplicate."""
    exclude_groups = set(config.get("exclude_groups", []))
    exclude_logo_substrings = [s.lower() for s in config.get("exclude_logo_substrings", [])]
    exclude_name_regexes = [
        re.compile(pat, re.IGNORECASE) for pat in config.get("exclude_name_patterns", [])
    ]
    exclude_ipv6 = bool(config.get("exclude_ipv6_urls", True))
    overseas_groups = set(config.get("overseas_groups", []))

    epg_urls: list[str] = []
    epg_seen: set[str] = set()
    channels: list[Channel] = []
    url_seen: set[str] = set()
    stats = ParseStats()

    pending_meta: tuple[str, dict[str, str]] | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("#EXTM3U"):
            for epg in _extract_epg_urls(line):
                if epg not in epg_seen:
                    epg_seen.add(epg)
                    epg_urls.append(epg)
            continue

        if line.startswith("#EXTINF"):
            pending_meta = _parse_extinf(line)
            continue

        if line.startswith("#"):
            # Skip comments / section banners / #EXTVLCOPT not used in this playlist
            continue

        # Stream URL line
        if pending_meta is None:
            continue

        name, attrs = pending_meta
        pending_meta = None
        stats.total_raw += 1

        try:
            scheme = urlsplit(line).scheme.lower()
        except ValueError:
            stats.dropped_invalid_url += 1
            continue

        if scheme not in _SUPPORTED_SCHEMES:
            stats.dropped_invalid_url += 1
            continue

        group = attrs.get("group-title", "未分组").strip() or "未分组"
        logo = attrs.get("tvg-logo", "").strip()
        tvg_name = attrs.get("tvg-name", "").strip()
        tvg_id = attrs.get("tvg-id", "").strip()

        if group in exclude_groups:
            stats.dropped_group += 1
            continue

        logo_lower = logo.lower()
        if any(sub in logo_lower for sub in exclude_logo_substrings):
            stats.dropped_ad_or_tip += 1
            continue

        if any(rx.search(name) for rx in exclude_name_regexes):
            stats.dropped_ad_or_tip += 1
            continue

        if exclude_ipv6 and is_ipv6_url(line):
            stats.dropped_ipv6 += 1
            continue

        norm = normalize_url(line)
        if norm in url_seen:
            stats.dropped_duplicate += 1
            continue
        url_seen.add(norm)

        is_overseas = group in overseas_groups
        ch = Channel(
            name=name or tvg_name or "未命名频道",
            group=group,
            url=norm,
            tvg_id=tvg_id,
            tvg_name=tvg_name,
            tvg_logo=logo,
            raw_attrs=attrs,
            is_overseas=is_overseas,
        )
        channels.append(ch)
        stats.kept += 1
        if is_overseas:
            stats.kept_overseas += 1
        else:
            stats.kept_domestic += 1

    return ParsedPlaylist(epg_urls=epg_urls, channels=channels, stats=stats)
