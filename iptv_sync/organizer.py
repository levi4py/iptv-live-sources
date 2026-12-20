from __future__ import annotations

import re
from dataclasses import replace

from .models import Channel, CheckMode, CheckResult
from .parser import normalize_channel_name

_RES_BRACKET_RE = re.compile(r"\s*[\[\(]\s*\d{3,4}\s*[*x×]\s*\d{3,4}\s*[\]\)]", re.IGNORECASE)
_GROUP_COUNT_SUFFIX_RE = re.compile(r"\s*\(\d+\)\s*$")
_MODE_GROUP_SUFFIX_RE = re.compile(r"-(?:直连|代理|需对应地区代理)$")
_MODE_NAME_SUFFIX_RE = re.compile(r"\s*\[(?:直连|代理|需地区代理|需对应地区代理)\]\s*$")
_LEADING_EMOJI_RE = re.compile(r"^[\s📺💰📡☘️🌊🎬🏀🪁🎵🏛💎🏙️⚽🧸📰🎮📻📦🇭🇰🇹🇼🇯🇵🇰🇷🇸🇬🇺🇸🇬🇧🇨🇦🇫🇷🎞️🌍📊]+")


def is_summary_entry(group: str, name: str) -> bool:
    """Return True if this entry is a synthetic playlist summary header item."""
    return group.strip().startswith("📊 合计") or name.strip().startswith("共 ") and "可看" in name

_CCTV_TITLES: dict[str, str] = {
    "1": "CCTV-1 综合",
    "2": "CCTV-2 财经",
    "3": "CCTV-3 综艺",
    "4": "CCTV-4 中文国际",
    "5": "CCTV-5 体育",
    "5+": "CCTV-5+ 体育赛事",
    "6": "CCTV-6 电影",
    "7": "CCTV-7 国防军事",
    "8": "CCTV-8 电视剧",
    "9": "CCTV-9 纪录",
    "10": "CCTV-10 科教",
    "11": "CCTV-11 戏曲",
    "12": "CCTV-12 社会与法",
    "13": "CCTV-13 新闻",
    "14": "CCTV-14 少儿",
    "15": "CCTV-15 音乐",
    "16": "CCTV-16 奥林匹克",
    "17": "CCTV-17 农业农村",
    "4k": "CCTV-4K 超高清",
    "8k": "CCTV-8K 超高清",
}

_CCTV_NUM_RE = re.compile(
    r"^cctv[\s\-_]*0*(\d{1,2}\+?|4k|8k)(?:[\s\-_]*(?:综合|财经|综艺|中文国际|体育赛事|体育|电影|国防军事|电视剧|纪录|科教|戏曲|社会与法|新闻|少儿|音乐|奥林匹克|农业农村|超高清|高清|标清|hd|fhd|uhd))*$",
    re.IGNORECASE,
)

_GENUINE_CCTV_RE = re.compile(
    r"(?:cctv|cgtn|央视|中央|cetv|中国教育|风云(?:剧场|音乐|足球)|怀旧剧场|第一剧场|世界地理|兵器科技|女性时尚|高尔夫|电视指南|卫生健康)",
    re.IGNORECASE,
)

_POPULAR_WEISHI_ORDER = [
    "湖南卫视",
    "浙江卫视",
    "东方卫视",
    "江苏卫视",
    "北京卫视",
    "广东卫视",
    "深圳卫视",
    "山东卫视",
    "四川卫视",
    "湖北卫视",
    "安徽卫视",
    "天津卫视",
    "辽宁卫视",
    "黑龙江卫视",
    "江西卫视",
    "东南卫视",
    "河南卫视",
    "河北卫视",
    "重庆卫视",
    "贵州卫视",
    "云南卫视",
    "广西卫视",
    "海南卫视",
    "山西卫视",
    "陕西卫视",
    "吉林卫视",
]

_PROVINCE_KEYWORDS = (
    "北京", "上海", "广东", "浙江", "江苏", "湖南", "湖北", "四川", "重庆",
    "福建", "山东", "河南", "河北", "辽宁", "吉林", "黑龙江", "安徽", "江西",
    "广西", "海南", "山西", "陕西", "云南", "贵州", "甘肃", "青海", "宁夏",
    "新疆", "西藏", "内蒙古",
)

# Canonical single-level sidebar order:
# 中国大陆 -> 港澳台 -> 日韩新马 -> 欧美国际 -> 底部补充
CANONICAL_GROUP_ORDER = [
    # 中国大陆核心电视
    "📺 央视频道",
    "📡 卫视频道",
    "💎 4K超高清",
    "🏙️ 地方频道",
    "🎬 影视剧场",
    "⚽ 体育赛事",
    "🧸 少儿动画",
    "📰 新闻财经",
    "🎵 音乐综艺",
    # 港澳台地区
    "🇭🇰 香港",
    "🇹🇼 台湾",
    "🌊 港澳台",
    # 日韩与新马
    "🇯🇵 日本",
    "🇰🇷 韩国",
    "🇸🇬 新马",
    # 欧美与国际
    "🇺🇸 美国",
    "🇬🇧 英国",
    "🇨🇦 加拿大",
    "🇫🇷 法国",
    "🏀 海外赛事",
    "🎞️ 海外4K",
    "🌍 国际综合",
    # 底部补充（保留全部有效频道）
    "🎮 网络轮播",
    "📻 广播与专线",
    "📦 综合其他",
]

_GROUP_RANK_MAP = {name: idx for idx, name in enumerate(CANONICAL_GROUP_ORDER)}

_MODE_BADGE: dict[CheckMode, str] = {
    "direct": "[直连]",
    "proxy": "[代理]",
    "geo_proxy": "[需地区代理]",
    "failed": "",
}


def detect_mode_from_labels(group: str, name: str) -> CheckMode | None:
    """Infer connectivity mode from existing group or channel name suffixes."""
    if name.endswith("[需地区代理]") or name.endswith("[需对应地区代理]") or group.endswith("-需对应地区代理"):
        return "geo_proxy"
    if name.endswith("[代理]") or group.endswith("-代理"):
        return "proxy"
    if name.endswith("[直连]") or group.endswith("-直连"):
        return "direct"
    return None


def clean_channel_name(name: str) -> str:
    """Strip connectivity badges & noisy resolution brackets, and standardize CCTV 1-17 names."""
    s = _MODE_NAME_SUFFIX_RE.sub("", name).strip()
    s = _RES_BRACKET_RE.sub("", s).strip()
    s = re.sub(r"\s+", " ", s)

    compact = re.sub(r"[\s_\-]+(?:高清|超清|标清|HD|FHD|UHD|1080P|720P)$", "", s, flags=re.IGNORECASE).strip()
    m = _CCTV_NUM_RE.match(compact)
    if m:
        key = m.group(1).lower()
        if key in _CCTV_TITLES:
            return _CCTV_TITLES[key]
    return s or name.strip()


def format_display_name(res: CheckResult) -> str:
    """Return clean channel name with connectivity badge for overseas channels."""
    base_name = clean_channel_name(res.channel.name)
    if res.channel.is_overseas:
        badge = _MODE_BADGE.get(res.mode, "")
        if badge:
            return f"{base_name} {badge}"
    return base_name


def _strip_group_decorations(group: str) -> str:
    base = _GROUP_COUNT_SUFFIX_RE.sub("", group.strip())
    base = _MODE_GROUP_SUFFIX_RE.sub("", base).strip()
    base = _LEADING_EMOJI_RE.sub("", base).strip()
    return base


def _classify_overseas_base(base: str) -> str | None:
    if any(k in base for k in ("香港", "埋堆堆")):
        return "🇭🇰 香港"
    if any(k in base for k in ("湾湾", "台湾")):
        return "🇹🇼 台湾"
    if any(k in base for k in ("港澳台", "港·澳·台", "港澳", "澳门")):
        return "🌊 港澳台"
    if "日本" in base:
        return "🇯🇵 日本"
    if "韩国" in base:
        return "🇰🇷 韩国"
    if any(k in base for k in ("新加坡", "马来西亚", "新马")):
        return "🇸🇬 新马"
    if "美国" in base:
        return "🇺🇸 美国"
    if "英国" in base:
        return "🇬🇧 英国"
    if "加拿大" in base:
        return "🇨🇦 加拿大"
    if "法国" in base:
        return "🇫🇷 法国"
    if any(k in base for k in ("赛事-NBA", "赛事-F1", "海外赛事")) or base in ("NBA", "F1"):
        return "🏀 海外赛事"
    if base in ("4K/UHD频道", "海外4K"):
        return "🎞️ 海外4K"
    if any(k in base for k in ("国际", "海外")):
        return "🌍 国际综合"
    return None


def _classify_domestic_group(base: str, clean_name: str) -> str:
    low_name = clean_name.lower()

    if "央视卫视" in base:
        if "卫视" in clean_name and not _GENUINE_CCTV_RE.search(clean_name):
            return "📡 卫视频道"
        if _GENUINE_CCTV_RE.search(clean_name):
            return "📺 央视频道"
        return "📡 卫视频道" if "卫视" in clean_name else "🏙️ 地方频道"

    if any(k in base for k in ("央视", "IPV4")):
        if _GENUINE_CCTV_RE.search(clean_name):
            return "📺 央视频道"
        if "卫视" in clean_name:
            return "📡 卫视频道"
        if "广播" in clean_name or "fm" in low_name:
            return "📻 广播与专线"
        if any(k in clean_name for k in ("影视", "电影", "剧场", "影院")):
            return "🎬 影视剧场"
        if any(k in clean_name for k in ("少儿", "卡通", "动漫", "动画")):
            return "🧸 少儿动画"
        if any(k in clean_name for k in ("体育", "足球", "篮球", "垂钓", "围棋")):
            return "⚽ 体育赛事"
        return "📦 综合其他"

    if "卫视" in base:
        return "📡 卫视频道"
    if "4K" in base.upper() or "超高清" in base:
        return "💎 4K超高清"
    if "地方" in base or any(base.startswith(p) or (p + "频道") in base for p in _PROVINCE_KEYWORDS):
        return "🏙️ 地方频道"
    if any(k in base for k in ("电影", "影视", "电视剧", "经典剧场", "点播")):
        return "🎬 影视剧场"
    if any(k in base for k in ("体育", "赛事", "咪咕视频")):
        return "⚽ 体育赛事"
    if any(k in base for k in ("少儿", "动画", "动漫", "卡通")):
        return "🧸 少儿动画"
    if any(k in base for k in ("新闻", "财经")):
        return "📰 新闻财经"
    if any(k in base for k in ("音乐", "综艺", "春晚")):
        return "🎵 音乐综艺"
    if any(k in base for k in ("斗鱼", "虎牙", "歪歪", "B站", "轮播", "一起看")):
        return "🎮 网络轮播"
    if any(k in base for k in ("广播", "APTV", "移动网络", "专线")):
        return "📻 广播与专线"
    return "📦 综合其他"


def organize_channel(ch: Channel) -> Channel:
    """Return a copy of Channel with cleaned display name, canonical country/region group, and is_overseas flag."""
    cleaned_name = clean_channel_name(ch.name)
    base = _strip_group_decorations(ch.group)

    overseas_group = _classify_overseas_base(base)
    if overseas_group is not None:
        return replace(ch, name=cleaned_name, group=overseas_group, is_overseas=True)

    if ch.is_overseas:
        return replace(ch, name=cleaned_name, group="🌍 国际综合", is_overseas=True)

    domestic_group = _classify_domestic_group(base, cleaned_name)
    return replace(ch, name=cleaned_name, group=domestic_group, is_overseas=False)


def group_sort_rank(group_name: str) -> tuple[int, str]:
    """Return canonical sort rank for a unified group title in output M3U files."""
    return (_GROUP_RANK_MAP.get(group_name, len(CANONICAL_GROUP_ORDER)), group_name)


def dedup_key(ch: Channel) -> tuple[bool, str]:
    """Global deduplication key isolating domestic vs overseas channels of the same name."""
    return (ch.is_overseas, normalize_channel_name(clean_channel_name(ch.name)))


def channel_in_group_sort_key(res: CheckResult) -> tuple[int, str, int, float]:
    """Sort channels inside a group: CCTV 1-17 -> popular satellite TVs -> grouped same-name, fastest first."""
    name = clean_channel_name(res.channel.name)
    norm = normalize_channel_name(name)
    mode_rank = {"direct": 0, "proxy": 1, "geo_proxy": 2, "failed": 3}.get(res.mode, 3)
    lat = res.latency_ms if res.latency_ms is not None else 999999.0

    m = re.match(r"^CCTV-(\d{1,2})(\+?)\b", name, re.IGNORECASE)
    if m:
        num = int(m.group(1)) * 2 + (1 if m.group(2) == "+" else 0)
        return (num, norm, mode_rank, lat)
    if name.upper().startswith("CCTV-4K"):
        return (40, norm, mode_rank, lat)
    if name.upper().startswith("CCTV-8K"):
        return (41, norm, mode_rank, lat)
    if name.upper().startswith("CGTN"):
        return (50, norm, mode_rank, lat)

    for idx, ws in enumerate(_POPULAR_WEISHI_ORDER, start=100):
        if ws in name:
            return (idx, norm, mode_rank, lat)

    return (1000, norm, mode_rank, lat)
