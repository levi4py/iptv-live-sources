import json
from pathlib import Path

from iptv_sync.models import Channel, CheckResult, ParseStats
from iptv_sync.packs import PACK_SPECS
from iptv_sync.writer import write_outputs


def test_resource_packs_and_catalog_generated(tmp_path: Path):
    results = [
        CheckResult(channel=Channel(name="CCTV-1", group="央视频道", url="http://cn/cctv1.m3u8"), ok=True, mode="direct", latency_ms=100.0),
        CheckResult(channel=Channel(name="南通社教", group="其他频道", url="http://cn/nt.m3u8"), ok=True, mode="direct", latency_ms=120.0),
        CheckResult(channel=Channel(name="广元综合", group="其他频道", url="http://cn/gy.m3u8"), ok=True, mode="direct", latency_ms=130.0),
        CheckResult(channel=Channel(name="CETV-1 综合教育", group="其他频道", url="http://cn/cetv1.m3u8"), ok=True, mode="direct", latency_ms=140.0),
        CheckResult(channel=Channel(name="靖天电影", group="其他频道", url="http://tw/jt.m3u8"), ok=True, mode="proxy", latency_ms=200.0),
        CheckResult(channel=Channel(name="ABC News Live", group="USA", url="http://us/abc.m3u8", is_overseas=True), ok=True, mode="proxy", latency_ms=210.0),
    ]

    paths = write_outputs(
        output_dir=tmp_path,
        epg_urls=["https://epg.test/e.xml"],
        source_url="test",
        stats=ParseStats(total_raw=6, kept=6),
        results=results,
        proxy_used=None,
        elapsed_seconds=1.0,
        max_per_channel=3,
    )

    catalog_path = paths["packs_catalog"]
    assert catalog_path.exists()
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert catalog["total_packs"] == len(PACK_SPECS) == 16

    by_id = {p["pack_id"]: p for p in catalog["packs"]}
    assert by_id["cn_core"]["total_links"] == 1
    assert by_id["cn_local_east_south"]["total_links"] == 1  # 南通 -> 华东
    assert by_id["cn_local_sw_central"]["total_links"] == 1  # 广元 -> 西南
    assert by_id["topic_docu_edu"]["total_links"] == 1       # CETV-1 -> 科教纪实
    assert by_id["hmt"]["total_links"] == 1                  # 靖天 -> 台湾
    assert by_id["north_america"]["total_links"] == 1        # ABC -> 美国

    for spec in PACK_SPECS:
        assert (tmp_path / "packs" / spec.filename).exists()
