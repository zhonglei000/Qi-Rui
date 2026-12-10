# 运维开发知识库落地规范（单人版）

> 场景：单人、无协作/无审批、一台阿里云跳板机；K8s/中间件/DB 运维、故障排查、告警处置、脚本自动化、交付文档。
> 存量：约 97 篇散落 Markdown（最长单篇 240KB），检索靠 grep。
> 结论先行：**目录管生命周期，front-matter 管检索，模板管结构——三者不许互相兼职。**

---

## 0. 两条痛点 → 两条硬规则

| 痛点 | 根因 | 硬规则 |
|---|---|---|
| 日常问题记录零散、事后找不到 | 没有固定入口，也没有"最少必须写什么" | 一切记录先落 `00-inbox/`，**10 个字段里该类型必填的字段缺一不许提交**；入口只有 6 个 |
| 长文档越写越长、结构混乱 | 没有拆分阈值，写的人（也是唯一读者）没有阻力 | **单文件 > 400 行或 > 24KB 即必须拆**，阈值写进模板注释，不靠自觉 |

### 为什么"半年后能还原现场"是这套模型的验收尺

半年后回看一条记录，你需要的不是作者当时的思路，而是**外部可核对的事实**：几点、哪台机、什么报错原文、跑了什么命令、输出是什么、后来怎么好的。所以每个模板都强制三块：**现象（原样抄）/ 判据（怎么确认是这个原因）/ 动作与结果**。凡是"改了一下感觉好了"这种句子，一律替换成命令 + 输出片段。

---

## 1. 条目模型：6 类条目 + 10 个字段

### 1.1 字段字典（总计 10 个，不得新增）

| # | 字段 | 取值形式 | 作用 | 缺了会怎样 |
|---|---|---|---|---|
| 1 | `id` | `2026-03-11-etcd-slow-fsync` / `runbook-etcd-fsync-spike` | 唯一标识，= 文件名主干 | 无法被 `related` 引用 |
| 2 | `type` | incident / problem / change / runbook / guide / scratch | 决定用哪个模板、放哪个目录 | 半年后不知道这条是"当时发生了什么"还是"以后该怎么做" |
| 3 | `title` | 一行中文，含对象+后果 | 索引与 grep 的第一行 | 文件名猜不出内容 |
| 4 | `date` | `YYYY-MM-DD`（事故=发生日；runbook=首次验证日） | 时间轴、同一故障反复发生的证据 | 无法排序，无法证明"第 2 次" |
| 5 | `updated` | `YYYY-MM-DD` | 判断这条是否过期（>180 天未更新的 runbook 打问号） | 会照着 2 年前的步骤执行 |
| 6 | `status` | incident: open/mitigated/closed；problem: open/known-error/fixed；change: planned/done/rolled-back；runbook: draft/verified/deprecated；guide: draft/active/archived | 唯一"这东西现在能不能用"的开关 | 不知道能不能照抄执行 |
| 7 | `impact` | 一句话：谁受影响、多久、多严重 | 决定要不要跟进、要不要交付文档 | 复盘时说不清损失面 |
| 8 | `systems` | 受控枚举数组：`[etcd, k8s-prod, node-10.0.3.21]` | 近似 CMDB：按组件拉全部相关条目 | 半夜只能整库 grep |
| 9 | `tags` | 受控词表（≤30 个）主题词 | 跨类型横向聚类 | 标签爆炸后等于没有 |
| 10 | `related` | 其它条目 id 数组 | 闭环链条：incident → problem → runbook → 脚本 | 沉淀断链，问题永远散着 |

### 1.2 六类条目：必填字段与使用时机

| 类型 | 它回答的问题 | 必填字段 | 何时新建 | 半年后回看必须能答出 |
|---|---|---|---|---|
| **scratch** 速记 | 刚才发生了什么，先别丢 | id, type, date, tags | 来不及整理的任何时刻 | 不用答——它必须在 7 天内归位或删除 |
| **incident** 事件/故障 | 什么时候、什么坏了、怎么先止血的 | id, type, title, date, status, impact, systems, tags | 告警响起 / 业务方报障 / 处置开始前 60 秒 | 发生窗口、现象原文、止血动作、还有什么没解 |
| **problem** 问题/根因 | 为什么会这样，怎么永久消除 | id, type, title, date, status, systems, tags, related | 故障止血之后（或同类第 2 次） | 根因结论、证据链、永久方案、判定"已修复"的判据 |
| **change** 变更 | 我动了什么，怎么回滚 | id, type, title, date, status, impact, systems, tags, related | 任何生产写操作前（改配置、重启、升级、扩缩容） | 改了哪个键/哪个版本、备份点在哪、回滚命令是什么、验证结果 |
| **runbook** 操作手册 | 现在立刻该怎么做 | id, type, title, date, updated, status, systems, tags, related | 同一操作要做第 2 次 / 故障复发 | 适用条件、逐步命令、每步判据、失败分支、是否已脚本化 |
| **guide** 长文档 | 设计、取舍、背景、全貌 | id, type, title, date, updated, status, systems, tags | 需要给别人交付 / 跨多次会话才能讲完 | 范围边界（含"不覆盖什么"）、关键决策与否决理由、入口链接 |

`related` 的方向约定：problem / runbook / change 指向"因为哪条 incident 才有我"；incident 的 `related` 可以留空（正在打仗时只填 incident 必填即可），但**关闭 incident 前必须补上**，否则闭环断在第一环。

---

## 2. 五个可直接复制的模板

存到 `_meta/templates/`，新建条目时整段复制、删注释不改结构。每个模板 ≤25 行。

### 2.1 incident.md

```markdown
---
id: 2026-03-11-etcd-slow-fsync
type: incident
title: etcd 写入延迟升高导致 apiserver 5xx
date: 2026-03-11
status: closed            # open | mitigated | closed
impact: 业务方 A 下单接口 5xx 约 8 分钟
systems: [k8s-prod, etcd, node-10.0.3.21]
tags: [etcd, disk-io, apiserver]
related: [2026-03-18-etcd-disk-io-problem]
---
## 现象（原样抄，不改写不总结）
- 告警名/时间：etcd_disk_wal_fsync_duration_seconds p99>1s @ 14:02
- 报错原文：`apiserver: etcdserver: request timed out`
## 时间线（精确到分，只写可核对的动作）
- 14:02 告警；14:05 SSH node-10.0.3.21，`iostat -x 1` 见 sdb %util 100
- 14:12 迁走 etcd 成员；14:20 5xx 归零
## 判据（怎么确认就是这个原因）
- fsync p99 与 sdb await 同涨同落；网络、CPU 曲线平稳 → 瓶颈在盘
## 止血动作（可回滚）
- 停该成员、迁盘至 vdb；未改任何 etcd 参数
## 未解 / 下一步
- sdb 为何尖刺未定位 → 已开 problem：2026-03-18-etcd-disk-io-problem
```

### 2.2 problem.md

```markdown
---
id: 2026-03-18-etcd-disk-io-problem
type: problem
title: etcd 成员盘 IO 抖动根因
date: 2026-03-18
status: known-error        # open | known-error | fixed
systems: [etcd, node-10.0.3.21]
tags: [etcd, disk-io]
related: [2026-03-11-etcd-slow-fsync]
---
## 一句话结论
- 02:00 的全量 tar 备份与 etcd 同盘，fsync 被 IO 抢占。
## 证据链（每条都要能被别人重跑）
- `cat /etc/cron.d/backup` → 02:00 tar /data；与告警时间对齐
- 手工复现：同盘 tar 时 fsync p99 > 1s；换盘后 < 80ms
## 影响范围
- 3 个成员中的 2 个；窗口 02:00-02:20；无数据丢失
## 永久方案 / 临时绕过
- 永久：备份改独立盘 + `ionice -c2 -n7` 限速
- 临时：备份窗口内对该告警静默 30 分钟（记录在案）
## 判定"已修复"的判据
- 连续 7 天 fsync p99 < 200ms 且备份 exit 0（脚本 check-etcd-fsync.sh）
## 关联
- runbook: runbook-etcd-fsync-spike ｜ 脚本: /scripts/backup-ionice.sh
```

### 2.3 runbook.md

```markdown
---
id: runbook-etcd-fsync-spike
type: runbook
title: etcd fsync 尖刺应急处置
date: 2026-03-18
updated: 2026-03-20
status: verified           # draft | verified | deprecated
systems: [etcd]
tags: [etcd, disk-io]
related: [2026-03-18-etcd-disk-io-problem]
---
## 适用条件（不满足就停手，别硬套）
- 告警 fsync p99>1s 且 `iostat -x 1` 目标盘 %util>90
## 前置检查（30 秒）
- `etcdctl endpoint status -w table` 记 leader；记当前 p99 基线
## 步骤（每步都有判据，判据不达标不许走下一步）
- [ ] 1. 定位吃盘进程：`iotop -oP` → 判据：确认是 tar/备份而非 etcd 自身
- [ ] 2. 降级备份进程：`ionice -c2 -n7 -p <pid>` → 判据：fsync p99 < 300ms
- [ ] 3. 5 分钟未回落：迁走该 etcd 成员 → 判据：apiserver 5xx 归零
## 失败分支
- 迁走后仍尖刺：停止在生产调参，转 problem 条目（新证据必须进 incident）
## 自动化现状
- 步骤 1-2 已脚本化：/scripts/etcd-io-guard.sh；步骤 3 保持人工
## 验证记录
- 2026-03-20 真机复跑通过（含一次演练）；复跑人：self
```

### 2.4 change.md

```markdown
---
id: 2026-03-25-redis-maxmemory
type: change
title: Redis 集群 maxmemory 0 → 12gb
date: 2026-03-25
status: done               # planned | done | rolled-back
impact: 4 个实例，预计抖动 <5s
systems: [redis-cache-a]
tags: [redis, config]
related: [runbook-redis-config-change]
---
## 改什么（精确到键与值，不写"优化配置"）
- `maxmemory` 0 → 12gb；`maxmemory-policy` 保持 allkeys-lru
## 为什么现在改
- 03-24 used_memory 92%，距 OOM killer 一步
## 回滚点（必须是一条能直接粘贴的命令）
- `CONFIG SET maxmemory 0`；配置备份 `/etc/redis/redis.conf.bak-20260325`
## 执行记录
- 21:10 逐实例 CONFIG SET；21:12 `INFO memory` 核对 used_memory_human
## 验证（24h 后回填，不能空着算完成）
- 无 evict 异常、无 OOM；`redis-cli --latency` p99 < 2ms
```

### 2.5 guide.md（长文档骨架）

```markdown
---
id: guide-k8s-rollout
type: guide
title: 生产 K8s 滚动发布手册
date: 2026-03-01
updated: 2026-03-26
status: active             # draft | active | archived
systems: [k8s-prod]
tags: [k8s, deploy]
related: [runbook-k8s-rollback]
---
# 范围：覆盖滚动发布与回滚；不覆盖集群升级与节点池扩缩（另见 guide-k8s-upgrade）
## TL;DR（≤5 行，先给结论，后文只是证据）
## 1. 背景与约束（版本、配额、不可用预算、谁受影响）
## 2. 设计与取舍（为什么这样；被否决的方案及理由）
## 3. 操作步骤（可执行）—— 唯一允许放命令的章节，见 4.4 语法
## 4. 验证与观测（指标名、期望值、看哪块面板）
## 5. 回滚（命令 + 判据 + 数据补偿，缺一条不算写完）
## 6. 已知坑（每条一行，来自 incident 的 related，禁止复制正文）
## 附录 A 外部参考（只记链接 + 一句要点，禁止粘贴整篇厂商文档）
```

---

## 3. 目录与命名

### 3.1 目录树（按"角色 + 生命周期"分层，≤30 行）

```text
kb/
├── README.md                 # 10 行：怎么用这个库、6 类条目、入口
├── 00-inbox/                 # scratch：当天的碎记录；7 天不清空就是失败
├── 10-incidents/
│   └── 2026/                 # 按年归档；一故障一文件
├── 20-problems/              # 按主题（不按年）：根因页长期维护、数量少
├── 30-runbooks/
│   ├── etcd/  k8s/  mysql/  redis/  mq/  ingress/   # 按系统分，与 systems 字段同名
├── 40-changes/
│   └── 2026/                 # 按年归档；一次生产写操作一条
├── 50-guides/
│   └── k8s-rollout/          # 一主题一目录：index.md + 分节文件
├── 60-refs/                  # 厂商文档要点、外链摘录（只存要点，不镜像全文）
├── 90-archive/               # 失效但可能还要查：不删，改 status
└── _meta/
    ├── tags.md               # 受控标签表（≤30 个，超了就合并或升级成目录）
    ├── index.md              # 反向索引：systems → 条目路径（脚本生成）
    └── templates/            # 上面 5 个模板
```

### 3.2 「按时间」与「按主题」的分工

- **按时间**：`10-incidents/`、`40-changes/` —— 这两类是"发生过的事实流"，只会追加、按年归档，检索永远从时间开始（"上周三那次"）。
- **按主题**：`20-problems/`、`30-runbooks/`、`50-guides/` —— 这三类会被反复修改，按**系统/主题**组织，检索从"我在处理什么"开始（"etcd 又抖了"）。
- 判据只有一句：**这条记录未来会被"改"还是只会被"追加"？会改 → 主题；只追加 → 时间。**

### 3.3 tag 与目录各管一件事

| | 目录 | tag | `systems` |
|---|---|---|---|
| 回答 | 这是什么角色、哪一年的 | 我想横向找同类主题 | 这台/这个组件出问题时要看什么 |
| 变化频率 | 几乎不变（搬迁成本高） | 可增删 | 受控枚举，与 runbook 目录同名 |
| 例子 | `10-incidents/2026/` | `#disk-io` 下同时有 incident/problem/runbook | `[etcd]` → 3 条记录 + 1 份 runbook |
| 禁止 | 不得用目录表达主题（否则 etcd 同时出现在 30 和 50，双份维护） | 不得当目录用（一个 tag 只挂 1 条就是目录） | 不得自由文本（必须来自枚举表） |

### 3.4 命名

- incident/change：`YYYY-MM-DD-<system>-<short-slug>.md`（如 `2026-03-11-etcd-slow-fsync.md`）
- runbook：`<system>/<operation>.md`（如 `etcd/fsync-spike.md`），**不带日期**——日期进 `updated`
- guide：`<topic>/index.md` + `<topic>/<section>.md`
- 文件名一律 ASCII kebab-case，中文进 `title`：避免排序错乱、URL 编码、grep 大小写问题
- 禁止：`笔记1.md`、`新文档.md`、`临时.md`、`copy of xxx.md`

---

## 4. 长文档写作规范

### 4.1 硬阈值（超了必须拆，先到先触发）

| 阈值 | 数值 | 为什么是这个数 |
|---|---|---|
| 单文件行数 | **> 400 行** 必须拆 | 终端一屏 ~50 行，400 行≈8 屏；grep 命中后要 `-B20 -A20` 看全上下文，超过 400 行的文件命中点分散，读一次要来回跳 |
| 单文件大小 | **> 24KB（UTF-8，约 8k 汉字）** 必须拆 | 网页端 diff/渲染在 24KB 以上明显卡；按 ~4 字节/token 粗算，240KB 那篇≈6 万 token，一次读完就吃掉一次会话的大半预算，谁都不敢整篇读 |
| 单个 H2 小节 | **> 60 行** 拆小节或拆文件 | 一节超过一屏半，说明这一节混了两个主题 |
| H2 数量 | **> 12 个** 拆文件 | TOC 超过一屏就没人看，等于没有目录 |
| 章节层级 | **最多 3 级（# / ## / ###）** | H4 以下进不了 TOC，grep 出来的片段也看不出从属关系 |
| 一文件主题数 | **1 个**；标题里出现"与"且两侧可独立成篇 → 拆 | "K8s 发布与回滚"该拆成发布/回滚两篇 + 索引 |

拆法固定：父文件只留 `## 范围` + 子文件链接列表（每条一行 + 一句话说明），**不留正文**；子文件补自己的 front-matter，`related` 指回父级。

### 4.2 TOC 维护

- 只列 H2、≤12 项，放在文件开头 `## 目录` 段；不列 H3。
- 不手写：`grep '^## ' file.md | sed 's/^## //' | nl` 直接生成，粘贴即用。
- 一致性检查（改完跑一次）：`grep -c '^## ' file.md` 与目录条目数必须相等（`## 目录` 自身除外）——不相等说明有人加了节没更新目录。
- guide 目录级 TOC 放 `<topic>/index.md`，子文件里只保留本文件 H2。

### 4.3 内容约束

- 每个 H2 开头**先给结论一句**，再给证据；禁止"随着业务发展……"式铺垫。
- 事实与推测分开写：推测必须写成 `假设（待验证）：…`，验证后改写为结论并注明日期。
- 不复述厂商文档：`60-refs/` 只存链接 + 5 行要点，正文用一句"详见 refs/xxx"。

### 4.4 从长文档抽取「可执行步骤」

规则：guide 里所有命令只能出现在唯一章节 `## 操作步骤（可执行）`，且每步是固定三行语法——

```markdown
- [ ] STEP 1: kubectl -n prod rollout undo deploy/api
    判据: kubectl -n prod rollout status deploy/api  # 期望 successfully rolled out
    回滚: 该步骤本身即回滚操作；执行前须有 deploy 快照
```

抽取（不改原文件，只读）：

```bash
awk '/^## 操作步骤（可执行）/{f=1;next} /^## /{f=0} f' guide.md   # 得到 STEP 块
awk '/STEP [0-9]+:/{print}' guide.md | wc -l                        # 步骤数，> 12 说明该拆成 runbook
```

验收：抽出来的 STEP 块粘进 runbook 模板，必须能独立执行——**若某一步的判据在 guide 里找不到，说明这步还不成熟，回退去补判据，而不是先写 runbook。**

---

## 5. 沉淀闭环：incident → problem → runbook → 自动化

状态机（每条故障记录沿这条路走，走到 S5 才算"沉淀完成"）：

| 状态 | 内容 | 进入条件 | 出口动作 |
|---|---|---|---|
| **S0** scratch | inbox 里 5 行碎片 | 事发当场 | 7 天内转 S1 或删除 |
| **S1** incident 已记录 | 现象原文 + 时间线 + 止血 | 处置开始前 60 秒建 | status=closed 前必须补 `related` |
| **S2** problem 已归因 | 根因结论 **或** 明确写"未定位" | 止血后 | 有结论 → status=known-error；无结论 → 保留 open 并写"下一步查什么" |
| **S3** runbook 已成型 | 适用条件 + 步骤 + 每步判据 + 失败分支 | 同类故障第 2 次 / 故障复发**当天** | 真机复跑一次 → status=verified |
| **S4** 已自动化 | 脚本路径写进 runbook，"自动化现状"段更新 | 某步骤连续 3 次被原样手敲 | 脚本失败必须能回落人工步骤（runbook 不许删人工步骤） |
| **S5** 闭环归档 | incident 的 `related` 能一路点到 problem → runbook → 脚本 | S4 或"明确决定不自动化" | 从 90 天后的任意入口出发，5 分钟内能复现处置 |

**完成判据（5 条，全中才叫沉淀完成）**
1. 次日早晨，只读 incident 能复述"坏了什么、怎么好的"；
2. problem 里有一条能被别人重跑的证据；
3. runbook 在真机上跑过一遍（status=verified），失败分支不为空；
4. 若已自动化，脚本路径出现在 runbook 里，且脚本失败时有明确回落；
5. 反向索引 `_meta/index.md` 里，`systems` 一查能看到这条链。

**触发规则（防止"永远在 S1"）**：同类故障第 2 次 → 当天出 runbook draft；runbook 写不出判据 → 说明 problem 还没做完，回 S2；某步骤 ≥3 次手敲 → 当天写脚本，不许"下次再说"。

---

## 6. 单人场景必须裁掉的团队流程

| # | 团队流程 | 单人为什么不需要 / 裁剪成什么 |
|---|---|---|
| 1 | **变更审批流（CAB / RFC 评审 / 变更窗口排期）** | 审批人和执行人是同一个人，审批不产生任何新信息；裁剪为「变更前 30 秒自检三行」：备份点、回滚命令、验证命令——保留信息，去掉流程 |
| 2 | **复盘会议 + action item 跟踪系统（JIRA/工单）** | 没有第二个参会者，"会议"就是自己念一遍；裁剪为 15 分钟书面复盘（incident 模板后半段），action item 直接落 `00-inbox/` 并在 7 天内转 problem/runbook，不建工单系统 |
| 3 | **On-call 轮值表、升级路径（escalation matrix）、交接班** | 没有交接对象，升级路径的终点就是自己（+ 厂商工单）；裁剪为「告警 → 自愈脚本 → runbook → 找厂商」四步，写在 runbook 顶部 |
| 4 | **发布评审 / 文档 sign-off / reviewer 制度** | 没有 reviewer；runbook 的唯一发布判据改为「真机复跑一次通过 + 写复跑日期」，即 status=verified |
| 5 | **ITIL 全套流程（问题管理 + 已知错误库 + 变更 + 发布 + CMDB + SLA 报表）** | 保留 incident/problem 的区分与 known-error 状态（这条真的有用），砍掉发布管理与 SLA/MTTR 报表（没有消费者）；CMDB 用 `systems` 字段近似 |
| 6 | **标签治理委员会 / 全员命名规范评审** | 裁剪为受控 30 词表：超限就合并同义词或把一个高频 tag 升级成目录；治理成本固定，收益随人数增长——单人时收益为零 |
| 7 | **对外状态页 / 客户通告模板 / 严重级别定义文档** | 交付文档本身就是给业务方的沟通物；裁剪为 `impact` 一个字段 + 复用 guide 模板，不再单独维护级别定义 |
| 8 | **Zettelkasten 全原子化（一卡一念头、卡片拆到最小）** | 对 problem/guide 有效（便于链接），但 **incident 绝不能拆**：故障现场拆成碎片后无法还原时序，禁止把一次故障拆成 5 张卡 |

---

## 7. 存量 97 篇怎么迁（不要一次性重写）

1. **先建索引，不动正文**：写一个脚本按「路径 + 首行 H1 + 出现频率最高的组件名」生成 `_meta/index.md`，让 97 篇立刻可被 `systems` 反查。
2. **使用频率驱动迁移**：只有当你**真的又用到**某篇旧文档时，才顺手抽 10 分钟把它转成新模板；90 天内没被碰过的，留在原地下沉到 `90-archive` 索引里即可。
3. **240KB 那篇单独处理**：按 `^## ` 切分为 `50-guides/<topic>/`，父文件保留范围 + 子文件链接，一次做完不复盘。
4. **禁止批量改写**：一次性重写 97 篇的收益是 0（你还没用到它们），成本是几个周末。

---

## 8. 依据与裁剪对照（引用公开来源，但只借能用的部分）

| 来源 | 公开做法 | 本方案采用 | 批判性裁剪点 |
|---|---|---|---|
| Google SRE Book, *Postmortem Culture: Learning from Failure*（sre.google/sre-book/postmortem-culture/） | blameless 复盘；focus on contributing causes，不指责个人；action item 必须可跟踪 | 保留 **blameless 的写法纪律**（不写"我太蠢"，写"缺了哪条判据"）+ 证据链要求 | 砍掉多人会议与行动项跟踪系统：无人可 blame，也无人跟踪；action item 就地转 problem/runbook |
| ITIL 流程（IT Process Wiki: Problem Management，wiki.en.it-processmaps.com/index.php/Problem_Management） | Incident Management 是"尽快恢复服务，常用临时方案/Workaround"；Problem Management 分析根因、防复发；已诊断的问题成为 **Known Error**；提供 Workaround；最终方案部署后正式关闭 | 保留 **incident / problem 两类分离** 与 `known-error` 状态、`workaround` 与"永久方案"两栏、正式关闭（closed 前必须补 related） | 砍掉 RFC/CAB/发布管理/CMDB/SLA：单人无委员会。注：ITIL 4 原文为付费标准，本文引用的是上述公开二手描述，**原文措辞未核实** |
| Diátaxis（diataxis.fr） | 文档分四类：tutorial / how-to / reference / explanation，各自写法不同 | 只取 how-to（→ runbook）与 explanation（→ guide）两象限，并强制 one page one kind | tutorial 不写（没学生，自己看代码更快）；reference 退化为 `60-refs/` 链接要点 |
| Zettelkasten（zettelkasten.de/introduction/） | 强调链接而非层级："重要的不是把新笔记放在哪，而是你能链接到它"；原子化、有机生长 | 保留 **链接（related）优于层级** 的核心：`related` 承担闭环，目录只承担生命周期 | 拒绝全原子化：incident 必须整体保留时序，拆成卡片即毁现场 |
| PARA（fortelabs.com/blog/para/） | 四个顶层容器：Projects / Areas / Resources / Archives，按"行动性"而非主题分 | 借三分：**活动流（10/40）→ 主题资产（20/30/50）→ 归档（90）** | 不建 Areas（单人时职责边界=全部）；不建 Resources 独立体系（并入 60-refs） |
| Google Technical Writing, *Documents*（developers.google.com/tech-writing/one/documents） | 明确写出范围（含"不覆盖什么"）、识别读者已有知识、开头先给要点 | guide 模板首行强制"范围 + 不覆盖什么"，第二节 TL;DR，H2 先结论 | 去掉面向外部读者的语气规范与大纲评审，只保留结构与范围两条硬约束 |

---

## 9. 速查表：现在该新建哪一种？（打印贴在跳板机 ~/kb/README.md 顶部）

| 你现在的处境 | 新建 | 落到哪 |
|---|---|---|
| 告警响了 / 业务方报障，正在处理 | incident | `10-incidents/<年>/` |
| 已经止血，想知道为什么 / 同类第 2 次 | problem | `20-problems/` |
| 同一套操作要再做一遍（或刚做完第二次） | runbook | `30-runbooks/<system>/` |
| 要动生产（改配置、重启、升级、扩缩容） | change（**动手前**写） | `40-changes/<年>/` |
| 要交付给业务方 / 讲清设计与取舍 | guide | `50-guides/<topic>/` |
| 来不及，先记两句 | scratch | `00-inbox/`（7 天内归位或删） |
| 某个步骤已连续手敲 3 次 | 脚本（不改条目类型） | `scripts/` + 回填 runbook「自动化现状」 |
| 文档过时但半年后可能要查 | 不删，`status: archived/deprecated` | `90-archive/` |

不确定放哪：先 `grep -r "systems:.*<组件>"` 找同主题条目，找不到再按上表。

> 最后一条纪律：**任何一条记录，如果半年后的你读完还需要打电话问人，那它就没写完。**
