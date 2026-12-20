from pathlib import Path

from iptv_sync.models import Channel, CheckResult, ParseStats
from iptv_sync.writer import write_outputs


def test_writer_limits_per_channel_and_splits_community(tmp_path: Path):
    results = [
        CheckResult(
            channel=Channel(name=f"CCTV1 HD", group="央视卫视", url=f"http://cdn/{i}.m3u8", source="primary" if i < 4 else "gh:test"),
            ok=True,
            mode="direct",
            latency_ms=float((7 - i) * 100),  # i=6 is fastest (100ms)
        )
        for i in range(7)
    ]
    results.append(
        CheckResult(
            channel=Channel(name="CNN", group="美国频道", url="http://us/cnn.m3u8", is_overseas=True, source="iptv-org/us"),
            ok=True,
            mode="direct",
            latency_ms=250.0,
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
        max_per_channel=5,
    )

    live_text = paths["live"].read_text(encoding="utf-8")
    community_text = paths["community"].read_text(encoding="utf-8")
    report_text = paths["report"].read_text(encoding="utf-8")

    # 5 fastest CCTV1 links + 1 CNN = 6 total
    assert live_text.count("#EXTINF:-1") == 6
    # Fastest CCTV1 (i=6, 100ms) kept, slowest (i=0, 700ms and i=1, 600ms) trimmed
    assert "http://cdn/6.m3u8" in live_text
    assert "http://cdn/0.m3u8" not in live_text
    assert "http://cdn/1.m3u8" not in live_text

    # community.m3u only contains non-primary sources (i=4,5,6 + CNN = 4)
    assert community_text.count("#EXTINF:-1") == 4
    assert "http://cdn/3.m3u8" not in community_text
    assert "美国频道-直连" in community_text

    # Report records trimmed count and source table
    assert "同名频道超出上限裁剪 | 2" in report_text
    assert "| iptv-org/us |" in report_text
