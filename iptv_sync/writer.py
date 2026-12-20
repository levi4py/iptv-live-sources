from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .models import CheckResult, ParseStats
from .parser import normalize_channel_name


def _escape_attr(value: str) -> str:
    return value.replace('"', "'").replace("\n", " ").replace("\r", " ").strip()


def _format_extinf(res: CheckResult) -> str:
    ch = res.channel
    group_label = ch.display_group(res.mode)
    attrs: list[str] = []
    if ch.tvg_id:
        attrs.append(f'tvg-id="{_escape_attr(ch.tvg_id)}"')
    if ch.tvg_name:
        attrs.append(f'tvg-name="{_escape_attr(ch.tvg_name)}"')
    if ch.tvg_logo:
        attrs.append(f'tvg-logo="{_escape_attr(ch.tvg_logo)}"')
    attrs.append(f'group-title="{_escape_attr(group_label)}"')
    return f"#EXTINF:-1 {' '.join(attrs)},{ch.name}"


def _sort_key(res: CheckResult) -> tuple[int, float]:
    mode_rank = {"direct": 0, "proxy": 1, "geo_proxy": 2, "failed": 3}.get(res.mode, 3)
    lat = res.latency_ms if res.latency_ms is not None else float("inf")
    return (mode_rank, lat)


def _limit_per_channel(items: list[CheckResult], max_per_channel: int) -> tuple[list[CheckResult], int]:
    """Within each display group, keep at most max_per_channel fastest links per normalized name."""
    if max_per_channel <= 0:
        return items, 0

    grouped: dict[str, list[CheckResult]] = defaultdict(list)
    for item in items:
        grouped[item.channel.display_group(item.mode)].append(item)

    kept: list[CheckResult] = []
    trimmed = 0
    for group_items in grouped.values():
        group_items.sort(key=_sort_key)
        seen_names: dict[str, int] = defaultdict(int)
        for item in group_items:
            key = normalize_channel_name(item.channel.name)
            if seen_names[key] >= max_per_channel:
                trimmed += 1
                continue
            seen_names[key] += 1
            kept.append(item)
    return kept, trimmed


def _write_m3u(path: Path, epg_urls: list[str], items: list[CheckResult]) -> None:
    lines: list[str] = []
    if epg_urls:
        lines.append(f'#EXTM3U x-tvg-url="{",".join(epg_urls)}"')
    else:
        lines.append("#EXTM3U")

    grouped: dict[str, list[CheckResult]] = defaultdict(list)
    for item in items:
        grouped[item.channel.display_group(item.mode)].append(item)

    for group_items in grouped.values():
        group_items.sort(key=_sort_key)
        for item in group_items:
            lines.append(_format_extinf(item))
            lines.append(item.channel.url)

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_report(
    path: Path,
    source_label: str,
    stats: ParseStats,
    all_results: list[CheckResult],
    kept_valid: list[CheckResult],
    trimmed_count: int,
    max_per_channel: int,
    proxy_used: str | None,
    elapsed_seconds: float,
    updated_at: str,
    env_label: str = "direct",
    cache_restored: int = 0,
) -> None:
    raw_valid_count = sum(1 for r in all_results if r.ok)
    domestic = [r for r in kept_valid if not r.channel.is_overseas]
    overseas_direct = [r for r in kept_valid if r.channel.is_overseas and r.mode == "direct"]
    overseas_proxy = [r for r in kept_valid if r.channel.is_overseas and r.mode == "proxy"]
    overseas_geo = [r for r in kept_valid if r.channel.is_overseas and r.mode == "geo_proxy"]
    community_valid = [r for r in kept_valid if r.channel.source != "primary"]
    failed = [r for r in all_results if not r.ok]

    source_stats: dict[str, dict[str, int]] = {}
    for r in all_results:
        st = source_stats.setdefault(r.channel.source, {"checked": 0, "valid": 0, "kept": 0})
        st["checked"] += 1
        if r.ok:
            st["valid"] += 1
    for r in kept_valid:
        source_stats.setdefault(r.channel.source, {"checked": 0, "valid": 0, "kept": 0})["kept"] += 1

    group_stats: dict[str, dict[str, float]] = {}
    for r in all_results:
        g = r.channel.display_group(r.mode) if r.ok else r.channel.group
        st = group_stats.setdefault(g, {"valid": 0, "failed": 0, "lat_sum": 0.0, "lat_cnt": 0})
        if r.ok:
            st["valid"] += 1
            if r.latency_ms is not None:
                st["lat_sum"] += r.latency_ms
                st["lat_cnt"] += 1
        else:
            st["failed"] += 1

    lines = [
        "# 直播源更新报告",
        "",
        f"- **更新时间**：{updated_at}",
        f"- **订阅来源**：{source_label}",
        f"- **运行环境**：{env_label}",
        f"- **代理端口**：{proxy_used if proxy_used else '未启用（直连或系统全局 VPN）'}",
        f"- **单频道线路上限**：{max_per_channel if max_per_channel > 0 else '不限制'}",
        f"- **检测耗时**：{elapsed_seconds:.1f} 秒",
        "",
        "## 总体统计",
        "",
        "| 指标 | 数量 |",
        "| :--- | ---: |",
        f"| 原始频道总数 | {stats.total_raw} |",
        f"| 剔除排除分组（含 V6网络专用/广告组） | {stats.dropped_group} |",
        f"| 剔除广告/占位提示 | {stats.dropped_ad_or_tip} |",
        f"| 剔除 IPv6 字面量 URL | {stats.dropped_ipv6} |",
        f"| 剔除重复 URL | {stats.dropped_duplicate} |",
        f"| 剔除无效协议/URL | {stats.dropped_invalid_url} |",
        f"| 本轮合并后总频道数 | {len(all_results)} |",
        f"| 跨环境缓存补回有效数 | {cache_restored} |",
        f"| 有效/保留频道数（裁剪前） | {raw_valid_count} |",
        f"| 同名频道超出上限裁剪 | {trimmed_count} |",
        f"| **最终输出有效频道数** | **{len(kept_valid)}** |",
        f"| ├ 国内及常规有效 | {len(domestic)} |",
        f"| ├ 大陆外直连有效 | {len(overseas_direct)} |",
        f"| ├ 大陆外代理有效 | {len(overseas_proxy)} |",
        f"| ├ 大陆外需对应地区代理（保留） | {len(overseas_geo)} |",
        f"| └ 来自 GitHub/网络精选 | {len(community_valid)} |",
        f"| 明确死链剔除数 | {len(failed)} |",
        "",
        "## 来源贡献统计",
        "",
        "| 来源 | 检测数 | 探活/保留 | 最终输出 |",
        "| :--- | ---: | ---: | ---: |",
    ]

    for src_name, st in sorted(source_stats.items(), key=lambda kv: (-kv[1]["kept"], kv[0])):
        lines.append(f"| {src_name} | {st['checked']} | {st['valid']} | {st['kept']} |")

    lines.extend(
        [
            "",
            "## 分组明细",
            "",
            "| 分组 | 有效/保留 | 死链 | 平均延迟 (ms) |",
            "| :--- | ---: | ---: | ---: |",
        ]
    )

    for g, st in sorted(group_stats.items(), key=lambda kv: (-kv[1]["valid"], kv[0])):
        valid_cnt = int(st["valid"])
        failed_cnt = int(st["failed"])
        lat_cnt = int(st["lat_cnt"])
        avg_lat = f"{st['lat_sum'] / lat_cnt:.0f}" if lat_cnt > 0 else "-"
        lines.append(f"| {g} | {valid_cnt} | {failed_cnt} | {avg_lat} |")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_outputs(
    output_dir: Path,
    epg_urls: list[str],
    source_url: str,
    stats: ParseStats,
    results: list[CheckResult],
    proxy_used: str | None,
    elapsed_seconds: float,
    max_per_channel: int = 5,
    env_label: str = "direct",
    cache_restored: int = 0,
) -> dict[str, Path]:
    """Write live.m3u, split playlists, community.m3u, and report.md into output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    raw_valid = [r for r in results if r.ok]
    kept_valid, trimmed_count = _limit_per_channel(raw_valid, max_per_channel)

    domestic = [r for r in kept_valid if not r.channel.is_overseas]
    overseas_direct = [r for r in kept_valid if r.channel.is_overseas and r.mode == "direct"]
    overseas_proxy = [r for r in kept_valid if r.channel.is_overseas and r.mode == "proxy"]
    overseas_geo = [r for r in kept_valid if r.channel.is_overseas and r.mode == "geo_proxy"]
    community_only = [r for r in kept_valid if r.channel.source != "primary"]

    paths = {
        "live": output_dir / "live.m3u",
        "domestic": output_dir / "domestic.m3u",
        "overseas_direct": output_dir / "overseas_direct.m3u",
        "overseas_proxy": output_dir / "overseas_proxy.m3u",
        "overseas_geo": output_dir / "overseas_geo.m3u",
        "community": output_dir / "community.m3u",
        "report": output_dir / "report.md",
    }

    _write_m3u(paths["live"], epg_urls, kept_valid)
    _write_m3u(paths["domestic"], epg_urls, domestic)
    _write_m3u(paths["overseas_direct"], epg_urls, overseas_direct)
    _write_m3u(paths["overseas_proxy"], epg_urls, overseas_proxy)
    _write_m3u(paths["overseas_geo"], epg_urls, overseas_geo)
    _write_m3u(paths["community"], epg_urls, community_only)
    _write_report(
        paths["report"],
        source_label=source_url,
        stats=stats,
        all_results=results,
        kept_valid=kept_valid,
        trimmed_count=trimmed_count,
        max_per_channel=max_per_channel,
        proxy_used=proxy_used,
        elapsed_seconds=elapsed_seconds,
        updated_at=updated_at,
        env_label=env_label,
        cache_restored=cache_restored,
    )
    return paths
