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


_NAME_SUFFIX_RE = re.compile(
    r"[\s_\-]*(?:\[(?:高清|超清|标清|4k|uhd|fhd|hd|sd|geo-blocked|not 24/7|\d+\s*[*x×]\s*\d+)\]|"
    r"\((?:高清|超清|标清|4k|uhd|fhd|hd|sd|\d+p|\d+\s*[*x×]\s*\d+|geo-blocked|not 24/7)\)|"
    r"(?:高清|超清|标清|4k|uhd|fhd|hd|sd|1080p|720p))+$",
    re.IGNORECASE,
)


def normalize_channel_name(name: str) -> str:
    """Normalize channel display name for grouping backup streams of the same channel."""
    s = name.strip()
    while True:
        cleaned = _NAME_SUFFIX_RE.sub("", s).strip()
        if cleaned == s:
            break
        s = cleaned
    s = re.sub(r"\s+", "", s).lower()
    s = re.sub(r"^(cctv-?)0+(\d+)", r"\1\2", s)
    return s or name.strip().lower()


def is_overseas_group_name(
    group: str,
    overseas_groups: set[str],
    overseas_keywords: list[str] | None = None,
) -> bool:
    base = re.sub(r"-(?:直连|代理|需对应地区代理)$", "", group.strip())
    if base in overseas_groups or group in overseas_groups:
        return True
    if overseas_keywords:
        return any(kw in base for kw in overseas_keywords)
    return False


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


def _filter_and_build_channel(
    name: str,
    group: str,
    url: str,
    attrs: dict[str, str],
    exclude_groups: set[str],
    exclude_logo_substrings: list[str],
    exclude_url_substrings: list[str],
    exclude_name_regexes: list[re.Pattern[str]],
    exclude_ipv6: bool,
    overseas_groups: set[str],
    overseas_keywords: list[str],
    url_seen: set[str],
    stats: ParseStats,
    default_group: str | None = None,
    force_overseas: bool | None = None,
    source: str = "primary",
) -> Channel | None:
    stats.total_raw += 1

    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        stats.dropped_invalid_url += 1
        return None

    if scheme not in _SUPPORTED_SCHEMES:
        stats.dropped_invalid_url += 1
        return None

    raw_group = (default_group if default_group else group).strip() or "未分组"
    # Skip synthetic playlist summary info entries so re-parsing stays idempotent
    if raw_group.startswith("📊 合计"):
        stats.total_raw -= 1
        return None
    clean_group = re.sub(r"\s*\(\d+\)\s*$", "", raw_group).strip() or raw_group
    clean_group = re.sub(r"-(?:直连|代理|需对应地区代理)$", "", clean_group) or clean_group
    logo = attrs.get("tvg-logo", "").strip()
    tvg_name = attrs.get("tvg-name", "").strip()
    tvg_id = attrs.get("tvg-id", "").strip()

    if group in exclude_groups or clean_group in exclude_groups:
        stats.dropped_group += 1
        return None

    logo_lower = logo.lower()
    if any(sub in logo_lower for sub in exclude_logo_substrings):
        stats.dropped_ad_or_tip += 1
        return None

    url_lower = url.lower()
    if any(sub in url_lower for sub in exclude_url_substrings):
        stats.dropped_ad_or_tip += 1
        return None

    name_for_filter = re.sub(r"\s*\[(?:直连|代理|需地区代理|需对应地区代理)\]\s*$", "", name).strip()
    if any(rx.search(name) or rx.search(name_for_filter) for rx in exclude_name_regexes):
        stats.dropped_ad_or_tip += 1
        return None

    if exclude_ipv6 and is_ipv6_url(url):
        stats.dropped_ipv6 += 1
        return None

    norm = normalize_url(url)
    if norm in url_seen:
        stats.dropped_duplicate += 1
        return None
    url_seen.add(norm)

    is_overseas = (
        bool(force_overseas)
        if force_overseas is not None
        else is_overseas_group_name(clean_group, overseas_groups, overseas_keywords)
    )
    ch = Channel(
        name=name or tvg_name or "未命名频道",
        group=clean_group,
        url=norm,
        tvg_id=tvg_id,
        tvg_name=tvg_name,
        tvg_logo=logo,
        raw_attrs=attrs,
        is_overseas=is_overseas,
        source=source,
    )
    stats.kept += 1
    if is_overseas:
        stats.kept_overseas += 1
    else:
        stats.kept_domestic += 1
    return ch


def parse_m3u(
    text: str,
    config: dict[str, Any],
    default_group: str | None = None,
    force_overseas: bool | None = None,
    source: str = "primary",
) -> ParsedPlaylist:
    """Parse raw M3U text, merge EPG headers, filter ads/IPv6, and deduplicate."""
    exclude_groups = set(config.get("exclude_groups", []))
    exclude_logo_substrings = [s.lower() for s in config.get("exclude_logo_substrings", [])]
    exclude_url_substrings = [s.lower() for s in config.get("exclude_url_substrings", [])]
    exclude_name_regexes = [
        re.compile(pat, re.IGNORECASE) for pat in config.get("exclude_name_patterns", [])
    ]
    exclude_ipv6 = bool(config.get("exclude_ipv6_urls", True))
    overseas_groups = set(config.get("overseas_groups", []))
    overseas_keywords = [str(k) for k in (config.get("overseas_group_keywords") or [])]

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
            continue

        if pending_meta is None:
            continue

        name, attrs = pending_meta
        pending_meta = None
        group = attrs.get("group-title", "未分组").strip() or "未分组"

        ch = _filter_and_build_channel(
            name=name,
            group=group,
            url=line,
            attrs=attrs,
            exclude_groups=exclude_groups,
            exclude_logo_substrings=exclude_logo_substrings,
            exclude_url_substrings=exclude_url_substrings,
            exclude_name_regexes=exclude_name_regexes,
            exclude_ipv6=exclude_ipv6,
            overseas_groups=overseas_groups,
            overseas_keywords=overseas_keywords,
            url_seen=url_seen,
            stats=stats,
            default_group=default_group,
            force_overseas=force_overseas,
            source=source,
        )
        if ch is not None:
            channels.append(ch)

    return ParsedPlaylist(epg_urls=epg_urls, channels=channels, stats=stats)


def parse_txt(
    text: str,
    config: dict[str, Any],
    default_group: str | None = None,
    force_overseas: bool | None = None,
    source: str = "community",
) -> ParsedPlaylist:
    """Parse TVBox/genre TXT playlist format (`Group,#genre#` + `Name,URL1#URL2`)."""
    exclude_groups = set(config.get("exclude_groups", []))
    exclude_logo_substrings = [s.lower() for s in config.get("exclude_logo_substrings", [])]
    exclude_url_substrings = [s.lower() for s in config.get("exclude_url_substrings", [])]
    exclude_name_regexes = [
        re.compile(pat, re.IGNORECASE) for pat in config.get("exclude_name_patterns", [])
    ]
    exclude_ipv6 = bool(config.get("exclude_ipv6_urls", True))
    overseas_groups = set(config.get("overseas_groups", []))
    overseas_keywords = [str(k) for k in (config.get("overseas_group_keywords") or [])]

    channels: list[Channel] = []
    url_seen: set[str] = set()
    stats = ParseStats()
    current_group = default_group or "网络精选"

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "," not in line:
            continue

        left, right = line.split(",", 1)
        left = left.strip()
        right = right.strip()
        if not left or not right:
            continue

        if right.lower() == "#genre#":
            current_group = left
            continue

        for candidate_url in right.split("#"):
            url = candidate_url.strip()
            if not url:
                continue
            ch = _filter_and_build_channel(
                name=left,
                group=current_group,
                url=url,
                attrs={"tvg-name": left, "group-title": current_group},
                exclude_groups=exclude_groups,
                exclude_logo_substrings=exclude_logo_substrings,
                exclude_url_substrings=exclude_url_substrings,
                exclude_name_regexes=exclude_name_regexes,
                exclude_ipv6=exclude_ipv6,
                overseas_groups=overseas_groups,
                overseas_keywords=overseas_keywords,
                url_seen=url_seen,
                stats=stats,
                default_group=default_group,
                force_overseas=force_overseas,
                source=source,
            )
            if ch is not None:
                channels.append(ch)

    return ParsedPlaylist(epg_urls=[], channels=channels, stats=stats)


def parse_playlist(
    text: str,
    config: dict[str, Any],
    default_group: str | None = None,
    force_overseas: bool | None = None,
    source: str = "primary",
) -> ParsedPlaylist:
    """Auto-detect M3U or TVBox TXT format and parse into ParsedPlaylist."""
    head = text[:4096]
    if "#EXTM3U" in head or "#EXTINF" in head:
        return parse_m3u(
            text,
            config,
            default_group=default_group,
            force_overseas=force_overseas,
            source=source,
        )
    if ",#genre#" in head or any(
        "," in ln and ("http://" in ln or "https://" in ln or "rtmp://" in ln)
        for ln in head.splitlines()
    ):
        return parse_txt(
            text,
            config,
            default_group=default_group,
            force_overseas=force_overseas,
            source=source,
        )
    return ParsedPlaylist(epg_urls=[], channels=[], stats=ParseStats())
