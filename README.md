# tv-sources-sync

纯粹的上游影视点播源与直播源**聚合、去重、分类与格式转换**同步仓库。

- **不做第三方采集站探活**：各上游仓库本身已做每日 / 每 6 小时测活，本仓库避免在 GitHub Actions 海外机房误杀国内直连源或触发 429 限流。
- **保留不同域名的镜像源，主备分层清晰**：仅合并同一主机下的冗余写法（`http`/`https`、`www.`、尾斜杠、`/from/xxx`、`/at/json`、旧版 XML 路径）；同品牌多镜像家族（如 `wujin`/`ffzy`/`360zy`/`hongniu` 等）在 `lite` 中仅保留 1 个主站，在 `full` 中主站置前、备用域排后并标注 `(备用N)`。
- **个人精选覆写持久化（`custom_sources.json`）**：可在仓库根目录维护 `custom_sources.json`（`add` / `exclude_hosts`），支持按 `targets`（`eshow` / `ouonnki`）和 `include_in_lite` 精细分发，每日自动同步时自动合并保留，不会丢失。
- **不覆盖下游官方档案**：给 e-show 输出干净的 `{"key", "name", "api"}`，直接命中 e-show 内置持续更新的 `lib/site-profiles/profiles.json`。
- **100% 确定性输出**：按独立上游共识数与规范主机名排序，上游未变动时不产生无意义提交。

原生输出两套兼容格式：

- **EdNovas / e-show**：`{"sites": [{"key", "name", "api"}]}`（可直接填 `REMOTE_DB_URL` 或用作 `db.json` / `SHORTS_SITES_FILE`）
- **OUONNKI TV**：标准裸数组 `[{"id", "name", "url", "isEnabled": true}]`（可直接填进「设置 → 视频源 → **添加订阅**」实现定时自动刷新）

## 上游数据源

1. [smallmain/moontv-aggr-config](https://github.com/smallmain/moontv-aggr-config)（每日测活主力底库，SFW + 18+ 分包）
2. [rss1126/libretv-sources](https://github.com/rss1126/libretv-sources)（VOD 补充 + 国内/海外 M3U 直播源）
3. [mylazily/ziyuanzhan](https://github.com/mylazily/ziyuanzhan)（每 6 小时监测的在线资源站清单）

## 图标优先级图例

所有源按推荐优先级排序并统一标注简洁图标，一眼区分主力与备用：

- `🟢` **首选推荐**（低广告/高口碑主站：`preferred_families` 与 `include_in_lite` 精选）
- `🔵` **主力稳定**（被 ≥2 个独立上游共同收录的主站）
- `⚪` **补充 / 备用**（单上游补充站、短剧、`无双资源` 及标注 `(备用N)` 的镜像域名）
- `🔞` **成人独立分包**（主站置前，镜像域名同样标注 `(备用N)`）

## 输出文件清单（`dist/`）

- GitHub Raw 前缀：`https://raw.githubusercontent.com/gsgqgyq/tv-sources-sync/main/dist/`
- jsDelivr CDN 前缀（国内更稳）：`https://cdn.jsdelivr.net/gh/gsgqgyq/tv-sources-sync@main/dist/`

### 1. 给 OUONNKI TV（填入「添加订阅」，支持自动刷新）

| 文件 | 说明 | 推荐场景 |
| :--- | :--- | :--- |
| `dist/ouonnki-lite.json` | 精选主力版（`🟢` + `🔵` 主站，零重复品牌镜像） | 追求极速精简 |
| `dist/ouonnki-primary.json` | **全品牌唯一主站版**（保留全部独立品牌，去掉纯重复备用域） | **日常主力推荐**，搜全且快、无重复 |
| `dist/ouonnki-primary-plus18.json` | 全品牌唯一主站版（含 18+ 主站） | 一条订阅、零重复镜像 |
| `dist/ouonnki-full.json` | 全量合并去重版（含 `(备用N)` 镜像域，主站置前） | 找冷门片/备用镜像兜底 |
| `dist/ouonnki-shorts.json` | 独立短剧源分包 | 单独开关短剧 |
| `dist/ouonnki-adult.json` | 独立 18+ 分包（含 eTLD+1 归族与 `(备用N)` 标注） | 单独开关，不污染普通搜索 |
| `dist/ouonnki-full-plus18.json` | 全量合集（含 18+，已跨组去重） | 一条订阅全包 |

### 2. 给 e-show（填入 `REMOTE_DB_URL` 或本地 `db.json`）

注：所有 `(备用N)` 镜像均已自动写入 `"search": true`，`e-show` `TitleIndex` 会自动跳过重复建索引。

| 文件 | 说明 |
| :--- | :--- |
| `dist/eshow-lite.json` | 精选主力版（`🟢` + `🔵` 主站，纯净无 18+） |
| `dist/eshow-primary.json` | 全品牌唯一主站版（纯净无 18+，零重复镜像） |
| `dist/eshow-primary-plus18.json` | 全品牌唯一主站版（含 18+ 主站） |
| `dist/eshow-full.json` | 全量合并去重版（纯净无 18+，保留备用镜像域） |
| `dist/eshow-shorts.json` | 短剧专用配置（可直接用作 `SHORTS_SITES_FILE`） |
| `dist/eshow-adult.json` | 独立 18+ 分包 |
| `dist/eshow-full-plus18.json` | 全量含 18+ |

### 3. 直播源与报告

- `dist/live-sources.json`：合并去重后的 M3U 直播源清单（可直接复制其中的 URL 填入 OUONNKI TV 直播导入或 e-show 的 `LIVE_M3U_URL`）
- `dist/report.json`：最近一次合并统计、多上游共识清单与同主机去重明细

## 自动同步（GitHub Actions）

- `.github/workflows/sync.yml` 默认每天北京时间 **04:30**（UTC `20:30`）拉取上游、合并去重并提交更新后的 `dist/*.json`。
- 也可随时在 GitHub 仓库 → **Actions** → `Sync TV Sources` 手动触发。

## 本地手动运行

```bash
python3 sync_sources.py
```
