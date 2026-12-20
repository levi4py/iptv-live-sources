from pathlib import Path

from iptv_sync.models import Channel, CheckResult, ParseStats
from iptv_sync.parser import parse_m3u
from iptv_sync.writer import write_outputs


def test_writer_global_dedup_counts_and_top_summary(tmp_path: Path):
    # CCTV1 appears across TWO different raw groups (央视卫视-A and 📺央视频道)
    results = [
        CheckResult(
            channel=Channel(
                name="CCTV1 HD",
                group="央视卫视-A" if i < 3 else "📺央视频道",
                url=f"http://cdn/{i}.m3u8",
                source="primary" if i < 2 else "gh:test",
            ),
            ok=True,
            mode="direct",
            latency_ms=float((6 - i) * 100),  # i=5 is fastest (100ms)
        )
        for i in range(6)
    ]
    results.append(
        CheckResult(
            channel=Channel(
                name="CNN",
                group="美国频道-代理",
                url="http://us/cnn.m3u8",
                is_overseas=True,
                source="iptv-org/us",
            ),
            ok=True,
            mode="proxy",
            latency_ms=250.0,
        )
    )
    results.append(
        CheckResult(
            channel=Channel(
                name="CNN",
                group="国际频道-直连",
                url="http://us/cnn_direct.m3u8",
                is_overseas=True,
                source="iptv-org/us",
            ),
            ok=True,
            mode="direct",
            latency_ms=400.0,
        )
    )

    paths = write_outputs(
        output_dir=tmp_path,
        epg_urls=["https://epg.test/e.xml"],
        source_url="test",
        stats=ParseStats(total_raw=8, kept=8),
        results=results,
        proxy_used=None,
        elapsed_seconds=1.5,
        max_per_channel=3,
    )

    live_text = paths["live"].read_text(encoding="utf-8")
    community_text = paths["community"].read_text(encoding="utf-8")
    report_text = paths["report"].read_text(encoding="utf-8")

    # 1 top summary info entry + 3 fastest CCTV1 + 2 CNN = 6 EXTINF lines
    assert live_text.count("#EXTINF:-1") == 6
    assert 'group-title="📊 合计 5 条 / 3 组"' in live_text
    assert 'group-title="📺 央视频道 (3)"' in live_text
    assert 'group-title="🇺🇸 美国 (1)"' in live_text
    assert 'group-title="🌍 国际综合 (1)"' in live_text
    assert "http://cdn/5.m3u8" in live_text
    assert "http://cdn/0.m3u8" not in live_text
    assert "CNN [代理]" in live_text
    assert "CNN [直连]" in live_text

    # Re-parsing live.m3u must skip the synthetic summary entry and remain idempotent
    reparsed = parse_m3u(live_text, {})
    assert reparsed.stats.total_raw == 5
    assert reparsed.stats.kept == 5
    assert all(not ch.group.startswith("📊 合计") for ch in reparsed.channels)

    # report.md has top bold summary row with unique channel count (2) & total links (5)
    assert "| **合计（3 组）** | **2** | **5** | **0** |" in report_text
    assert "| 📺 央视频道 | 1 | 3 | 0 |" in report_text
    assert "| 🇺🇸 美国 | 1 | 1 | 0 |" in report_text
    assert "| 🌍 国际综合 | 1 | 1 | 0 |" in report_text
    assert "全局同名频道去重裁剪 | 3" in report_text
    assert community_text.count("#EXTINF:-1") == 6
