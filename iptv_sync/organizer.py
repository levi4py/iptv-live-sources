from __future__ import annotations

import re
from dataclasses import replace

from .models import Channel, CheckMode, CheckResult
from .parser import normalize_channel_name

_RES_BRACKET_RE = re.compile(r"\s*[\[\(]\s*\d{3,4}\s*[*x×]\s*\d{3,4}\s*[\]\)]", re.IGNORECASE)
_GROUP_COUNT_SUFFIX_RE = re.compile(r"\s*\(\d+\)\s*$")
_MODE_GROUP_SUFFIX_RE = re.compile(r"-(?:直连|代理|需对应地区代理)$")
_MODE_NAME_SUFFIX_RE = re.compile(r"\s*\[(?:直连|代理|需地区代理|需对应地区代理)\]\s*$")
_LEADING_EMOJI_RE = re.compile(
    r"^[\s📺💰📡☘️🌊🎬🏀🪁🎵🏛💎🏙️⚽🧸📰🎮📻📦🇭🇰🇹🇼🇯🇵🇰🇷🇸🇬🇺🇸🇬🇧🇨🇦🇫🇷🇩🇪🇦🇺🇪🇺🌴🎓🎭🌄🎞️🌍📊🔄]+"
)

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
    r"(?:^cctv|^cgtn|^gctn|央视|中央电视台|风云(?:剧场|音乐|足球)|怀旧剧场|第一剧场|世界地理|兵器科技|女性时尚|高尔夫网球|电视指南|卫生健康)",
    re.IGNORECASE,
)

_POPULAR_WEISHI_ORDER = [
    "湖南卫视", "浙江卫视", "东方卫视", "江苏卫视", "北京卫视", "广东卫视",
    "深圳卫视", "山东卫视", "四川卫视", "湖北卫视", "安徽卫视", "天津卫视",
    "辽宁卫视", "黑龙江卫视", "江西卫视", "东南卫视", "河南卫视", "河北卫视",
    "重庆卫视", "贵州卫视", "云南卫视", "广西卫视", "海南卫视", "山西卫视",
    "陕西卫视", "吉林卫视",
]

# 七大地理区域词典（覆盖 31 省简称/全称、主流电视台呼号及高频市县名）
_CN_REGION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "🏙️ 地方·华东": (
        "上海", "沪", "SMG", "东方影视", "上海都市", "金色学堂", "七彩戏剧", "法治天地", "乐游",
        "江苏", "南京", "无锡", "徐州", "常州", "苏州", "南通", "连云港", "淮安", "盐城", "扬州", "镇江", "泰州", "宿迁", "昆山", "江阴", "张家港", "常熟", "东海", "泗洪", "句容",
        "浙江", "杭州", "HZTV", "华数", "之江", "宁波", "温州", "嘉兴", "湖州", "绍兴", "金华", "衢州", "舟山", "台州", "丽水", "余姚", "上虞", "慈溪", "义乌", "诸暨", "萧山", "新昌", "缙云",
        "安徽", "合肥", "芜湖", "蚌埠", "淮南", "马鞍山", "淮北", "铜陵", "安庆", "黄山", "滁州", "阜阳", "宿州", "六安", "亳州", "池州", "宣城", "枞阳", "湾沚",
        "福建", "福州", "厦门", "莆田", "三明", "泉州", "漳州", "南平", "龙岩", "宁德", "晋江", "云霄",
        "江西", "南昌", "景德镇", "萍乡", "九江", "新余", "鹰潭", "赣州", "吉安", "宜春", "抚州", "上饶", "乐安",
        "山东", "济南", "青岛", "QD", "淄博", "枣庄", "东营", "烟台", "潍坊", "济宁", "泰安", "威海", "日照", "临沂", "德州", "聊城", "滨州", "菏泽", "济阳", "莱州", "青州", "桓台", "金乡",
    ),
    "🏙️ 地方·华南": (
        "广东", "广州", "GDTV", "TVS", "南方电视", "珠江", "岭南", "深圳", "珠海", "汕头", "佛山", "韶关", "湛江", "肇庆", "江门", "茂名", "惠州", "梅州", "汕尾", "河源", "阳江", "清远", "东莞", "中山", "潮州", "揭阳", "云浮", "顺德", "增城",
        "广西", "南宁", "柳州", "桂林", "梧州", "北海", "防城港", "钦州", "贵港", "玉林", "百色", "贺州", "河池", "来宾", "崇左", "藤县",
        "海南", "海口", "三亚", "三沙", "儋州", "琼海",
    ),
    "🏙️ 地方·西南": (
        "四川", "成都", "CDTV", "蓉城", "自贡", "攀枝花", "泸州", "德阳", "绵阳", "广元", "遂宁", "内江", "乐山", "南充", "眉山", "宜宾", "广安", "达州", "雅安", "巴中", "资阳", "阿坝", "甘孜", "凉山",
        "双流", "温江", "郫都", "新都", "龙泉驿", "青白江", "简阳", "都江堰", "彭州", "邛崃", "崇州", "金堂", "大邑", "蒲江", "新津", "苍溪", "三台", "乐至", "渠县", "金川", "射洪", "仁寿", "江油", "峨眉",
        "重庆", "CQTV", "万州", "涪陵", "永川", "合川", "江津", "南川",
        "贵州", "贵阳", "六盘水", "遵义", "安顺", "毕节", "铜仁", "黔东南", "黔南", "黔西南", "瓮安",
        "云南", "昆明", "曲靖", "玉溪", "保山", "昭通", "丽江", "普洱", "临沧", "大理", "红河", "文山", "西双版纳", "元江",
        "西藏", "拉萨", "日喀则", "昌都", "林芝",
    ),
    "🏙️ 地方·华北": (
        "北京", "BTV", "BRTV", "京视", "首都", "延庆",
        "天津", "滨海",
        "河北", "石家庄", "唐山", "秦皇岛", "邯郸", "邢台", "保定", "张家口", "承德", "沧州", "廊坊", "衡水", "徐水", "定州", "辛集", "晋州", "涞水", "高碑店", "安平",
        "山西", "太原", "大同", "阳泉", "长治", "晋城", "朔州", "晋中", "运城", "忻州", "临汾", "吕梁", "高平",
        "内蒙古", "内蒙", "呼和浩特", "包头", "乌海", "赤峰", "通辽", "鄂尔多斯", "呼伦贝尔", "巴彦淖尔",
    ),
    "🏙️ 地方·华中": (
        "河南", "郑州", "开封", "洛阳", "平顶山", "安阳", "鹤壁", "新乡", "焦作", "濮阳", "许昌", "漯河", "三门峡", "南阳", "商丘", "信阳", "周口", "驻马店", "济源", "内黄",
        "湖北", "武汉", "黄石", "十堰", "宜昌", "襄阳", "鄂州", "荆门", "孝感", "荆州", "黄冈", "咸宁", "随州", "恩施", "仙桃", "潜江", "天门", "房县", "阳新",
        "湖南", "长沙", "HNTV", "芒果", "株洲", "湘潭", "衡阳", "邵阳", "岳阳", "常德", "张家界", "益阳", "郴州", "永州", "怀化", "娄底", "湘西", "金鹰纪实", "茶频道", "快乐垂钓", "道县", "宁远",
    ),
    "🏙️ 地方·东北": (
        "辽宁", "沈阳", "大连", "鞍山", "抚顺", "本溪", "丹东", "锦州", "营口", "阜新", "辽阳", "盘锦", "铁岭", "朝阳", "葫芦岛",
        "吉林", "长春", "四平", "Siping", "辽源", "通化", "白山", "松原", "白城", "延边", "延吉", "梨树", "九台", "永吉",
        "黑龙江", "哈尔滨", "齐齐哈尔", "鸡西", "鹤岗", "双鸭山", "大庆", "伊春", "佳木斯", "七台河", "牡丹江", "黑河", "绥化",
    ),
    "🏙️ 地方·西北": (
        "陕西", "西安", "铜川", "宝鸡", "咸阳", "渭南", "延安", "汉中", "榆林", "安康", "商洛",
        "甘肃", "兰州", "嘉峪关", "金昌", "白银", "天水", "武威", "张掖", "平凉", "酒泉", "庆阳", "定西", "陇南", "平川",
        "青海", "西宁", "海东", "海西",
        "宁夏", "银川", "石嘴山", "吴忠", "固原", "中卫",
        "新疆", "乌鲁木齐", "克拉玛依", "吐鲁番", "哈密", "昌吉", "伊犁", "喀什", "阿克苏", "兵团",
    ),
}

# 标准排序：中国核心与专题 -> 七大区域地方 -> 港澳台 -> 亚太 -> 欧美国际 -> 底部长尾
CANONICAL_GROUP_ORDER = [
    # 1. 中国大陆核心与精准专题
    "📺 央视频道",
    "📡 卫视频道",
    "💎 4K超高清",
    "🎬 影视剧场",
    "⚽ 体育赛事",
    "🧸 少儿动画",
    "🎓 科教纪实",
    "📰 新闻财经",
    "🎵 音乐综艺",
    "🎭 戏曲生活",
    "🌄 景区慢直播",
    # 2. 中国大陆七大地理区域地方台
    "🏙️ 地方·华东",
    "🏙️ 地方·华南",
    "🏙️ 地方·西南",
    "🏙️ 地方·华北",
    "🏙️ 地方·华中",
    "🏙️ 地方·东北",
    "🏙️ 地方·西北",
    "🏙️ 地方频道",  # 未匹配具体省市时的通用地方兜底
    # 3. 港澳台地区
    "🇭🇰 香港",
    "🇹🇼 台湾",
    "🌊 港澳台",
    # 4. 亚太地区
    "🇯🇵 日本",
    "🇰🇷 韩国",
    "🇸🇬 新马",
    "🌴 东南亚",
    "🇦🇺 澳新",
    # 5. 欧美与全球专题
    "🇺🇸 美国",
    "🇨🇦 加拿大",
    "🇬🇧 英国",
    "🇫🇷 法国",
    "🇩🇪 德国",
    "🇪🇺 欧洲多语",
    "🏀 海外赛事",
    "🎞️ 海外4K",
    "🌍 国际综合",
    # 6. 底部补充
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

_JP_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_KR_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")


def is_summary_entry(group: str, name: str) -> bool:
    """Return True if this entry is a synthetic playlist summary header item."""
    return group.strip().startswith("📊 合计") or (name.strip().startswith("共 ") and "可看" in name)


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


def _match_cn_region(text: str) -> str | None:
    for region_group, keywords in _CN_REGION_KEYWORDS.items():
        if any(kw in text for kw in keywords):
            return region_group
    return None


def _refine_overseas_country(clean_name: str, url: str, fallback: str) -> str:
    """Correct FAST/multi-country feeds (e.g. Samsung/Pluto/Plex) whose default_group was set to US/SG."""
    nm = clean_name
    ul = url.lower()
    if re.search(r"\((?:UK|GB|United Kingdom)\)|-gb[-./]|samsung-gb|\bBBC\b|\bITV\b|Channel 4|Channel 5", nm + " " + ul, re.I):
        return "🇬🇧 英国"
    if re.search(r"\((?:CA|Canada)\)|-ca[-./]|samsung-ca|\bCBC\b", nm + " " + ul, re.I):
        return "🇨🇦 加拿大"
    if re.search(r"\((?:AU|NZ|Australia|New Zealand)\)|-au[-./]|samsung-au|\bSBS Australia\b", nm + " " + ul, re.I):
        return "🇦🇺 澳新"
    if re.search(r"\((?:DE|Germany)\)|-de[-./]|samsung-de|Deutsch", nm + " " + ul, re.I):
        return "🇩🇪 德国"
    if re.search(r"\((?:FR|France)\)|-fr[-./]|samsung-fr|Français|法·24台", nm + " " + ul, re.I):
        return "🇫🇷 法国"
    if re.search(r"\((?:ES|IT|NL|DK|SE|NO|FI|CH|AT|PT|PL|CZ|Netherlands|Spain|Italy|Czech Republic|Russia)\)|-dk[-./]|-se[-./]|-no[-./]|-nl[-./]|-es[-./]|-it[-./]|samsung-(?:es|it|nl|se|no|dk|at|ch)|\.dk\b|俄罗斯|俄国", nm + " " + ul, re.I):
        return "🇪🇺 欧洲多语"
    if re.search(r"\((?:KR|Korea|South Korea)\)|-kr[-./]|samsung-kr|^tvN\b|韩国", nm + " " + ul, re.I):
        return "🇰🇷 韩国"
    if re.search(r"\((?:JP|Japan)\)|-jp[-./]|samsung-jp", nm + " " + ul, re.I):
        return "🇯🇵 日本"
    if re.search(r"\((?:IN|AR|CL|CO|MX|BR|PE|Peru|India)\)|Spanish\s*\((?:AR|CL|CO|MX)\)|印度|Al Jazeera|半岛电视台", nm + " " + ul, re.I):
        return "🌍 国际综合"
    return fallback


def _rescue_overseas_by_name(clean_name: str) -> str | None:
    """Identify clear HK/TW/JP/KR/US/INTL channels that were dumped into uncategorized groups."""
    if any(k in clean_name for k in ("埋堆", "TVB", "翡翠台", "明珠台", "ViuTV", "凤凰香港", "Now新闻", "无线新闻")):
        return "🇭🇰 香港"
    if any(k in clean_name for k in ("靖天", "東森", "东森", "緯來", "纬来", "三立", "民視", "民视", "TVBS", "中天新闻", "中天综合", "八大", "寰宇")):
        return "🇹🇼 台湾"
    if any(k in clean_name for k in ("凤凰中文", "凤凰资讯", "澳视", "澳门卫视", "莲花卫视")):
        return "🌊 港澳台"
    if _JP_KANA_RE.search(clean_name) or clean_name.upper().startswith("NHK"):
        return "🇯🇵 日本"
    if _KR_HANGUL_RE.search(clean_name) or any(clean_name.upper().startswith(p) for p in ("KBS", "SBS ", "MBC ", "TVN ", "JTBC", "YTN")) or clean_name.startswith("韩国"):
        return "🇰🇷 韩国"
    if clean_name.startswith(("[美国]", "🔄美国", "美国")):
        return "🇺🇸 美国"
    if clean_name.startswith(("法·24台", "法国")):
        return "🇫🇷 法国"
    if any(k in clean_name for k in ("俄罗斯", "俄国", "(Czech Republic)")):
        return "🇪🇺 欧洲多语"
    if clean_name.startswith("印度") or any(k in clean_name for k in ("半岛电视台", "Al Jazeera", "(Peru)")):
        return "🌍 国际综合"
    if re.match(r"^NBA\b", clean_name, re.I):
        return "🏀 海外赛事"
    return None


def _classify_overseas_base(base: str, clean_name: str) -> str | None:
    low = base.lower()
    if any(k in base for k in ("香港", "埋堆堆")) or low in ("hong kong", "hk"):
        return "🇭🇰 香港"
    if any(k in base for k in ("湾湾", "台湾")) or low in ("taiwan", "tw"):
        return "🇹🇼 台湾"
    if any(k in base for k in ("港澳台", "港·澳·台", "港澳", "澳门")) or low in ("macau", "macao"):
        return "🌊 港澳台"
    if "日本" in base or low in ("japan", "jp"):
        return "🇯🇵 日本"
    if "韩国" in base or low in ("south korea", "korea", "kr"):
        return "🇰🇷 韩国"
    if any(k in base for k in ("新加坡", "马来西亚", "新马")) or low in ("singapore", "malaysia"):
        return "🇸🇬 新马"
    if any(k in base for k in ("东南亚", "泰国", "越南", "印尼", "菲律宾")) or low in ("thailand", "vietnam", "indonesia", "philippines"):
        return "🌴 东南亚"
    if any(k in base for k in ("澳大利亚", "澳洲", "澳新", "新西兰")) or low in ("australia", "new zealand"):
        return "🇦🇺 澳新"
    if "美国" in base or low in ("usa", "united states", "us"):
        return "🇺🇸 美国"
    if "加拿大" in base or low in ("canada", "ca"):
        return "🇨🇦 加拿大"
    if "英国" in base or low in ("uk", "united kingdom", "great britain"):
        return "🇬🇧 英国"
    if "法国" in base or low in ("france", "fr"):
        return "🇫🇷 法国"
    if "德国" in base or low in ("germany", "de"):
        return "🇩🇪 德国"
    if any(k in base for k in ("欧洲多语", "欧洲", "西班牙", "意大利", "俄罗斯", "俄语")) or low in (
        "spain", "italy", "europe", "switzerland", "austria", "netherlands", "belgium", "portugal"
    ):
        return "🇪🇺 欧洲多语"
    if any(k in base for k in ("赛事-NBA", "赛事-F1", "海外赛事")) or base in ("NBA", "F1"):
        return "🏀 海外赛事"
    if base in ("4K/UHD频道", "海外4K"):
        return "🎞️ 海外4K"
    if any(k in base for k in ("国际", "海外")) or low in ("international", "world", "global"):
        # Check if channel name reveals a more specific country/topic
        rescued = _rescue_overseas_by_name(clean_name)
        return rescued or "🌍 国际综合"
    return None


def _classify_domestic_by_content(clean_name: str) -> str | None:
    """Content-level classification for channels dumped into '其他频道' or mislabeled '央视频道'."""
    low = clean_name.lower()

    if _GENUINE_CCTV_RE.search(clean_name):
        return "📺 央视频道"
    if "卫视" in clean_name:
        return "📡 卫视频道"
    if any(k in low for k in ("4k", "8k", "超高清", "uhd")):
        return "💎 4K超高清"
    if "广播" in clean_name or re.search(r"\bfm\b", low):
        return "📻 广播与专线"
    if any(k in clean_name for k in ("慢直播", "景区", "静心系列", "风光直播")):
        return "🌄 景区慢直播"
    if any(
        k in clean_name
        for k in (
            "CETV", "中国教育", "空中课堂", "职业教育", "早教", "好学生", "国学",
            "纪实", "纪录", "探索", "地理", "解密", "科教", "科学", "考古",
        )
    ) or any(k in low for k in ("discovery", "nat geo", "national geographic", "love nature", "history")):
        return "🎓 科教纪实"
    if any(
        k in clean_name
        for k in (
            "戏曲", "京剧", "豫剧", "越剧", "黄梅戏", "秦腔", "曲剧", "川剧", "粤剧", "评剧", "梨园", "七彩戏剧",
            "养生", "健康", "垂钓", "钓鱼", "围棋", "象棋", "武术", "汽摩", "书画", "墨宝", "茶频道",
        )
    ):
        return "🎭 戏曲生活"
    if any(k in clean_name for k in ("少儿", "卡通", "动漫", "动画", "宝贝", "BABY", "baby", "巧虎", "熊出没", "猪猪侠", "巨兵长城")):
        return "🧸 少儿动画"
    if any(k in clean_name for k in ("体育", "足球", "篮球", "NBA", "英超", "西甲", "欧冠", "台球", "搏击", "网球", "排球", "赛车")):
        return "⚽ 体育赛事"
    if any(k in clean_name for k in ("电影", "影视", "剧场", "影院", "电视剧", "剧集_", "百视通", "睛彩", "周星驰", "成龙", "林正英", "金庸", "仙侠", "修仙", "古装", "悬疑", "动作片", "喜剧")):
        return "🎬 影视剧场"
    if any(k in clean_name for k in ("新闻", "财经", "资讯", "财富", "证券", "股票", "天气")):
        return "📰 新闻财经"
    if any(k in clean_name for k in ("音乐", "综艺", "演唱会", "DJ", "舞曲", "串烧", "MTV", "KTV", "春晚", "金曲", "老歌", "粤语歌", "酒廊情歌", "歌曲", "合集", "卓依婷", "孟庭苇", "王菲", "陈淑桦", "滚石", "飞轮海")) or re.search(r"精选\d+首", clean_name):
        return "🎵 音乐综艺"

    # Province / city / county TV callsign & geographic prefix match
    reg = _match_cn_region(clean_name)
    if reg is not None:
        return reg

    if any(clean_name.endswith(suf) for suf in ("综合", "综合频道", "公共", "公共频道", "电视台", "一套", "二套", "都市", "生活", "新闻综合", "社教", "农牧", "农村")):
        return "🏙️ 地方频道"

    return None


def _classify_domestic_group(base: str, clean_name: str) -> str:
    if "央视卫视" in base:
        if "卫视" in clean_name and not _GENUINE_CCTV_RE.search(clean_name):
            return "📡 卫视频道"
        if _GENUINE_CCTV_RE.search(clean_name):
            return "📺 央视频道"
        return _classify_domestic_by_content(clean_name) or "🏙️ 地方频道"

    if any(k in base for k in ("央视", "IPV4")):
        if _GENUINE_CCTV_RE.search(clean_name):
            return "📺 央视频道"
        return _classify_domestic_by_content(clean_name) or "📦 综合其他"

    if "卫视" in base:
        if "卫视" in clean_name:
            return "📡 卫视频道"
        return _classify_domestic_by_content(clean_name) or "📡 卫视频道"

    if "4K" in base.upper() or "超高清" in base:
        return "💎 4K超高清"

    if "地方" in base:
        if _GENUINE_CCTV_RE.search(clean_name):
            return "📺 央视频道"
        if "半岛电视台" in clean_name:
            return "🌍 国际综合"
        return _match_cn_region(f"{base} {clean_name}") or "🏙️ 地方频道"

    reg_from_group = _match_cn_region(base)
    if reg_from_group is not None:
        return reg_from_group

    if any(k in base for k in ("科教", "纪实", "纪录", "教育")):
        return "🎓 科教纪实"
    if any(k in base for k in ("戏曲", "生活", "养生")):
        return "🎭 戏曲生活"
    if any(k in base for k in ("景区", "慢直播")):
        return "🌄 景区慢直播"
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

    # Uncategorized ('其他频道' / '其他' / '电视频道' / '未分组') -> run deep content classifier!
    return _classify_domestic_by_content(clean_name) or "📦 综合其他"


def organize_channel(ch: Channel) -> Channel:
    """Return a copy of Channel with cleaned display name, canonical group, and accurate is_overseas flag."""
    cleaned_name = clean_channel_name(ch.name)
    base = _strip_group_decorations(ch.group)

    # 1. Explicit overseas group match (refine FAST/multi-country channels back to real country)
    overseas_group = _classify_overseas_base(base, cleaned_name)
    if overseas_group is not None:
        if overseas_group in ("🇺🇸 美国", "🇸🇬 新马", "🌍 国际综合"):
            overseas_group = _refine_overseas_country(cleaned_name, ch.url, overseas_group)
        return replace(ch, name=cleaned_name, group=overseas_group, is_overseas=True)

    # 2. Overseas thematic source (e.g. iptv-org/cat/documentary where ch.is_overseas=True)
    if ch.is_overseas:
        rescued = _rescue_overseas_by_name(cleaned_name)
        if rescued is not None:
            return replace(ch, name=cleaned_name, group=rescued, is_overseas=True)
        # Keep overseas thematic categories mapped cleanly while preserving is_overseas=True
        if any(k in base for k in ("科教", "纪实", "纪录")) or base.lower() == "documentary":
            return replace(ch, name=cleaned_name, group="🎓 科教纪实", is_overseas=True)
        if any(k in base for k in ("电影", "影视")) or base.lower() == "movies":
            return replace(ch, name=cleaned_name, group="🎬 影视剧场", is_overseas=True)
        if any(k in base for k in ("少儿", "动画")) or base.lower() in ("kids", "animation"):
            return replace(ch, name=cleaned_name, group="🧸 少儿动画", is_overseas=True)
        if any(k in base for k in ("音乐", "综艺")) or base.lower() == "music":
            return replace(ch, name=cleaned_name, group="🎵 音乐综艺", is_overseas=True)
        if any(k in base for k in ("体育", "赛事")) or base.lower() == "sports":
            return replace(ch, name=cleaned_name, group="🏀 海外赛事", is_overseas=True)
        return replace(ch, name=cleaned_name, group="🌍 国际综合", is_overseas=True)

    # 3. Check if an uncategorized domestic entry is actually an obvious HK/TW/JP/KR/US channel
    if base in ("其他频道", "其他", "未分组", "电视频道"):
        rescued_ovs = _rescue_overseas_by_name(cleaned_name)
        if rescued_ovs is not None:
            return replace(ch, name=cleaned_name, group=rescued_ovs, is_overseas=True)

    # 4. Domestic classification (group + deep content dictionary)
    domestic_group = _classify_domestic_group(base, cleaned_name)
    is_ovs = domestic_group == "🌍 国际综合"
    return replace(ch, name=cleaned_name, group=domestic_group, is_overseas=is_ovs)


def group_sort_rank(group_name: str) -> tuple[int, str]:
    """Return canonical sort rank for a unified group title in output M3U files."""
    base = _GROUP_COUNT_SUFFIX_RE.sub("", group_name.strip())
    return (_GROUP_RANK_MAP.get(base, len(CANONICAL_GROUP_ORDER)), group_name)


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
