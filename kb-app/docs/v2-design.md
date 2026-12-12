# ops-kb V2 设计：单用户运维知识库

> 对齐对象：《OpsNote 运维知识库产品设计方案 V1.0》（/tmp/kbdoc.txt，15116 字，ChatGPT 分享页）
> 落点：现有 ops-kb（/root/date/kb-app，线上 https://kb.example.com）
> 本文件是产品与信息架构设计，不含实现代码。

---

## 0. 一页结论

1. **PRD 的模块骨架可以照搬，协作层不能照搬。** OpsNote 是多人平台（用户权限、审核中心、审批记录、创建人字段）；这里是一个人的库。V2 保留它的**知识组织层**（故障案例 / Runbook / 命令库 / 组件目录 / 图谱 / RAG 问答），砍掉**协作层**（角色、权限、审批流），把「审核」降级为 `draft → verified` 的自检发布闸门。
2. **现有库已经做了一半的地基，只是没长成 PRD 的形状。** front-matter 里 `type` 已有六种知识类型、`status` 已按类型区分状态机、`systems` 字段已存在、`_templates/` 已有 incident 与 runbook 模板、双向链接与版本历史已可用。缺的不是存储，是**按类型出视图**。
3. **V2 的核心动作只有一个：一种 type 对应一种入口和一种渲染。** 现在的列表 chips（文档/思维导图/图片/代码）过滤的是**正文形态**（是否含代码块、是否含图片），不是知识类型——所以「故障案例」在界面上根本不是一个可点的事物。V2 把它改成知识类型 chip，并给 command / system 两种新类型补专属渲染。
4. **不引入数据库表、不引入前端构建。** 命令库与组件目录都是 `type: command` / `type: system` 的 markdown 文件，走同一套 store / 检索 / 版本 / 回收站 / 备份。

---

## 1. 现状盘点（能力矩阵）

| 能力 | 现状 | 代码依据 |
|---|---|---|
| 笔记 CRUD / 自动保存 / 版本历史 / 回收站 | 已实现 | `server/store.py`、`server/api.py`、`/api/trash`、`/api/trash/restore` |
| 八种知识类型 + 目录分流 | 已实现（六种在用，界面不暴露） | `server/store.py:24-33` `TYPE_DIRS`：scratch→00-inbox、incident→10-incidents、problem→20-problems、change→30-changes、runbook→40-runbooks、guide→50-guides、system→90-systems |
| 按类型的状态机 | 契约有、界面弱 | `CONTRACT.md` §3.1：incident 是 open/mitigated/closed，problem 是 open/known-error/fixed，change 是 planned/done/rolled-back，runbook 是 draft/verified/deprecated，guide 是 draft/active/archived |
| 组件（system）维度 | 半成品 | `systems` 字段在 `server/store_listing.py:62`、`server/api.py:822-834`、`server/store_audit.py:40` 已贯通；`90-systems` 目录已在；**没有任何界面** |
| 命令库 | 未做 | 无 `command` 类型，无命令结构化字段 |
| 模板 | 已实现 | `/api/templates`、`/api/templates/<name>/instantiate`；内置 incident（现象/影响/证据链/根因/处置/待办）与 runbook（适用场景/前置检查/步骤/验证/回滚） |
| 双向链接 | 已实现（有上限） | `/api/entry/<id>/links`；backlinks 全库扫描上限 500 篇，超出标 `degraded:true` |
| 检索 | 已实现 | FTS5 + bigram，`search/query.py:308 search()`；索引不可用走 `_degraded_search` 全量扫 |
| AI 问答 / 摘要 / 故障草稿 | 已实现（带外发治理） | `/api/ai/ask`、`/api/ai/summarize`、`/api/ai/incident-draft`；`sent_chars` 计数、`/etc/kb/ai.disabled` → 503 |
| 待办中心 | 已实现 | `/api/todos`，扫正文的 `- [ ]`，跳过代码围栏 |
| 知识库体检 | 已实现 | `/api/audit`，四类：未打标签 / 死链 / 重复标题 / 90 天未动 |
| 分类（文件夹） | 已实现（虚拟目录） | `folder:` front-matter，`server/store.py:292 normalize_folder()`、`server/api.py:228 folders()` |
| 列表 chips | **形态过滤，不是类型过滤** | `static/app.js:4651 CARD_TYPE`（doc/code/image/mind）+ `bodyTypeOf()` 按正文判定；`mind` 点了只弹「暂未开放」 |
| 最近浏览 / 标签管理 / 知识图谱 / 通知 / 分享 | **占位未做** | `static/app.js:4961-4963 soonMap`、`:4824 uiSoon()` |
| 多条件筛选 | 未做 | 漏斗按钮 → 「多条件筛选还在做」 |

**结论**：V2 的工作量集中在「视图层与类型语义」，而不是「再写一个应用」。

---

## 2. V2 原则（五条，冲突时按序裁决）

1. **文件即数据库不变。** 任何新对象都是 vault 里的 `.md`（命令、组件也一样），因此备份、回收站、版本、grep、AI 取材全部免费复用。
2. **类型驱动视图。** 一个 `type` 决定：目录、必填字段、状态机、卡片形态、正文渲染增强、编辑模板。新增类型只加配置，不改流程。
3. **一种对象一个入口。** 故障案例不再靠标题从「全部笔记」里认出来；导航一级项直接进该类型的列表。
4. **检索先于 AI。** 找不到的文档，AI 也答不出来；先把结构化字段（组件、报错签名、风险等级）做成可过滤维度，再谈向量。
5. **密度优先。** PRD 的「首页不堆图表」照做：工作台只回答三个问题——今天要复核什么、最近动了什么、还有哪些坑没填。

---

## 3. 信息架构

### 3.1 导航（V2）

```text
工作台            今日复核 / 待办 / 最近编辑 / 未打标签
知识
  全部知识        类型 chips + 分类树 + 多条件筛选 + 批量操作
  故障案例        type: incident
  问题库          type: problem（长期未解 / 已知错误）
  变更记录        type: change
  Runbook         type: runbook
  命令库          type: command   ← 新增
  技术文档        type: guide
组件目录           type: system（组件页 = 该组件的故障史 / Runbook / 命令聚合）  ← 新增
智能
  检索            关键词 + 报错签名 + 组件 / 类型 / 风险过滤
  问答            RAG，带引用
  图谱            以组件为中心的局部关系图
整理
  标签            重命名 / 合并 / 停用 / 使用统计
  体检            现有 /api/audit 四类 + 到期复核
  回收站
  导入            公众号 / HTML / 文件 / 链接
设置              阅读、AI 开关、备份、TOTP、审计
```

相比现有导航：**合并**「我的收藏 / 最近浏览」进工作台与检索（收藏保留为列表内开关，不再占一级）；**新增**故障案例 / 问题库 / 变更 / Runbook / 命令库 / 组件目录六个类型入口；**保留**图谱（这次真做局部版）。

### 3.2 页面与四栏职责

三栏（侧栏 / 列表 / 正文）+ 右栏，沿用现有布局，只换内容语义：

| 区域 | 现有 | V2 |
|---|---|---|
| 侧栏 | 导航 + 知识库树 + 智能问答卡 | 导航 + 分类树 + **待复核角标** |
| 列表 | chips（形态）+ 卡片 | chips（**类型** + 收藏开关）+ 卡片（类型图标色块 + 标题 + 摘要 + 标签 + 时间 + **风险 / 状态徽标**） |
| 正文 | H1 + meta + 大纲 | 按 type 换头部（案例带编号 / 等级 / 影响系统；Runbook 带风险级别与有效期；命令带参数表与只读标记） |
| 右栏 | 大纲 / 信息 | 大纲 / 信息（**组件、风险、有效期、引用与反向引用**） |
---

## 4. 知识对象模型

### 4.1 类型清单

| type | 目录 | 用途 | 状态机 | 专属渲染 |
|---|---|---|---|---|
| `scratch` | 00-inbox | 随手记 | — | 无 |
| `incident` | 10-incidents | 故障案例 | open → mitigated → closed | 案例头部（编号 / 等级 / 影响系统 / 时间线）+ 排查命令高亮 |
| `problem` | 20-problems | 长期问题 / 已知错误 | open → known-error → fixed | 已知错误徽标 |
| `change` | 30-changes | 变更记录 | planned → done / rolled-back | 变更窗口、回滚链接 |
| `runbook` | 40-runbooks | 标准操作 | draft → verified → deprecated | **步骤清单可逐项勾**、风险横幅、回滚区 |
| `command` | 60-commands | 命令库条目 | draft → verified → deprecated | 命令卡：命令体 + 参数表 + 风险 / 只读 / 预期输出 |
| `system` | 90-systems | 组件目录条目 | active → deprecated | 组件页：聚合该组件的案例 / Runbook / 命令 |
| `guide` | 50-guides | 技术文档 | draft → active → archived | 普通阅读 |

> `TYPE_DIRS` 只需追加一行 `"command": "60-commands"`（`server/store.py:24-33`），其余类型已就位。

### 4.2 front-matter 字段（V2 新增部分）

现有必填：`id, type, title, date, updated`；列表字段 `systems, tags, related`；`KNOWN_ORDER` 见 `server/store.py:36-39`。V2 追加的字段全部是**标量或字符串数组**，符合解析器支持的 YAML 子集，不引入嵌套：

| 字段 | 适用 type | 取值 | 用途 |
|---|---|---|---|
| `risk` | runbook, command, change | low / medium / high | 列表与正文风险徽标；high 在编辑器顶部出横幅 |
| `readonly` | command | true / false | 只读查询还是会改状态；会改状态的命令渲染上加深色警示底 |
| `env` | runbook, command, change | prod / staging / lab / any | 生产操作单独筛选 |
| `expires` | runbook, guide | YYYY-MM-DD | 到期进「今日复核」，过期文档正文顶部提示可能过期 |
| `severity` | incident | P1 / P2 / P3 / P4 | 等级筛选与徽标 |
| `signature` | incident, command | 字符串数组（报错关键片段） | **报错签名检索**：把「mysqld 被 OOM Killer 杀死」映射到 OOM 类案例 |
| `command` | command | 单行字符串 | 命令本体（正文放参数解释、变体与常见错误） |
| `component` | system | 字符串 | 组件页与 `systems` 的中文名 / 别名对齐 |

兼容性：解析器保留未知字段（`CONTRACT.md` §3.2「未知字段原样保留」），因此**新增字段对旧文件零影响**，无需迁移。

### 4.3 命令块扩展语法（Markdown fence info）

不引入自定义容器语法，只扩展 fence 的 info string，保持 CommonMark 合法（未知 info 词按纯文本降级）：

```text
```bash {risk=high readonly=false env=prod}
systemctl restart mysqld
```
```

渲染规则（解析侧与前端侧各一份判定）：

- 解析 info string 里的 key=value；未知键忽略。
- `risk=high` → 代码块加红色左边框 + 顶部「高风险」条；`readonly=false` → 加「会修改系统状态」标记。
- 危险命令名单（`rm -rf`、`mkfs`、`iptables -F`、`kubectl delete`、`DROP`、`TRUNCATE`、`dd of=`、`chmod -R 777`）命中时，即便未标 risk 也强制出警示——名单是兜底，不是主路径。
- 命令块默认只展示，**任何按钮都不得直接执行**（PRD 的安全约束，V2 写进不做清单）。

### 4.4 生命周期（单用户版）

```text
新建草稿 → 编辑 → 自检（有前置条件？有回滚？有验证？风险已标注？）
        → verified（可用） → 到期 / 失效 → draft 或 deprecated
```

- 自检清单在保存时以**非阻塞提示**呈现（不阻止保存，只在列表与正文标「未自检」）。
- 多人版的 reviewer / approver 字段不建，但 `verified_at` 由保存动作自动写入，将来接人可平滑扩展。

---

## 5. 模块设计（8 项）

### 5.1 工作台（首页重做）

替换现有「晚上好 + 最近编辑」巨型标题（`static/app.js:745 renderHome()`）为四块紧凑内容：

1. **今日复核**：`expires` 已过或 30 天内到期、状态仍是 draft 的 runbook / guide。
2. **待办**：沿用 `/api/todos`（现首页已有计数，保留）。
3. **最近编辑**：12 条，带类型图标与字数。
4. **未打标签 / 死链 / 重复标题**：来自 `/api/audit`，各带一键跳转。

首页最大字号 ≤ 28px（现有 `.home-h1` 已收口到 28px，延续该约束）。

### 5.2 全部知识（列表重做）

- chips 从「文档 / 思维导图 / 图片 / 代码」改为「全部 / 故障 / 问题 / 变更 / Runbook / 命令 / 文档」，数据源是 `entry.type` 而非 `bodyTypeOf()`。收藏变成 chips 右侧的独立开关。
- 漏斗筛选项：类型、分类、标签、组件、风险、环境、状态、时间范围。
- 卡片加徽标位：`P1`、`high`、`已验证`、`将过期`。
- 批量操作沿用 `/api/batch`，增加「移动到分类」「批量加标签」两个动作（PRD §4.2 的批量能力）。

### 5.3 故障案例

- 模板：现有 `_templates/incident.md`（现象 / 影响 / 证据链 / 根因 / 处置 / 待办）与 PRD 模板合并，补「时间线」「恢复验证」「预防措施」三节，**原有小节名不删**（旧文档不失效）。
- 正文头部：编号、`severity`、影响系统（`systems` 渲染成可点组件 chip）、发生与恢复时间。
- 检索：`signature` 进 FTS 索引，支持「贴一段报错找历史案例」。
- 状态沿用 open / mitigated / closed；「已失效」只作筛选词，不新增枚举。

### 5.4 Runbook

- 结构：基本信息（编号 / 适用环境 / 适用版本 / 风险级别）→ 操作前检查 → 步骤 → 验证 → 回滚 → 风险说明。
- **步骤清单**：正文有序列表项渲染成可勾选行；勾选状态存 `localStorage`，不写回文件——避免把「今天执行到第 3 步」污染知识本体。
- 风险横幅：`risk=high` 时正文顶部固定一条不可忽略的提示；`env=prod` 加「生产环境」红标。
- 有效期：`expires` 到期 → 列表标「待复核」，工作台「今日复核」收口。

### 5.5 命令库（新增）

- 数据：`type: command` 的 md，一文件一命令；`command` 字段存命令本体，正文写参数解释、使用场景、常见错误、变体。
- 列表：按分类（Linux / Docker / K8s / MySQL / OceanBase / 网络 / 文件系统 / Shell）分组，复用 `folder:` 机制，不新造分类字段。
- 详情：命令体代码块（带复制）+ 参数表 + 风险 / 只读 / 环境徽标 + 「引用到笔记」（插入 `[[命令 id]]`）。
- 检索：命令名、参数、场景文本都进 FTS；`readonly=true` 可一键筛出「只读排查命令」集合——故障现场最常用的一屏。

### 5.6 组件目录（新增，复用 systems）

- `type: system` 的 md 描述一个组件：定位、依赖、常见故障模式、监控指标、关联 Runbook。
- **反向聚合**（这是它的价值）：扫描全库 `systems:` 命中该组件的条目，按类型分组展示「这个组件的 3 个故障案例、2 个 Runbook、5 条命令」。
- 实现路径：不新建索引，复用 `store_listing` 已有的 `systems` 字段 + 一次过滤；条目多时走新查询参数 `/api/entries?system=<name>`。

### 5.7 检索与问答

- 检索增强（不引入向量）：`signature` 命中加权，`type` / `systems` / `risk` 作为过滤参数进 `search/query.py:308 search()`，现有 bigram + idf 兜底策略不变。
- 问答沿用现有 `/api/ai/ask` 的引用闸门：无引用不给结论；补「运维排查模式」提示词（问题分析 / 可能原因 / 排查步骤 / 检查命令 / 结果判断 / 处理建议 / 注意事项），输出结构写进后端 prompt 常量而非前端拼装。
- 外发治理不变：`sent_chars` 计数、AI 关闭时 503、脱敏规则不动。

### 5.8 图谱（第一版：局部，不做全库力导向）

- 以**当前打开的条目**为中心、半径 1 的关系图：出链、反向链接、同 `systems` 的兄弟条目、同标签强关联。
- 节点可点，点开进对应条目；布局用固定两列环形，不引入图形库（保持零构建、零 CDN）。
- 全库力导向图明确不做：节点一多就无法阅读，PRD 自己也要求「点击节点看详情而非静态图」。
---

## 6. 与 PRD 的差异表

| PRD 条目 | V2 处理 | 理由 |
|---|---|---|
| 工作台三栏 + 统计 | **对齐**（改成 4 个紧凑块，不堆图表） | PRD 自己要求「不要堆图表」 |
| 全部笔记三栏 + 分类树 | **对齐** | 现有布局已具备 |
| 分类 2~3 级固定树 | **改造**：沿用虚拟文件夹 `folder:`，不做独立「分类管理」页，改为树内就地新建 / 重命名 | 已有实现且文件不动；独立管理页是重复入口 |
| 编辑器能力表（Markdown / 高亮 / 图片 / Mermaid / 表格 / 附件 / 自动保存 / 大纲 / 双链 / 版本） | **大部分已有**；缺 Mermaid 与正文附件展示 | Mermaid 需离线渲染库，违反零 CDN，**延后**并记为已知缺口 |
| 命令块增强（用途 / 适用系统 / 执行账户 / 前置条件 / 风险 / 是否改状态 / 预期输出 / 失败处理 / 回滚） | **改造落地**：fence info 只承载 `risk` / `readonly` / `env` 三个机器可判定项，其余写正文结构化小标题 | 全塞进 info string 不可读也不可维护 |
| 危险命令提示名单 | **对齐** | 纯前端规则，成本低 |
| 故障案例模板 + 六态状态机 | **对齐**（状态枚举沿用契约，不新增六态；「已失效」作筛选词） | 现有状态机已被测试与列表消费，改枚举要动契约 |
| 按报错 / 日志 / 系统 / 组件 / 等级 / 时间检索 | **改造**：`signature` + `systems` + `severity` 进索引与过滤；日志靠 FTS 全文 | 不做日志聚类（PRD 也没要求自动聚类） |
| Runbook 步骤逐项确认 + 审批记录 | **对齐（去掉审批）**：步骤勾选存本地，「审批」变自检清单 + `verified_at` | 单用户没有审批人 |
| Runbook 不直连生产执行 | **对齐，写进不做清单** | 安全红线 |
| 命令库 + 13 个字段 | **对齐**，字段收到 front-matter + 正文两段式 | 13 个字段全进 YAML 会让解析与渲染都变脆 |
| RAG（关键词 + 向量 + 元数据过滤） | **部分对齐**：关键词 + 元数据过滤已有，**向量检索延后** | 单机 1608MB 内存，向量库要常驻；FTS 在中文短查询上已调优过 |
| 引用展示（文档名 / 片段 / 版本 / 更新时间 / 跳转） | **对齐** | `/api/ai/ask` 已返回 cites |
| 七段式排查回答 | **对齐**（后端 prompt 常量） | — |
| 知识图谱（八类节点七类关系，可点） | **降级实现**：局部关系图，节点收敛为「条目 / 组件 / 标签」 | 全库图不可读 |
| 组件目录 | **对齐**，复用 `systems` + 新 `type: system` | 地基已在 |
| 标签合并 / 重命名 / 停用 / 统计 | **对齐** | 现有体检已能算未打标签，合并是纯数据操作 |
| 审核中心 + 版本 + 差异对比 + 恢复 | **裁剪审批，保留版本与 diff** | 无多人流转；版本与 diff 已有 |
| 用户权限 / 角色 / 操作审计 | **裁剪权限**，审计保留（现有 `/api/audit` 是知识体检，另需操作审计日志） | 单用户 |
| 有效期 / 定期复核 | **对齐**（`expires` + 工作台收口） | 运维文档最容易腐坏 |
| 企业级 SaaS 视觉规范 | **已对齐**（深蓝侧栏 + 白卡片 + 6~10px 圆角） | 无需返工 |

---

## 7. 改造清单（按文件，供实现期派单）

### 后端

| 文件 | 改动 |
|---|---|
| `server/store.py:24-33` | `TYPE_DIRS` 增 `"command": "60-commands"`；`KNOWN_ORDER` 增 `risk, readonly, env, expires, severity, signature, command, component` |
| `server/api.py` | `entries()` 支持 `system` / `type` / `risk` / `env` 过滤；新增 `GET /api/entry/<id>/aggregate`（组件页聚合） |
| `search/query.py:308` | 检索参数扩 `type` / `system` / `risk`；`signature` 命中加权 |
| `server/api.py`（模板） | `_templates/` 增 `command.md`、`system.md`；incident 模板补三节（不删旧节） |
| `server/store_audit.py` | 体检增第五类「将过期 / 已过期」 |
| `server/main.py` | 注册新路由；`_kb_needs_auth` 语义不变 |

### 前端（零构建，手写）

| 文件 | 改动 |
|---|---|
| `static/index.html:122-127` | chips 的 `data-ui-chip` 值改成类型枚举，去掉 `mind` |
| `static/app.js:4651 CARD_TYPE` / `bodyTypeOf()` | 卡片图标改由 `entry.type` 决定；`bodyTypeOf` 只留作「是否含图 / 代码」的次要标记 |
| `static/app.js:745 renderHome()` | 重写为 4 块工作台 |
| `static/app.js:4944` 起的 chips 事件 | 过滤键换成类型 |
| `static/app.js:4961-4963 soonMap` | 逐条落地（最近浏览走本地记录、标签管理走新页、图谱走局部图） |
| 新增命令详情与组件聚合视图 | 先并入 `app.js`，超过 2500 行再拆文件 |
| `static/style.css` | 追加风险横幅、步骤清单、徽标样式，沿用现有 CSS 变量与 6~10px 圆角 |

### 不改

`paintBody()` 分片上屏、6 种阅读背景、手机底部导航、`TOC_MIN_COL=560` 判据、`#h1` / `#meta` / `#body` id 契约、`bodyEl = $("body")`。

---

## 8. 分期与验收

### P0（先做：让类型可见）

1. `TYPE_DIRS` + `KNOWN_ORDER` 扩字段（含 `command`）。
2. chips 改类型过滤 + 卡片图标按 type + 徽标位。
3. 导航增六个类型入口，落地命令库空态与新条目创建。
4. `_templates/command.md`。

**验收**：新建一篇 `type: command` 能出现在命令库列表并可读；chips 切换后列表只出该类型；旧文档全部可读、无 front-matter 丢失；`python3 -m unittest discover -s tests` 不低于现有基线（实测 478 个用例，1 个与本次无关的既有失败 test_trash.test_restore_same_name_gets_suffix）。

### P1（结构化与检索）

5. `risk` / `readonly` / `env` / `severity` / `signature` / `expires` 落渲染与筛选。
6. 检索参数扩 type / system / risk + signature 加权。
7. 组件目录页 + 聚合接口。
8. 工作台四块。

**验收**：贴一段报错能搜到对应 incident；组件页列出的案例 / Runbook / 命令计数与全库扫描一致；工作台「今日复核」条数等于 `expires` 到期数。

### P2（图谱与体验）

9. 局部关系图。
10. 标签合并 / 停用 / 统计。
11. Runbook 步骤勾选 + 风险横幅 + 到期复核流。
12. 操作审计日志（与知识体检分开）。

**验收**：图谱节点点击可达条目；合并标签后旧标签引用全部改写且可回滚；步骤勾选刷新后仍在；审计记录保存 / 删除 / 恢复三类动作。

### 2.0 补充实现状态（基于 1.0 最新源码）

此前列入 P0 / P1 的类型入口、组合筛选、命令与组件视图、到期复核、Runbook 风险提示、知识工作台和编辑器均已在现有代码中落地。本补包补齐局部关系浏览、标签停用和操作记录三个剩余体验闭环：

- **局部关系图**：详情页“关系图”按显式出链、反向引用、同组件和共享标签分组；最多展示 30 个邻居。关系结果受扫描上限影响时，会标注截断或降级状态。
- **标签治理**：沿用既有使用统计和重命名/合并；新增停用/启用。停用只从“标签生成组件”的候选中隐藏，不删除或改写旧笔记中的标签。
- **个人操作记录**：新增 `GET /api/activity`，以 `_derived/activity.jsonl` 保存新建、更新、移入回收站、恢复、彻底删除、恢复历史版本、Runbook 复核、标签治理和组件批量生成事件。只记录时间、操作、条目 ID/标题/类型及简短说明，不记录正文、请求内容或 AI 对话。自动保存产生的同条目更新会在 60 秒内合并，文件最多保留 1000 条。

操作记录属于个人本地数据，不提供团队审计或多人身份归因。备份脚本打包整个 vault 时会包含该文件；“下载全部 Markdown”导出仍只导出知识文件和附件。

---

## 9. 不做清单（写死，避免以后当成遗漏）

- 用户、角色、权限、审批流。
- AI 直接执行命令、任何按钮触发生产操作。
- 向量库 / embedding 常驻服务（内存预算 1608MB）。
- Mermaid 客户端渲染（需外链库，违反零 CDN）。
- 全库力导向图谱。
- 独立「分类管理」页（分类即虚拟文件夹，树内就地管理）。
- 命令库与故障案例的独立数据库表。

---

## 10. 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| `KNOWN_ORDER` 扩字段影响往返写盘 | 字段丢失会污染数据 | 单测覆盖「未知字段原样保留」；先在副本 vault 上回归 |
| `backlinks` 500 篇上限 | 组件页聚合在库变大时少算 | 组件页走 `/api/entries?system=` 直查，不依赖 backlinks |
| `signature` 手填质量 | 报错检索命中率依赖录入习惯 | 从 incident 正文「证据链」小节自动预填候选 |
| chips 语义切换 | 找不到原先的「图片 / 代码」筛选 | 保留为漏斗里的次要筛选，不进一级 chips |
| 文档腐坏 | `expires` 没人维护就成摆设 | 工作台首块就是「今日复核」，不做通知、做前置可见 |
