# iptv-sync

本地手动执行的 IPTV 直播源解析、清洗、两级验活与 GitHub 同步工具。

## 功能特性

- 合并并去重订阅源内多段 `#EXTM3U` 头部中的 EPG 地址
- 自动剔除 QQ 售后广告、`温馨提示.png` 占位提示条目
- 自动剔除国内 IPv6 源（`V6网络专用` 分组 + 所有 IPv6 字面量 URL）
- 两级快速探活（HTTP/M3U8 入口 + 首个子列表/分片可达性；`rtmp://` 使用 `ffprobe` 兜底）
- 大陆外分组自动执行 **直连 → 代理回退 → 地区锁/赛事保留** 三级策略，分别标注 `-直连`、`-代理` 或 `-需对应地区代理`（仅剔除 404/410/死链）
- 支持 **双环境增量缓存（`cache/direct.json` + `cache/proxy.json`）**：自动识别系统级全局 VPN（如 `surfshark_tun`），无论开或关 Surfshark 跑都会自动合并保留直连与代理两边的有效频道，并支持 `--skip-cached` 极速补测
- 同分组内按响应延迟升序排列并限制同名频道最多保留最快 5 条线路，生成全量、拆分列表与统计报告 `report.md`

## 安装依赖

```bash
pip install -r requirements.txt
```

（如使用 `socks5://` 代理，`httpx[socks]` 会安装 `socksio`。）

## 常用命令

```bash
# 快速冒烟测试（仅测社区源前 100 条，不推送）
python3 sync.py --community-only --limit 100 --no-push

# 全量更新（自动识别当前是直连还是 Surfshark VPN，并与另一环境的缓存自动合并后推送）
python3 sync.py --no-proxy

# 关掉/切换 Surfshark 后的极速增量补测（跳过已缓存有效源，仅测之前未通的频道）
python3 sync.py --no-proxy --skip-cached

# 全量更新并开启 GitHub Search API 自动发现新仓库
python3 sync.py --no-proxy --discover

# 仅跑主订阅（跳过社区源）
python3 sync.py --no-proxy --no-community

# 使用本地 HTTP/SOCKS5 代理做大陆外双检
python3 sync.py --proxy http://127.0.0.1:7890
```

也可以在 [config.yaml](config.yaml) 中直接配置 `proxy`，或通过环境变量 `IPTV_PROXY` 传入。

## 首次绑定 GitHub 公开仓库

```bash
gh auth login
git init -b main
gh repo create iptv-live-sources --public --source=. --remote=origin --push
```

推送后即可直接使用以下 Raw 链接订阅（将 `<USER>` 替换为你的 GitHub 用户名）：

- 全量：`https://raw.githubusercontent.com/<USER>/iptv-live-sources/main/output/live.m3u`
- 国内及常规：`https://raw.githubusercontent.com/<USER>/iptv-live-sources/main/output/domestic.m3u`
- 大陆外直连：`https://raw.githubusercontent.com/<USER>/iptv-live-sources/main/output/overseas_direct.m3u`
- 大陆外代理：`https://raw.githubusercontent.com/<USER>/iptv-live-sources/main/output/overseas_proxy.m3u`
- 大陆外地区锁/赛事保留：`https://raw.githubusercontent.com/<USER>/iptv-live-sources/main/output/overseas_geo.m3u`
- GitHub/网络精选独立对比：`https://raw.githubusercontent.com/<USER>/iptv-live-sources/main/output/community.m3u`
- 精选（凤凰卫视 / 台湾新闻 / 英美等国际新闻 / 英文影视·动漫·体育·喜剧）：`https://raw.githubusercontent.com/<USER>/iptv-live-sources/main/output/精选.m3u`（每次同步自动生成，也可单独运行 `python3 -m iptv_sync.curated`）

## 国内加速访问（精选.m3u）

raw.githubusercontent.com 在国内常打不开，可改用镜像（任选其一）：

- jsDelivr：`https://cdn.jsdelivr.net/gh/levi4py/iptv-live-sources@main/output/%E7%B2%BE%E9%80%89.m3u`
- jsDelivr 备用：`https://fastly.jsdelivr.net/gh/levi4py/iptv-live-sources@main/output/%E7%B2%BE%E9%80%89.m3u`
- ghproxy：`https://ghfast.top/https://raw.githubusercontent.com/levi4py/iptv-live-sources/main/output/%E7%B2%BE%E9%80%89.m3u`

说明：`%E7%B2%BE%E9%80%89` 即「精选」的 URL 编码；jsDelivr 有缓存，更新可能延迟；列表中带 `[代理]` 的频道播放时仍需代理。
