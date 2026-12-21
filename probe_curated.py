"""探测 output/精选.m3u 每条链接可用率（按分组、直连/代理标记统计）。"""
import asyncio, re, sys, collections
from pathlib import Path
import httpx

PROXY = sys.argv[1] if len(sys.argv) > 1 else None
path = Path(__file__).parent / "output" / "精选.m3u"
items = []
L = path.read_text(encoding="utf8").splitlines()
for i, l in enumerate(L):
    if l.startswith("#EXTINF") and "合计统计" not in l:
        g = re.search(r'group-title="([^"]*)"', l).group(1)
        g = re.sub(r"\s*\(\d+\)$", "", g)
        n = l.rsplit(",", 1)[1]
        m = re.search(r"\[(直连|代理|需地区代理)\]\s*$", n)
        items.append((g, n, m.group(1) if m else "国内/未标", L[i + 1]))

sem = asyncio.Semaphore(80)

async def probe(client, url):
    if True:
        try:
            async with client.stream("GET", url, timeout=8) as r:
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

async def guarded(c, url):
    async with sem:
      try:
        return await asyncio.wait_for(probe(c, url), 15)
      except BaseException:
        return False

async def main():
    async with httpx.AsyncClient(follow_redirects=True, verify=False, proxy=PROXY) as c:
        res = await asyncio.gather(*(guarded(c, it[3]) for it in items))
    st = collections.defaultdict(lambda: [0, 0])
    for (g, n, mode, u), ok in zip(items, res):
        for k in ((g, mode), (g, "合计")):
            st[k][0] += ok; st[k][1] += 1
    for k in sorted(st, key=lambda k: (k[0], k[1] != "合计", k[1])):
        a, b = st[k]
        print(f"{k[0]:<22}{k[1]:<10}{a:>4}/{b:<4} {a*100//b}%")
    bad = [(g, n) for (g, n, m, u), ok in zip(items, res) if not ok and g.startswith(("🔥", "🇹🇼"))]
    print("\n凤凰/台湾不可用:", *[f"{g[:2]}{n}" for g, n in bad], sep="\n  ")
asyncio.run(main())
