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
    # County/city channels inside 央视频道 or 其他频道 now route accurately to their 7-region local group!
    county = Channel(name="乐至综合", group="央视频道", url="http://cn/1.m3u8")
    assert organize_channel(county).group == "🏙️ 地方·西南"

    unmatched_misc = Channel(name="未知测试源XYZ", group="央视频道", url="http://cn/misc.m3u8")
    assert organize_channel(unmatched_misc).group == "📦 综合其他"

    east = Channel(name="南通社教", group="其他频道", url="http://cn/nt.m3u8")
    assert organize_channel(east).group == "🏙️ 地方·华东"

    opera = Channel(name="曲剧《哑女告状》完整版", group="其他频道", url="http://cn/op.m3u8")
    assert organize_channel(opera).group == "🎭 戏曲生活"

    tw_rescue = Channel(name="東森洋片", group="其他频道", url="http://tw/ds.m3u8")
    org_tw = organize_channel(tw_rescue)
    assert org_tw.group == "🇹🇼 台湾"
    assert org_tw.is_overseas is True

    jp_rescue = Channel(name="ウェザーニュースLiVE", group="其他频道", url="http://jp/wn.m3u8")
    assert organize_channel(jp_rescue).group == "🇯🇵 日本"

    ws = Channel(name="湖南卫视", group="央视卫视-A", url="http://cn/2.m3u8")
    assert organize_channel(ws).group == "📡 卫视频道"

    cctv = Channel(name="CCTV-5+", group="央视卫视-③", url="http://cn/3.m3u8")
    org_c = organize_channel(cctv)
    assert org_c.group == "📺 央视频道"
    assert org_c.name == "CCTV-5+ 体育赛事"

    assert detect_mode_from_labels("香港频道①-代理", "TVB") == "proxy"
    assert detect_mode_from_labels("🇭🇰 香港", "TVB [需地区代理]") == "geo_proxy"
    assert detect_mode_from_labels("🇺🇸 美国", "CNN [直连]") == "direct"

    # CCTV misfiled in 地方频道 and FAST multi-country feeds misfiled in 美国/新马
    cctv_local = Channel(name="CCTV-13 HD (1080p)", group="地方频道", url="http://cn/cctv13.m3u8")
    assert organize_channel(cctv_local).group == "📺 央视频道"

    aj = Channel(name="半岛电视台", group="地方频道", url="http://intl/aj.m3u8")
    org_aj = organize_channel(aj)
    assert org_aj.group == "🌍 国际综合"
    assert org_aj.is_overseas is True

    uk_fast = Channel(name="BBC Earth", group="🇺🇸 美国", url="https://amg-samsung-gb-123.amagi.tv/playlist.m3u8", is_overseas=True)
    assert organize_channel(uk_fast).group == "🇬🇧 英国"

    nl_sg = Channel(name="BTL TV (Netherlands)", group="🇸🇬 新马", url="https://cdn.liveplustv.com/master.m3u8", is_overseas=True)
    assert organize_channel(nl_sg).group == "🇪🇺 欧洲多语"


def test_group_sort_rank_country_order():
    assert group_sort_rank("📺 央视频道") < group_sort_rank("📡 卫视频道")
    assert group_sort_rank("📡 卫视频道") < group_sort_rank("🇭🇰 香港")
    assert group_sort_rank("🇭🇰 香港") < group_sort_rank("🇯🇵 日本")
    assert group_sort_rank("🇯🇵 日本") < group_sort_rank("🇺🇸 美国")
    assert group_sort_rank("🇺🇸 美国") < group_sort_rank("🎮 网络轮播")
    assert group_sort_rank("🎮 网络轮播") < group_sort_rank("📦 综合其他")
