"""精选频道：凤凰卫视 / 台湾新闻 / 英美等国际新闻 / 英文影视·动漫·体育·喜剧。

直接基于已生成的 live.m3u（已验活、已去重）做二次筛选，输出 output/精选.m3u。
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

MAX_PER_NAME = 3

_SUFFIX_RE = re.compile(r"\s*\[(?:直连|代理|需地区代理|需对应地区代理)\]\s*$")
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff\u0600-\u06ff\u0900-\u0dff\u0e00-\u0e7f]")
_PREFIX_RE = re.compile(r"^(?:\d+\s+|[A-Za-z]{2,3}\s*[|:：]\s*)")

_PHOENIX_RE = re.compile(
    r"^(?:HK\s*\|\s*)?(?:[鳳凤]凰(?!传奇|花开|飞|古城|岭|网|卫士)|phoenix\s*(?:tv|chinese|info|hong|movie|north))",
    re.I,
)

_TW_NEWS_RE = re.compile(
    r"三立\s*(?:新[闻聞]|i?news)|SET[\s_-]*News"
    r"|中[视視]新[闻聞]|中天新[闻聞]|中天亚洲|CTi[\s_-]*News"
    r"|非凡(?:新[闻聞]|[财財]经|商业)"
    r"|民视新[闻聞]|FTV[\s_-]*News"
    r"|寰宇新[闻聞]|寰宇[财財]经"
    r"|TVBS[\s_-]*(?:新[闻聞]|News)|^TVBS(?:\s*HD)?$"
    r"|台[视視]新[闻聞]|台视财经|TTV[\s_-]*News"
    r"|[镜鏡]新[闻聞]|Mirror\s*TV\s*News"
    r"|壹[电電]视(?!电影)|Next\s*TV"
    r"|华视新[闻聞]|華視新聞|CTS[\s_-]*News",
    re.I,
)

_LOCAL_NEWS = re.compile(
    r"(?:CBS\s*News|CBC\s*News|Global\s*News|ABC\s*News)\s+(?!24/7|Live\s*\d*$|Network|International|Australia|Now|Explore)(?!\()\w+"
    r"|ABC\s*News\s*\((?:India)\)|ABC\s*News\s*Radio|Antena|^A2\s|Bloomberg\s*(?:TV\s*)?(?:Mongolia|HT|Live\s*Event|Politics|Australia|Asia)"
    r"|Pashto|CNN\s*(?:Brasil|en\s*Espa|Noticias|Portugal|Turk|Prima|News\s*18|International\s*Latin)|Newsmax\s*(?:Balkans|Spanish)|Radio|Times\s*Brasil|Bloomberg\s*TV\s*Bulgaria|Navbharat|TRT\s*World\s*TR|The\s*Hills|\bNBA\s*\d+|\bNBA\s+[A-Z]+\s+[A-Z]+|Sky\s*News\s*Now|\bFAST\b|CNN\s*Envivo|CNBC[\s-]*(?:e|Arabiya|AWAAZ|Bajar|TV\s*18|TV18|MGL)|\((?:DE|ES|FR|IT|PT|IN|AT|CH|BE|DK|FI|LU|NL|NO)\)|Euronews\s*(?:FR|IN|EN\s*DIRECT)|Arirang\s*(?:Radio|K-pop|UN)|Sport$|Africa\s*24\s*Sport",
    re.I,
)

_NEWS_UK = re.compile(
    r"BBC\s*(?:News|World)|Sky\s*News(?!\s*(?:Australia|Arabia))|GB\s*News|Channel\s*4\s*News|ITV\s*News|TalkTV",
    re.I,
)
_NEWS_OTHER = re.compile(
    r"Al\s*Jazeera\s*English|France\s*24\s*(?:English|EN)|DW\s*(?:English|News)|NHK\s*World|CBC\s*News|CTV\s*News|Global\s*News"
    r"|Sky\s*News\s*Australia|ABC\s*News\s*(?:Australia|\(Australia\)|24)|WION|Channel\s*NewsAsia|\bCNA\b|Arirang(?:\s*(?:TV|Korea))?$|NDTV\s*24|India\s*Today"
    r"|Times\s*Now|i24\s*News\s*English|TRT\s*World|CGTN(?:\s*English)?$|Al\s*Arabiya\s*English|Africa\s*24\s*English|Euronews(?:\s*(?:English|EN|Live))?$|SBS\s*News|Newshub|RTE\s*News|CCTVNEWS|CCTV-?\s*NEWS",
    re.I,
)
_NEWS_US = re.compile(
    r"\bCNN\b|\bMSNBC\b|MS\s*NOW|\bNBC\s*News|\bABC\s*News|\bCBS\s*News|\bCBSN\b|Fox\s*News|Fox\s*Business|Bloomberg|\bCNBC\b|Newsmax|NewsNation|C-?SPAN"
    r"|Scripps\s*News|Reuters|PBS\s*News|LiveNOW|\bAP\s*News|Cheddar|Weather\s*Channel|The\s*Hill|Real\s*America|Yahoo\s*Finance",
    re.I,
)

_BAD_LANG = re.compile(
    r"\b(?:xxx|adult|erotic|playboy|porn|sex|hustler|espa[nñ]ol|spanish|latino|latin\s*america|latam|mena|arabic|hindi|tamil|telugu|malayalam|kannada|bangla|urdu|punjabi|russia\w*|german\w*|deutsch|french|fran[cç]ais|ital(?:y|ia\w*)|portugu\w*|brasil\w*|brazil|turk\w*|thai|viet\w*|polish|poland|polska|czech\w*|magyar|hungar\w*|greek|persian|farsi|hebrew|romania\w*|dutch|nederland\w*|swedish|norsk|dansk|finnish|albania\w*|bulgar\w*|serb\w*|croat\w*|ukrain\w*|armenia\w*|azeri|kurd\w*|bhojpuri|marathi|gujarati|odia|spain|france|india\w*|pakistan|pashto|rakuten|korean?|k-?drama|asian?|bein|zee|colors|b4u|anmol|asianet|bible|3abn|mongolia|bahrain|jordan|rotana|uruguay|argentina|chile|colombia|mexic\w*|peru|venezuela|ecuador|bolivia|paraguay|claro|dsports|digi|diema|antena\w*|arena|canal|cl[aá]sic\w*|pel[ií]culas|visi[oó]n|pegadinhas|bromas|rire|herlige|generation|g[eé]n[eé]ration|pitaara|dd|sony\s*one|sat\.?1|rtl|prosieben|kabel|sky\s*(?:de|it|es|deutschland)|pluto\s*tv\s*latam|es|fr|de|it|pt|pl|nl|ar|tr)\b|\([A-Z]{2}\)\s*(?:geo)?$|Ⓢ|ñ|é|ü|ö|ä|ç|ã|ó|í|á",
    re.I,
)

_MOVIE = re.compile(
    r"movie|films?\b|cinema|\bHBO\b|cinemax|showtime|starz|\bAMC\b|\bTCM\b|paramount\s*(?:movies|network)|\bMGM\b|lionsgate|hallmark|filmrise|western|thriller|horror|sci-?fi|\bsyfy\b|sundance|\bIFC\b|epix|retro\s*tv|classic\s*(?:tv|movies)|hollywood|blockbuster|flix\b|great!?\s*(?:movies|tv)|talking\s*pictures|film4|sky\s*cinema|true\s*crime|crime\s*network|mystery|drama",
    re.I,
)
_ANIME = re.compile(
    r"anime|cartoon|toons?\b|nickelodeon|\bnick(?:toons|elodeon|\s*jr)?\b|disney|crunchyroll|animax|adult\s*swim|boomerang|\bkids\b|\bjunior\b|cbeebies|cbbc|pokemon|naruto|one\s*piece|dragon\s*ball|ghibli|sonic|spongebob|simpsons|family\s*guy|south\s*park|futurama|rick\s*and\s*morty|bob'?s\s*burgers|tom\s*(?:and|&)\s*jerry|looney|peppa|paw\s*patrol|bluey|sesame|gundam|manga|animation|animated|hidive|bleach|attack\s*on\s*titan|my\s*hero|jujutsu|demon\s*slayer",
    re.I,
)
_SPORTS = re.compile(
    r"sports?\b|espn|\bNBA\b|\bNFL\b|\bMLB\b|\bNHL\b|\bMLS\b|\bUFC\b|\bWWE\b|\bAEW\b|golf|tennis|racing|\bF1\b|formula\s*1|motogp|nascar|boxing|wrestling|dazn|tnt\s*sports|\bbt\s*sport|eurosport|olympic|premier\s*league|champions\s*league|cricket|rugby|fight|\bPGA\b|\bNCAA\b|stadium|fubo|red\s*bull\s*tv|fanduel|willow|\bbtn\b|\bSEC\s*network|\bACC\s*network|big\s*ten|world\s*cup|football|soccer|basketball|baseball|hockey|\bsportsnet|\bTSN\b|\bbally",
    re.I,
)
_COMEDY = re.compile(
    r"comedy|laugh|funny|sitcom|stand-?up|comic|humou?r|\bgags?\b|seinfeld|big\s*bang|frasier|cheers|the\s*office|parks\s*(?:and|&)\s*rec|brooklyn\s*nine|\bmash\b|modern\s*family|two\s*and\s*a\s*half|everybody\s*loves|home\s*improvement|fresh\s*prince|king\s*of\s*queens|that\s*70|mr\.?\s*bean|monty\s*python|only\s*fools|failarmy|fail\s*army|people\s*are\s*awesome|dry\s*bar|jackass|\bsnl\b|saturday\s*night\s*live|tonight\s*show|daily\s*show|conan|colbert|kimmel",
    re.I,
)

_ENT_GROUPS = {
    "美国", "英国", "加拿大", "澳新", "国际综合", "综合其他", "影视剧场", "少儿动画",
    "体育赛事", "海外赛事", "网络轮播",
}
_ENT_ORDER = [
    ("😂 英文喜剧", _COMEDY),
    ("🎌 英文动漫卡通", _ANIME),
    ("⚽ 英文体育", _SPORTS),
    ("🎬 英文影视", _MOVIE),
]
GROUP_ORDER = [
    "🔥 凤凰卫视", "🇹🇼 台湾新闻", "🇺🇸 美国新闻", "🇬🇧 英国新闻", "🌍 其他国家新闻(英文)",
    "🎬 英文影视", "🎌 英文动漫卡通", "⚽ 英文体育", "😂 英文喜剧",
]
_ADULT = re.compile(r"xxx|adult|erotic|playboy|porn|\bsex|18\+|nsfw|thirst|hustler", re.I)


def _attr(line: str, key: str) -> str:
    m = re.search(rf'{key}="([^"]*)"', line)
    return m.group(1) if m else ""


def _clean(name: str) -> str:
    return _SUFFIX_RE.sub("", name).strip()


def classify(group: str, name: str) -> str | None:
    base = _clean(name)
    probe = _PREFIX_RE.sub("", base)
    if _ADULT.search(base):
        return None
    if _PHOENIX_RE.search(base) or _PHOENIX_RE.search(probe):
        return "🔥 凤凰卫视"
    has_cn = bool(re.search(r"[\u4e00-\u9fff]", base))
    if _TW_NEWS_RE.search(probe) and not re.search(r"^CCTV", probe, re.I):
        if has_cn or "台湾" in group or "港澳台" in group:
            return "🇹🇼 台湾新闻"
    if has_cn or _CJK_RE.search(base):
        return None
    if _LOCAL_NEWS.search(probe):
        return None
    for label, rx in (
        ("🇬🇧 英国新闻", _NEWS_UK),
        ("🌍 其他国家新闻(英文)", _NEWS_OTHER),
        ("🇺🇸 美国新闻", _NEWS_US),
    ):
        if rx.search(probe):
            return label
    if _BAD_LANG.search(probe):
        return None
    grp = re.sub(r"\s*\(\d+\)\s*$", "", group)
    if any(k in grp for k in _ENT_GROUPS):
        for label, rx in _ENT_ORDER:
            if rx.search(probe):
                return label
    return None


def _key(name: str) -> str:
    base = _PREFIX_RE.sub("", _clean(name)).lower()
    base = re.sub(r"\((?:\d{3,4}p?|geo-blocked|not 24/7)[^)]*\)|\[[^\]]*\]|\bhd\b|\bfhd\b|\buhd\b|ⓖ", "", base)
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", base)


def build_curated(src: Path, dst: Path) -> dict[str, int]:
    lines = src.read_text(encoding="utf-8").splitlines()
    header = lines[0] if lines and lines[0].startswith("#EXTM3U") else "#EXTM3U"
    buckets: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    seen: dict[tuple[str, str], int] = defaultdict(int)
    for i, line in enumerate(lines):
        if not line.startswith("#EXTINF") or i + 1 >= len(lines):
            continue
        if _attr(line, "tvg-name") == "合计统计":
            continue
        name = line.rsplit(",", 1)[1]
        label = classify(_attr(line, "group-title"), name)
        if not label:
            continue
        k = (label, _key(name))
        if seen[k] >= MAX_PER_NAME:
            continue
        seen[k] += 1
        buckets[label].append((line, name, lines[i + 1]))

    total = sum(len(v) for v in buckets.values())
    out = [header, f'#EXTINF:-1 tvg-name="合计统计" group-title="📊 精选合计 {total} 条",共 {len(buckets)} 组']
    out.append(next(iter(buckets.values()))[0][2] if buckets else "")
    stats: dict[str, int] = {}
    for label in GROUP_ORDER:
        items = buckets.get(label, [])
        stats[label] = len(items)
        items.sort(key=lambda t: _key(t[1]))
        for extinf, _name, url in items:
            extinf = re.sub(r'group-title="[^"]*"', f'group-title="{label} ({len(items)})"', extinf)
            out += [extinf, url]
    dst.write_text("\n".join(out) + "\n", encoding="utf-8")
    return stats


if __name__ == "__main__":
    import sys

    base = Path(__file__).resolve().parent.parent / "output"
    s = build_curated(Path(sys.argv[1]) if len(sys.argv) > 1 else base / "live.m3u", base / "精选.m3u")
    for k, v in s.items():
        print(f"{k}: {v}")
