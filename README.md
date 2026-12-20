# iptv-sync

本地手动执行的 IPTV 直播源解析、清洗、两级验活与 GitHub 同步工具。

## 功能特性

- 合并并去重订阅源内多段 `#EXTM3U` 头部中的 EPG 地址
- 自动剔除 QQ 售后广告、`温馨提示.png` 占位提示条目
- 自动剔除国内 IPv6 源（`V6网络专用` 分组 + 所有 IPv6 字面量 URL）
- 两级快速探活（HTTP/M3U8 入口 + 首个子列表/分片可达性；`rtmp://` 使用 `ffprobe` 兜底）
- 大陆外分组自动执行 **直连 → 代理回退** 双检测，并在 `group-title` 追加 `-直连` 或 `-代理`
- 同分组内按响应延迟升序排列，生成全量、拆分列表与统计报告 `report.md`

## 安装依赖

```bash
pip install -r requirements.txt
```

（如使用 `socks5://` 代理，`httpx[socks]` 会安装 `socksio`。）

## 常用命令

```bash
# 快速冒烟测试（仅测前 60 条，不推送）
python3 sync.py --limit 60 --no-push

# 全量更新（直连 + 代理回退）并自动推送到 GitHub
python3 sync.py --proxy http://127.0.0.1:7890

# 仅直连更新并自动推送
python3 sync.py --no-proxy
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
