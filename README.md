# Codex Lens

Windows 上的本地 Codex 用量面板 · v1.9.0

按任务、项目、模型或会话追踪 Token 消耗，从趋势图查看单次调用，还可以导出 CSV。程序只读取本机可用的 Codex 记录，不需要 API Key。

[下载 Windows x64 稳定版](https://jqzhang.top/codex-lens/downloads/latest/CodexLens.exe) · [网站与预算试算](https://jqzhang.top/codex-lens/) · [校验文件](https://jqzhang.top/codex-lens/downloads/v1.9/SHA256SUMS.txt) · [反馈问题](https://github.com/JiaqiZhang-NJU/Codex-Lens/issues)

双击 **CodexLens.exe**，面板会在默认浏览器中打开。首次运行会建立本地索引，无需安装 Python、Node.js 或浏览器插件。若要从源码运行，请看文末的构建步骤。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/preview-dark.png">
  <img src="docs/preview.png" alt="Codex Lens 用量概览，展示每日 Token 趋势、模型分布与项目排名">
</picture>

*预览使用模拟数据。额度预测和 API 等值费用仅供参考。*

这是独立开发的工具，与 OpenAI 官方用量页面分开运行。提交问题时，请勿上传原始会话日志、索引数据库或含个人信息的截图。

[更新记录](CHANGELOG.md) · [开发路线](ROADMAP.md) · [GitHub 发布页](https://github.com/JiaqiZhang-NJU/Codex-Lens/releases)

## v1.9 的变化

在「使用报告」查看日、周、月、年用量，点击热力图看每天的活跃时段，导出匿名 HTML 或 PDF。在「任务分析」复核归属、比较模型成本并设置任务预算。「费用分析」集中显示未计价调用和项目预算。

[使用说明](docs/insights.md) · [模拟年度报告 PDF](docs/examples/annual.pdf) · [浏览器预览](https://jqzhang.top/codex-lens/assets/v1.9/annual.html)

## v1.8 的变化

「额度管理」新增联合预算、真实预测记录、模型比较和区间覆盖率。本机记录与历史回测单独展示。数据不足时只报告样本和限制。[算法、回测与使用说明](docs/adaptive.md)

## v1.7 的变化

在「数据与设置 → 管理账本」检查异常、按来源重读、核对维护前后差异或演练恢复。可选择加密导出备份，在统一隐私模式下预览调用 CSV。[恢复与隐私指南](docs/recovery.md)

## v1.6.2 的变化

重建、清理和修复前自动备份。归档损坏时保留已读记录并提示异常。开启匿名导出后，已经打开的账单也会遵守新设置。

## v1.6 的变化

**v1.6.1** 修正了任务时间线中单次调用的费用显示。升级后可直接查看已有记录，无需重新导入。

在 **任务分析** 按最近使用、Token 或费用找任务。点开一张账单，查看每次调用的时间、输入与输出、子智能体占比、缓存变化和费用。为相近任务设置同一标签，积累至少 3 条历史记录后可查看下次预算建议。

![使用模拟数据生成的任务账单](docs/16.png)

[如何核对任务、合并轮次和导出报告](docs/tasks.md) · [升级与备份](docs/architecture.md)

缺少轮次标识的调用单列。账号额度变化可能包含其他任务和设备的用量，只作同期参考。

## v1.5 的变化

在 **额度管理** 查看个人活跃时段、三档使用情景与历史回测。拖动滑块，试算每小时或每天的消耗和希望保留的余额。模拟器不会修改提醒或实际限额。

![个人使用节奏与回测，模拟数据](docs/15.png)

[预测原理与两组独立生成的回测数据](docs/prediction.md) · 预测会受漏采、临时任务和多设备使用影响，界面会显示有实测值的样本数。

## v1.4 的变化

**数据与设置 → 管理账本** 可以检查数据完整性，查看和移除已保留的历史，创建、导入或合并备份。单份日志移除后默认保留已有统计，可自行调整保留期。定期备份默认关闭。另有价格日历、项目与账号别名及匿名导出选项。

[历史保留、迁移、自动备份与隐私指南](docs/ledger.md)

## v1.3.1 的变化

打开明细后可以连续翻页并导出同一批记录。新数据到达时点击 **刷新明细** 查看新结果。最多保留 8 个明细快照，每个有效 5 分钟。快照过期、重建或恢复后请刷新。额度按各窗口最近一次实际观测计时。已索引的日志目录离线时保留统计并显示提示，单份文件移除后的行为由 v1.4 的保留策略控制。

## v1.3 的变化

- 历史记录改用 SQLite 逐条索引和按小时汇总。概览按需查询，追加一条记录时只更新受影响的统计。明细每页 30 条，导出包含完整的匹配结果。
- 日期区间、筛选、分组和各列表排序保存在本机。超过两年的趋势按月展示，逐日数据仍可从用量报表查看。
- Windows 托盘可查看最近账号的额度，单击打开面板，右键可以直达额度管理、同步或退出。**后台持续监控和登录启动默认关闭**。在数据与设置中按需开启。
- 使用 **数据与设置 → 立即备份** 保存数据库、价格及视图偏好。可从本机备份恢复，操作前自动保留现状。备份含本地元数据，请勿上传。
- 更新检查只在点击时读取[网站版本文件](https://jqzhang.top/codex-lens/version.json)。不自动安装，不上传日志、账号、用量或索引。网络请求会像访问网站一样向服务器提供网络地址。

[性能测试与复现](docs/performance.md) · [索引设计、迁移、恢复与回退](docs/architecture.md) · [各版本下载](https://jqzhang.top/codex-lens/changelog/)

## 数据质量与账号

进入 **数据质量** 核对日志完整性、计费来源和未计价模型。账号标识只保留摘要，界面使用简短代号。没有账号信息的记录归入「未知账号」，同类匿名记录无法进一步拆分。提供方、项目、档位和账号按调用发生时的元数据记录，依赖客户端实际上报的字段。

有明确 API 认证标识时归为 API。OpenAI 调用带 ChatGPT 登录标识或对应套餐信息时归为订阅。没有证据时保留「未知来源」，不依据模型名推断支付方式。套餐识别不代表该次一定扣减额度。在筛选面板可分开核对。额度页仅跟随账号筛选，未指定时展示最近活跃账号。

## 从用量峰值追到具体调用

1. 在 **用量概览** 查看今天、本周、本月的 Token 和上期同期变化。三张卡片跟随项目、模型等维度筛选，点击卡片会将下方图表切换到对应时段。
2. 点击日期，切换近 7 天、14 天、30 天、90 天、全部历史或自定义区间。默认近 14 天，计入今天。按本机时区划分，周一为每周起点。图表支持时、天、月，超过 32 天时若要看小时数据请先缩短区间。
3. 点击图例可以隐藏某个类别。例如缓存命中量很大时，隐藏它就能看清未命中输入和输出。趋势指标还可切换为调用次数、输出构成、缓存命中率和 API 等值。
4. 点击柱形，或在 **用量报表** 点击时段。再点明细里的时间，查看单次调用的模型、推理强度、服务档位、缓存读写、推理 Token、会话 ID 和轮次 ID。
5. 在 **项目分析** 或 **模型分析** 点击一行，可按该项目、模型、推理强度、服务档位或提供方查看会话。项目按会话工作目录归类。**会话明细** 可合并父子会话，或单列主会话、子智能体与自动审批。视图中的筛选条件会跨分析页保留。
6. 右上角 **导出明细** 生成当前范围内逐条调用的 UTF-8 CSV。**用量报表 → 导出汇总** 生成分时段 CSV，供 Excel 或其他分析软件使用。金额为空代表未定价。

## 额度管理与消耗归因

- 打开 **额度管理**，选择账号和 5 小时、每周等实际返回的窗口，查看建议预算、今日已用、耗尽区间、重置倒计时与历史周期。缺少完整观测时会标注下限或暂停预测。
- 通过 **预算与提醒** 设置当前账号各窗口的每日上限。默认按剩余额度和剩余天数动态分配。提醒只做提示，不会中断 Codex。面板提醒默认开启，Windows 通知需自行开启，可设置静默时段。
- **费用分析 → 消耗归因** 可定位高消耗项目、会话和低缓存命中记录，比较不同推理强度与子智能体占比。点击名称可核对原始调用。
- 预测误差受采样覆盖率与任务变化影响，周耗尽时间有时与简单均速法接近。详见[算法、使用示例与回测结果](docs/prediction.md)。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/quota-dark.png">
  <img src="docs/quota.png" alt="使用模拟数据展示每日额度预算、近期消耗速度与预测区间">
</picture>

## 数字怎么读

- 总 Token = 输入 + 输出。输入包含缓存命中和缓存写入，未命中输入 = 输入 − 缓存命中。推理 Token 已包含在输出内。每次模型调用都可能重复处理历史上下文，大量输入可来自缓存。
- 命中率 = 缓存命中输入总数 ÷ 输入总数。各时段按输入量加权。K、M、B 分别代表千、百万和十亿，表格与导出保留原数。
- 一次用户提问可能触发多次调用。调用次数依据去重后的 token_count 事件统计。优先取 last_token_usage，仅在缺失时使用可计算的累计差值。相同累计快照只计算一次，累计值重置后继续统计。可匹配到祖先的继承记录会排除。缺失父日志、格式变化、服务端未返回用量都可能导致差异。
- 环比以当前自然周期的起点到此刻，对比上个自然周期到相应时刻。上月较短时取对应月末。上期没有数据时不展示增长率。
- **额度管理** 使用最近本机记录的 Codex 账号快照，独立于日期、项目和模型筛选，支持切换账号。窗口随账号返回的实际信息显示。窗口到期后不沿用旧百分比。每个窗口以同一重置周期内的有效样本变化估计均速，再结合近期和历史同期估算，至少有 3 个样本、2 个百分点的用量变化，长窗口跨度至少 30 分钟，短窗口至少 10 分钟。超过 6 小时未更新会暂停外推。
- 理论剩余 Token 按同时段同一账号的本机 GPT 主会话及子智能体 Token 与额度变化的比例推算。缓存比例、用量档位、其他设备和不同模型都会改变结果。自动审批及其他提供方不参与此项估算。余额和重置时间以 [官方用量页](https://chatgpt.com/codex/settings/usage) 为准。

## API 等值与订阅价值

在 **费用分析 → 设置单价与月费** 中填写实际订阅月费（美元），面板会将当前选择的项目、模型等维度在本自然月的 API 等值与月费比较。默认留空，避免替你假设订阅价格。本月订阅等值只计算可识别的 OpenAI 订阅调用，不含 API、自动审批、第三方和来源不明确的记录。所选区间 API 等值仍包含所有已计价记录。

- 单价单位为每百万 Token 美元。普通输入、缓存读取、缓存写入和输出各计一次。普通输入会扣除缓存读取和写入。默认按标准档模拟，缓存写入按 30 分钟计价。可切换 12 小时，或为标有 priority、fast 的 GPT 调用启用 2 倍快速档模拟。
- GPT 的内置参考价按单次输入判断长上下文，超过 272,000 时整次输入和缓存按 2 倍、输出按 1.5 倍。DeepSeek 内置的是低谷单价，周一至周五 UTC 01–04 和 06–10 按 2 倍近似，未单独处理中国法定节假日。
- 优先使用调用日期已生效的模型单价，未分段的记录按基础价回算。没有自动联网调价。未知模型及 codex-auto-review 等路由别名默认保留用量、排除金额，补全单价后可参与模拟。数字带 * 表示只覆盖部分调用。工具、图像等独立收费未额外计入。结果仅供对比，不能用于核对实际账单或反推固定订阅配额。
- 单价快照取自 2026-12-31 查阅的 [OpenAI 定价](https://developers.openai.com/api/docs/pricing/)、[OpenAI 模型页](https://developers.openai.com/api/docs/models)、[DeepSeek 定价](https://api-docs.deepseek.com/quick_start/pricing/)。历史型号包括 [6.2 Astra](https://developers.openai.com/api/docs/models/gpt-6.2-astra)、[6.1 Sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol)、[6 Astra](https://developers.openai.com/api/docs/models/gpt-6-astra)、[6 Sol](https://developers.openai.com/api/docs/models/gpt-6-sol)、[5.6 Sol](https://developers.openai.com/api/docs/models/gpt-5.6-sol)、[5.6 Terra](https://developers.openai.com/api/docs/models/gpt-5.6-terra)、[5.6 Luna](https://developers.openai.com/api/docs/models/gpt-5.6-luna)。

## 本机数据与退出

- 默认只读 `%USERPROFILE%/.codex`，如果已设置 `CODEX_HOME` 则使用该路径。支持 `sessions/`、`archived_sessions/` 内的 `.jsonl` 和 `.jsonl.zst`，从 `session_index.jsonl` 读取可用的会话名称。不读取 API Key 或登录凭据。
- 索引和设置在 `%LOCALAPPDATA%/CodexLens/`。索引 `usage.db` 保存目录、ID、模型、时间和计数等本地元数据，不保存对话正文。会话标题在内存中使用。数据未加密，勿公开分享此目录或完整日志。**数据与设置** 提供截图隐私模式，会隐藏名称并在导出时省略项目路径，仍保留 ID。
- Windows 下每约 4 秒检查目录变更信号和最近活跃文件，每约 30 秒完整核对目录。页面轮询后刷新。弹窗打开时暂停替换当前页面，避免打断操作。默认仅监听本机 `127.0.0.1` 随机端口，使用每次启动生成的随机地址。网页资源随程序内置。不要把浏览器地址当成固定书签，下一次直接双击程序。
- 默认关闭所有面板后，约 4 分钟无页面心跳即停止。开启后台监控后将继续运行。也可在 **数据与设置 → 停止** 立即关闭本地服务。浏览器长时间冻结后台标签时服务也可能停止，重新打开程序即可。
- 若日志被移动、压缩或修复，可点 **重建索引**。清理缓存还会收缩数据库。重建前请备份，已离线文件按保留策略处理。退出程序后也可单独备份 `settings.json` 和 `view.json`。移除程序时，可先停止服务，再按需处理程序和本地数据目录。保留原始 Codex 日志。
- 只统计本机可读取的记录，未同步的云端或其他设备记录不在其中。若已有其他设备的本地 Codex 目录副本，可把该目录拖到 EXE 上附加统计。应选择包含 `sessions` 的上级目录，避免使用不可信日志。多个数据源使用独立索引，相同会话 ID 以记录较多的副本为基础，按时间、轮次和用量合并其他副本的独有调用。时间、轮次、模型一致但数值冲突时保留优先副本，冲突数在数据质量页显示。

## 可选启动方式

在程序所在目录打开 Git Bash。正常使用只需双击 EXE。

```bash
# 仅查看指定的 Codex 根目录，另存本次索引
./CodexLens.exe --home "D:/backup/.codex" --data "D:/backup/lens-data"

# 同时统计默认目录与另一台设备的本地副本
./CodexLens.exe "D:/backup/.codex"

# 启动到 Windows 托盘，不自动打开网页
./CodexLens.exe --background

# 保持服务常驻，直到从设置中主动停止
./CodexLens.exe --idle 0
```

## 从源码运行与复测

Windows x64，Python 3.13。程序运行只需要 zstandard，PyInstaller 用于打包。验证脚本另需 Node.js 22 和 Python Playwright，默认使用已安装的 Edge，也可用 `LENS_BROWSER` 指定本机 Chromium 可执行文件。

```bash
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
./.venv/Scripts/python.exe app.py
./.venv/Scripts/python.exe -m unittest discover -s tests -v
node --experimental-default-type=module tests/calc.mjs
./.venv/Scripts/python.exe build.py
./.venv/Scripts/python.exe -m pip install playwright
./.venv/Scripts/python.exe tests/ui.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/live_pages.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/ledger_ui.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/forecast_ui.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/task_ui.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/safety_ui.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/vault_ui.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/predictions_ui.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/reports_ui.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/recovery_exe.py dist/CodexLens.exe
./.venv/Scripts/python.exe tests/compare.py --independent
./.venv/Scripts/python.exe tests/backtest.py
./.venv/Scripts/python.exe tests/backtest.py --independent
```

界面测试默认使用临时生成的数据。运行 `tests/ui.py dist/CodexLens.exe --live` 会读取本机真实日志，使用临时索引与测试设置。该模式面向本机已有历史、当日有用量和额度记录的情况。`tests/task_ui.py dist/CodexLens.exe --live` 额外检查近期任务核对与账单布局。`tests/reports_ui.py dist/CodexLens.exe --live` 核对年度用量和调用数。两者均不生成真实记录截图。
