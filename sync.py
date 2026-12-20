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

from iptv_sync.checker import check_channels
from iptv_sync.git_sync import commit_and_push
from iptv_sync.models import CheckResult
from iptv_sync.parser import parse_m3u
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
        description="拉取 IPTV 订阅源，清洗/去 IPv6/双路验活，并更新保存到 GitHub。"
    )
    parser.add_argument("--config", type=Path, default=BASE_DIR / "config.yaml", help="配置文件路径")
    parser.add_argument("--source", type=str, default=None, help="覆盖订阅源 URL")
    parser.add_argument("--input-file", type=Path, default=None, help="从本地 M3U 文件读取（跳过下载）")
    parser.add_argument("--proxy", type=str, default=None, help="大陆外回退代理地址，如 http://127.0.0.1:7890")
    parser.add_argument("--no-proxy", action="store_true", help="禁用代理，仅测直连")
    parser.add_argument("--concurrency", type=int, default=None, help="覆盖直连并发数")
    parser.add_argument("--timeout", type=float, default=None, help="覆盖请求超时（秒）")
    parser.add_argument("--limit", type=int, default=None, help="仅检测前 N 条频道（用于快速测试）")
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


def _make_progress_printer(step: int = 50, interval_sec: float = 5.0):
    counts = {"ok": 0, "direct": 0, "proxy": 0, "failed": 0}
    start = time.monotonic()
    last_print = start

    def _on_progress(done: int, total: int, res: CheckResult) -> None:
        nonlocal last_print
        if res.ok:
            counts["ok"] += 1
            if res.mode == "proxy":
                counts["proxy"] += 1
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
                f"有效 {counts['ok']} (直连 {counts['direct']} / 代理 {counts['proxy']}) | "
                f"失效 {counts['failed']} | {rate:4.1f} 条/秒",
                flush=True,
            )

    return _on_progress


async def main_async(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    source_url = args.source or str(config.get("source_url", "")).strip()
    user_agent = str(config.get("user_agent", "AptvPlayer/1.4.2"))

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
                f"将自动降级为仅直连模式。如已开启代理，请确认真实端口后通过 --proxy 传入。"
            )
            proxy_url = None

    output_dir = args.output_dir or (BASE_DIR / str(config.get("output_dir", "output")))

    t0 = time.monotonic()
    if args.input_file:
        print(f"正在读取本地文件: {args.input_file}")
        raw_text = args.input_file.read_text(encoding="utf-8", errors="ignore")
        source_label = str(args.input_file)
    else:
        if not source_url:
            print("错误: 未配置 source_url，也未指定 --input-file。", file=sys.stderr)
            return 2
        print(f"正在下载订阅源: {source_url}")
        raw_text = await fetch_subscription(source_url, user_agent=user_agent)
        source_label = source_url

    playlist = parse_m3u(raw_text, config)
    st = playlist.stats
    print(
        f"解析完成: 原始 {st.total_raw} 条 | "
        f"剔除分组 {st.dropped_group} | 剔除广告/提示 {st.dropped_ad_or_tip} | "
        f"剔除 IPv6 {st.dropped_ipv6} | 去重 {st.dropped_duplicate} | "
        f"保留待测 {st.kept} 条 (国内/常规 {st.kept_domestic}, 大陆外 {st.kept_overseas})"
    )

    channels = playlist.channels
    if args.limit is not None and args.limit > 0:
        channels = channels[: args.limit]
        print(f"测试模式: 仅检测前 {len(channels)} 条频道")

    print(
        f"开始两级探活 (直连并发 {config.get('concurrency_direct', 60)}, "
        f"代理: {proxy_url or '未启用'}) ..."
    )
    step = 20 if len(channels) <= 200 else 100
    results = await check_channels(
        channels,
        config=config,
        proxy_url=proxy_url,
        progress_cb=_make_progress_printer(step=step),
    )

    elapsed = time.monotonic() - t0
    paths = write_outputs(
        output_dir=output_dir,
        epg_urls=playlist.epg_urls,
        source_url=source_label,
        stats=st,
        results=results,
        proxy_used=proxy_url,
        elapsed_seconds=elapsed,
    )

    valid_count = sum(1 for r in results if r.ok)
    print(f"完成! 共有效 {valid_count}/{len(results)} 条，耗时 {elapsed:.1f} 秒。")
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
