from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .curated import build_curated
from .models import CheckResult, ParseStats
from .organizer import (
    channel_in_group_sort_key,
    dedup_key,
    format_display_name,
    group_sort_rank,
    organize_channel,
)
from .packs import write_resource_packs

_CLASSIC_CN_GROUPS = (
    "📺 央视频道",
    "📡 卫视频道",
    "🎬 影视剧场",
    "⚽ 体育赛事",
)
_CLASSIC_CN_EXCLUDE_RE = re.compile(r"91\s*康|康先生|美国之音|\bvoa\b|voa-|爆操", re.IGNORECASE)


def _escape_attr(value: str) -> str:
    return value.replace('"', "'").replace("\n", " ").replace("\r", " ").strip()


def _format_extinf(res: CheckResult, group_title_override: str | None = None) -> str:
    ch = res.channel
    display_name = format_display_name(res)
    group_label = group_title_override if group_title_override is not None else ch.group
    attrs: list[str] = []
    if ch.tvg_id:
        attrs.append(f'tvg-id="{_escape_attr(ch.tvg_id)}"')
    if ch.tvg_name:
        attrs.append(f'tvg-name="{_escape_attr(ch.tvg_name)}"')
    if ch.tvg_logo:
        attrs.append(f'tvg-logo="{_escape_attr(ch.tvg_logo)}"')
    attrs.append(f'group-title="{_escape_attr(group_label)}"')
    return f"#EXTINF:-1 {' '.join(attrs)},{display_name}"


def _sort_key(res: CheckResult) -> tuple[int, float, int]:
    mode_rank = {"direct": 0, "proxy": 1, "geo_proxy": 2, "failed": 3}.get(res.mode, 3)
    lat = res.latency_ms if res.latency_ms is not None else float("inf")
    g_rank = group_sort_rank(res.channel.group)[0]
    return (mode_rank, lat, g_rank)


def _limit_per_channel_global(
    items: list[CheckResult],
    max_per_channel: int,
) -> tuple[list[CheckResult], int]:
    """Globally deduplicate by normalized channel name across all groups, keeping best max_per_channel links."""
    if max_per_channel <= 0:
        return items, 0

    ordered = sorted(items, key=_sort_key)
    seen_counts: dict[tuple[bool, str], int] = defaultdict(int)
    kept: list[CheckResult] = []
    trimmed = 0

    for item in ordered:
        key = dedup_key(item.channel)
        if seen_counts[key] >= max_per_channel:
            trimmed += 1
            continue
        seen_counts[key] += 1
        kept.append(item)

    return kept, trimmed


def _write_m3u(path: Path, epg_urls: list[str], items: list[CheckResult], updated_at: str) -> None:
    lines: list[str] = []
    if epg_urls:
        lines.append(f'#EXTM3U x-tvg-url="{",".join(epg_urls)}"')
    else:
        lines.append("#EXTM3U")

    grouped: dict[str, list[CheckResult]] = defaultdict(list)
    for item in items:
        grouped[item.channel.group].append(item)

    sorted_group_names = sorted(grouped.keys(), key=group_sort_rank)
    if sorted_group_names:
        total_links = len(items)
        total_groups = len(sorted_group_names)
        unique_total = len({dedup_key(it.channel) for it in items})
        first_group_items = sorted(grouped[sorted_group_names[0]], key=channel_in_group_sort_key)
        fallback_url = first_group_items[0].channel.url
        short_date = updated_at[5:10] if len(updated_at) >= 10 else updated_at
        summary_group = f"📊 合计 {total_links} 条 / {total_groups} 组"
        summary_name = f"共 {unique_total} 台 · {total_links} 条可看 · 更新 {short_date}"
        lines.append(f'#EXTINF:-1 tvg-name="合计统计" group-title="{summary_group}",{summary_name}')
        lines.append(fallback_url)

    for group_name in sorted_group_names:
        group_items = grouped[group_name]
        group_items.sort(key=channel_in_group_sort_key)
        group_label_with_count = f"{group_name} ({len(group_items)})"
        for item in group_items:
            lines.append(_format_extinf(item, group_title_override=group_label_with_count))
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
    pack_entries: list[dict[str, object]] | None = None,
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

    group_stats: dict[str, dict[str, object]] = {}
    for r in kept_valid:
        g = r.channel.group
        st = group_stats.setdefault(
            g,
            {"unique": set(), "valid": 0, "failed": 0, "lat_sum": 0.0, "lat_cnt": 0},
        )
        st["unique"].add(dedup_key(r.channel))  # type: ignore[union-attr]
        st["valid"] = int(st["valid"]) + 1
        if r.latency_ms is not None:
            st["lat_sum"] = float(st["lat_sum"]) + r.latency_ms
            st["lat_cnt"] = int(st["lat_cnt"]) + 1
    for r in failed:
        g = r.channel.group
        st = group_stats.setdefault(
            g,
            {"unique": set(), "valid": 0, "failed": 0, "lat_sum": 0.0, "lat_cnt": 0},
        )
        st["failed"] = int(st["failed"]) + 1

    sorted_groups = sorted(group_stats.keys(), key=group_sort_rank)
    total_unique = len({dedup_key(r.channel) for r in kept_valid})
    total_valid = len(kept_valid)
    total_failed = len(failed)
    total_lat_sum = sum(float(st["lat_sum"]) for st in group_stats.values())
    total_lat_cnt = sum(int(st["lat_cnt"]) for st in group_stats.values())
    total_avg_lat = f"{total_lat_sum / total_lat_cnt:.0f}" if total_lat_cnt > 0 else "-"

    lines = [
        "# 直播源更新报告",
        "",
        f"- **更新时间**：{updated_at}",
        f"- **订阅来源**：{source_label}",
        f"- **运行环境**：{env_label}",
        f"- **代理端口**：{proxy_used if proxy_used else '未启用（直连或系统全局 VPN）'}",
        f"- **全局单频道线路上限**：{max_per_channel if max_per_channel > 0 else '不限制'}",
        f"- **检测/整理耗时**：{elapsed_seconds:.1f} 秒",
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
        f"| 本轮输入频道总数 | {len(all_results)} |",
        f"| 跨环境缓存补回有效数 | {cache_restored} |",
        f"| 有效/保留频道数（去重前） | {raw_valid_count} |",
        f"| 全局同名频道去重裁剪 | {trimmed_count} |",
        f"| **最终输出有效频道数** | **{total_valid}** |",
        f"| ├ 独立频道数（去重台数） | {total_unique} |",
        f"| ├ 国内及常规有效 | {len(domestic)} |",
        f"| ├ 大陆外直连有效 | {len(overseas_direct)} |",
        f"| ├ 大陆外代理有效 | {len(overseas_proxy)} |",
        f"| ├ 大陆外需地区代理（保留） | {len(overseas_geo)} |",
        f"| └ 来自 GitHub/网络精选 | {len(community_valid)} |",
        f"| 明确死链剔除数 | {total_failed} |",
        "",
        "## 分组明细（按国家/地区优先排序）",
        "",
        "| 分组 | 独立频道数 | 可看总线路 | 死链 | 平均延迟 (ms) |",
        "| :--- | ---: | ---: | ---: | ---: |",
        f"| **合计（{len(sorted_groups)} 组）** | **{total_unique}** | **{total_valid}** | **{total_failed}** | **{total_avg_lat}** |",
    ]

    for g in sorted_groups:
        st = group_stats[g]
        unique_cnt = len(st["unique"])  # type: ignore[arg-type]
        valid_cnt = int(st["valid"])
        failed_cnt = int(st["failed"])
        lat_cnt = int(st["lat_cnt"])
        avg_lat = f"{float(st['lat_sum']) / lat_cnt:.0f}" if lat_cnt > 0 else "-"
        lines.append(f"| {g} | {unique_cnt} | {valid_cnt} | {failed_cnt} | {avg_lat} |")

    if pack_entries:
        lines.extend(
            [
                "",
                f"## 用户可选资源包清单（{len(pack_entries)} 个独立包）",
                "",
                "| 资源包 ID | 名称 | 维度 | 独立频道数 | 可看总线路 | 文件路径 |",
                "| :--- | :--- | :---: | ---: | ---: | :--- |",
            ]
        )
        for p in pack_entries:
            dim_label = "地区包" if p.get("dimension") == "region" else "专题包"
            lines.append(
                f"| `{p['pack_id']}` | {p['title']} | {dim_label} | "
                f"{p['unique_channels']} | {p['total_links']} | `{p['filename']}` |"
            )

    lines.extend(
        [
            "",
            "## 来源贡献统计",
            "",
            "| 来源 | 输入数 | 探活/保留 | 最终输出 |",
            "| :--- | ---: | ---: | ---: |",
        ]
    )

    for src_name, st in sorted(source_stats.items(), key=lambda kv: (-kv[1]["kept"], kv[0])):
        lines.append(f"| {src_name} | {st['checked']} | {st['valid']} | {st['kept']} |")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_outputs(
    output_dir: Path,
    epg_urls: list[str],
    source_url: str,
    stats: ParseStats,
    results: list[CheckResult],
    proxy_used: str | None,
    elapsed_seconds: float,
    max_per_channel: int = 3,
    env_label: str = "direct",
    cache_restored: int = 0,
) -> dict[str, Path]:
    """Write reorganized live.m3u, split playlists, community.m3u, and report.md into output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    organized_results = [
        replace(r, channel=organize_channel(r.channel))
        for r in results
    ]

    raw_valid = [r for r in organized_results if r.ok]
    kept_valid, trimmed_count = _limit_per_channel_global(raw_valid, max_per_channel)

    domestic = [r for r in kept_valid if not r.channel.is_overseas]
    classic_cn = [
        r
        for r in domestic
        if (r.channel.group in _CLASSIC_CN_GROUPS or r.channel.group.startswith("🏙️ 地方"))
        and not _CLASSIC_CN_EXCLUDE_RE.search(f"{r.channel.name} {r.channel.tvg_name} {r.channel.url}")
    ]
    overseas_direct = [r for r in kept_valid if r.channel.is_overseas and r.mode == "direct"]
    overseas_proxy = [r for r in kept_valid if r.channel.is_overseas and r.mode == "proxy"]
    overseas_geo = [r for r in kept_valid if r.channel.is_overseas and r.mode == "geo_proxy"]
    community_only = [r for r in kept_valid if r.channel.source != "primary"]

    catalog_path, pack_entries = write_resource_packs(
        output_dir=output_dir,
        epg_urls=epg_urls,
        kept_valid=kept_valid,
        updated_at=updated_at,
        write_m3u_fn=_write_m3u,
    )

    paths = {
        "live": output_dir / "live.m3u",
        "domestic": output_dir / "domestic.m3u",
        "classic_cn": output_dir / "大陆经典.m3u",
        "overseas_direct": output_dir / "overseas_direct.m3u",
        "overseas_proxy": output_dir / "overseas_proxy.m3u",
        "overseas_geo": output_dir / "overseas_geo.m3u",
        "community": output_dir / "community.m3u",
        "packs_catalog": catalog_path,
        "report": output_dir / "report.md",
    }

    _write_m3u(paths["live"], epg_urls, kept_valid, updated_at)
    _write_m3u(paths["domestic"], epg_urls, domestic, updated_at)
    _write_m3u(paths["classic_cn"], epg_urls, classic_cn, updated_at)
    _write_m3u(paths["overseas_direct"], epg_urls, overseas_direct, updated_at)
    _write_m3u(paths["overseas_proxy"], epg_urls, overseas_proxy, updated_at)
    _write_m3u(paths["overseas_geo"], epg_urls, overseas_geo, updated_at)
    _write_m3u(paths["community"], epg_urls, community_only, updated_at)
    build_curated(paths["live"], output_dir / "curated.m3u")
    _write_report(
        paths["report"],
        source_label=source_url,
        stats=stats,
        all_results=organized_results,
        kept_valid=kept_valid,
        trimmed_count=trimmed_count,
        max_per_channel=max_per_channel,
        proxy_used=proxy_used,
        elapsed_seconds=elapsed_seconds,
        updated_at=updated_at,
        env_label=env_label,
        cache_restored=cache_restored,
        pack_entries=pack_entries,
    )
    return paths
