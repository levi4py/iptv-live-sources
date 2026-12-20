from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


CheckMode = Literal["direct", "proxy", "geo_proxy", "failed"]


@dataclass
class Channel:
    name: str
    group: str
    url: str
    tvg_id: str = ""
    tvg_name: str = ""
    tvg_logo: str = ""
    raw_attrs: dict[str, str] = field(default_factory=dict)
    is_overseas: bool = False
    source: str = "primary"

    def display_group(self, mode: CheckMode | None = None) -> str:
        """Return group title with overseas connectivity suffix when applicable."""
        if not self.is_overseas:
            return self.group
        if mode == "direct":
            return f"{self.group}-直连"
        if mode == "proxy":
            return f"{self.group}-代理"
        if mode == "geo_proxy":
            return f"{self.group}-需对应地区代理"
        return self.group


@dataclass
class ParseStats:
    total_raw: int = 0
    dropped_group: int = 0
    dropped_ad_or_tip: int = 0
    dropped_ipv6: int = 0
    dropped_duplicate: int = 0
    dropped_invalid_url: int = 0
    kept: int = 0
    kept_overseas: int = 0
    kept_domestic: int = 0


@dataclass
class ParsedPlaylist:
    epg_urls: list[str]
    channels: list[Channel]
    stats: ParseStats


@dataclass
class CheckResult:
    channel: Channel
    ok: bool
    mode: CheckMode
    latency_ms: float | None = None
    status_code: int | None = None
    reason: str = ""
    resolved_url: str | None = None
