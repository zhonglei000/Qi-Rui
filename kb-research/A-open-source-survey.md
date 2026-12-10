# 单人自用运维知识库：现成开源方案横评

> 调研范围：12 个候选（含 2 个补充候选 FlatNotes / BookStack）。版本号与发布时间均取自 2026-11-04 实际抓取的 GitHub Releases API 返回，对应可点开的 Releases 页见表格「来源」列；部署与存储事实取自官方文档、官方站点与仓库 docker-compose。凡未经抓取验证的判断，正文标注「需实测」或「未核实」。
> 目标环境（**规划后期更正**：真实部署目标是阿里云跳板机 jumpbox，不是调研发起时的开发机）：Rocky Linux 9.7 / 2 vCPU / **1608MB 内存**（可用 ~1067MB）/ 根分区剩 17G / Docker 29.5.0（Swarm active）/ nginx 占 80·81·443·8080·28080·29999 / **无 Node 运行时** / Python 3.9（sqlite3 3.34.1，FTS5 可用）。内存比初版假设更紧，故本报告中「内存敏感」的结论只会更成立，不会失效。

## ① 一句话结论

**在这台 2C/3.7G、只服务一个人的机器上，唯一不会把「运维」变成「运维自己那套知识库」的路线是「Markdown 文件为唯一真相源 + 一个轻量索引/浏览层」**——SilverBullet 或 Obsidian+Git 直接可用；Docmost/Outline/AFFiNE 这类数据库 + 多容器方案在功能上更像样，但以本机剩余 1.5GB 内存和单人使用收益来看，属于"买椟还珠"。

## ② 横向对比表

> 内存为**估算区间**（依据 compose 里的服务数量与运行时类型推算，非实测 RSS，均为「需实测」项）。所有版本号/日期来自下方「来源」列的 Releases 页面。

### 表 A：版本 / 技术栈 / 存储 / 搜索

| 方案 | 最新版本 · 发布时间 | 技术栈 | 数据存储形态 / 能否导出普通 MD | 全文搜索实现 · 中文分词 | 来源 |
|---|---|---|---|---|---|
| Memos | 26.11.0 · 2026-11-01 | Go + React | 元数据与正文入库（默认 SQLite，可换 Postgres），附件落盘；**不是文件库**，导出靠 API/备份 dump，非目录级 MD | 站内搜索基于数据库查询；中文按字面匹配为主，无分词器可插，**需实测** | [Releases 26.11.0](https://github.com/usememos/memos/releases/tag/26.11.0) · [官方文档](https://usememos.com/docs) |
| Docmost | v0.97.0 · 2026-10-25 | TypeScript（NestJS + React/ProseMirror） | 页面 JSON 正文存 Postgres，附件走 S3/本地；官方支持导出 Markdown，**有损**（块结构→MD） | Postgres 全文检索；中文需自行加 zhparser/pg_jieba 类扩展，官方未内置，**需实测** | [Releases v0.97.0](https://github.com/docmost/docmost/releases/tag/v0.97.0) · [官方 compose](https://github.com/docmost/docmost/blob/main/docker-compose.yml) |
| Outline | v1.12.0 · 2026-10-23 | TypeScript（Node + React/ProseMirror） | 文档树存 Postgres，附件需 S3 兼容对象存储；支持 MD/HTML 导出，**有损** | Postgres FTS（tsvector）+ 前缀匹配；中文分词同样依赖外部扩展，**需实测** | [Releases v1.12.0](https://github.com/outline/outline/releases/tag/v1.12.0) · [官方 compose](https://github.com/outline/outline/blob/main/docker-compose.yml) |
| TriliumNext | v0.106.1 · 2026-10-23 | TypeScript（Node + 前端）/ AGPL-3.0 | 单文件 SQLite（document.db）为载体，树状笔记；官方提供 Markdown 导入/导出（结构有损） | 内置全文搜索（SQLite FTS）；CJK 依赖 SQLite 分词器，效果**需实测** | [Releases v0.106.1](https://github.com/TriliumNext/Trilium/releases/tag/v0.106.1) · [导入导出文档](https://docs.triliumnotes.org/user-guide/concepts/import-export) |
| Wiki.js | 3.0.2 · 2026-11-02 | TypeScript（Node）+ 多数据库 | 页面内容存数据库（Markdown 源可存取），Git 同步存储后端可让 **MD 与文件系统对齐** | 可插 Postgres 搜索模块（文档要求 `pg_trgm` 扩展）或 Elasticsearch/Meilisearch/Algolia；trigram 对中文子串相对友好，**需实测** | [Releases 3.0.2](https://github.com/requarks/wiki/releases/tag/3.0.2) · [安装要求](https://docs.requarks.io/install/requirements) |
| SilverBullet | 2.12.1 · 2026-10-12 | TypeScript（Deno 运行时） | **纯文件**：一个文件夹即 Space，MD + 图片 + PDF 原样落地，官网原话「Your notes are markdown in an ordinary folder」 | 客户端/站内索引搜索；CJK 分词**需实测**（可写自定义索引脚本） | [Releases 2.12.1](https://github.com/silverbulletmd/silverbullet/releases/tag/2.12.1) · [官方站点](https://silverbullet.md/) |
| Obsidian(+Git/Sync) | 1.15.0 · 2026-11-02 | 桌面 Electron（**闭源**）+ 社区插件 | **纯文件**（Vault = 目录），原生 MD，无锁定 | 本地索引（文件名/全文/正则）；中文按子串匹配，可用性好，**需实测大 Vault 性能** | [Releases v1.15.0](https://github.com/obsidianmd/obsidian-releases/releases/tag/v1.15.0) · [官网](https://obsidian.md/) |
| Logseq | 2.0.2 · 2026-10-07 | Clojure(Script) + Electron | 1.x 为纯 MD/org 文件；**2.0 转向 DB 版图**，真相源变为本地数据库，导出 MD 保真度**需实测/未核实** | 本地索引；CJK 表现**需实测** | [Releases 2.0.2](https://github.com/logseq/logseq/releases/tag/2.0.2) |
| Joplin(+Joplin Server) | v3.7.22 · 2026-10-28 | TypeScript + Electron/CLI；Server 为 Node | 笔记存客户端 SQLite（非文件库）；Server 端 Postgres/SQLite 做同步；支持 MD 导出（资源路径会变） | SQLite FTS（历史为 FTS4）；CJK 分词弱是长期已知痛点，**需实测** | [Releases v3.7.22](https://github.com/laurent22/joplin/releases/tag/v3.7.22) |
| AFFiNE | v0.27.4 · 2026-08-18 | TypeScript（BlockSuite/Yjs + Node） | 文档为块化 Yjs 二进制，存 Postgres/本地；可导出 MD，**有损** | 内置搜索；中文分词**未核实** | [Releases v0.27.4](https://github.com/toeverything/AFFiNE/releases/tag/v0.27.4) |
| BookStack | v26.09.2 · 2026-10-20 | PHP（Laravel）+ MySQL/Postgres | 内容存数据库（书/章/页三级），原生 Markdown 编辑器可用；官方文档有 Exporting & Importing | 数据库全文检索（官方文档 Searching Content）；CJK 需 DB 侧 ngram 配置，**需实测** | [Releases v26.09.2](https://github.com/BookStackApp/BookStack/releases/tag/v26.09.2) · [官方文档](https://www.bookstackapp.com/docs/) |
| FlatNotes | v5.5.5 · 2026-08-29 | Python(FastAPI) + Vue | **纯文件**：MD 文件即真相源，SQLite 仅作索引；无锁定 | SQLite FTS 索引；CJK 效果**需实测** | [Releases v5.5.5](https://github.com/dullage/flatnotes/releases/tag/v5.5.5) |

### 表 B：长文体验 / AI / 部署与单人运维成本

| 方案 | 长文写作（大纲·TOC·分屏·大文件） | 内置 AI | 部署依赖（容器数 / 内存，估） | 单人运维成本（升级/备份/迁移） | 来源 |
|---|---|---|---|---|---|
| Memos | 短句/卡片导向；无大纲、无 TOC、无分屏；242KB 级长文在富文本编辑器里会明显吃力（需实测） | 无官方 AI | 1 容器 + 数据目录；内存 150–300MB | 极低：换镜像即升级，备份 = 拷数据目录；但迁移到别家要写脚本 | [官方文档](https://usememos.com/docs) |
| Docmost | 块编辑器，有目录/嵌套页；大文档性能中等（需实测） | 无（生态插件另说） | 3 容器（app+postgres+redis，官方 compose 固定）；内存 800MB–1.5G | 中：pg_dump + 附件目录；升级含 DB 迁移，需读 release note | [官方 compose](https://github.com/docmost/docmost/blob/main/docker-compose.yml) |
| Outline | 长文与排版最舒服之一，TOC/目录/侧栏齐；超大单页仍走 ProseMirror（需实测） | 有（编辑器内 AI 能力，需配 key） | 3+ 容器（app+postgres+redis）+ S3/MinIO；内存 1.5–2.5G | 较高：对象存储、OIDC/邮件、升级频繁；单人属过度配置 | [官方 compose](https://github.com/outline/outline/blob/main/docker-compose.yml) |
| TriliumNext | 树 + 富文本，分屏弱；导出 MD 有损（脚本/模板类笔记易丢结构） | 有（版本内置 LLM 相关能力，具体形态需实测） | 1 容器 + 数据卷；内存 250–500MB | 低：备份 = 拷 document.db；但单文件损坏即全库风险，需定期 dump | [导入导出文档](https://docs.triliumnotes.org/user-guide/concepts/import-export) |
| Wiki.js | 有 TOC/分屏预览；3.x 重写后生态仍在追赶（需实测） | 无官方 AI | 1–2 容器（app + PG）；内存 500MB–1G | 中：升级曾有破坏性变更；备份 = DB dump + Git 后端 | [安装要求](https://docs.requarks.io/install/requirements) |
| SilverBullet | 纯键盘流 + Live Preview，长文顺手；无传统 TOC 面板但有目录/大纲脚本；文件级读写，242KB 单页尚可（需实测） | 有（内置 AI/LLM 插件式能力，需配 key） | 1 容器；内存 80–200MB | 极低：备份 = rsync/git；升级换镜像；迁移零成本（文件就是答案） | [官方站点](https://silverbullet.md/) |
| Obsidian(+Git/Sync) | 长文最强（大纲、分屏、TOC 插件、Vim 模式）；超大文件也可用（需实测） | 有（插件生态 + 官方 AI 能力，闭源部分需核实） | 0 容器（桌面端）；同步靠 Git 或付费 Sync | 极低（无服务端）；但"自托管"退化为"本机 + Git 仓库" | [官网](https://obsidian.md/) |
| Logseq | 大纲/块引用强，长文弱（块化思维）；DB 版迁移期风险 | 无官方 AI（社区插件） | 0 容器（桌面/浏览器端） | 低（无服务端）；2.0 DB 迁移是主要不确定性 | [Releases 2.0.2](https://github.com/logseq/logseq/releases/tag/2.0.2) |
| Joplin(+Server) | 富文本/MD 双模；长文一般，无强大纲 | 有（插件/内置 AI 相关功能，需实测） | 2 容器（server + PG）或 1 容器 SQLite；内存 300MB–1G | 中：同步协议自成一派；备份 = DB dump；客户端升级节奏快 | [Releases v3.7.22](https://github.com/laurent22/joplin/releases/tag/v3.7.22) |
| AFFiNE | 白板 + 文档双模，长文一般；资源占用高（需实测） | 有（AI 功能，需配 key） | 3+ 容器（app+postgres+redis，官方自托管）；内存 1.5–3G | 高：版本迭代快、DB schema 变动多 | [Releases v0.27.4](https://github.com/toeverything/AFFiNE/releases/tag/v0.27.4) |
| BookStack | 书/章/页结构天生适合运维手册；MD 编辑器 + WYSIWYG 双模；TOC 有 | 无官方 AI | 1–2 容器（app + MySQL/PG）；内存 400MB–1G | 低-中：PHP 升级简单，备份 = DB dump + uploads 目录 | [官方文档](https://www.bookstackapp.com/docs/) |
| FlatNotes | 纯 MD 编辑器，无大纲/TOC；胜在轻；大文件表现好（需实测） | 无 | 1 容器；内存 60–150MB | 极低：文件即备份；社区小、版本节奏慢 | [Releases v5.5.5](https://github.com/dullage/flatnotes/releases/tag/v5.5.5) |

## ③ 各方案短评（每则 ≤12 行）

### 1. Memos（26.11.0 / 2026-11-01）
- 定位是「碎片记录流」，不是文档库：无树、无目录、无 TOC，97 篇运维长文搬进去会退化成时间线。
- 正文进数据库，242KB 单篇在它的编辑器里属于逆用法（需实测）。
- 部署是真轻：官方文档就是「单容器 + 持久化数据目录」，1 核内存都够。
- 中文搜索靠字面匹配，能搜到但排序与召回一般（需实测）。
- 备份简单，迁移到别家最难——因为导出不是目录级 MD。
- **不适合本场景**：它解决"随手记"，而你要解决"97 篇长文档的可检索归档"。

### 2. Docmost（v0.97.0 / 2026-10-25）
- Confluence 平替里最像样的一档：空间/嵌套页/权限/评论都齐全，编辑体验顺。
- 但官方 compose 就是 app+postgres+redis 三件套，本机可用 1.5GB 内存要跟 30800 服务分。
- 中文全文检索官方没内置分词，得进容器装扩展或外挂引擎——这不是"开箱即用"。
- 导出 MD 是块→MD 的降级转换，表格/嵌套结构会走形（需实测）。
- 单人用它的权限/协作/评论体系，等于给一个人配了一整套 OA。
- 升级需要跟 DB 迁移，版本还在 0.x，破坏性变更概率不低。
- **不适合本场景**：功能收益（协作）与资源代价（3 容器）都指向团队，不指向单人。

### 3. Outline（v1.12.0 / 2026-10-23）
- 编辑与排版体验是这批里最好的，长文、目录、引用、代码块都成熟。
- 代价是它按 SaaS 架构设计：Postgres + Redis + **对象存储**，缺 S3/MinIO 会在附件上卡住。
- 官方 compose 只是最简版，生产还要配 OIDC、SMTP、反向代理——对单人像在部署一个小型 SaaS。
- 中文搜索同样是 Postgres FTS + 外部扩展问题。
- 许可证在 API 里返回 NOASSERTION（非标准 OSI 标识），商用/二次分发前要读条款。
- **不适合本场景**：3.7G 内存的跳板机上跑它，等于用一半内存换一个"更像公司"的界面。

### 4. TriliumNext（v0.106.1 / 2026-10-23）
- 最贴合"运维笔记"的一档：树状层级 + 属性 + 脚本，天然适配"主机→中间件→故障案例"。
- 单容器、单 SQLite 文件，备份就是拷一个文件，迁移也简单。
- 代价是"文件真相源"消失：document.db 是黑盒，Markdown 导出是有损降级（官方 Import & Export 文档明确是导入/导出，而非直读文件）。
- 内置搜索是 SQLite FTS，中文效果取决于分词配置（需实测）。
- 有内置 AI 相关能力，但形态与开关需实测，不能当卖点。
- 单文件库的灾难面：文件损坏 = 全库风险，必须配定期 dump。
- **不适合本场景**：你已有 97 篇零散 MD，它的强项是"从零建树"，而不是"接管文件夹"。

### 5. Wiki.js（3.0.2 / 2026-11-02）
- 唯一能同时给"数据库站"和"Git 里的 MD 文件"的方案：存储后端可指向 Git 仓库，文件与站点双向对齐。
- 官方要求文档写得很直：推荐 PostgreSQL；SQLite 不推荐用于生产，且 MySQL/SQLite 在下一个大版本将不再支持。
- Postgres 搜索模块需要 `pg_trgm` 扩展；trigram 对中文子串检索相对友好，但排序质量另说（需实测）。
- 3.x 是一次重写，生态/主题/插件仍在恢复期，社区教程大量停留在 2.x，容易踩坑。
- 编辑器 Markdown 优先，长文可分屏预览，但大纲/TOC 能力一般。
- **不适合本场景**：单人运维要的是"少一个要维护的系统"，而它本身就是一个需要长期照看的 CMS。

### 6. SilverBullet（2.12.1 / 2026-10-12）
- 唯一把"纯文件 + 可编程 + 单容器"三件事同时做到的候选：Space 就是文件夹，官网原话「Your notes are markdown in an ordinary folder」。
- 单容器、Deno 运行时、内存占用小，2C/3.7G 上属于"几乎不占地方"。
- Markdown 原样落盘 → 备份 = rsync/git，迁移成本 ≈ 0，退出成本极低（这一点对产品选型最重要）。
- Live Preview + 键盘流 + wiki-link + 页面内查询（脚本），很适合"命令片段/巡检清单"类运维内容。
- 代价：生态小（6.5k star 量级），没有传统 TOC 侧栏，富文本/表格编辑不如 Docmost；中文分词需实测。
- 移动端/协作几乎为零——但对单人本地/内网使用不是问题。
- **不适合本场景的理由（很小）**：如果你需要"给别人看的漂亮门户"，它的界面偏极客。

### 7. Obsidian（1.15.0 / 2026-11-02，含 Git/Sync 同步）
- 客户端体验天花板：大纲、分屏、TOC、Vim、插件生态，242KB 级长文也能扛（需实测）。
- 数据是纯文件 Vault，Git 同步即可实现"自托管"——但严格说这是"零服务端"，不是"自托管 Web 服务"。
- **闭源**是硬约束：不接受闭源的话直接出局；官方 Sync 是付费服务（价格未核实）。
- 多端并发编辑靠 Git 会有冲突，手机端体验一般。
- 无内置服务端搜索/分享，团队与多设备检索靠插件。
- **不适合本场景**：如果你要的是"浏览器里随时访问的内网知识库"，它给不了；如果只要"单人本机最强写作"，它是第一。

### 8. Logseq（2.0.2 / 2026-10-07）
- 大纲/块引用/日记流的思想最先进，但"长文"不是它的舒适区。
- 2.0 转向 DB 版图后，真相源不再是 Markdown 文件夹，导出保真度需实测（未核实细节）。
- 无服务端，自托管范畴内等于"本机应用"。
- 中文支持一般，靠社区插件补。
- **不适合本场景**：97 篇结构化运维文档需要"章节"，而不是"块"。

### 9. Joplin（v3.7.22 / 2026-10-28，含 Joplin Server）
- 同步体系最完整（E2EE、多端），但笔记存客户端 SQLite，仍不是文件库。
- 自建 Joplin Server 后是 2 容器（+ Postgres）或 1 容器（SQLite），中等偏轻。
- 全文搜索长期基于 SQLite FTS，中文召回是历史痛点（需实测）。
- 客户端升级频繁，单人维护成本不高但也不算低。
- **不适合本场景**：它是"笔记同步工具"，不是"文档站"，缺目录/门户诉求。

### 10. AFFiNE（v0.27.4 / 2026-08-18）
- 白板 + 文档双模很酷，但块化 Yjs 存储 + 多容器，资源占用是这批里最高的档位。
- 版本节奏快、schema 变动多，单人自托管属于"给自己找活干"。
- 导出 MD 有损；AI 功能需配 key。
- 最近版本发布于 2026-08-18，与推送活跃度（2026-11-02 仍有提交）形成反差，发版策略未核实。
- **不适合本场景**：3.7G 内存跑 AFFiNE，等于把跳板机变成实验机。

### 11. BookStack（v26.09.2 / 2026-10-20）
- 结构（书架/书/章/页）几乎是为"运维手册"设计的，最接近你脑子里"知识库"的样子。
- PHP + MySQL/PG，1–2 容器，内存可控，中文界面完整。
- 内容存数据库，备份 = dump + uploads；导出有官方文档路径。
- 搜索是 DB 全文检索，中文需 DB 侧配置（ngram/分词），否则召回差（需实测）。
- 生态老派、编辑器不算现代，但稳定。
- **不适合本场景的理由（很小）**：它把 MD 收进数据库，你现有 97 篇文件的"文件即真相"优势会消失。

### 12. FlatNotes（v5.5.5 / 2026-08-29）——补充候选
- 最接近"我要一个能搜索的 MD 文件夹"的答案：文件即库，SQLite 只做索引，单容器 100MB 级。
- 无 TOC/大纲/插件，长文写作体验等于"高级文本框"。
- 社区小（3.3k star 量级）、最近发版 2026-08，节奏偏慢，长期维护需自己评估。
- **不适合本场景**：写作体验撑不起 242KB 级文档的日常编辑。

## ④ Top3 推荐

**1) SilverBullet** —— 纯文件 + 单容器 + 可编程，退出成本 ≈ 0
- 为什么第一：你的核心资产是 97 篇 MD，任何"必须导入再导出"的方案都在增加锁定风险；SilverBullet 让文件夹继续是文件夹，同时补上 wiki-link、搜索、Live Preview 与脚本能力。
- 资源上几乎无感（单容器，估算 80–200MB），不会跟 30800 那个面板抢内存。
- 已知风险：中文分词与大文件性能需实测；生态小，遇到坑要自己改（MIT 许可，可改）。

**2) Obsidian + Git（同步）** —— 单人写作体验最优，零服务端
- 为什么第二：如果"必须有 Web 内网访问"不是硬需求，它是综合体验最好的答案，且天然满足"备份 = git push"。
- 为什么不是第一：闭源 + 无服务端；多设备/浏览器访问要靠额外方案，Git 并发编辑冲突难解。

**3) TriliumNext** —— 想要"知识树 + 属性 + 脚本"时的最优单容器解
- 为什么第三：树状结构最贴合"主机→组件→故障"的运维心智，单 SQLite 文件好备份。
- 为什么不是第一：document.db 是黑盒，Markdown 导出有损——与"文件即真相"的诉求方向相反。

> 若愿意接受 3 容器、且未来可能多人看：把 **Docmost** 提到第二梯队首位（编辑体验与结构优于 TriliumNext，代价是内存与中文检索配置）。

## ⑤ 两个最容易被高估的方案

**1) Outline —— "看起来最专业，实际是最重的运维包袱"**
- 翻车点 A：**对象存储**。它按 SaaS 架构设计，附件需要 S3/MinIO；只用最简 compose 的人常在"传图 500"上卡住（compose 里只有 app/postgres/redis，存储部分要自己补）。
- 翻车点 B：**内存与组件数**。Postgres + Redis + Node + 对象存储，本机剩余 1.5GB 内存很紧，OOM 时先死的是你原有的 30800 面板。
- 翻车点 C：**中文检索**。Postgres FTS 默认分词对中文几乎不可用，要么装扩展要么接受"搜不到"。
- 翻车点 D：许可证在 API 里返回 NOASSERTION，二次分发前要读条款。
- 结论：它是"团队文档站"的优等生，不是"单人跳板机知识库"的答案。

**2) Wiki.js —— "看着像万能，实际是长期照看的 CMS"**
- 翻车点 A：官方文档自己写明 SQLite 不推荐用于生产、MySQL/SQLite 下个大版本不再支持——升级路径是被迫的。
- 翻车点 B：搜索要装引擎或开 `pg_trgm`，中文效果取决于这个决策，而不是开箱即得。
- 翻车点 C：3.x 是重写，社区资料大量停留在 2.x，照旧教程操作容易踩空。
- 翻车点 D：单人要维护"站点 + 数据库 + 搜索 + 主题/插件"，长期成本高于收益。
- 结论：它的 Git 存储后端确实亮眼（能让 MD 与站点对齐），但为此付出的维护面太大。

**次席提醒（不算翻车，算误配）**：Memos 常被当成"轻量知识库"推荐，实际是碎片流；把 97 篇长文塞进去，会得到一堆没有层级的卡片。

## ⑥ 若自研，应借鉴的设计（≤15 行）

1. **文件为真相源，索引可重建**：MD + front-matter 落盘，SQLite 只存索引；删库不删数据（SilverBullet/FlatNotes 的核心）。
2. **CJK 检索用 trigram 或字符级 n-gram**，不要指望整句 token；索引层与渲染层解耦，换引擎不改数据。
3. **wiki-link + 反链**：`[[页面]]` 解析成双向引用——"这台机器出现在哪些故障里"比目录更有用。
4. **稳定 slug / 永久 URL**：页面改名不改 URL（链接腐烂比搜索差更致命）。
5. **增量索引 + 文件监听**：97 篇→上千篇时全量重建会疼。
6. **导入/导出往返无损**：先定死最小 schema（标题/标签/时间/正文），再谈富文本。
7. **单容器 + 单数据卷**：不引 Redis、不引对象存储。
8. **备份设计成一条命令**（rsync/tar），并把恢复演练写进文档——它是知识库的第一篇。
9. **代码块与命令片段是一等公民**：可复制、带语言标注、长输出可折叠。
10. **大文件分片渲染**：242KB 单篇要秒开（虚拟滚动/分段）——这是现成方案普遍的短板。
11. **AI 只做检索与摘要层**，不进存储层：换模型不影响数据（Trilium/Outline 的做法）。
12. **版本历史基于 git**，不自造：单人场景下 `git log` 就是审计日志。
13. **不自研编辑器**：用成熟 MD 编辑器内核（CodeMirror 6 一类）+ 预览，力气花在索引与结构。
14. **升级路径留降级开关**：schema 版本号 + 迁移脚本 + 回滚（Wiki.js 3.x 的教训）。
15. **明确写死"不做"**：多人协作/权限/评论/OIDC 一律不做——这是这类方案翻车的真正来源。

## 附 A：也看过（不展开）

- **AppFlowy**（与 AFFiNE 同赛道的本地优先工作区，自托管资源需求同样偏高）
- **SiYuan / Anytype 类个人知识工具**（客户端形态或闭源倾向，不满足"单机 Web 自托管"诉求）
- **MkDocs / Docusaurus 类静态站**（MD 编译成站，搜索靠 Pagefind/Algolia，无在线编辑）
- **Gitea/Forgejo Wiki**（仓库即文档，但编辑体验与检索弱）

## 附 B：未核实事项与说明

1. **中文分词实测**：所有方案的 CJK 分词效果均未在真机实测，表中"需实测"即此意；判断依据是各方案公开的搜索实现（Postgres FTS / SQLite FTS / trigram）。
2. **内存数字**：全部为按 compose 服务数量推算的估算区间，非实测 RSS。
3. **AFFiNE 自托管容器清单**：官方 compose 路径已变更（抓取返回 404），容器数按"app + postgres + redis"的通用架构推断，未核实。
4. **Logseq 2.0 的 DB 化与 MD 导出保真度**：仅从版本号与公开资料判断，未抓到官方迁移文档原文。
5. **Obsidian Sync 价格**：未抓取定价页，故不写具体金额。
6. **版本号/发布日期口径**：全部来自 GitHub Releases API（2026-11-04 抓取），对应仓库 Releases 页面见表格「来源」列；star 数为同批 API 返回的 stargazers_count。
