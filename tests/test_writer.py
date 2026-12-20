from pathlib import Path

from iptv_sync.models import Channel, CheckResult, ParseStats
from iptv_sync.writer import write_outputs


def test_writer_global_dedup_and_single_country_groups(tmp_path: Path):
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

    # 3 fastest CCTV1 links + 2 CNN (direct + proxy) = 5 total
    assert live_text.count("#EXTINF:-1") == 5
    assert "http://cdn/5.m3u8" in live_text
    assert "http://cdn/4.m3u8" in live_text
    assert "http://cdn/3.m3u8" in live_text
    assert "http://cdn/0.m3u8" not in live_text

    # Single clean country/region group with badge in channel name
    assert 'group-title="📺 央视频道"' in live_text
    assert 'group-title="🇺🇸 美国"' in live_text
    assert "CNN [代理]" in live_text
    assert "CNN [直连]" in live_text

    # community.m3u has all 5 since kept CCTV1 (3,4,5) and both CNNs are from community
    assert community_text.count("#EXTINF:-1") == 5
    assert "全局同名频道去重裁剪 | 3" in report_text
