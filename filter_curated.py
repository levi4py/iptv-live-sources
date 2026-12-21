"""探测 精选.m3u：国内/[直连] 链接只保留可播的；[代理]/[需地区代理] 链接无条件保留。"""
import asyncio, re
from pathlib import Path
import httpx

path = Path(__file__).parent / "output" / "精选.m3u"
L = path.read_text(encoding="utf8").splitlines()
header = L[0]
items = []  # (extinf, url, need_probe)
for i, l in enumerate(L):
    if l.startswith("#EXTINF") and "合计统计" not in l:
        n = l.rsplit(",", 1)[1]
        proxied = bool(re.search(r"\[(代理|需地区代理|需对应地区代理)\]\s*$", n))
        items.append((l, L[i + 1], not proxied))

sem = asyncio.Semaphore(80)

async def probe(c, url):
    async with sem:
        try:
            async with c.stream("GET", url, timeout=8) as r:
                if r.status_code >= 400:
                    return False
                chunk = b""
                async for b in r.aiter_bytes():
                    chunk += b
                    if len(chunk) >= 2048:
                        break
                if b"#EXTM3U" in chunk[:20] or url.lower().split("?")[0].endswith(".m3u8"):
                    return b"#EXT" in chunk
                return len(chunk) > 0
        except Exception:
            return False

async def main():
    async with httpx.AsyncClient(follow_redirects=True, verify=False) as c:
        res = await asyncio.gather(*(probe(c, u) if p else asyncio.sleep(0, True) for _, u, p in items))
    keep = [(e, u) for (e, u, p), ok in zip(items, res) if ok]
    # 重算分组计数
    import collections
    cnt = collections.Counter(re.search(r'group-title="([^"]*?)\s*\(\d+\)"', e).group(1) for e, _ in keep)
    out = [header, f'#EXTINF:-1 tvg-name="合计统计" group-title="📊 精选合计 {len(keep)} 条",共 {len(cnt)} 组', keep[0][1]]
    for e, u in keep:
        g = re.search(r'group-title="([^"]*?)\s*\(\d+\)"', e).group(1)
        out += [re.sub(r'group-title="[^"]*"', f'group-title="{g} ({cnt[g]})"', e), u]
    path.write_text("\n".join(out) + "\n", encoding="utf8")
    print(f"原 {len(items)} 条 -> 保留 {len(keep)} 条（丢弃 {len(items)-len(keep)} 条不可用的直连/国内链接）")
    for g, n in cnt.items():
        print(g, n)
asyncio.run(main())
