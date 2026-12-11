# v19 验收标准（草稿保护 / Runbook 验证闭环 / AI 会话与引用 / 故障—问题—变更关联 / 编辑与列表完善）

> 依据：用户 2026-12-10 给出的五行开发表（P0 草稿保护、P1 Runbook 验证闭环、P1 AI 会话与引用可信度、P2 故障—问题—变更关联、P2 编辑与列表完善）。
> 每条分四段：**行为规格**（可验收的语句）、**验收步骤**（谁、怎么点、看什么）、**验收数据**（必须给数字，不接受“看起来正常”）、**失败判据**（出现即不通过）。

---

## 0. 通用验收环境与工具

- 本地实例：`cd /root/date/kb-app && KB_VAULT=<vault> KB_STATE_DIR=<state> KB_INDEX_PATH=<state>/index.db TMPDIR=/root/date/tmpsqlite nohup python3 -u /tmp/kbdev/run.py`（端口自选，密码沿用实例的 app.password）。
- 生产验收必须 `ssh kb-host` 在服务器上 curl，登录用 `Host: kb.example.com` + https；直接打 127.0.0.1:443 会落到别的服务。
- 单元测试基线：**607 用例全绿**（v18 收尾值）。v19 交付后要求 failures=0 且用例数 ≥ 650。
- 每条验收都要贴：命令原文 + 返回 JSON 片段 + 关键数字（毫秒/字节/hash 前 16 位），或 playwright 抓到的 DOM 数值（尺寸、文本、计数）。

---

## 1. P0 草稿保护

### 行为规格
1. 三个入口统一：编辑笔记（进入编辑态）、恢复草稿（阅读态草稿条 / 进入编辑时的拦截弹层）、“保存冲突”弹层，三者读写同一个草稿对象（localStorage 键 `kb.draft.<entryId>`，字段 title/body/at/base_mtime）。
2. 打开编辑器本身不写草稿：进入编辑态且未输入任何字符时，`kb.draft.<id>` 不存在；首次 title 或 body 变化后立即写入（≤100ms）。
3. 检测到草稿时先让用户选：**恢复 / 比较 / 丢弃**（弹层，不是一闪而过的 toast）。“比较”打开双栏：左=服务器当前版本，右=草稿，逐行标注差异行数。
4. 保存冲突：PUT 带 `base_mtime`；服务器发现文件 mtime 与 base_mtime 不一致 → 409 `{"error":"条目已被外部修改","server_mtime":…}`；前端弹三选：**覆盖保存 / 另存为副本 / 比较**。
5. 取消、关闭页面、保存冲突三种情况下，草稿内容必须仍在（刷新后仍可找回）。

### 验收步骤
1. 打开 `#/entry/<id>` → 点“编辑笔记” → 什么都不输入 → 查 `localStorage` 里 `kb.draft.<id>` → 必须为 null。
2. 输入 `DRAFT-PROBE-<随机>` → 等 300ms → 刷新页面（F5）→ 点“编辑笔记” → 必须弹出含“恢复/比较/丢弃”的弹层 → 点“恢复” → 正文里必须含该探针。
3. 同一流程，弹层点“比较” → 断言两栏都存在、差异行数 ≥1 且探针出现在右栏。
4. 再走一遍，弹层点“丢弃” → 阅读态正文不含探针，`kb.draft.<id>` 删除。
5. 冲突：编辑中另开 curl `PUT /api/entry/<id>` 改正文（模拟他人修改）→ 回到编辑器按 ⌘S/保存 → 必须出现 409 弹层；点“另存为副本” → 列表多一条副本，原条目标题不变；点弹层外/Esc → 草稿仍在（`kb.draft.<id>` 非空）。
6. 关页面：编辑中输入探针 → 直接关闭标签页 → 重开同一 URL → 点“编辑笔记” → 弹层出现且草稿含探针。

### 验收数据
- 步骤 1 的返回值必须是 `null`（不是 `{}`）。
- 步骤 2/6 的草稿 JSON 里 `body` 含探针、`at` 为 13 位时间戳。
- 步骤 5 的 409 响应体必须含 `server_mtime` 且为整数。
- 弹层按钮数量 = 3（恢复/比较/丢弃）与 3（覆盖/另存/比较），不得出现原生 `confirm`。

### 失败判据
- 进入编辑即产生草稿；或弹层缺失、只有 toast；或冲突被静默覆盖；或取消/关闭后草稿丢失。

---

## 2. P1 Runbook 验证闭环

### 行为规格
1. 验证结论绑定三要素写入 front-matter：`verify_at`、`verify_body_hash`（正文原始字节 sha256 前 16 位）、`verify_env`、`verify_version`、`verify_evidence`（列表）。
2. 判据：`pending = type=="runbook" and status=="verified" and (verify_body_hash != 当前正文 hash or verify_env != meta.env or verify_version != meta.version)`。
3. 正文或适用环境/版本变化 → 阅读页显示“当前版本待复核”横幅，体检页 `/api/audit` 的 `pending_review` 出现该条；只改标题/标签 → 不置待复核。
4. 普通状态选择器不能直接把 Runbook 标成已验证：PUT status=verified 且 hash 不匹配 → 400「请通过验证入口标记」。
5. 完成复核走 `POST /api/entry/<id>/verify`（env/version/evidence），复核后可查到该版本的验证证据（verify_at/verify_env/verify_version/verify_evidence + 历史版本记录）。

### 验收步骤
1. 对一条 runbook 调 verify（env=prod，version=1.4，evidence 两条）→ 读 `/api/entry/<id>` → 断言 `review_pending=false`、`verify_body_hash == sha256(body)[:16]`。
2. 用 curl PUT 改正文一个字符 → 再读 → 断言 `review_pending=true`、`review_reason="正文已修改"`；`/api/audit` 的 `pending_review` 里出现该 id，且 `stats.pending_review` 与其长度相等。
3. 只 PUT 改 title → `review_pending` 仍 false、`verify_at` 不变。
4. PUT `meta.status=verified`（不经过 verify 入口）→ 400，且文件 md5 前后一致。
5. 改 env（prod→test）→ `review_pending=true`、reason「适用环境变化」；再 verify 一次 → false，evidence 更新为新一批。
6. 阅读页（playwright）：待复核 runbook 的 `#read` 顶部出现“当前版本待复核”横幅，文案含原因；右侧信息区出现 verify_env/verify_version/verify_at 三行。

### 验收数据
- hash 一致性：`sha256(body 原始字节)[:16]` 与 `verify_body_hash` 逐字符相等。
- `/api/audit` 里 `stats.pending_review == len(pending_review)`。
- 400 前后 `md5sum` 相同（贴两个值）。
- 横幅 `getBoundingClientRect().top` 小于 `#h1` 的 top（不遮挡标题）。

### 失败判据
- 改正文后仍显示已验证；或状态选择器能绕过；或待复核没有出现在体检页；或旧证据被覆盖丢失（要求保留历史版本可查）。

---

## 3. P1 AI 会话与引用可信度

### 行为规格
1. 会话在服务端：`<KB_STATE_DIR>/ai-sessions/<sid>.json`，保留最近 6 轮；返回 `session_id` 与 `turn`。
2. 续问优先使用本会话最新轮次（最近 3 轮的问题、答案摘要、涉及条目 id 拼进上下文，≤2000 字）。
3. 引用必须能读到源笔记并识别版本：每条 cite 带 `version`（正文 sha256 前 16 位）、`mtime`、`alive`；源笔记已删除 → 该引用失效，全部失效则拒答（reason「引用的源笔记已删除」）。
4. 证据不足 → 返回 `missing`（≤3 条）向用户索取缺失信息；diagnose 模式下本轮证据推翻先前结论时，answer 首行必须是“修正判断：…”，并给“依据：…”。

### 验收步骤（三轮诊断）
1. 第 1 轮：给一个模糊故障现象（如“接口 502 但 CPU 不高”），记录 `session_id`、`turn=1`、cites 的 version。
2. 第 2 轮（同 session_id）：补一条现场记录（“nginx 日志 upstream timed out”），断言返回 `turn=2` 且 `history_turns≥1`；回答里必须出现第 1 轮的条目 id 或结论片段（证明确实带了上文）。
3. 第 3 轮：再补一条推翻性证据（“其实是 etcd leader 频繁切换，nginx 只是表象”），断言 answer 首行以“修正判断：”开头，且含“依据：”与第 3 轮证据 id。
4. 引用有效性：把第 1 轮某个 cite 的源笔记移到 `_trash/`，再问同一问题 → 该 cite 不再出现或 `alive=false`；把全部命中源笔记移走 → `refused=true`、`reason="引用的源笔记已删除"`。
5. 会话持久：重启进程后再用同一 `session_id` 续问 → `turn` 继续递增（证明落在 state 目录而非内存）。
6. 缺失信息：问“怎么修”不给任何对象 → `missing` 非空且 ≤3 条。

### 验收数据
- `turns` 数组长度：连问 7 轮后为 6。
- 第 3 轮 answer 前 20 字必须以“修正判断：”开头。
- cite 的 `version` 长度 = 16，且与该笔记正文 `sha256[:16]` 相等。
- 会话文件路径必须位于 `KB_STATE_DIR/ai-sessions/`，不得在 vault 内（`find /srv/kb-vault -name '*.json'` 为 0）。

### 失败判据
- 会话存在浏览器内存/localStorage 里（重启即丢）；或引用没有版本；或删了源笔记仍给出“有效引用”；或第 3 轮照抄第 1 轮结论且不写依据。

---

## 4. P2 故障—问题—变更关联

### 行为规格
1. front-matter `relations` 列表，元素 `"type:id"`，type ∈ incident/problem/change/runbook/guide/system。
2. `GET /api/entry/<id>/chain` 返回出边（该条目 relations）+ 入边（全库反查），出边在前；不存在的目标进 `broken`。
3. 组件页聚合在既有类型计数之外，能给出链路四类统计（chain: incident/problem/change/runbook）。
4. 阅读页右栏出现“关联链路”卡，按 故障 → 根因(问题) → 修复变更 → 验证结果 → 手册 的顺序渲染，点击可跳转。

### 验收步骤
1. 造一条链：incident A（relations 指向 problem B）→ problem B（指向 change C）→ change C（指向 runbook D）→ runbook D 已 verify。
2. 打开 A → `GET /api/entry/A/chain` → 必须含 B、C、D（双向解析后入边也要出现）；删掉 C 的文件 → 再查 → `broken` 含 `change:<C>`。
3. 组件页：对该链涉及的组件调 aggregate → `chain` 四类数字与 chain 里同类型条目数一致。
4. 阅读页（playwright）：右栏链路卡 4 行，顺序正确；点 runbook 行 → hash 变 `#/entry/D`，标题为 D。

### 验收数据
- `chain` 数组顺序：出边在前（索引 0 起连续为出边）。
- `broken` 里的字符串与原始 `type:id` 完全一致。
- aggregate.chain 四数之和 = chain 中去重条目数。
- 链路卡行数 = 4，点击后 `location.hash` 精确等于 `#/entry/<id>`。

### 失败判据
- 只能单向查到（出边查得到、反查不到）；或断链被静默丢弃；或卡片不可点。

---

## 5. P2 编辑与列表完善

### 行为规格
1. 标题修改走元数据更新：PUT 只带 `meta.title`（不带 body）→ 只重写 front-matter 的 title 行，正文**原始字节**不变（含 CRLF）。
2. 列表先筛选再分页，只读当页正文：`GET /api/entries?page=&page_size=` 返回 `{entries,total,page,page_size,has_more,body_reads}`；`body_reads` 等于当页读正文的篇数（≤page_size）。
3. 筛选总数准确：`total` 是筛选后的真实总数（不是当页或上限 200 的截断值）。

### 验收步骤
1. 造一篇 CRLF 正文的笔记（`printf 'a\r\nb\r\n'`），记录 `md5sum` 与正文字节长度 → PUT 只改 title → 断言正文 md5 与字节长度都不变、title 已变。
2. 501 篇样本库：`GET /api/entries?page=1&page_size=50` → `total=501`、`entries` 长度 50、`body_reads<=50`；`page=11` → 1 条、`has_more=false`。
3. 带筛选 `?type=runbook&page=1&page_size=20` → `total` 等于该类型真实篇数（与 `?type=runbook&limit=500` 的长度一致）。
4. 列表页（playwright）：底部分页条显示“第 1/11 页 · 共 501 篇”，点下一页 → 卡片换成第 51–100 篇且首屏渲染 ≤600ms。

### 验收数据
- 步骤 1：改标题后正文 md5 与改前逐字符相等，`\r\n` 计数不变。
- 步骤 2：`body_reads` 报数必须 ≤ 50（若读到全库 501 即失败）。
- 步骤 3：`total` 与真实条目数完全相等。
- 步骤 4：分页条文本含总数与页码，点击后 `location.hash` 带 `page=2`。

### 失败判据
- 改标题导致正文换行被规范化（`\r\n`→`\n`）；或列表翻页仍读全库正文；或 `total` 是上限值/当页值。

---

## 6. 交付门（整体）

| 门 | 内容 | 判据 |
| --- | --- | --- |
| G1 | 单元测试 | `python3 -m unittest discover -s tests` failures=0，用例数 ≥650 |
| G2 | 契约文档 | CONTRACT.md 增补 verify/chain/pending_review/entries 分页/ai session 五节 |
| G3 | 生产部署 | 备份 tar → rsync → `systemctl restart kb.service` → 9 文件双侧 md5 全等 |
| G4 | 线上冒烟 | /api/audit、/api/entries?page=1、/api/entry/<id>/chain、/api/trash 全 200；purge GET 405；匿名 401 |
| G5 | 回归红线 | 1440 四栏 256/360/600/224、1000 下 #toc display:none、390 scrollWidth===clientWidth、pageerror 为空、6 种 data-bg 与 paintBody 分片常量不被破坏 |
| G6 | 回滚点 | 备份文件路径 + `tar xzf … -C /opt/kb/app && systemctl restart kb.service` 记录在交付说明里 |

## 7. 当前实现假设（若与预期不符请指出，我会按你的口径改）
1. 验证证据只存 front-matter 的 `verify_evidence` 列表 + 历史版本（`_derived/history`），不建独立证据库。
2. 关联存放在条目自身 front-matter（`relations`），读取时双向解析；不建反向索引表。
3. AI 会话落在 `<KB_STATE_DIR>/ai-sessions/`（服务端单机 JSON），保留 6 轮；不做多用户隔离（单用户精简版定位）。
4. 列表分页在服务端做（page/page_size），前端保留“先筛选后分页”的顺序；`body_reads` 作为验收可观测字段随响应返回。

## 8. 验收结果（v19 交付，2026-12-10 22:47）

| 门 | 结果 | 证据 |
|---|---|---|
| G1 单元测试 | 通过 | `Ran 664 tests OK`（基线 619 → 664，新增 45 用例） |
| G2 契约文档 | 通过 | CONTRACT.md 745 行 / md5 `fc6ea7410858122e8666a12c39ce73fd`，含 §4.19 验证闭环、§4.20 关联链、§4.21 编辑与列表、§4.22 方法别名与 body drain、§4.23 AI 会话 |
| G3 生产部署 | 通过 | 备份 `/root/kb-app.bak-20261210-2245-v19.tar.gz`（1,480,167 B）；rsync static/ server/ ai/ + CONTRACT.md；11 文件双侧 md5 全等 |
| G4 线上冒烟 | 通过 | /api/entries?page=1&page_size=5 → total 17 / body_reads 5 / has_more true；/api/entry/<id> 顶层 `['body','id','meta','mtime','review']`；/api/audit 七键 + stats 七键（total 17 / untagged 0 / deadlinks 0 / duplicates 0 / stale 0 / expiring 0 / pending_review 0）；/api/trash 9 条含 8 字段；POST /api/entries → 400（别名生效，不再是 405）；匿名 /api/audit → 401；/static/app.js → 200 |
| G5 回归红线 | 通过 | 1440 四栏 256/360/600/224；1000 侧栏 64 + `#toc display:none`；390 `scrollWidth===clientWidth===390`、#pager 299/299；三档 pageerror 空；`node --check static/app.js` OK |
| G6 回滚点 | 已记录 | `ssh kb-host 'tar xzf /root/kb-app.bak-20261210-2245-v19.tar.gz -C /opt/kb && systemctl restart kb.service'` |

### 逐条功能验收数据

- **草稿保护**：进编辑 `draft_keys=[]`；输入探针后立即出现 `kb.draft.<id>`；刷新点编辑 → 弹层「发现未保存的草稿 / 草稿保存于 12-10 21:59 · 草稿 18 字 / 服务器当前 2 字」，三按钮齐全且未进编辑（`#edit.hidden=true`）；比较差异 → 8 个 `.dd-cell`、差异 4 行；恢复 → 正文含探针；丢弃 → 草稿键清空；Esc → 守卫弹层三选，取消后文本保留。
- **Runbook 验证闭环**：已验证 Runbook 改正文 → 阅读页横幅「当前版本待复核 · 正文已修改」+ 体检 `pending_review=1`；复核弹层预填环境与旧证据，21 条证据被就地拦下（「证据最多 20 条」）；提交后 `review.pending=false`；普通状态下拉里 `verified` 选项 disabled（文本「已验证（请用复核入口）」）；`PUT {status:verified}` → 400「请通过验证入口标记」。
- **AI 会话与引用**：三轮提问渲染「第 1 轮 / 第 2 轮 · 参考 1 轮上文 / 第 3 轮 · 参考 2 轮上文」；请求体第 2 次起带同一 `session_id`；`invalid_cites=2` → 「有 2 条引用因源笔记已删除被移除」；`missing` → 「需要补充：」；「新会话」清空对话区与 localStorage。
- **关联链**：`GET /api/entry/<id>/chain` 出边在前、缺失目标标 `exists=false` 并计入 `broken`；右栏「关联」卡渲染两行「标题 状态 ✕」，点 ✕ 删除后 `relations` 只剩缺失项；组件页 `aggregate.chain` 四计数与逐条链一致。
- **编辑与列表**：CRLF 笔记只改标题 → 正文 md5 `8bd88bda4bd5bac2c3c63d58132a45f6` 前后一致、`\r\n` 3→3；`base_mtime=1` → 409「条目已被外部修改」且不落盘；深链保存 PUT 体含 `base_mtime`，外部 `os.utime +40s` 后保存 → 冲突层「服务器 mtime：1796913786」、磁盘未被覆盖；121 篇 vault 分页 50/50/21、`body_reads` 等于当页条数、`#/list?page=2` 刷新保持、`type=runbook` 回流第 1 页 total 20。

### 交付说明

- 新增/改动源码：`ai/session.py`、`ai/ask.py`、`server/store.py`、`server/store_listing.py`、`server/store_audit.py`、`server/api.py`、`server/main.py`、`static/{index.html,app.js,style.css}`、`CONTRACT.md`；新增测试 `tests/test_verify_chain.py`、`tests/test_ai_session.py`、`tests/test_v19_*.py`。
- 生产 md5：app.js `517997d252b4fc1152b05ce3b134dae5`、index.html `790215edb87b76c2b16dd51baf1e899d`、style.css `849e5de956516f76aa38ee7247258af0`、store.py `151c137e350deb49b3e98cdd0c08f764`、store_listing.py `d8ec215aea4d95090c8c88a99b6f5cef`、store_audit.py `50f0b1abd3f6b06f0c7b7c4518a74405`、api.py `a5a2436bfb1f58c3322729d0805f7bf6`、main.py `1ffa908bbf78210d5c6f041e323b5eec`、ai/session.py `60c930182bb3a9904f58fd6f84c1b8f0`、ai/ask.py `cb7506a58dbddd48daadb03bcf988eaf`、CONTRACT.md `fc6ea7410858122e8666a12c39ce73fd`。
- 已知未修（不阻塞）：`#ui-count-fav` 仍按当前页统计；深链打开会先发一次 `page=1&page_size=50` 的既有启动请求；冲突弹层展示服务端 error 原文（3 行）。