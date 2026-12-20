from iptv_sync.models import Channel, CheckResult
from iptv_sync.organizer import (
    clean_channel_name,
    detect_mode_from_labels,
    format_display_name,
    group_sort_rank,
    organize_channel,
)


def test_clean_channel_name_and_badge_idempotency():
    assert clean_channel_name("CCTV1 HD") == "CCTV-1 综合"
    assert clean_channel_name("CCTV-08 电视剧 [1920*1080]") == "CCTV-8 电视剧"
    assert clean_channel_name("TVB翡翠台 [代理]") == "TVB翡翠台"

    ch = Channel(name="TVB翡翠台 [代理]", group="香港频道①-代理", url="http://hk/1.m3u8", is_overseas=True)
    org = organize_channel(ch)
    assert org.group == "🇭🇰 香港"
    assert org.is_overseas is True
    res = CheckResult(channel=org, ok=True, mode="proxy")
    assert format_display_name(res) == "TVB翡翠台 [代理]"


def test_organize_reclassifies_misplaced_cctv_and_detects_mode():
    county = Channel(name="乐至综合", group="央视频道", url="http://cn/1.m3u8")
    assert organize_channel(county).group == "📦 综合其他"

    ws = Channel(name="湖南卫视", group="央视卫视-A", url="http://cn/2.m3u8")
    assert organize_channel(ws).group == "📡 卫视频道"

    cctv = Channel(name="CCTV-5+", group="央视卫视-③", url="http://cn/3.m3u8")
    org_c = organize_channel(cctv)
    assert org_c.group == "📺 央视频道"
    assert org_c.name == "CCTV-5+ 体育赛事"

    assert detect_mode_from_labels("香港频道①-代理", "TVB") == "proxy"
    assert detect_mode_from_labels("🇭🇰 香港", "TVB [需地区代理]") == "geo_proxy"
    assert detect_mode_from_labels("🇺🇸 美国", "CNN [直连]") == "direct"


def test_group_sort_rank_country_order():
    assert group_sort_rank("📺 央视频道") < group_sort_rank("📡 卫视频道")
    assert group_sort_rank("📡 卫视频道") < group_sort_rank("🇭🇰 香港")
    assert group_sort_rank("🇭🇰 香港") < group_sort_rank("🇯🇵 日本")
    assert group_sort_rank("🇯🇵 日本") < group_sort_rank("🇺🇸 美国")
    assert group_sort_rank("🇺🇸 美国") < group_sort_rank("🎮 网络轮播")
    assert group_sort_rank("🎮 网络轮播") < group_sort_rank("📦 综合其他")
