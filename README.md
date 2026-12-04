# dca-compass

个人美股走势追踪工具：大盘和行业的长期走势、回撤和估值，配合历史重大事件看市场。
（项目最初为定投设计，2026-11-30 起先只追踪走势；定投相关的代码 `portfolio.py`、`dca-portfolio` 暂时保留但不在页面上显示。）

**它只做提示，不做择时，也不自动交易。**

- 每日拉取指数 ETF（交易所交易基金）和行业 ETF 的日线行情，从各自上市第一天开始（约 1998 年起），存在本地 SQLite
- 指标：涨跌幅、10 年 / 20 年 / 上市以来年化收益、偏离 MA200（200日均线）、距 52 周高点回撤、历史最大回撤、PE（市盈率）及历史分位
- 走势大图：点开任一标的看全部历史，可缩放、拖动、切换对数坐标，并标出 130 多个历史重大事件（分 8 类，点开看详情和事后涨跌）
- 回撤提醒：距 52 周高点回撤或 PE 分位达到阈值时标出
- 静态页面：可上传到 Cloudflare Pages 私有站点，手机上看（有密码门）；另有本机 Streamlit 看板

## 不在 iCloud 同步

项目放在“文稿”文件夹里，而“文稿”开着 iCloud 同步。iCloud 同步 SQLite 数据库、git 仓库和 Python 环境时会产生
带“ 2”的冲突副本，甚至损坏文件，所以这三样都不让 iCloud 同步，备份也不放 iCloud（2026-12-04 决定）：

| 路径 | 实际位置 | 说明 |
|---|---|---|
| `data` | `data.nosync/` | 数据库、页面、备份、日志、站点密码 |
| `.git` | `.git.nosync/` | `.git` 是一行 `gitdir: .git.nosync` 的指向文件，git 原生支持 |
| `.venv` | `.venv.nosync/` | Python 环境 |

iCloud 不同步名字以 `.nosync` 结尾的文件和文件夹；`data`、`.venv` 是指向它们的链接，命令和定时任务的路径都不变。
在新电脑上克隆后，按下面的“安装”做即可；如果新位置也在 iCloud 里，照这张表重做一次。

## 安装

需要 [uv](https://docs.astral.sh/uv/)。uv 会自动下载合适的 Python（3.11+），不影响系统 Python。

```bash
# 安装 uv（任选一种）
brew install uv
pip install --user uv        # 装到 ~/Library/Python/3.x/bin，需要加到 PATH

# 安装依赖
uv sync
```

## 日常使用

```bash
uv run dca-update        # 更新行情和估值（首次约 30 秒，之后只补新交易日）
uv run dca-signals       # 终端查看回撤提醒
uv run dca-dashboard     # 启动看板，打开 http://127.0.0.1:8501
uv run dca-page --open   # 生成静态页面并在本机浏览器预览（Ctrl+C 停止）
uv run dca-publish --deploy   # 生成页面并上传到私有站点（见下文）
```

`dca-update` 的常用参数：

```bash
uv run dca-update --symbols VTI QQQ   # 只更新部分代码
uv run dca-update --full              # 全量重新拉取
```

估值分位依赖每天积累的 PE 快照，跑得越久越有意义，所以建议装上定时任务（见下文）。

## 定时任务

```bash
uv run dca-schedule install     # 装一次即可（macOS launchd）
uv run dca-schedule status      # 看上次运行情况
uv run dca-schedule run --force # 立即跑一次
uv run dca-schedule uninstall   # 卸载
```

- 每小时检查一次；美股收盘后（纽约时间工作日 17:00 起）当天还没成功跑过，就依次运行
  `dca-backup create` → `dca-update` → `dca-page` →（已设密码时）`dca-publish --deploy`
- 每次醒来还检查站点密码，用满 3 天就自动更换并发邮件（见上文）
- 按纽约时间判断，和本机时区、夏令时无关，换时区或出国不用重装
- Mac 睡眠时错过的会在醒来后补跑；运行中防止睡眠，每步最多 30 分钟
- 某一步失败（比如个别标的拉不到）：页面照样生成上传，顶部列出失败；下个小时自动重试，同一个交易日只弹一次通知
- 日志在 `data/schedule/logs/`，状态在 `data/schedule/status.json`

看板数据缓存 10 分钟；更新数据后点侧边栏的“重新加载数据”立即刷新。

### 云端运行（2026-12-04 起，你的决定）

搬家期间 Mac 关机也照常更新：每日任务改在 GitHub 的云端机器上跑（`.github/workflows/cloud-daily.yml`），
由 Cloudflare 上的小程序 `cloud-trigger`（和龙脉共用，代码在龙脉仓库 `cloud/trigger`）在纽约时间 17:30、20:30、08:30 触发；
已经成功的交易日不会重跑。全部免费：本仓库是公开的，云端机器不收费。

- **数据**放在私有仓库 `dca-data`：数据库按表导出成 CSV（每天只多几行），云端每次先下载、重建数据库，跑完再导出上传。
  仓库历史就是备份。数据库文件本身、本机备份、站点密码和邮箱地址不上传。
- **Mac 上**每小时的任务只做两件事：拉取最新数据、重建本机数据库（看板用）；站点密码到期就换并发邮件
  （Gmail 应用专用密码只在钥匙串里）。Mac 关着时密码暂时不换，站点照常能用。
- 手动：`uv run dca-sync pull` 拉取，`uv run dca-sync status` 看差多少。首次设置：`uv run dca-sync init git@github.com:LiRongji1995/dca-data.git`。
- 云端出错：本仓库 Actions 页面每次运行有一行结果，详细日志在数据仓库的 `schedule/logs/`。

## 数据保护和备份

- **写入前检查**：价格为 0 或负数、日期重复或乱序的数据直接拒绝；单日涨跌超过 40% 只提示“可疑跳变”
- **不会被半截数据覆盖**：全量重拉（`--full`，或检测到分红/拆股）会替换整段历史；新数据比现有的短、
  起点更晚或终点更早时拒绝替换，保留原数据并报失败。确认数据源确实变了，才用
  `uv run dca-update --symbols VTI --full --force`
- **每日备份**：定时任务每次更新行情之前先备份数据库（SQLite 在线备份，完整性检查和行数核对通过才算成功），
  保留最近 14 份和更早的每月一份（12 个月）。PE（市盈率）每日记录数据源补不回来，备份是唯一保障

```bash
uv run dca-backup create                      # 手动备份一次
uv run dca-backup list                        # 列出备份
uv run dca-backup restore data/backups/dca-20261201-090000.db   # 恢复（当前数据库会先另存为 pre-restore-…）
```

备份默认在 `data/backups/`，和数据库在同一块硬盘上，硬盘坏了会一起丢。想放到别处（例如 iCloud 云盘），
改 `settings.yaml` 里的 `data.backup_dir`。

## 私有站点（手机上看）

做法和龙脉一样：只把生成好的静态页面上传到 Cloudflare Pages，前面有一道密码门；页面里的本机路径会被替换掉。
（2026-12-04 起计算改在云端，行情数据在私有仓库 `dca-data`，见上文“云端运行”。）

```bash
uv run dca-publish --new-password   # 首次：建 Pages 项目、生成密码、设到 Cloudflare，并上传一次
uv run dca-publish --deploy         # 之后每次：重新生成页面并上传
uv run dca-publish --show-password  # 在终端显示当前密码
```

- 网址是 `https://<project>.pages.dev`，项目名在 `settings.yaml` 的 `publish.project`（默认 `dca-compass`）
- 需要 Node（用 `npx wrangler@3`），并且 wrangler 已登录你的 Cloudflare 账户（`npx wrangler@3 login`）
- 密码存在 `data/publish/password.txt`（权限 600，不进 Git）
- **每 3 天自动换密码并发邮件**：定时任务调用 `dca-publish --rotate`，新密码从你的 Gmail 发给你自己；
  换完后旧密码和已登录的设备都失效。立即换一次：`uv run dca-publish --rotate --force`
  - 收件地址在 `data/publish/mail.json`（`{"address": ..., "keychain_service": ...}`，不进 Git）
  - Gmail 应用专用密码只在 macOS 钥匙串里，沿用龙脉的 `longmai-gmail` 条目（账户 = 地址）
  - 换之前先试登录 Gmail，登录不上（比如在国内网络下）就不换，旧密码继续有效，下个小时再试
- 输入一次密码后 30 天内不用再输
- 页面跟随系统浅色/深色；最上方列出数据问题（缺行情、行情过期、PE 样本不足、用的是示例记录）

## 配置

所有配置都在 `config/` 下，改完下次运行即生效。

| 文件 | 内容 |
|---|---|
| `watchlist.yaml` | 追踪的标的：指数 ETF、行业 ETF（个股已去掉，需要时按注释加回） |
| `settings.yaml` | 数据源与存储路径、估值回看年数、提示阈值 |
| `events.yaml` | 走势大图上的重大事件：分类和每条事件的日期、标题、说明，可随意增删改 |

### 回撤提醒

```yaml
signals:
  drawdown_from_high: 0.15   # 距 52 周高点回撤 >= 15% 开始提醒
  drawdown_release: 0.10     # 回撤收窄到 10% 以内才结束（缓冲，避免在 15% 附近反复出现又消失）
  valuation_percentile: 0.20 # PE（市盈率）处于过去 N 年 20% 分位以下时也提醒
  below_ma200: true          # 低于 MA200（200日均线）时写进原因（不单独触发提醒）
```

- **提醒历史**：按同一规则从价格历史算出每一段提醒期（只用当天及以前的数据），走势大图上用淡橙色底标出；
  大图上方显示这只标的历史上提醒过几次、提醒开始后 1 年的中位涨跌和上涨比例，并和“任意一天开始持有 1 年”对比
- **每日日志**：每次生成页面时，每个标的按行情日期记一笔当天的提醒状态和当时的阈值（`alert_log` 表），
  同一天重复运行不重复记。PE 分位的提醒没有历史可算，只能从日志开始积累
- **事件基准**：事件详情里每个事后涨跌旁边给出“分位”，即这只标的所有同样长度的历史区间里，有百分之几比这次差；
  接近 0% 或 100% 才算异常

## 指标口径

- 最新价、200 日均线、52 周高点用**收盘价**，与行情网站一致
- 涨跌幅、历史最大回撤用**复权价**，包含分红
- 周 / 月 / 年涨跌幅按日历回推，取当天或之前最近一个交易日
- PE 分位 = 过去 N 年的 PE 快照中 ≤ 当前值的比例；快照少于 `min_samples` 时不计算
- 年化收益用复权价（含分红）按实际天数计算；历史不足 10 年 / 20 年的显示“—”
- 走势大图、区间统计和事件的事后涨跌默认“含分红”（复权价，相当于分红再投入的总回报），可切换为“只看价格”；
  事后涨跌相对事件前一个交易日收盘，按交易日计
- 现价、走势小图、距 52 周高点、偏离 MA200（200日均线）用收盘价，这些是价格位置指标，和行情网站一致

## 目录结构

```
config/                 观察列表、设置、重大事件
data/                   SQLite 数据库、生成的页面、站点密码（不进 Git）
src/dca_compass/
  providers/            数据源接口与 yfinance 实现
  storage.py            SQLite 读写
  update.py             dca-update：增量更新、重试
  metrics.py            行情与估值指标
  portfolio.py          成本、收益、XIRR
  signals.py            回撤提醒
  dashboard/            Streamlit 看板
  report.py             dca-page：静态页面和走势大图
  publish.py            dca-publish：上传到 Cloudflare Pages
  site/_middleware.js   私有站点的密码门
  schedule.py           dca-schedule：每日定时任务
  cloudsync.py          dca-sync：和私有数据仓库同步（云端运行）
  quality.py            行情写入前的质量检查和覆盖保护
  alerts.py             回撤提醒期、提醒事后表现、每日提醒日志
  backup.py             dca-backup：数据库备份与恢复
  mail.py               发新密码邮件（Gmail，发给自己）
tests/                  pytest
```

## 更换数据源

在 `src/dca_compass/providers/` 下新建一个类，实现 `PriceProvider` 的两个方法（`get_history`、`get_valuation`，见 `base.py`），在 `providers/__init__.py` 的 `get_provider` 中注册，然后修改 `settings.yaml` 的 `data.provider`。

## 开发

```bash
uv run pytest
```

## 已知限制

- ETF（交易所交易基金）的历史最早只到上市日（约 1993–2001 年），更长的历史要用指数本身（例如标普 500 指数从 1927 年起）
- 重大事件清单是人工整理的初版，可能有遗漏或日期出入，直接改 `config/events.yaml`
- yfinance 只提供当前 PE，历史分位需要靠每日快照积累；多数 ETF 没有远期 PE
- yfinance 是非官方接口，偶尔会失败或限流；失败的代码会被列出，重跑即可
