from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .models import CheckResult, ParseStats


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


def _write_m3u(path: Path, epg_urls: list[str], items: list[CheckResult]) -> None:
    lines: list[str] = []
    if epg_urls:
        lines.append(f'#EXTM3U x-tvg-url="{",".join(epg_urls)}"')
    else:
        lines.append("#EXTM3U")

    # Preserve group order while sorting channels inside each group by latency ascending
    grouped: dict[str, list[CheckResult]] = defaultdict(list)
    for item in items:
        grouped[item.channel.display_group(item.mode)].append(item)

    for group_name, group_items in grouped.items():
        group_items.sort(key=lambda r: r.latency_ms if r.latency_ms is not None else float("inf"))
        for item in group_items:
            lines.append(_format_extinf(item))
            lines.append(item.channel.url)

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_report(
    path: Path,
    source_url: str,
    stats: ParseStats,
    results: list[CheckResult],
    proxy_used: str | None,
    elapsed_seconds: float,
    updated_at: str,
) -> None:
    valid = [r for r in results if r.ok]
    domestic = [r for r in valid if not r.channel.is_overseas]
    overseas_direct = [r for r in valid if r.channel.is_overseas and r.mode == "direct"]
    overseas_proxy = [r for r in valid if r.channel.is_overseas and r.mode == "proxy"]
    failed = [r for r in results if not r.ok]

    group_stats: dict[str, dict[str, float]] = {}
    for r in results:
        g = r.channel.display_group(r.mode) if r.ok else r.channel.group
        st = group_stats.setdefault(g, {"valid": 0, "failed": 0, "lat_sum": 0.0})
        if r.ok:
            st["valid"] += 1
            if r.latency_ms is not None:
                st["lat_sum"] += r.latency_ms
        else:
            st["failed"] += 1

    lines = [
        "# 直播源更新报告",
        "",
        f"- **更新时间**：{updated_at}",
        f"- **订阅来源**：{source_url}",
        f"- **代理状态**：{proxy_used if proxy_used else '未启用（仅直连）'}",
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
        f"| 进入检测频道数 | {len(results)} |",
        f"| **有效频道总数** | **{len(valid)}** |",
        f"| ├ 国内及常规有效 | {len(domestic)} |",
        f"| ├ 大陆外直连有效 | {len(overseas_direct)} |",
        f"| └ 大陆外代理有效 | {len(overseas_proxy)} |",
        f"| 失效频道数 | {len(failed)} |",
        "",
        "## 分组明细",
        "",
        "| 分组 | 有效 | 失效 | 平均延迟 (ms) |",
        "| :--- | ---: | ---: | ---: |",
    ]

    for g, st in sorted(group_stats.items(), key=lambda kv: (-kv[1]["valid"], kv[0])):
        valid_cnt = int(st["valid"])
        failed_cnt = int(st["failed"])
        avg_lat = f"{st['lat_sum'] / valid_cnt:.0f}" if valid_cnt > 0 else "-"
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
) -> dict[str, Path]:
    """Write live.m3u, split playlists, and report.md into output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    valid = [r for r in results if r.ok]
    domestic = [r for r in valid if not r.channel.is_overseas]
    overseas_direct = [r for r in valid if r.channel.is_overseas and r.mode == "direct"]
    overseas_proxy = [r for r in valid if r.channel.is_overseas and r.mode == "proxy"]

    paths = {
        "live": output_dir / "live.m3u",
        "domestic": output_dir / "domestic.m3u",
        "overseas_direct": output_dir / "overseas_direct.m3u",
        "overseas_proxy": output_dir / "overseas_proxy.m3u",
        "report": output_dir / "report.md",
    }

    _write_m3u(paths["live"], epg_urls, valid)
    _write_m3u(paths["domestic"], epg_urls, domestic)
    _write_m3u(paths["overseas_direct"], epg_urls, overseas_direct)
    _write_m3u(paths["overseas_proxy"], epg_urls, overseas_proxy)
    _write_report(
        paths["report"],
        source_url=source_url,
        stats=stats,
        results=results,
        proxy_used=proxy_used,
        elapsed_seconds=elapsed_seconds,
        updated_at=updated_at,
    )
    return paths
