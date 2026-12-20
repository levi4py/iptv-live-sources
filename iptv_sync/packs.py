from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .models import CheckResult
from .organizer import dedup_key


@dataclass(frozen=True)
class PackSpec:
    pack_id: str
    filename: str
    title: str
    dimension: str  # "region" | "topic"
    description: str
    groups: tuple[str, ...]


PACK_SPECS: tuple[PackSpec, ...] = (
    # --- A. 地区维度可选包 (9 个) ---
    PackSpec(
        pack_id="cn_core",
        filename="cn_core.m3u",
        title="大陆核心卫视包",
        dimension="region",
        description="央视全套、各大省级主流卫视与国内 4K 超高清频道",
        groups=("📺 央视频道", "📡 卫视频道", "💎 4K超高清"),
    ),
    PackSpec(
        pack_id="cn_local_east_south",
        filename="cn_local_east_south.m3u",
        title="华东与华南地方包",
        dimension="region",
        description="沪苏浙皖闽赣鲁 + 粤桂琼省市县地方频道",
        groups=("🏙️ 地方·华东", "🏙️ 地方·华南"),
    ),
    PackSpec(
        pack_id="cn_local_sw_central",
        filename="cn_local_sw_central.m3u",
        title="西南与华中地方包",
        dimension="region",
        description="川渝贵云藏 + 豫鄂湘省市县地方频道",
        groups=("🏙️ 地方·西南", "🏙️ 地方·华中"),
    ),
    PackSpec(
        pack_id="cn_local_north",
        filename="cn_local_north.m3u",
        title="北方地方包（华北/东北/西北）",
        dimension="region",
        description="京津冀晋蒙 + 辽吉黑 + 陕甘青宁新地方与通用地方频道",
        groups=("🏙️ 地方·华北", "🏙️ 地方·东北", "🏙️ 地方·西北", "🏙️ 地方频道"),
    ),
    PackSpec(
        pack_id="hmt",
        filename="hmt.m3u",
        title="港澳台全享包",
        dimension="region",
        description="香港、台湾、澳门及粤语综合频道",
        groups=("🇭🇰 香港", "🇹🇼 台湾", "🌊 港澳台"),
    ),
    PackSpec(
        pack_id="asia_pacific",
        filename="asia_pacific.m3u",
        title="日韩与亚太包",
        dimension="region",
        description="日本、韩国、新加坡、马来西亚、东南亚及澳新频道",
        groups=("🇯🇵 日本", "🇰🇷 韩国", "🇸🇬 新马", "🌴 东南亚", "🇦🇺 澳新"),
    ),
    PackSpec(
        pack_id="north_america",
        filename="north_america.m3u",
        title="北美英语包",
        dimension="region",
        description="美国与加拿大新闻、娱乐及 FAST 流媒体频道",
        groups=("🇺🇸 美国", "🇨🇦 加拿大"),
    ),
    PackSpec(
        pack_id="europe",
        filename="europe.m3u",
        title="欧洲多语包",
        dimension="region",
        description="英国、法国、德国及西班牙/意大利等欧洲频道",
        groups=("🇬🇧 英国", "🇫🇷 法国", "🇩🇪 德国", "🇪🇺 欧洲多语"),
    ),
    PackSpec(
        pack_id="global_general",
        filename="global_general.m3u",
        title="国际综合与海外4K包",
        dimension="region",
        description="海外 4K 超高清与多语种国际综合频道",
        groups=("🎞️ 海外4K", "🌍 国际综合"),
    ),
    # --- B. 专题维度可选包 (7 个) ---
    PackSpec(
        pack_id="topic_movies",
        filename="topic_movies.m3u",
        title="影视剧场专题包",
        dimension="topic",
        description="院线电影、热播剧场、经典影视与影院专线",
        groups=("🎬 影视剧场",),
    ),
    PackSpec(
        pack_id="topic_sports",
        filename="topic_sports.m3u",
        title="全球体育赛事包",
        dimension="topic",
        description="国内体育台 + 海外 NBA / F1 / 足球搏击赛事",
        groups=("⚽ 体育赛事", "🏀 海外赛事"),
    ),
    PackSpec(
        pack_id="topic_kids",
        filename="topic_kids.m3u",
        title="少儿动画早教包",
        dimension="topic",
        description="少儿卡通、动漫剧场与早教启蒙频道",
        groups=("🧸 少儿动画",),
    ),
    PackSpec(
        pack_id="topic_docu_edu",
        filename="topic_docu_edu.m3u",
        title="科教纪实探索包",
        dimension="topic",
        description="教育课堂、自然探索、历史地理与人文纪录片",
        groups=("🎓 科教纪实",),
    ),
    PackSpec(
        pack_id="topic_news_music",
        filename="topic_news_music.m3u",
        title="新闻财经与音乐综艺包",
        dimension="topic",
        description="实时新闻资讯、财经证券、音乐现场与综艺晚会",
        groups=("📰 新闻财经", "🎵 音乐综艺"),
    ),
    PackSpec(
        pack_id="topic_lifestyle",
        filename="topic_lifestyle.m3u",
        title="戏曲生活与慢直播包",
        dimension="topic",
        description="传统戏曲、养生垂钓围棋与全国景区风光慢直播",
        groups=("🎭 戏曲生活", "🌄 景区慢直播"),
    ),
    PackSpec(
        pack_id="topic_carousel_radio",
        filename="topic_carousel_radio.m3u",
        title="网络轮播与广播包",
        dimension="topic",
        description="斗鱼/虎牙/YY/B站精选轮播与广播电台专线",
        groups=("🎮 网络轮播", "📻 广播与专线"),
    ),
)


def write_resource_packs(
    output_dir: Path,
    epg_urls: list[str],
    kept_valid: list[CheckResult],
    updated_at: str,
    write_m3u_fn: Callable[[Path, list[str], list[CheckResult], str], None],
) -> tuple[Path, list[dict[str, Any]]]:
    """Generate 16 selectable resource pack .m3u files and packs/catalog.json."""
    packs_dir = output_dir / "packs"
    packs_dir.mkdir(parents=True, exist_ok=True)

    catalog_entries: list[dict[str, Any]] = []
    for spec in PACK_SPECS:
        group_set = set(spec.groups)
        pack_items = [r for r in kept_valid if r.channel.group in group_set]
        pack_path = packs_dir / spec.filename
        write_m3u_fn(pack_path, epg_urls, pack_items, updated_at)

        unique_cnt = len({dedup_key(r.channel) for r in pack_items})
        direct_cnt = sum(1 for r in pack_items if (not r.channel.is_overseas) or r.mode == "direct")
        proxy_cnt = sum(1 for r in pack_items if r.channel.is_overseas and r.mode == "proxy")
        geo_cnt = sum(1 for r in pack_items if r.channel.is_overseas and r.mode == "geo_proxy")

        catalog_entries.append(
            {
                "pack_id": spec.pack_id,
                "title": spec.title,
                "dimension": spec.dimension,
                "description": spec.description,
                "filename": f"packs/{spec.filename}",
                "groups": list(spec.groups),
                "unique_channels": unique_cnt,
                "total_links": len(pack_items),
                "direct_links": direct_cnt,
                "proxy_links": proxy_cnt,
                "geo_proxy_links": geo_cnt,
            }
        )

    catalog_payload = {
        "updated_at": updated_at,
        "total_packs": len(catalog_entries),
        "packs": catalog_entries,
    }
    catalog_path = packs_dir / "catalog.json"
    catalog_path.write_text(json.dumps(catalog_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return catalog_path, catalog_entries
