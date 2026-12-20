from iptv_sync.parser import is_ipv6_url, normalize_channel_name, parse_m3u, parse_playlist

BASE_CONFIG = {
    "exclude_groups": ["V6网络专用", "🏵售后请联系新QQ🏵"],
    "exclude_logo_substrings": ["温馨提示.png"],
    "exclude_name_patterns": ["售后", "QQ[:：]\\s*\\d+", "^💎.*💎$"],
    "exclude_ipv6_urls": True,
    "overseas_groups": ["香港频道①", "美国频道", "埋堆堆频道"],
}


def test_is_ipv6_url():
    assert is_ipv6_url("http://[2409:8087:1a01:df::4077]/ottrrs.hl.chinamobile.com/test.m3u8") is True
    assert is_ipv6_url("https://[::1]:8080/live.m3u8") is True
    assert is_ipv6_url("http://127.0.0.1:8080/live.m3u8") is False
    assert is_ipv6_url("https://example.com/live.m3u8") is False


def test_parse_merges_epg_and_filters_correctly():
    sample = """#EXTM3U x-tvg-url="https://epg.a/1.xml,https://epg.b/2.xml"
#EXTM3U url-tvg="https://epg.b/2.xml,https://epg.c/3.xml"
#EXTINF:-1 tvg-name="💎售后请联系新QQ💎" tvg-logo="https://epg.iill.top/logo/温馨提示.png" group-title="🏵售后请联系新QQ🏵",💎售后请联系新QQ💎
https://mpimg.cn/down.php/ad.mp4
#EXTINF:-1 tvg-name="APTV" tvg-logo="https://epg.iill.top/logo/温馨提示.png" group-title="香港频道①",💎请使用香港魔法观看💎
https://mpimg.cn/down.php/tip.mp4
#EXTINF:-1 tvg-id="CCTV1" tvg-name="CCTV1" group-title="V6网络专用",CCTV1 V6
http://example.com/v6group.m3u8
#EXTINF:-1,tvg-id="CCTV2" tvg-name="CCTV2" tvg-logo="https://logo/cctv2.png" group-title="央视卫视-A",CCTV2
http://[2409:8087::1]/cctv2.m3u8
#EXTINF:-1,tvg-id="CCTV3" tvg-name=CCTV3" tvg-logo="https://logo/cctv3.png" group-title="央视卫视-A",CCTV3
http://cdn.example.com/cctv3.m3u8
#EXTINF:-1,tvg-id="CCTV3" tvg-name="CCTV3" group-title="央视卫视-A",CCTV3 Dup
http://cdn.example.com/cctv3.m3u8
#EXTINF:-1 tvg-id="TVB" tvg-name="TVB翡翠台" group-title="香港频道①",TVB翡翠台
https://hk.example.com/tvb.m3u8
"""
    parsed = parse_m3u(sample, BASE_CONFIG)

    assert parsed.epg_urls == [
        "https://epg.a/1.xml",
        "https://epg.b/2.xml",
        "https://epg.c/3.xml",
    ]
    assert parsed.stats.total_raw == 7
    assert parsed.stats.dropped_group == 2  # ad group + V6网络专用
    assert parsed.stats.dropped_ad_or_tip == 1  # 温馨提示.png
    assert parsed.stats.dropped_ipv6 == 1
    assert parsed.stats.dropped_duplicate == 1
    assert parsed.stats.kept == 2
    assert parsed.stats.kept_domestic == 1
    assert parsed.stats.kept_overseas == 1

    cctv3, tvb = parsed.channels
    assert cctv3.name == "CCTV3"
    assert cctv3.tvg_name == "CCTV3"
    assert cctv3.is_overseas is False
    assert tvb.name == "TVB翡翠台"
    assert tvb.is_overseas is True
    assert tvb.display_group("direct") == "香港频道①-直连"
    assert tvb.display_group("proxy") == "香港频道①-代理"


def test_normalize_channel_name():
    assert normalize_channel_name("CCTV1 HD") == "cctv1"
    assert normalize_channel_name("CCTV1 [高清]") == "cctv1"
    assert normalize_channel_name("CNN (1080p) (Geo-blocked)") == "cnn"
    assert normalize_channel_name("CCTV-1 超清") == "cctv-1"


def test_parse_txt_genre_and_multi_urls():
    txt = """央视频道,#genre#
CCTV1,http://a.example.com/1.m3u8#http://b.example.com/1.m3u8
CCTV1 V6,http://[2409::1]/1.m3u8
海外频道,#genre#
CNN,https://us.example.com/cnn.m3u8
"""
    parsed = parse_playlist(txt, BASE_CONFIG, default_group="美国频道", force_overseas=True, source="gh:txt")
    assert parsed.stats.total_raw == 4
    assert parsed.stats.dropped_ipv6 == 1
    assert parsed.stats.kept == 3
    assert all(ch.group == "美国频道" and ch.is_overseas and ch.source == "gh:txt" for ch in parsed.channels)


def test_nsfw_url_and_name_filters_zero_false_positive_on_xumo():
    import yaml
    from pathlib import Path

    cfg = yaml.safe_load((Path(__file__).resolve().parents[1] / "config.yaml").read_text(encoding="utf-8"))
    sample = """#EXTM3U
#EXTINF:-1 group-title="其他频道",☕️9传媒01
https://d862cp.cdnedge.live/file/avple-images/hls/abc/playlist.m3u8
#EXTINF:-1 group-title="其他频道",FC2PPV-1260163 测试
http://bad.example.com/1.m3u8
#EXTINF:-1 group-title="其他频道",岛国09
http://bad.example.com/2.m3u8
#EXTINF:-1 group-title="USA",ABC News Live [代理]
https://dbrb49pjoymg4.cloudfront.net/10001/99951517/hls/master.m3u8?ads.xumo_channelId=99951517
"""
    parsed = parse_m3u(sample, cfg)
    assert parsed.stats.dropped_ad_or_tip == 3
    assert parsed.stats.kept == 1
    assert parsed.channels[0].name == "ABC News Live [代理]"
