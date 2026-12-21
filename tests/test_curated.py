from pathlib import Path

from iptv_sync.curated import build_curated, classify


def test_classify_priority_and_new_groups() -> None:
    # Phoenix wins even if it comes from the satellite TV group
    assert classify("📡 卫视频道 (231)", "凤凰中文") == "🔥 凤凰卫视"
    assert classify("📡 卫视频道 (231)", "凤凰卫视电影台") == "🔥 凤凰卫视"
    # CCTV and Weishi full inclusion
    assert classify("📺 央视频道 (365)", "CCTV-1 综合") == "📺 央视频道"
    assert classify("📡 卫视频道 (231)", "湖南卫视") == "📡 卫视频道"
    # Sichuan & Chengdu local channels (including Kangba Tibetan & Panda live cams)
    assert classify("🏙️ 地方·西南 (200)", "四川经济") == "🏙️ 地方·四川与成都"
    assert classify("🏙️ 地方·西南 (200)", "成都新闻综合") == "🏙️ 地方·四川与成都"
    assert classify("🏙️ 地方·西南 (200)", "CDTV蓉城先锋") == "🏙️ 地方·四川与成都"
    assert classify("🏙️ 地方·西南 (200)", "熊猫·成都基地") == "🏙️ 地方·四川与成都"
    assert classify("🏙️ 地方频道 (620)", "康巴藏语综合") == "🏙️ 地方·四川与成都"
    # Other provinces excluded
    assert classify("🏙️ 地方·华北 (261)", "北京文艺") is None
    assert classify("🏙️ 地方·华东 (548)", "浙江经济") is None
    # Existing groups preserved
    assert classify("🌊 港澳台 (422)", "三立新闻台 [代理]") == "🇹🇼 台湾新闻"
    assert classify("🇺🇸 美国 (5815)", "CNN International [代理]") == "🇺🇸 美国新闻"
    assert classify("🇬🇧 英国 (333)", "BBC News [代理]") == "🇬🇧 英国新闻"


def test_build_curated_with_probe_filter(tmp_path: Path) -> None:
    src = tmp_path / "live.m3u"
    dst = tmp_path / "curated.m3u"
    src.write_text(
        "\n".join(
            [
                "#EXTM3U",
                '#EXTINF:-1 group-title="📺 央视频道 (1)",CCTV-1 综合',
                "http://example.com/cctv1.m3u8",
                '#EXTINF:-1 group-title="📡 卫视频道 (1)",凤凰中文',
                "http://example.com/phoenix.m3u8",
                '#EXTINF:-1 group-title="📡 卫视频道 (1)",湖南卫视',
                "http://example.com/hunan.m3u8",
                '#EXTINF:-1 group-title="🏙️ 地方·西南 (2)",熊猫·成都基地',
                "http://example.com/panda.m3u8",
                '#EXTINF:-1 group-title="🏙️ 地方·西南 (2)",重庆新闻',
                "http://example.com/cq.m3u8",
                '#EXTINF:-1 group-title="🇹🇼 台湾 (1)",TVBS新闻 [代理]',
                "http://example.com/tvbs_dead.m3u8",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    def fake_probe(urls: list[str], **_kwargs: object) -> list[bool]:
        return ["dead" not in u for u in urls]

    stats = build_curated(src, dst, probe=True, probe_fn=fake_probe)
    assert stats["📺 央视频道"] == 1
    assert stats["📡 卫视频道"] == 1
    assert stats["🏙️ 地方·四川与成都"] == 1
    assert stats["🔥 凤凰卫视"] == 1
    assert stats["🇹🇼 台湾新闻"] == 0

    content = dst.read_text(encoding="utf-8")
    assert 'group-title="📊 精选合计 4 条",共 4 组' in content
    assert "CCTV-1 综合" in content
    assert "湖南卫视" in content
    assert "熊猫·成都基地" in content
    assert "凤凰中文" in content
    assert "重庆新闻" not in content
    assert "TVBS新闻" not in content
