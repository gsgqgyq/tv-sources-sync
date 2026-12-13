# tv-sources-sync

自动聚合、去重、实测活性的影视点播源与直播源同步仓库，原生输出两套完美兼容格式：

- **EdNovas / e-show**：`{"sites": [{"key", "name", "api", ...}]}`（可直接填 `REMOTE_DB_URL` 或用作 `db.json` / `SHORTS_SITES_FILE`）
- **OUONNKI TV**：标准裸数组 `[{"id", "name", "url", "isEnabled": true}]`（可直接填进「设置 → 视频源 → **添加订阅**」实现定时自动刷新）

## 上游数据源

1. [smallmain/moontv-aggr-config](https://github.com/smallmain/moontv-aggr-config)（每日自动测活主力底库，SFW + 18+ 分包）
2. [rss1126/libretv-sources](https://github.com/rss1126/libretv-sources)（补充短剧源 + 高质量国内/海外 M3U 直播源）
3. [mylazily/ziyuanzhan](https://github.com/mylazily/ziyuanzhan)（每 6 小时监测的独占源 + 无广告/无水印标记，自动映射为 e-show 的 `ad_tier: "noburn"`）

## 输出文件清单（`dist/`）

将下方 `gsgqgyq/tv-sources-sync` 替换为你推送后的 GitHub 用户名与仓库名：

- GitHub Raw 前缀：`https://raw.githubusercontent.com/gsgqgyq/tv-sources-sync/main/dist/`
- jsDelivr CDN 前缀（国内更稳）：`https://cdn.jsdelivr.net/gh/gsgqgyq/tv-sources-sync@main/dist/`

### 1. 给 OUONNKI TV（填入「添加订阅」，支持自动刷新）

| 文件 | 说明 | 推荐场景 |
| :--- | :--- | :--- |
| `dist/ouonnki-lite.json` | 精选高速版（Top 35，无广告/高活跃优先，纯净无 18+） | **日常主力**，搜索响应最快 |
| `dist/ouonnki-full.json` | 全量测活版（纯净影视 + 短剧，无 18+） | 找冷门片/老剧 |
| `dist/ouonnki-shorts.json` | 独立短剧源分包 | 单独开关短剧 |
| `dist/ouonnki-adult.json` | 独立 18+ 分包 | 单独开关，不污染普通搜索 |
| `dist/ouonnki-full-plus18.json` | 全量合集（含 18+） | 一条订阅全包 |

### 2. 给 e-show（填入 `REMOTE_DB_URL` 或本地 `db.json`）

| 文件 | 说明 |
| :--- | :--- |
| `dist/eshow-lite.json` | 精选高速版（Top 35，纯净无 18+，带 `ad_tier: "noburn"` 标记） |
| `dist/eshow-full.json` | 全量测活版（纯净无 18+） |
| `dist/eshow-shorts.json` | 短剧专用配置（可直接用作 `SHORTS_SITES_FILE`） |
| `dist/eshow-adult.json` | 独立 18+ 分包 |
| `dist/eshow-full-plus18.json` | 全量含 18+ |

### 3. 直播源与报告

- `dist/live-sources.json`：实测可用的 M3U 直播源清单（含频道数与延迟，可直接复制其中的 M3U URL 填入 OUONNKI TV 直播导入或 e-show 的 `LIVE_M3U_URL`）
- `dist/report.json`：最近一次测活统计与剔除明细

## 启用每日自动更新（GitHub Actions）

1. 在 GitHub 新建一个仓库（Public 仓库可直接使用 Raw / jsDelivr 链接无需 Token；若建 Private 仓库，e-show / OUONNKI TV 需带 Token 访问）。
2. 在本目录推送代码：
   ```bash
   git remote add origin https://github.com/gsgqgyq/tv-sources-sync.git
   git push -u origin main
   ```
3. 打开 GitHub 仓库 → **Actions** 标签页，确认 `Sync TV Sources` 已启用。
   - 默认每天北京时间 **04:30** 自动拉取上游、并发测活并提交更新后的 `dist/*.json`。
   - 也可随时点击 **Run workflow** 手动触发一次。

## 本地手动运行

```bash
python3 sync_sources.py
```
