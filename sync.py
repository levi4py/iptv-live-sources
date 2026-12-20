#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import yaml

from iptv_sync.cache_store import (
    EnvMode,
    bootstrap_cache_from_m3u,
    detect_vpn_interface,
    load_verified_cache_map,
    merge_with_other_env_cache,
    save_cache,
)
from iptv_sync.checker import check_channels
from iptv_sync.crawler import fetch_community_sources
from iptv_sync.git_sync import commit_and_push
from iptv_sync.models import Channel, CheckMode, CheckResult, ParseStats
from iptv_sync.organizer import detect_mode_from_labels
from iptv_sync.parser import normalize_url, parse_m3u, parse_playlist
from iptv_sync.writer import write_outputs

BASE_DIR = Path(__file__).resolve().parent


def load_config(config_path: Path) -> dict[str, Any]:
    with config_path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data


async def fetch_subscription(url: str, user_agent: str, timeout: float = 30.0) -> str:
    async with httpx.AsyncClient(
        headers={"User-Agent": user_agent},
        follow_redirects=True,
        verify=False,
        trust_env=False,
    ) as client:
        resp = await client.get(url, timeout=timeout)
        resp.raise_for_status()
        return resp.text


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="拉取 IPTV 订阅源与 GitHub 开源源，清洗/去 IPv6/双环境合并验活，并更新保存到 GitHub。"
    )
    parser.add_argument("--config", type=Path, default=BASE_DIR / "config.yaml", help="配置文件路径")
    parser.add_argument("--source", type=str, default=None, help="覆盖订阅源 URL")
    parser.add_argument("--input-file", type=Path, default=None, help="从本地 M3U 文件读取（跳过下载）")
    parser.add_argument(
        "--mode",
        choices=["auto", "direct", "vpn"],
        default="auto",
        help="当前网络环境模式：auto 自动识别全局 VPN 网卡（如 surfshark_tun），direct 直连，vpn 全局代理",
    )
    parser.add_argument("--proxy", type=str, default=None, help="大陆外回退代理地址，如 http://127.0.0.1:7890")
    parser.add_argument("--no-proxy", action="store_true", help="禁用本地代理端口")
    parser.add_argument("--no-cache", action="store_true", help="禁用双环境缓存读写与合并")
    parser.add_argument(
        "--skip-cached",
        action="store_true",
        help="跳过已在缓存中验证有效的 URL，仅探活新源与上次未通的源（极速补测）",
    )
    parser.add_argument(
        "--bootstrap-from-output",
        choices=["direct", "vpn"],
        default=None,
        help="仅将当前 output/live.m3u 快速导入为 direct 或 vpn 缓存（不发起网络请求）",
    )
    parser.add_argument(
        "--reorganize-only",
        action="store_true",
        help="不发起网络探活，直接对当前 output/live.m3u 执行美化、按国家/地区重组与全局去重",
    )
    parser.add_argument("--concurrency", type=int, default=None, help="覆盖直连并发数")
    parser.add_argument("--timeout", type=float, default=None, help="覆盖请求超时（秒）")
    parser.add_argument("--limit", type=int, default=None, help="仅检测前 N 条频道（用于快速测试）")
    parser.add_argument("--no-community", action="store_true", help="跳过 GitHub/网络精选源，仅检测主订阅")
    parser.add_argument("--community-only", action="store_true", help="仅爬取并检测 GitHub/网络精选源")
    parser.add_argument("--discover", action="store_true", help="开启 GitHub Search API 自动发现新仓库")
    parser.add_argument("--max-per-channel", type=int, default=None, help="同分组同名频道最多保留线路数（默认读取配置）")
    parser.add_argument("--output-dir", type=Path, default=None, help="覆盖输出目录")
    parser.add_argument("--no-push", action="store_true", help="只生成本地文件，不执行 git 提交和推送")
    return parser.parse_args()


def _check_proxy_reachable(proxy_url: str, timeout: float = 2.0) -> bool:
    parsed = urlsplit(proxy_url)
    host = parsed.hostname
    port = parsed.port
    if not host or not port:
        return True
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _resolve_env_mode(requested_mode: str) -> tuple[EnvMode, str]:
    if requested_mode == "direct":
        return "direct", "direct（手动指定直连）"
    if requested_mode == "vpn":
        return "proxy", "vpn（手动指定全局 VPN/代理）"
    vpn_iface = detect_vpn_interface()
    if vpn_iface:
        return "proxy", f"vpn（自动检测到全局 VPN 网卡: {vpn_iface}）"
    return "direct", "direct（自动检测：无全局 VPN 网卡）"


def _make_progress_printer(step: int = 50, interval_sec: float = 5.0):
    counts = {"ok": 0, "direct": 0, "proxy": 0, "geo": 0, "failed": 0}
    start = time.monotonic()
    last_print = start

    def _on_progress(done: int, total: int, res: CheckResult) -> None:
        nonlocal last_print
        if res.ok:
            counts["ok"] += 1
            if res.mode == "proxy":
                counts["proxy"] += 1
            elif res.mode == "geo_proxy":
                counts["geo"] += 1
            else:
                counts["direct"] += 1
        else:
            counts["failed"] += 1

        now = time.monotonic()
        if done % step == 0 or done == total or (now - last_print) >= interval_sec:
            last_print = now
            elapsed = max(0.001, now - start)
            rate = done / elapsed
            pct = (done / total * 100.0) if total else 100.0
            print(
                f"进度: {done}/{total} ({pct:5.1f}%) | "
                f"保留 {counts['ok']} (直连 {counts['direct']} / 代理 {counts['proxy']} / 地区锁 {counts['geo']}) | "
                f"死链 {counts['failed']} | {rate:4.1f} 条/秒",
                flush=True,
            )

    return _on_progress


async def main_async(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    output_dir = args.output_dir or (BASE_DIR / str(config.get("output_dir", "output")))
    cache_dir = BASE_DIR / str(config.get("cache_dir", "cache"))
    cache_max_age = float(config.get("cache_max_age_days", 7.0))

    if args.bootstrap_from_output:
        target_env: EnvMode = "proxy" if args.bootstrap_from_output == "vpn" else "direct"
        live_path = output_dir / "live.m3u"
        if not live_path.exists():
            print(f"错误: 找不到 {live_path}，无法导入缓存。", file=sys.stderr)
            return 2
        cache_path, cnt = bootstrap_cache_from_m3u(
            m3u_path=live_path,
            cache_dir=cache_dir,
            env_mode=target_env,
            config=config,
            community_m3u_path=output_dir / "community.m3u",
        )
        print(f"已从 {live_path} 导入 {cnt} 条有效频道到缓存: {cache_path}")
        return 0

    source_url = args.source or str(config.get("source_url", "")).strip()
    user_agent = str(config.get("user_agent", "AptvPlayer/1.4.2"))
    env_mode, env_label = _resolve_env_mode(args.mode)

    if args.concurrency is not None:
        config["concurrency_direct"] = args.concurrency
    if args.timeout is not None:
        config["timeout_seconds"] = args.timeout

    if args.no_proxy:
        proxy_url: str | None = None
    else:
        proxy_url = (
            args.proxy
            or os.environ.get("IPTV_PROXY")
            or str(config.get("proxy", "")).strip()
            or None
        )
        if proxy_url and not _check_proxy_reachable(proxy_url):
            print(
                f"警告: 代理 {proxy_url} 当前无法连接（端口未监听或被拒绝），"
                f"将自动降级为无本地代理端口模式。"
            )
            proxy_url = None

    max_per_channel = (
        args.max_per_channel
        if args.max_per_channel is not None
        else int(config.get("max_links_per_channel", 3))
    )

    if args.reorganize_only:
        live_path = output_dir / "live.m3u"
        if not live_path.exists():
            print(f"错误: 找不到 {live_path}，无法重组。", file=sys.stderr)
            return 2
        t0 = time.monotonic()
        community_urls: set[str] = set()
        comm_path = output_dir / "community.m3u"
        if comm_path.exists():
            c_parsed = parse_m3u(comm_path.read_text(encoding="utf-8", errors="ignore"), config, source="community")
            community_urls = {normalize_url(ch.url) for ch in c_parsed.channels}

        raw_text = live_path.read_text(encoding="utf-8", errors="ignore")
        # Read original group-title before parse_m3u strips -直连/-代理/-需对应地区代理 suffixes
        raw_mode_by_url: dict[str, CheckMode] = {}
        pending_mode: CheckMode | None = None
        for ln in raw_text.splitlines():
            s = ln.strip()
            if s.startswith("#EXTINF"):
                if "-需对应地区代理" in s or "[需地区代理]" in s or "[需对应地区代理]" in s:
                    pending_mode = "geo_proxy"
                elif "-代理" in s or "[代理]" in s:
                    pending_mode = "proxy"
                elif "-直连" in s or "[直连]" in s:
                    pending_mode = "direct"
                else:
                    pending_mode = None
            elif s and not s.startswith("#"):
                if pending_mode is not None:
                    raw_mode_by_url[normalize_url(s)] = pending_mode
                pending_mode = None

        raw_parsed = parse_m3u(raw_text, config, source="primary")
        reorg_results: list[CheckResult] = []
        for ch in raw_parsed.channels:
            if normalize_url(ch.url) in community_urls:
                ch.source = "community"
            inferred_mode = raw_mode_by_url.get(normalize_url(ch.url)) or detect_mode_from_labels(ch.group, ch.name) or "direct"
            reorg_results.append(
                CheckResult(
                    channel=ch,
                    ok=True,
                    mode=inferred_mode,
                    latency_ms=None,
                    status_code=200,
                    reason=f"reorganized_{inferred_mode}",
                    resolved_url=ch.url,
                )
            )
        elapsed = time.monotonic() - t0
        paths = write_outputs(
            output_dir=output_dir,
            epg_urls=raw_parsed.epg_urls,
            source_url="本地重组（output/live.m3u）",
            stats=raw_parsed.stats,
            results=reorg_results,
            proxy_used=None,
            elapsed_seconds=elapsed,
            max_per_channel=max_per_channel,
            env_label="reorganize-only（免重测）",
            cache_restored=0,
        )
        print(f"重组完成! 输入 {len(reorg_results)} 条，耗时 {elapsed:.2f} 秒。")
        for key, p in paths.items():
            print(f"  - {key}: {p}")

        git_cfg = config.get("git", {}) or {}
        if (not args.no_push) and bool(git_cfg.get("auto_push", True)):
            ok, msg = commit_and_push(
                repo_dir=BASE_DIR,
                output_dir=output_dir,
                valid_count=len(reorg_results),
                commit_prefix=str(git_cfg.get("commit_prefix", "chore: reorganize playlists")),
                branch=str(git_cfg.get("branch", "main")),
            )
            print(msg)
            return 0 if ok else 1
        return 0

    print(f"当前运行环境: {env_label}")

    t0 = time.monotonic()
    epg_urls: list[str] = []
    epg_seen: set[str] = set()
    url_seen: set[str] = set()
    channels: list[Channel] = []
    total_stats = ParseStats()
    source_labels: list[str] = []

    def _merge_parsed(parsed) -> int:
        added = 0
        for epg in parsed.epg_urls:
            if epg not in epg_seen:
                epg_seen.add(epg)
                epg_urls.append(epg)
        total_stats.total_raw += parsed.stats.total_raw
        total_stats.dropped_group += parsed.stats.dropped_group
        total_stats.dropped_ad_or_tip += parsed.stats.dropped_ad_or_tip
        total_stats.dropped_ipv6 += parsed.stats.dropped_ipv6
        total_stats.dropped_duplicate += parsed.stats.dropped_duplicate
        total_stats.dropped_invalid_url += parsed.stats.dropped_invalid_url

        for ch in parsed.channels:
            norm = normalize_url(ch.url)
            if norm in url_seen:
                total_stats.dropped_duplicate += 1
                continue
            url_seen.add(norm)
            channels.append(ch)
            total_stats.kept += 1
            if ch.is_overseas:
                total_stats.kept_overseas += 1
            else:
                total_stats.kept_domestic += 1
            added += 1
        return added

    if not args.community_only:
        if args.input_file:
            print(f"正在读取本地文件: {args.input_file}")
            raw_text = args.input_file.read_text(encoding="utf-8", errors="ignore")
            source_labels.append(str(args.input_file))
        else:
            if not source_url:
                print("错误: 未配置 source_url，也未指定 --input-file。", file=sys.stderr)
                return 2
            print(f"正在下载主订阅源: {source_url}")
            raw_text = await fetch_subscription(source_url, user_agent=user_agent)
            source_labels.append(source_url)
        added = _merge_parsed(parse_playlist(raw_text, config, source="primary"))
        print(f"  主订阅解析保留 {added} 条频道")

    if not args.no_community:
        print("正在爬取 GitHub / 网络精选直播源 ...")
        crawl = await fetch_community_sources(
            config=config,
            user_agent=user_agent,
            enable_discovery=args.discover,
        )
        source_labels.append(f"GitHub/社区源 ({len(crawl.succeeded)} 成功 / {len(crawl.failed)} 失败)")
        print(
            f"社区源抓取完成: 成功 {len(crawl.succeeded)} 个, 失败 {len(crawl.failed)} 个"
            + (f", 自动发现仓库 {crawl.discovered_repos} 个" if args.discover else "")
        )
        for name, url, err in crawl.failed:
            print(f"  [跳过] {name} ({err}): {url}")
        for fetched in crawl.succeeded:
            parsed = parse_playlist(
                fetched.text,
                config,
                default_group=fetched.default_group,
                force_overseas=fetched.is_overseas,
                source=fetched.name,
            )
            if fetched.max_channels and len(parsed.channels) > fetched.max_channels:
                parsed.channels = parsed.channels[: fetched.max_channels]
            added = _merge_parsed(parsed)
            tag = "[发现] " if fetched.discovered else ""
            print(f"  + {tag}{fetched.name}: 新增 {added} 条 (原始 {parsed.stats.total_raw})")

    st = total_stats
    source_label = " + ".join(source_labels) if source_labels else source_url
    print(
        f"合并解析完成: 原始 {st.total_raw} 条 | "
        f"剔除分组 {st.dropped_group} | 剔除广告/提示 {st.dropped_ad_or_tip} | "
        f"剔除 IPv6 {st.dropped_ipv6} | 去重 {st.dropped_duplicate} | "
        f"保留待测 {st.kept} 条 (国内/常规 {st.kept_domestic}, 大陆外 {st.kept_overseas})"
    )

    if args.limit is not None and args.limit > 0:
        channels = channels[: args.limit]
        print(f"测试模式: 仅检测前 {len(channels)} 条频道")

    pre_cached_results: list[CheckResult] = []
    channels_to_probe = channels
    if args.skip_cached and not args.no_cache:
        verified_map = load_verified_cache_map(cache_dir, max_age_days=cache_max_age)
        if verified_map:
            remaining: list[Channel] = []
            for ch in channels:
                cached = verified_map.get(normalize_url(ch.url))
                if cached is not None:
                    pre_cached_results.append(
                        CheckResult(
                            channel=ch,
                            ok=True,
                            mode=cached.mode,
                            latency_ms=cached.latency_ms,
                            status_code=cached.status_code,
                            reason=cached.reason,
                            resolved_url=cached.resolved_url,
                        )
                    )
                else:
                    remaining.append(ch)
            channels_to_probe = remaining
            print(
                f"增量跳过已缓存有效源: 直接复用 {len(pre_cached_results)} 条, "
                f"仅需实际探活 {len(channels_to_probe)} 条"
            )

    print(
        f"开始两级探活 (待测 {len(channels_to_probe)} 条, 直连并发 {config.get('concurrency_direct', 60)}, "
        f"默认模式: {env_mode}, 代理端口: {proxy_url or '无'}, 单频道上限: {max_per_channel or '不限制'}) ..."
    )
    step = 20 if len(channels_to_probe) <= 200 else 100
    probed_results = (
        await check_channels(
            channels_to_probe,
            config=config,
            proxy_url=proxy_url,
            default_mode=env_mode,
            progress_cb=_make_progress_printer(step=step),
        )
        if channels_to_probe
        else []
    )

    results = pre_cached_results + probed_results
    cache_restored = 0
    if not args.no_cache:
        cache_path, saved_cnt = save_cache(cache_dir=cache_dir, env_mode=env_mode, results=probed_results)
        results, cache_restored = merge_with_other_env_cache(
            cache_dir=cache_dir,
            current_results=results,
            current_env=env_mode,
            max_age_days=cache_max_age,
            append_missing=(args.limit is None),
        )
        print(
            f"双环境缓存已更新: {cache_path.name} ({saved_cnt} 条) | "
            f"跨环境缓存补回有效频道: {cache_restored} 条"
        )

    elapsed = time.monotonic() - t0
    paths = write_outputs(
        output_dir=output_dir,
        epg_urls=epg_urls,
        source_url=source_label,
        stats=st,
        results=results,
        proxy_used=proxy_url,
        elapsed_seconds=elapsed,
        max_per_channel=max_per_channel,
        env_label=env_label,
        cache_restored=cache_restored,
    )

    valid_count = sum(1 for r in results if r.ok)
    print(f"完成! 共保留/有效 {valid_count}/{len(results)} 条，耗时 {elapsed:.1f} 秒。")
    for key, p in paths.items():
        print(f"  - {key}: {p}")

    git_cfg = config.get("git", {}) or {}
    should_push = (not args.no_push) and bool(git_cfg.get("auto_push", True))
    if should_push:
        ok, msg = commit_and_push(
            repo_dir=BASE_DIR,
            output_dir=output_dir,
            valid_count=valid_count,
            commit_prefix=str(git_cfg.get("commit_prefix", "chore: update playlists")),
            branch=str(git_cfg.get("branch", "main")),
        )
        print(msg)
        if not ok:
            return 1
    else:
        print("已跳过 Git 推送（--no-push 或 auto_push=false）。")

    return 0


def main() -> int:
    return asyncio.run(main_async(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
