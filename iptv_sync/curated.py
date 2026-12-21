"""精选频道：央视 / 卫视 / 四川与成都地方台 / 凤凰卫视 / 台湾新闻 / 英美等国际新闻 / 英文影视·动漫·体育·喜剧。

直接基于已生成的 live.m3u（已验活、已去重）做二次筛选，输出 output/curated.m3u。
CLI 默认开启异步探活并剔除不可用链接；writer.py 同步调用时默认不重复探活。
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import re
from collections import defaultdict
from pathlib import Path
from typing import Callable

import httpx

MAX_PER_NAME = 3

_SUFFIX_RE = re.compile(r"\s*\[(?:直连|代理|需地区代理|需对应地区代理)\]\s*$")
_MODE_RE = re.compile(r"\[(直连|代理|需地区代理|需对应地区代理)\]\s*$")
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff\u0600-\u06ff\u0900-\u0dff\u0e00-\u0e7f]")
_PREFIX_RE = re.compile(r"^(?:\d+\s+|[A-Za-z]{2,3}\s*[|:：]\s*)")

_SC_CD_RE = re.compile(r"四川|成都|SCTV|CDTV|康巴|峨眉|锦官|蜀|蓉", re.I)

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
    "📺 央视频道",
    "📡 卫视频道",
    "🏙️ 地方·四川与成都",
    "🔥 凤凰卫视",
    "🇹🇼 台湾新闻",
    "🇺🇸 美国新闻",
    "🇬🇧 英国新闻",
    "🌍 其他国家新闻(英文)",
    "🎬 英文影视",
    "🎌 英文动漫卡通",
    "⚽ 英文体育",
    "😂 英文喜剧",
]
_ADULT = re.compile(r"xxx|adult|erotic|playboy|porn|\bsex|18\+|nsfw|thirst|hustler", re.I)


def _attr(line: str, key: str) -> str:
    m = re.search(rf'{key}="([^"]*)"', line)
    return m.group(1) if m else ""


def _clean(name: str) -> str:
    return _SUFFIX_RE.sub("", name).strip()


def _mode_label(name: str) -> str:
    m = _MODE_RE.search(name)
    return m.group(1) if m else "国内/未标"


def classify(group: str, name: str) -> str | None:
    base = _clean(name)
    probe = _PREFIX_RE.sub("", base)
    if _ADULT.search(base):
        return None
    if _PHOENIX_RE.search(base) or _PHOENIX_RE.search(probe):
        return "🔥 凤凰卫视"
    if "央视频道" in group:
        return "📺 央视频道"
    if "卫视频道" in group:
        return "📡 卫视频道"
    if "地方" in group and _SC_CD_RE.search(base):
        return "🏙️ 地方·四川与成都"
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
    base = re.sub(r"\s*(?:\(.*?\)|ⓖ|geo)\s*$", "", base)
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", base)


async def _probe_one(client: httpx.AsyncClient, url: str, timeout: float) -> bool:
    if not url.lower().startswith(("http://", "https://")):
        return True
    try:
        async with client.stream("GET", url, timeout=timeout) as r:
            if r.status_code >= 400:
                return False
            chunk = b""
            async for c in r.aiter_bytes():
                chunk += c
                if len(chunk) >= 2048:
                    break
            if url.lower().split("?")[0].endswith(".m3u8") or b"#EXTM3U" in chunk[:20]:
                return b"#EXT" in chunk
            return len(chunk) > 0
    except Exception:
        return False


async def _probe_urls_async(
    urls: list[str],
    *,
    proxy: str | None = None,
    concurrency: int = 40,
    timeout: float = 8.0,
    hard_timeout: float = 15.0,
) -> list[bool]:
    batch_size = 200
    limits = httpx.Limits(
        max_connections=max(20, concurrency * 2),
        max_keepalive_connections=max(10, concurrency),
    )
    req_timeout = httpx.Timeout(timeout, connect=5.0, read=timeout)
    results: list[bool] = []

    for start in range(0, len(urls), batch_size):
        batch = urls[start : start + batch_size]
        sem = asyncio.Semaphore(max(1, concurrency))

        async def guarded(client: httpx.AsyncClient, url: str) -> bool:
            async with sem:
                for attempt in range(2):
                    try:
                        ok = await asyncio.wait_for(_probe_one(client, url, timeout), hard_timeout)
                        if ok:
                            return True
                    except BaseException:
                        pass
                    if attempt == 0:
                        await asyncio.sleep(0.2)
                return False

        async with httpx.AsyncClient(
            follow_redirects=True,
            verify=False,
            proxy=proxy,
            limits=limits,
            timeout=req_timeout,
        ) as client:
            results.extend(await asyncio.gather(*(guarded(client, u) for u in batch)))
    return results


def probe_urls(
    urls: list[str],
    *,
    proxy: str | None = None,
    concurrency: int = 40,
    timeout: float = 8.0,
    hard_timeout: float = 15.0,
) -> list[bool]:
    """Synchronously probe a batch of stream URLs and return per-URL reachability."""
    if not urls:
        return []
    return asyncio.run(
        _probe_urls_async(
            urls,
            proxy=proxy,
            concurrency=concurrency,
            timeout=timeout,
            hard_timeout=hard_timeout,
        )
    )


def format_probe_report(
    entries: list[tuple[str, str, str, str]],
    results: list[bool],
) -> str:
    """Format a per-group & per-mode availability table."""
    stats: dict[tuple[str, str], list[int]] = collections.defaultdict(lambda: [0, 0])
    for (label, _extinf, name, _url), ok in zip(entries, results):
        mode = _mode_label(name)
        for key in ((label, "合计"), (label, mode)):
            stats[key][0] += int(ok)
            stats[key][1] += 1

    order_index = {g: idx for idx, g in enumerate(GROUP_ORDER)}
    rows: list[str] = []
    for k in sorted(stats, key=lambda k: (order_index.get(k[0], 999), k[1] != "合计", k[1])):
        passed, total = stats[k]
        pct = (passed * 100 // total) if total else 0
        rows.append(f"{k[0]:<22}{k[1]:<12}{passed:>4}/{total:<4} {pct:>3}%")

    bad_core = [
        f"  {label[:2]} {name}"
        for (label, _extinf, name, _url), ok in zip(entries, results)
        if not ok and label in ("🔥 凤凰卫视", "🇹🇼 台湾新闻")
    ]
    if bad_core:
        rows.append("\n凤凰/台湾不可用:")
        rows.extend(bad_core)
    return "\n".join(rows)


def build_curated(
    src: Path,
    dst: Path,
    *,
    probe: bool = False,
    proxy: str | None = None,
    concurrency: int = 40,
    timeout: float = 8.0,
    hard_timeout: float = 15.0,
    probe_fn: Callable[..., list[bool]] | None = None,
) -> dict[str, int]:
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

    if probe:
        entries: list[tuple[str, str, str, str]] = [
            (label, extinf, name, url)
            for label in GROUP_ORDER
            for extinf, name, url in buckets.get(label, [])
        ]
        runner = probe_fn or probe_urls
        flags = runner(
            [e[3] for e in entries],
            proxy=proxy,
            concurrency=concurrency,
            timeout=timeout,
            hard_timeout=hard_timeout,
        )
        print(format_probe_report(entries, flags))
        filtered: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        for (label, extinf, name, url), ok in zip(entries, flags):
            if ok:
                filtered[label].append((extinf, name, url))
        buckets = filtered

    total = sum(len(v) for v in buckets.values())
    non_empty_groups = sum(1 for g in GROUP_ORDER if buckets.get(g))
    out = [header, f'#EXTINF:-1 tvg-name="合计统计" group-title="📊 精选合计 {total} 条",共 {non_empty_groups} 组']
    first_bucket = next((buckets[g] for g in GROUP_ORDER if buckets.get(g)), None)
    out.append(first_bucket[0][2] if first_bucket else "")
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


def main(argv: list[str] | None = None) -> None:
    base = Path(__file__).resolve().parent.parent / "output"
    parser = argparse.ArgumentParser(description="生成精选 IPTV 播放列表 output/curated.m3u")
    parser.add_argument("--src", type=Path, default=base / "live.m3u", help="源 M3U 路径（默认 output/live.m3u）")
    parser.add_argument("--dst", type=Path, default=base / "curated.m3u", help="输出 M3U 路径（默认 output/curated.m3u）")
    probe_group = parser.add_mutually_exclusive_group()
    probe_group.add_argument("--probe", dest="probe", action="store_true", default=True, help="开启异步探活并剔除不可用链接（默认）")
    probe_group.add_argument("--no-probe", dest="probe", action="store_false", help="跳过探活，直接按规则筛选输出")
    parser.add_argument("--proxy", type=str, default=None, help="可选 HTTP/SOCKS5 代理 URL")
    parser.add_argument("--concurrency", type=int, default=40, help="探活并发数（默认 40）")
    args = parser.parse_args(argv)

    stats = build_curated(
        args.src,
        args.dst,
        probe=args.probe,
        proxy=args.proxy,
        concurrency=args.concurrency,
    )
    print("\n保留统计:")
    for k, v in stats.items():
        print(f"  {k}: {v}")
    print(f"已写入: {args.dst} (共 {sum(stats.values())} 条)")


if __name__ == "__main__":
    main()
