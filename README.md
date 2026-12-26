# tv-sources-sync

纯粹的上游影视点播源与直播源**聚合、去重、分类与格式转换**同步仓库。

- **SFW 与 18+ 严格分流**：普通清单（`*-lite.json`、`*-primary.json`、`*-full.json`、`*-shorts.json`）**100% 纯净无 18+**；同时保留独立的 `*-adult.json` 与 `*-plus18.json` 分流文件供按需使用。默认两个 TV 站（`OuonnkiTV`、`e-show`）均仅订阅 SFW 的 `primary` 清单，不订阅 18+。
- **短剧择优（Curated Shorts）**：淘汰伪装成人站、低质水印站与单文件「全集」源（如 `bfzy` 全是单文件整片），`eshow-shorts.json` / `ouonnki-shorts.json` 固定优选 4 大真分集、无烧录水印（`noburn` / `1080p`）短剧主库（如意、非凡、西瓜、电影天堂）。
- **不做第三方采集站探活**：各上游仓库本身已做每日 / 每 6 小时测活；GitHub Raw 偶发 503 时自动回退 jsDelivr CDN 并退避重试。
- **保留不同域名的镜像源，主备分层清晰**：仅合并同一主机下的冗余写法（`http`/`https`、`www.`、尾斜杠、`/from/xxx`、`/at/json`、旧版 XML 路径）；同品牌多镜像家族在 `lite`/`primary` 中仅保留 1 个主站，在 `full` 中主站置前、备用域排后并标注 `(备用N)`。
- **个人精选覆写持久化（`custom_sources.json`）**：支持 `preferred_families`、`preferred_primary_hosts`、`add`、`exclude_hosts` 与 `ouonnki_exclude_hosts`，每日自动同步时自动合并保留，不会丢失。
- **不覆盖下游官方档案**：给 e-show 输出干净的 `{"key", "name", "api"}`，直接命中 e-show 内置持续更新的 `lib/site-profiles/profiles.json`。
- **100% 确定性输出**：按推荐优先级、独立上游共识数与规范主机名排序，上游未变动时不产生无意义提交。

## 上游数据源

1. [smallmain/moontv-aggr-config](https://github.com/smallmain/moontv-aggr-config)（每日测活主力底库，SFW + 18+ 分包）
2. [rss1126/libretv-sources](https://github.com/rss1126/libretv-sources)（VOD 补充 + 国内/海外 M3U 直播源）
3. [mylazily/ziyuanzhan](https://github.com/mylazily/ziyuanzhan)（每 6 小时监测的在线资源站清单）

## 图标优先级图例

- `⭐` **首选推荐**（高口碑 / 低广告 / 1080p 主站，置顶）
- **无图标**：其余主力、补充与 `(备用N)` 镜像（已按推荐顺序排列）
- `🔞` **成人独立分包**（仅出现在 `*-adult.json` / `*-plus18.json`，主站置前，镜像标注 `(备用N)`）

## 输出文件清单（`dist/`）

- GitHub Raw 前缀：`https://raw.githubusercontent.com/gsgqgyq/tv-sources-sync/main/dist/`
- jsDelivr CDN 前缀（抗 503，国内更稳）：`https://cdn.jsdelivr.net/gh/gsgqgyq/tv-sources-sync@main/dist/`

### 1. 给 OUONNKI TV（填入「添加订阅」，支持自动刷新）

| 文件 | 说明 | 推荐场景 |
| :--- | :--- | :--- |
| `dist/ouonnki-lite.json` | 精选主力版（`⭐` 首选 + 多上游共识主站，零重复镜像、零 18+） | 追求极速精简 |
| `dist/ouonnki-primary.json` | **全品牌唯一主站版**（纯 SFW，剔除死链与不支持搜索克隆站） | **当前默认订阅**，搜全且快 |
| `dist/ouonnki-full.json` | 全量合并去重版（纯 SFW，含 `(备用N)` 镜像域，主站置前） | 备用镜像兜底 |
| `dist/ouonnki-shorts.json` | 精选无水印真分集短剧主站分包（4 站） | 单独开关短剧 |
| `dist/ouonnki-adult-primary.json` | 精选 18+ 主站分包（零 `(备用N)` 重复镜像、零死站/克隆） | **OuonnkiTV 推荐 18+ 订阅** |
| `dist/ouonnki-adult.json` | 完整 18+ 分包（含 `(备用N)` 镜像域） | 需要备用镜像兜底时 |
| `dist/ouonnki-primary-plus18.json` | 主站合集（含 18+ 主站） | 按需单独订阅 |
| `dist/ouonnki-full-plus18.json` | 全量合集（含 18+ 及备用镜像） | 按需单独订阅 |

### 2. 给 e-show（填入 `REMOTE_DB_URL` 或本地 `db.json`）

注：所有 `(备用N)` 镜像均已自动写入 `"search": true`，`e-show` `TitleIndex` 会自动跳过重复建索引。

| 文件 | 说明 |
| :--- | :--- |
| `dist/eshow-lite.json` | 精选主力版（`⭐` 首选 + 多上游共识主站，纯 SFW） |
| `dist/eshow-primary.json` | **全品牌唯一主站版**（纯 SFW，含 `无双资源` 供 TitleIndex 分页索引，**当前默认订阅**） |
| `dist/eshow-full.json` | 全量合并去重版（纯 SFW，保留备用镜像域） |
| `dist/eshow-shorts.json` | 精选无水印真分集短剧主站配置（4 站，可直接用作 `SHORTS_SITES_FILE`） |
| `dist/eshow-adult-primary.json` | 精选 18+ 主站分包（默认不订阅） |
| `dist/eshow-adult.json` | 完整 18+ 分包（含备用镜像，默认不订阅） |
| `dist/eshow-primary-plus18.json` | 主站合集（含 18+ 主站，默认不订阅） |
| `dist/eshow-full-plus18.json` | 全量合集（含 18+ 及备用镜像，默认不订阅） |

### 3. 直播源与报告

- `dist/live-sources.json`：合并去重后的 M3U 直播源清单
- `dist/report.json`：最近一次合并统计、精选清单与同主机去重明细

## 自动同步（GitHub Actions）

- `.github/workflows/sync.yml` 默认每天北京时间 **04:30**（UTC `20:30`）拉取上游、合并去重并提交更新后的 `dist/*.json`。

## 本地手动运行

```bash
python3 sync_sources.py
```
