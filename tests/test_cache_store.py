from pathlib import Path

from iptv_sync.cache_store import (
    bootstrap_cache_from_m3u,
    detect_vpn_interface,
    load_verified_cache_map,
    merge_with_other_env_cache,
    save_cache,
)
from iptv_sync.models import Channel, CheckResult


def test_detect_vpn_interface(tmp_path: Path):
    lo = tmp_path / "lo"
    lo.mkdir()
    (lo / "flags").write_text("0x49\n", encoding="utf-8")

    tun = tmp_path / "surfshark_tun"
    tun.mkdir()
    (tun / "flags").write_text("0x1091\n", encoding="utf-8")  # IFF_UP bit set

    assert detect_vpn_interface(tmp_path) == "surfshark_tun"


def test_cache_merge_priority_and_dead_purge(tmp_path: Path):
    cache_dir = tmp_path / "cache"

    # Step 1: VPN run verifies HK TV (proxy) and US TV (proxy)
    vpn_results = [
        CheckResult(
            channel=Channel(name="HK TV", group="香港频道①", url="http://hk/1.m3u8", is_overseas=True),
            ok=True,
            mode="proxy",
            latency_ms=320.0,
            status_code=200,
        ),
        CheckResult(
            channel=Channel(name="US TV", group="美国频道", url="http://us/1.m3u8", is_overseas=True),
            ok=True,
            mode="proxy",
            latency_ms=410.0,
            status_code=200,
        ),
    ]
    save_cache(cache_dir, "proxy", vpn_results)

    # Step 2: Direct run verifies Hunan TV (direct), HK TV also works direct (upgrade!),
    # while US TV gets 403 geo_proxy in direct mode (should restore to 'proxy' from VPN cache!)
    direct_results = [
        CheckResult(
            channel=Channel(name="湖南经视", group="湖南频道", url="http://hn/1.m3u8", is_overseas=False),
            ok=True,
            mode="direct",
            latency_ms=110.0,
            status_code=200,
        ),
        CheckResult(
            channel=Channel(name="HK TV", group="香港频道①", url="http://hk/1.m3u8", is_overseas=True),
            ok=True,
            mode="direct",
            latency_ms=180.0,
            status_code=200,
        ),
        CheckResult(
            channel=Channel(name="US TV", group="美国频道", url="http://us/1.m3u8", is_overseas=True),
            ok=True,
            mode="geo_proxy",
            latency_ms=None,
            status_code=403,
        ),
    ]
    save_cache(cache_dir, "direct", direct_results)
    merged, restored = merge_with_other_env_cache(cache_dir, direct_results, current_env="direct")

    by_name = {r.channel.name: r for r in merged}
    assert restored == 1  # US TV upgraded from geo_proxy -> proxy
    assert by_name["湖南经视"].mode == "direct"
    assert by_name["HK TV"].mode == "direct"  # direct > proxy
    assert by_name["US TV"].mode == "proxy"   # proxy > geo_proxy


def test_bootstrap_cache_from_m3u(tmp_path: Path):
    live = tmp_path / "live.m3u"
    comm = tmp_path / "community.m3u"
    m3u_content = (
        '#EXTM3U\n'
        '#EXTINF:-1 group-title="美国频道-直连",CNN\n'
        'http://us.example.com/cnn.m3u8\n'
        '#EXTINF:-1 group-title="央视频道",CCTV1\n'
        'http://cn.example.com/cctv1.m3u8\n'
    )
    live.write_text(m3u_content, encoding="utf-8")
    comm.write_text('#EXTM3U\n#EXTINF:-1 group-title="美国频道-直连",CNN\nhttp://us.example.com/cnn.m3u8\n', encoding="utf-8")

    cfg = {"overseas_groups": ["美国频道"], "overseas_group_keywords": ["美国"]}
    cache_dir = tmp_path / "cache"
    path, cnt = bootstrap_cache_from_m3u(live, cache_dir, "proxy", cfg, community_m3u_path=comm)

    assert cnt == 2
    assert path.exists()
    loaded = load_verified_cache_map(cache_dir)
    cnn = loaded["http://us.example.com/cnn.m3u8"]
    assert cnn.mode == "proxy"
    assert cnn.channel.group == "美国频道"
    assert cnn.channel.is_overseas is True
    assert cnn.channel.source == "community"
